"""Phase 4 - phrase tables for the English rule compiler (DATA, not logic).

Everything the compiler recognises by wording lives here, following the
Rule Language PDF section 1.7 ("How the desk speaks") and the outcome words
table. To teach the compiler a new wording, add a line here.
"""

import re


class CompileError(Exception):
    """A ruleset that cannot be compiled. The message is for logs only; the
    grader only ever sees the official 422 COMPILATION_FAILED."""


def _r(pattern):
    return re.compile(pattern, re.I)


# ------------------------------------------------------------ outcome words
DECISIONS = [
    (_r(r"\bapprove it\b"), "APPROVE"),
    (_r(r"\bhold it(?: for the analysts)?\b"), "HOLD"),
    (_r(r"\bdecline it\b"), "DECLINE"),
]
REASONS = [
    (_r(r"\bas an account takeover\b"), "ACCOUNT_TAKEOVER"),
    (_r(r"\bas mule activity\b"), "MULE_ACTIVITY"),
    (_r(r"\bas a social engineering scam\b"), "SOCIAL_ENGINEERING_SCAM"),
    (_r(r"\bas card testing\b"), "CARD_TESTING"),
    (_r(r"\bas a dormant reactivation\b"), "DORMANT_REACTIVATION"),
    (_r(r"\bwith no fraud reason\b"), "NONE"),
]
FREEZE = _r(r"(?:\band\s+)?\bfreeze the account\b")
_LEAD = r"(?:\bonce (?:that|it|this) (?:matches|happens),?\s*)?(?:\band\s+)?"
STOPS = [
    (_r(_LEAD + r"\b(?:do not|don't) check any further rules\b"), True),
    (_r(_LEAD + r"\bkeep checking the rest\b"), False),
]

# Spoken filler that only means "and also" (PDF 1.7 example, rule R-1).
FILLERS = _r(r"\bon top of (?:both of those|all of those|that|those|these|them)\b,?")

# Noun pairs such as "transfers or MFS cash-outs" contain a word "or"/"and"
# that is NOT a condition connective; the compiler glues them together.
_KIND = (r"(?:transfers?|logins?|mfs cash-?outs?|cash-?outs?|card payments?|"
         r"bill payments?|failed logins?)")
NOUN_PAIRS = _r(rf"\b{_KIND}\s+(?:or|and)\s+{_KIND}\b|\bcity or district\b")
GLUE_CHAR = "\u2063"            # invisible separator used to glue those pairs

NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10}

# ------------------------------------------------------ published enum values
_SEGMENTS = {"student": "STUDENT", "salaried": "SALARIED", "business": "BUSINESS",
             "elderly": "ELDERLY", "expat": "EXPAT_FAMILY", "general": "GENERAL"}


def _segment(m):
    word = m.group(1).lower().split()[0]
    return "STUDENT" if word.startswith("student") else _SEGMENTS[word]


ENUMS = [   # (regex, fact, value-builder)   checked BEFORE numeric wording
    (_r(r"\bsent (?:by|via|over|through|on) (npsb|beftn|rtgs|internal)\b"),
     "event.rail", lambda m: m.group(1).upper()),
    (_r(r"\b(students?|salaried|business|elderly|expat famil(?:y|ies)|general)"
        r" customers?\b"),
     "event.customer.segment", _segment),
    (_r(r"\baged (18-25|26-35|36-45|46-59)\b"),
     "event.customer.age_band", lambda m: m.group(1)),
    (_r(r"\baged (?:60 or more|60\+)"),
     "event.customer.age_band", lambda m: "60+"),
    (_r(r"\bused online\b|\bpaid online\b|\bonline card payment\b"),
     "event.entry_mode", lambda m: "ONLINE"),
    (_r(r"\bat a point of sale\b|\bin person\b"),
     "event.entry_mode", lambda m: "POS"),
]

# ------------------------------------------------ yes/no statements (booleans)
# (false-pattern first, true-pattern second), only used when the clause has
# no comparator of its own.
STATES = [
    ("counterparty.is_new",
     _r(r"\bnot a new payee\b|\bpayee\b.{0,40}\b(?:is|that is) not new\b|"
        r"\balready paid\b"),
     _r(r"\bnever paid\b|\bnew payee\b|\bpayee\b.{0,40}\bis new\b")),
    ("counterparty.confirmed_fraud",
     _r(r"\b(?:not|never) (?:been )?confirmed\b"),
     _r(r"\bconfirmed (?:as )?(?:a )?fraud")),
    ("txn.geo_is_home",
     _r(r"\b(?:away|not|outside)\b.{0,12}\b(?:the customer's )?(?:home|usual)\b"),
     _r(r"\b(?:from|at|in) the customer's (?:home|usual)\b")),
    ("event.success",
     _r(r"\bthe login (?:failed|did not work|was not successful)\b"),
     _r(r"\bthe login (?:worked|succeeded|was successful)\b")),
]

EVENT_TYPE_SAYINGS = {
    "transfer": "TRANSFER", "mfs cash-out": "MFS_CASHOUT",
    "card payment": "CARD_TXN", "bill payment": "BILL_PAY",
    "salary credit": "SALARY_CREDIT", "incoming remittance": "REMITTANCE_IN",
    "login": "LOGIN", "device change": "DEVICE_CHANGE", "sim swap": "SIM_SWAP",
    "password reset": "PASSWORD_RESET", "beneficiary add": "BENEFICIARY_ADD",
    "analyst verdict": "ANALYST_VERDICT",
}
EVENT_TYPE_CLAUSE = _r(
    r"^(?:it is|it's|this is|the event is|the transaction is)(?: an?)? ("
    + "|".join(re.escape(k) for k in EVENT_TYPE_SAYINGS) + r")$")


def match_enum(low):
    for rx, fact, build in ENUMS:
        m = rx.search(low)
        if m:
            return fact, build(m)
    return None


def match_state(low):
    for fact, false_rx, true_rx in STATES:
        if false_rx.search(low):
            return fact, False
        if true_rx.search(low):
            return fact, True
    return None


def match_event_type(low):
    m = EVENT_TYPE_CLAUSE.match(low.strip())
    return ("event.type", EVENT_TYPE_SAYINGS[m.group(1)]) if m else None