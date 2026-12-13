"""Phase 3 - the keyword table (DATA ONLY), transcribed from the Rule Language
PDF, Section 2 ("Built-in facts" and "Features").

Anything not listed here is a MISSING fact (PDF 1.6 item 5 - never compute it).
Event fields (event.<path>) are not listed: any dotted path of the current
event is a fact (PDF 1.5).

A feature spec is a dict:
  kind    : "count" | "distinct" | "sum" | "max" | "last" | "mins_since"
  types   : event types that are looked at
  key     : dotted path that must have the SAME value in the past event and
            the current event (account_id, customer.id, card_id, device_id,
            counterparty.account_id). Current event without it -> missing.
  window  : minutes W; past ts must lie in [t-W, t] (both ends included).
            None = no window ("latest earlier event" features)
  current : True = the current event also counts when it qualifies
  where   : optional filter (path, op, value); ops: is, gte, lte, missing
  field   : path read by distinct / last (sum and max read "amount")
"""

OUT4 = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")

FEATURES = {}


def _add(name, kind, types, key, window=None, current=False, where=None,
         field=None):
    FEATURES[name] = {"kind": kind, "types": tuple(types), "key": key,
                      "window": window, "current": current, "where": where,
                      "field": field}


# ---- counts (current event does not count unless stated)
_add("f.bills_20m", "count", ["BILL_PAY"], "account_id", 20)
_add("f.card_cnt_5m", "count", ["CARD_TXN"], "card_id", 5)
_add("f.card_count_10m", "count", ["CARD_TXN"], "card_id", 10)
_add("f.card_txn_15m", "count", ["CARD_TXN"], "card_id", 15)
_add("f.card_30m", "count", ["CARD_TXN"], "card_id", 30)
_add("f.cash_count_60m", "count", ["MFS_CASHOUT"], "customer.id", 60)
_add("f.cashouts_10m", "count", ["MFS_CASHOUT"], "account_id", 10)
_add("f.dev_big_60m", "count", ["TRANSFER", "MFS_CASHOUT"], "device_id", 60,
     where=("amount", "gte", 10000))
_add("f.dev_fail_30m", "count", ["LOGIN"], "device_id", 30,
     where=("success", "is", False))
_add("f.failed_25m", "count", ["LOGIN"], "customer.id", 25,
     where=("success", "is", False))
_add("f.out_cnt_60m", "count", OUT4, "account_id", 60)
_add("f.small_card_10m", "count", ["CARD_TXN"], "card_id", 10,
     where=("amount", "lte", 100))
for _n in (20, 30, 45, 60):                       # no other window is defined
    _add(f"f.failed_logins_{_n}m", "count", ["LOGIN"], "customer.id", _n,
         where=("success", "is", False))
for _n in (10, 15, 20, 25, 30):                   # no other window is defined
    _add(f"f.out_count_{_n}m", "count", OUT4, "account_id", _n)

# ---- distinct counts ("values of different types differ")
_add("f.agents_90m", "distinct", ["MFS_CASHOUT"], "account_id", 90,
     current=True, field="agent_id")
_add("f.cp_senders_30m", "distinct", ["TRANSFER"], "counterparty.account_id",
     30, current=True, field="account_id")
_add("f.senders_15m", "distinct", ["TRANSFER"], "counterparty.account_id",
     15, current=True, field="account_id")
_add("f.senders_to_cp_60m", "distinct", ["TRANSFER"],
     "counterparty.account_id", 60, current=True, field="account_id")
_add("f.payers_60m", "distinct", ["TRANSFER"], "counterparty.account_id", 60,
     field="account_id")
_add("f.dev_people_60m", "distinct", ["LOGIN", "TRANSFER"], "device_id", 60,
     field="customer.id")
_add("f.devices_60m", "distinct", ["LOGIN"], "customer.id", 60,
     field="device_id")

# ---- sums (events without amount are skipped)
_add("f.cust_amt_60m", "sum", ["TRANSFER", "LOGIN"], "customer.id", 60)
_add("f.out_new_sum_90m", "sum", ["TRANSFER"], "account_id", 90,
     where=("counterparty.first_seen", "missing", None))
_add("f.out_sum_30m_inc", "sum", OUT4, "account_id", 30, current=True)
for _n in (15, 30, 60, 90):                       # no other window is defined
    _add(f"f.out_sum_{_n}m", "sum", OUT4, "account_id", _n)

# ---- largest amount (missing when none)
_add("f.card_max_120m", "max", ["CARD_TXN"], "card_id", 120, current=True)
_add("f.card_max_30m", "max", ["CARD_TXN"], "card_id", 30)
_add("f.cash_max_45m", "max", ["MFS_CASHOUT"], "account_id", 45)
_add("f.tr_max_60m", "max", ["TRANSFER"], "account_id", 60)

# ---- a field of the latest earlier event (missing if none or field absent)
_add("f.last_memo", "last", ["TRANSFER"], "account_id", field="memo")
_add("f.last_out_memo", "last", ["TRANSFER", "MFS_CASHOUT"], "account_id",
     field="memo")
_add("f.last_reset_method", "last", ["PASSWORD_RESET"], "customer.id",
     field="method")
_add("f.new_device", "last", ["DEVICE_CHANGE"], "customer.id",
     field="new_device_id")

# ---- whole minutes (rounded down) since the latest earlier event
_add("f.mins_since_device_change", "mins_since", ["DEVICE_CHANGE"], "customer.id")
_add("f.mins_since_fail", "mins_since", ["LOGIN"], "customer.id",
     where=("success", "is", False))
_add("f.mins_since_login", "mins_since", ["LOGIN"], "customer.id",
     where=("success", "is", True))
_add("f.mins_since_out", "mins_since", OUT4, "account_id")
_add("f.mins_since_reset", "mins_since", ["PASSWORD_RESET"], "customer.id")
_add("f.mins_since_sim_swap", "mins_since", ["SIM_SWAP"], "customer.id")

BUILTINS = (
    "account.balance", "txn.hour", "txn.geo_is_home",
    "txn.amount_pct_of_monthly_avg", "counterparty.is_new",
    "counterparty.first_seen_days", "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
)

ALL_KNOWN = set(FEATURES) | set(BUILTINS)