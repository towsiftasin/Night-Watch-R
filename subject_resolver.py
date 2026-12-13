"""Phase 4 - turns the SUBJECT of a clause (what is being measured) into a
keyword of the Rule Language PDF's table (Section 2).

resolve(...) works on lower-case text from which the numbers, the comparator,
the window phrase and parentheses were already removed. It returns a keyword,
or None when nothing in the table fits. Windows the table does not define
produce a keyword that is not in the table (for example f.out_count_45m),
which the engine reads as a MISSING fact - exactly what PDF 1.6 item 5 says.
"""

import re

from lexicon import CompileError


def _r(pattern):
    return re.compile(pattern, re.I)


SUM = _r(r"\b(?:total|sum)\b")
MAX = _r(r"\b(?:largest|biggest|highest|maximum)\b")
DISTINCT = _r(r"\b(?:different|distinct)\b")
SIM = _r(r"\bsim\b")
LOGIN = _r(r"\blog(?:ged)? in\b|\blogins?\b")
FAIL = _r(r"\bfail")
SUCCESS = _r(r"\bsuccess|\bworked\b|\bsucceeded\b")
OUT = _r(r"\boutgoing payments?\b")
CASHOUT = _r(r"\bcash-?outs?\b|\bcash out\b")
CARD = _r(r"\bcard (?:payments?|transactions?)\b|\bcard\b")
BILL = _r(r"\bbill payments?\b")
TRANSFER = _r(r"\btransfers?\b")
DEVICE_CHANGE = _r(r"\bdevice change\b|\bchanged (?:the |their |his |her )?device\b|"
                   r"\bmoved .{0,30}device\b")
RESET = _r(r"\bpassword reset\b|\bpassword was reset\b")
BENEFICIARY = _r(r"\bbeneficiar")
FIRST_PAID = _r(r"\bfirst (?:paid|seen)\b|\bfirst_seen\b")
NEW_PAYEES = _r(r"\bnever paid\b|\bnew payees?\b|\bfirst.seen\b")
PAYEE = _r(r"\bpayee\b")
ACCOUNTS_SENT = _r(r"\b(?:different|distinct) (?:accounts|senders|payers)\b|\bsenders\b")
SAME_DEVICE = _r(r"\b(?:same|this|that|the) device\b|\bon (?:a|one) device\b")
CUSTOMER_SCOPE = _r(r"\bcustomer\b")
MEMO = _r(r"\bmemo\b")
EARLIER = _r(r"\b(?:latest|last|previous|earlier)\b")
LATEST = _r(r"\b(?:latest|last)\b")
METHOD = _r(r"\bmethod\b")
NEW_DEVICE = _r(r"\bnew device\b|\bmoved to\b|\bdevice the customer\b|\bwhich device\b")
BALANCE = _r(r"\bbalance\b|\bcould still spend\b|\bavailable\b")
HOUR = _r(r"\bhour\b")
PERCENT = _r(r"\bpercent\b|%|\bper cent\b")
MONTHLY = _r(r"\bmonthly\b")
SINCE = _r(r"\bsince\b|\bminutes passed\b")

CARD_COUNT = {5: "f.card_cnt_5m", 10: "f.card_count_10m", 15: "f.card_txn_15m",
              30: "f.card_30m"}
CARD_MAX = {30: "f.card_max_30m", 120: "f.card_max_120m"}


def _name(prefix, window, suffix="m"):
    if window is None:
        raise CompileError(f"{prefix}...: the text gives no window in minutes")
    return f"{prefix}{window}{suffix}"


