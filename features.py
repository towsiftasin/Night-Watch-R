"""Phase 3 - computes facts for ONE event being evaluated.

FactContext.get(name) returns the fact's value, or None when it is missing.
Results are cached per context, so a fact is computed once per event.

Rules (Rule Language PDF 1.6), all applied here:
  - history = valid, non-duplicate events already processed, whatever
    decision they got; it is never cleared by RULES_UPDATE
  - a past event counts only if it has the same value as the current event at
    the feature's key; current event without that value -> feature missing;
    a past event without it never counts
  - window "in the W minutes before" = past ts in [t-W, t], both ends included
  - "minutes since" = whole minutes, rounded down
  - the current event counts only where the table says so, and only if it
    qualifies (right type, passes the filter)
"""

import json
from datetime import date, datetime, timedelta

import keywords


def _path(event, path):
    """Dotted path into an event dict. Absent or null -> None (missing)."""
    node = event
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _same_value(a, b):
    return a is not None and b is not None and type(a) is type(b) and a == b


def _passes(where, event):
    if where is None:
        return True
    path, op, expected = where
    v = _path(event, path)
    if op == "is":
        return v is expected
    if op == "missing":
        return v is None
    if op == "gte":
        return _is_int(v) and v >= expected
    if op == "lte":
        return _is_int(v) and v <= expected
    return False


class FactContext:
    def __init__(self, session, event):
        self.session = session
        self.event = event
        self.dt = datetime.fromisoformat(event["ts"])
        self._cache = {}

    def get(self, name):
        if name not in self._cache:
            self._cache[name] = self._compute(name)
        return self._cache[name]

    # ------------------------------------------------------------------
    def _compute(self, name):
        if name.startswith("event."):
            return _path(self.event, name[len("event."):])
        if name in keywords.FEATURES:
            return self._feature(keywords.FEATURES[name])
        if name in keywords.BUILTINS:
            return self._builtin(name)
        return None                      # not in the table -> missing

    # ---------------------------------------------------------- features
    def _selected(self, spec):
        """[(dt, event)] that count, oldest first, or None if key is missing."""
        key_value = _path(self.event, spec["key"])
        if key_value is None:
            return None
        low = None
        if spec["window"] is not None:
            low = self.dt - timedelta(minutes=spec["window"])
        picked = []
        for h in self.session.history.entries:
            if h["type"] not in spec["types"] or h["dt"] > self.dt:
                continue
            if low is not None and h["dt"] < low:
                continue
            e = h["event"]
            if not _same_value(_path(e, spec["key"]), key_value):
                continue
            if _passes(spec["where"], e):
                picked.append((h["dt"], e))
        if (spec["current"] and self.event["type"] in spec["types"]
                and _passes(spec["where"], self.event)):
            picked.append((self.dt, self.event))
        return picked

    def _feature(self, spec):
        picked = self._selected(spec)
        if picked is None:
            return None
        kind = spec["kind"]
        if kind == "count":
            return len(picked)
        if kind == "distinct":
            seen = set()
            for _, e in picked:
                v = _path(e, spec["field"])
                if v is not None:
                    seen.add((type(v).__name__, json.dumps(v, sort_keys=True)))
            return len(seen)
        if kind in ("sum", "max"):
            amounts = [a for a in (_path(e, "amount") for _, e in picked)
                       if _is_int(a)]
            if kind == "sum":
                return sum(amounts)
            return max(amounts) if amounts else None
        if not picked:                               # last / mins_since
            return None
        last_dt, last_event = picked[-1]
        if kind == "last":
            return _path(last_event, spec["field"])
        return int((self.dt - last_dt).total_seconds() // 60)

    # ---------------------------------------------------------- built-ins
    def _builtin(self, name):
        e, etype = self.event, self.event["type"]
        if name.startswith("counterparty."):
            if etype != "TRANSFER":                  # transfers only
                return None
            return self._counterparty_fact(name)
        if etype not in keywords.OUT4:               # money-out events only
            return None
        if name == "account.balance":
            return self.session.ledger.balance(e["account_id"])
        if name == "txn.hour":
            return int(e["ts"][11:13])               # ts is already Dhaka time
        if name == "txn.geo_is_home":
            geo = _path(e, "geo")
            home = _path(e, "customer.home_geo")
            if geo is None or home is None:
                return None
            return geo == home
        if name == "txn.amount_pct_of_monthly_avg":
            amount = _path(e, "amount")
            avg = _path(e, "customer.avg_monthly_out")
            if not _is_int(amount) or not _is_int(avg):
                return None
            return amount * 100 // max(1, avg)
        return None

    def _counterparty_fact(self, name):
        e = self.event
        cp = e.get("counterparty")
        if not isinstance(cp, dict):
            return None
        if name == "counterparty.is_new":
            return cp.get("first_seen") is None
        if name == "counterparty.first_seen_days":
            first_seen = cp.get("first_seen")
            if first_seen is None:
                return None
            today = date.fromisoformat(e["ts"][:10])     # Dhaka calendar day
            return (today - date.fromisoformat(first_seen)).days
        if name == "counterparty.confirmed_fraud":
            return cp.get("account_id") in self.session.ledger.fraud_payees
        if name == "counterparty.mins_since_beneficiary_add":
            customer = _path(e, "customer.id")
            payee = cp.get("account_id")
            latest = None
            for h in self.session.history.entries:
                if h["type"] != "BENEFICIARY_ADD" or h["dt"] > self.dt:
                    continue
                he = h["event"]
                if (_same_value(_path(he, "customer.id"), customer)
                        and _same_value(_path(he, "beneficiary.account_id"), payee)):
                    latest = h["dt"]
            if latest is None:
                return None
            return int((self.dt - latest).total_seconds() // 60)
        return None


def is_known_fact(name):
    return name in keywords.ALL_KNOWN