def resolve(s, window, ago, incl, excl, big, small, unit):
    """s: lower-case subject text. Returns a keyword or None."""
    since = ago or bool(SINCE.search(s))

    if BENEFICIARY.search(s) and (since or "minute" in unit):
        return "counterparty.mins_since_beneficiary_add"
    if FIRST_PAID.search(s) and ("day" in unit or "day" in s):
        return "counterparty.first_seen_days"
    if SIM.search(s):
        return "f.mins_since_sim_swap"
    if RESET.search(s):
        return "f.last_reset_method" if METHOD.search(s) else "f.mins_since_reset"

    if SUM.search(s) and TRANSFER.search(s) and LOGIN.search(s):
        return _name("f.cust_amt_", window)

    if LOGIN.search(s):
        if since:
            if FAIL.search(s):
                return "f.mins_since_fail"
            if SUCCESS.search(s):
                return "f.mins_since_login"
            return None
        if DISTINCT.search(s) and re.search(r"\b(?:customers|people|persons)\b", s):
            return _name("f.dev_people_", window)
        if DISTINCT.search(s) and re.search(r"\bdevices?\b", s):
            return _name("f.devices_", window)
        if FAIL.search(s):
            if SAME_DEVICE.search(s):
                return _name("f.dev_fail_", window)
            if window == 25:
                return "f.failed_25m"
            return _name("f.failed_logins_", window)
        if DISTINCT.search(s):                       # logins or transfers
            return _name("f.dev_people_", window)
        return None

    if DEVICE_CHANGE.search(s):
        if since:
            return "f.mins_since_device_change"
        if NEW_DEVICE.search(s):
            return "f.new_device"
        return None

    if OUT.search(s):
        if since:
            return "f.mins_since_out"
        if SUM.search(s):
            if incl:
                return _name("f.out_sum_", window, "m_inc")
            return _name("f.out_sum_", window)
        if window == 60:
            return "f.out_cnt_60m"                   # not out_count_60m!
        return _name("f.out_count_", window)

    if MEMO.search(s) and EARLIER.search(s):
        if CASHOUT.search(s):
            return "f.last_out_memo"
        if TRANSFER.search(s):
            return "f.last_memo"
        return None

    if ACCOUNTS_SENT.search(s) and PAYEE.search(s):
        if window == 60:
            return "f.senders_to_cp_60m" if incl or not excl else "f.payers_60m"
        if window == 15:
            return "f.senders_15m"
        if window == 30:
            return "f.cp_senders_30m"
        return _name("f.senders_", window)
    if SUM.search(s) and TRANSFER.search(s) and NEW_PAYEES.search(s):
        return _name("f.out_new_sum_", window)
    if MAX.search(s) and TRANSFER.search(s):
        return _name("f.tr_max_", window)
    if big and (TRANSFER.search(s) or CASHOUT.search(s)):
        return _name("f.dev_big_", window)

    if CASHOUT.search(s):
        if DISTINCT.search(s) and re.search(r"\bagents?\b", s):
            return _name("f.agents_", window)
        if MAX.search(s):
            return _name("f.cash_max_", window)
        if CUSTOMER_SCOPE.search(s):
            return _name("f.cash_count_", window)
        return _name("f.cashouts_", window)

    if CARD.search(s) and (small or MAX.search(s) or "payment" in s
                           or "transaction" in s):
        if small:
            return _name("f.small_card_", window)
        if MAX.search(s):
            return CARD_MAX.get(window) or _name("f.card_max_", window)
        return CARD_COUNT.get(window) or _name("f.card_count_", window)

    if BILL.search(s):
        return _name("f.bills_", window)

    if PAYEE.search(s) and re.search(r"\bnew\b|\bnever paid\b", s):
        return "counterparty.is_new"
    if PAYEE.search(s) and re.search(r"\bconfirmed\b", s) and re.search(r"\bfraud", s):
        return "counterparty.confirmed_fraud"
    if re.search(r"\bgeo\b", s) and re.search(r"\bhome\b", s):
        return "txn.geo_is_home"
    if BALANCE.search(s):
        return "account.balance"
    unit_pct = re.sub(r"\s+", " ", unit) in ("percent", "per cent", "%")
    if (PERCENT.search(s) or unit_pct) and MONTHLY.search(s):
        return "txn.amount_pct_of_monthly_avg"
    if HOUR.search(s):
        return "txn.hour"
    return None


# --------------------------------------------------------- event.<path>
# (regex, path) tried in order. Only used when no feature/built-in fits.
EVENT_FIELDS = [
    (_r(r"\bsegment\b"), "event.customer.segment"),
    (_r(r"\bage band\b"), "event.customer.age_band"),
    (_r(r"\baccount age\b|\baccount (?:is|was opened).{0,10}days\b"),
     "event.customer.account_age_days"),
    (_r(r"\blast active\b"), "event.customer.last_active_days"),
    (_r(r"\baverage monthly\b"), "event.customer.avg_monthly_out"),
    (_r(r"\bhome (?:city|district|location)\b|\busual (?:city|district)\b"),
     "event.customer.home_geo"),
    (_r(r"\bpayee'?s? account\b|\bpayee account\b"), "event.counterparty.account_id"),
    (_r(r"\bpayee'?s? bank\b|\bbank of the payee\b"), "event.counterparty.bank"),
    (_r(r"\bpayee'?s? name\b|\bname of the payee\b"), "event.counterparty.name"),
    (_r(r"\bbeneficiary'?s? account\b"), "event.beneficiary.account_id"),
    (_r(r"\bbeneficiary'?s? bank\b"), "event.beneficiary.bank"),
    (_r(r"\bbeneficiary'?s? name\b"), "event.beneficiary.name"),
    (_r(r"\bold device\b|\bdevice before\b"), "event.old_device_id"),
    (_r(r"\bnew device\b|\bdevice after\b"), "event.new_device_id"),
    (_r(r"\bmerchant'?s? category\b|\bmerchant category\b|\bwhat the merchant sells\b"),
     "event.merchant.category"),
    (_r(r"\bmerchant'?s? country\b|\bmerchant country\b"), "event.merchant.country"),
    (_r(r"\bmerchant\b"), "event.merchant.id"),
    (_r(r"\bentry mode\b|\bhow the card was used\b"), "event.entry_mode"),
    (_r(r"\bcard id\b|\bcard number\b"), "event.card_id"),
    (_r(r"\bbiller category\b|\bkind of bill\b|\btype of bill\b"),
     "event.biller_category"),
    (_r(r"\bsalary source\b|\bwho paid the salary\b|\bsalary (?:is )?paid by\b"),
     "event.source"),
    (_r(r"\bremittance (?:came|comes|is) from\b|\bsource country\b"),
     "event.source_country"),
    (_r(r"\bagent\b"), "event.agent_id"),
    (_r(r"\breset method\b|\bmethod\b"), "event.method"),
    (_r(r"\bverdict\b"), "event.verdict"),
    (_r(r"\breferenced seq\b|\bref seq\b"), "event.ref_seq"),
    (_r(r"\brail\b"), "event.rail"),
    (_r(r"\bmemo\b"), "event.memo"),
    (_r(r"\bdevice\b"), "event.device_id"),
    (_r(r"\bwas made (?:in|from|at)\b|\bgeo\b|\blocation\b|\bplace\b"), "event.geo"),
    (_r(r"\bevent type\b|\btype of (?:the )?event\b"), "event.type"),
    (_r(r"\bamount\b"), "event.amount"),
]

AGGREGATE_CUES = _r(r"\b(?:total|sum|largest|biggest|highest|maximum|number of|"
                    r"different|distinct|latest|last|earlier|previous)\b")


def resolve_event_field(s, unit=""):
    if AGGREGATE_CUES.search(s):
        return None            # looks like a feature we could not place
    if "day" in unit:          # "... is 30 days old", "... active 3 days ago"
        if re.search(r"\blast active\b", s):
            return "event.customer.last_active_days"
        if re.search(r"\baccount\b", s):
            return "event.customer.account_age_days"
    for rx, path in EVENT_FIELDS:
        if rx.search(s):
            return path
    return None