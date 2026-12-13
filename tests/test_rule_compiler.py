"""Phase 4 tests: the English rule compiler (no HTTP, no engine)."""

import copy
import json

import pytest

from lexicon import CompileError
from rule_compiler import compile_ruleset, compile_text

TAIL = ", approve it with no fraud reason, and keep checking the rest."


def when(clause):
    """Compile 'If <clause>, approve it ...' and return the condition."""
    return compile_text("If " + clause + TAIL)["when"]


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


# ---- the official texts of Night 0 (Rule Language PDF 1.7) -----------------
R1_TEXT = ("If the customer's SIM was swapped 60 minutes ago or less, and it's a "
           "transfer to a payee they have never paid before, and on top of both of "
           "those either the amount is 50000 Taka or more or the account has already "
           "sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments "
           "or bill payments) in the 10 minutes before this one, then decline it as an "
           "account takeover, freeze the account, and don't check any further rules.")
R2_ATO_02_TEXT = ("Decline it as an account takeover and freeze the account when three "
                  "things come together: the customer's latest SIM swap was 60 minutes "
                  "ago or less, it's a transfer to a payee this customer has never paid "
                  "before, and either the amount is at least 50000 Taka or this account "
                  "already made at least 1 outgoing payment (a transfer, MFS cash-out, "
                  "card payment or bill payment) in the 10 minutes before this one. "
                  "Once that matches, don't check any further rules.")
R2_ATO_03_TEXT = ("If the customer has failed to log in 2 or more times in the 45 "
                  "minutes before this event, and their SIM was swapped 60 minutes ago "
                  "or less, hold it for the analysts as an account takeover, and keep "
                  "checking the rest.")

# ---- compiled form printed in the PDF (section 1.7) -------------------------
PDF_R_ATO_02 = {
    "id": "R-ATO-02",
    "when": {"all": [
        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
        {"fact": "counterparty.is_new", "op": "eq", "value": True},
        {"any": [{"fact": "event.amount", "op": "gte", "value": 50000},
                 {"fact": "f.out_count_10m", "op": "gte", "value": 1}]}]},
    "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
    "stop": True}
PDF_R_ATO_03 = {
    "id": "R-ATO-03",
    "when": {"all": [
        {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]},
    "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER"},
    "stop": False}


def same_as_pdf(compiled, pdf):
    """PDF 'then' may omit freeze (= false); nothing else may differ."""
    assert compiled["when"] == pdf["when"]
    assert compiled["stop"] == pdf["stop"]
    assert compiled["then"]["decision"] == pdf["then"]["decision"]
    assert compiled["then"]["reason"] == pdf["then"]["reason"]
    assert compiled["then"]["freeze"] == pdf["then"].get("freeze", False)


def test_night0_r1_text_compiles_to_the_pdf_condition():
    same_as_pdf(compile_text(R1_TEXT), PDF_R_ATO_02)


def test_night0_r2_texts_compile_to_the_pdf_rules():
    same_as_pdf(compile_text(R2_ATO_02_TEXT), PDF_R_ATO_02)
    same_as_pdf(compile_text(R2_ATO_03_TEXT), PDF_R_ATO_03)


def test_same_rule_said_differently_compiles_the_same():
    assert compile_text(R1_TEXT) == compile_text(R2_ATO_02_TEXT)


# ------------------------------------------------------------ numeric words
@pytest.mark.parametrize("words,op", [
    ("50000 Taka or more", "gte"), ("at least 50000 Taka", "gte"),
    ("50000 Taka or less", "lte"), ("no more than 50000 Taka", "lte"),
    ("more than 50000 Taka", "gt"), ("less than 50000 Taka", "lt")])
def test_every_numeric_boundary_wording(words, op):
    assert when(f"the amount is {words}") == leaf("event.amount", op, 50000)


def test_negative_numbers():
    assert when("the amount is at least -5") == leaf("event.amount", "gte", -5)


@pytest.mark.parametrize("vague", [
    "the amount is over 500", "the amount is under 500", "the amount is about 500",
    "the amount is within 500", "the amount is above 500"])
def test_vague_wording_is_never_a_boundary(vague):
    with pytest.raises(CompileError):
        compile_text("If " + vague + TAIL)


# ------------------------------------------------------ values and types
def test_exact_string_equality_keeps_case_and_spacing():
    assert when('the payee\'s bank is "Eastern Bank "') == \
        leaf("event.counterparty.bank", "eq", "Eastern Bank ")
    assert when('the merchant\'s category is "Cash"') == \
        leaf("event.merchant.category", "eq", "Cash")


def test_booleans_null_and_typed_values():
    assert when("whether the payee is new equals true") == \
        leaf("counterparty.is_new", "eq", True)
    assert when("whether the payee is new equals false") == \
        leaf("counterparty.is_new", "eq", False)
    assert when("whether the payee is new equals the number 1") == \
        leaf("counterparty.is_new", "eq", 1)             # never matches, by design
    assert when('the memo equals the string "7000"') == leaf("event.memo", "eq", "7000")
    assert when("the memo equals null") == leaf("event.memo", "eq", None)
    assert when("the amount is equal to 7000") == leaf("event.amount", "eq", 7000)


def test_neq_is_not_not():
    assert when('the payee\'s bank is not equal to "BRAC"') == \
        leaf("event.counterparty.bank", "neq", "BRAC")
    assert when('the payee\'s bank is something other than "BRAC"')["op"] == "neq"
    assert when('it is not the case that the payee\'s bank is "BRAC"') == \
        {"not": leaf("event.counterparty.bank", "eq", "BRAC")}


def test_is_missing_is_not_equality_to_null():
    assert when("the memo is missing or null") == leaf("event.memo", "is_missing")


def test_in_and_not_in_lists():
    assert when('the merchant\'s country is one of "BD", "IN", "PK"') == \
        leaf("event.merchant.country", "in", ["BD", "IN", "PK"])
    assert when('the merchant\'s country is none of these: "BD"') == \
        leaf("event.merchant.country", "not_in", ["BD"])         # list of one
    assert when("the hour in Dhaka is one of 0, 1, 2, 3") == \
        leaf("txn.hour", "in", [0, 1, 2, 3])
    assert when("the merchant's country is one of an empty list of values, "
                "which is never true") == leaf("event.merchant.country", "in", [])
    assert when("the merchant's country is none of an empty list of values, "
                "which is always true") == leaf("event.merchant.country", "not_in", [])


def test_contains_any_is_not_equality():
    assert when('the memo contains any of these, ignoring case: "loan", "invest bonus"') \
        == leaf("event.memo", "contains_any", ["loan", "invest bonus"])


def test_published_enum_words():
    assert when("the transfer was sent by RTGS") == leaf("event.rail", "eq", "RTGS")
    assert when("the customer is an elderly customer") == \
        leaf("event.customer.segment", "eq", "ELDERLY")
    assert when("the customer is aged 60 or more") == \
        leaf("event.customer.age_band", "eq", "60+")
    assert when("the customer is aged 26-35") == \
        leaf("event.customer.age_band", "eq", "26-35")
    assert when("the card was used online") == leaf("event.entry_mode", "eq", "ONLINE")
    assert when("the login failed") == leaf("event.success", "eq", False)


# ---------------------------------------------------------------- grouping
A = "the amount is at least 500 Taka"
B = "the transfer was sent by RTGS"
C = "the memo is missing or null"
LA, LB, LC = (leaf("event.amount", "gte", 500), leaf("event.rail", "eq", "RTGS"),
              leaf("event.memo", "is_missing"))


def test_and_or_not_and_nesting():
    assert when(f"both {A} and {B}") == {"all": [LA, LB]}
    assert when(f"either {A} or {B}") == {"any": [LA, LB]}
    assert when(f"all of these: {A}; {B}; {C}") == {"all": [LA, LB, LC]}
    assert when(f"any one of these: {A}; {B}; {C}") == {"any": [LA, LB, LC]}
    assert when(f"three things: {A}, {B}, and {C}") == {"all": [LA, LB, LC]}
    assert when(f"it is not the case that both {A} and {B}") == \
        {"not": {"all": [LA, LB]}}
    assert when(f"{A}, and {B}") == {"all": [LA, LB]}
    assert when(f"{A}, {B}, and {C}") == {"all": [LA, LB, LC]}
    assert when(f"either {A} or {B}, or {C}") == {"any": [{"any": [LA, LB]}, LC]}
    assert when(f"both either {A} or {B} and it is not the case that {C}") == \
        {"all": [{"any": [LA, LB]}, {"not": LC}]}
    assert when(f"{A}, and either {B} or {C}") == {"all": [LA, {"any": [LB, LC]}]}


def test_empty_groups_are_said_as_one():
    assert when("all of an empty list of conditions are met, which is always true") \
        == {"all": []}
    assert when("any one of an empty list of conditions, which is never true") \
        == {"any": []}


@pytest.mark.parametrize("text", [
    f"{A}, and {B}, or {C}",                 # bare "A and B or C"
    f"{A} and {B} or {C}",
    f"both {A}",                             # malformed grouping
    f"either {A} and {B}",
    f"both {A} or {B}",
    f"three things: {A}, {B}",
    f"all of these: {A}; {B} or {C}",
    f"{A}, {B}",                             # list without and/or
])
def test_ambiguous_or_malformed_grouping_is_an_error(text):
    with pytest.raises(CompileError):
        compile_text("If " + text + TAIL)


# ----------------------------------------------------------------- outcome
BASE = "if the amount is at least 500 Taka"


def outcome(text):
    c = compile_text(text)
    return c["then"]["decision"], c["then"]["reason"], c["then"]["freeze"], c["stop"]


def test_decisions_reasons_freeze_and_stop_words():
    assert outcome(f"{BASE}, approve it with no fraud reason, and keep checking the rest.") \
        == ("APPROVE", "NONE", False, False)
    assert outcome(f"{BASE}, hold it for the analysts as mule activity, and don't check any further rules.") \
        == ("HOLD", "MULE_ACTIVITY", False, True)
    assert outcome(f"{BASE}, decline it as a social engineering scam and freeze the account, and keep checking the rest.") \
        == ("DECLINE", "SOCIAL_ENGINEERING_SCAM", True, False)


@pytest.mark.parametrize("words,code", [
    ("as an account takeover", "ACCOUNT_TAKEOVER"), ("as mule activity", "MULE_ACTIVITY"),
    ("as a social engineering scam", "SOCIAL_ENGINEERING_SCAM"),
    ("as card testing", "CARD_TESTING"),
    ("as a dormant reactivation", "DORMANT_REACTIVATION"),
    ("with no fraud reason", "NONE")])
def test_every_official_fraud_reason(words, code):
    assert outcome(f"{BASE}, hold it {words}, and keep checking the rest.")[1] == code


def test_outcome_first_and_outcome_last():
    first = compile_text("Decline it as card testing and freeze the account when the "
                         "amount is at least 500 Taka. Don't check any further rules.")
    last = compile_text("If the amount is at least 500 Taka, then decline it as card "
                        "testing, freeze the account, and don't check any further rules.")
    assert first == last
    assert first["then"] == {"decision": "DECLINE", "reason": "CARD_TESTING", "freeze": True}


def test_freeze_omitted_means_false_and_stop_is_always_said():
    c = compile_text(f"{BASE}, decline it as card testing, and don't check any further rules.")
    assert c["then"]["freeze"] is False and c["stop"] is True


@pytest.mark.parametrize("text", [
    "If the amount is at least 500 Taka, and keep checking the rest.",      # no decision/reason
    "If the amount is at least 500 Taka, hold it, and keep checking the rest.",   # no reason
    "If the amount is at least 500 Taka, hold it as mule activity.",        # no stop sentence
    "Hold it as mule activity, and keep checking the rest.",                # no condition
    "If the amount is at least 500 Taka, hold it as mule activity and decline it as "
    "card testing, and keep checking the rest.",                            # two decisions
    "If the amount is at least 500 Taka, hold it as mule activity, and keep checking "
    "the rest, and don't check any further rules.",                         # two stops
    "", "   ", "complete nonsense"])
def test_missing_or_broken_outcome_is_an_error(text):
    with pytest.raises(CompileError):
        compile_text(text)


def test_unterminated_quote_and_no_comparator_are_errors():
    with pytest.raises(CompileError):
        when('the memo is "abc')
    with pytest.raises(CompileError):
        when("the payee is purple elephants")
    with pytest.raises(CompileError):
        when("the transfer happened")


# -------------------------------------------------- unknown keywords = missing
def test_an_undefined_thing_compiles_to_a_fact_the_table_does_not_define():
    node = when("the customer's risk score is 700 or more")
    assert node["op"] == "gte" and node["value"] == 700
    assert node["fact"].startswith("unknown.")          # engine reads it as missing
    undefined_window = when("the account has made 2 or more outgoing payments "
                            "(transfers, MFS cash-outs, card payments or bill payments) "
                            "in the 45 minutes before this one")
    assert undefined_window == leaf("f.out_count_45m", "gte", 2)   # not in the table


# ------------------------------------ every keyword of the official table
CLAUSE_CASES = [
    # --- built-in facts
    ("the balance the customer could still spend is less than 1000 Taka",
     leaf("account.balance", "lt", 1000)),
    ("the hour in Dhaka is 23 or more", leaf("txn.hour", "gte", 23)),
    ("the transaction was made from the customer's home city or district",
     leaf("txn.geo_is_home", "eq", True)),
    ("the amount is 150 percent or more of the customer's average monthly outgoing amount",
     leaf("txn.amount_pct_of_monthly_avg", "gte", 150)),
    ("it's a transfer to a payee they have never paid before",
     leaf("counterparty.is_new", "eq", True)),
    ("it's a transfer to a payee that is not new", leaf("counterparty.is_new", "eq", False)),
    ("the customer first paid this payee 3 days ago or less",
     leaf("counterparty.first_seen_days", "lte", 3)),
    ("the payee has been confirmed as a fraudster by the analysts",
     leaf("counterparty.confirmed_fraud", "eq", True)),
    ("the customer added this payee as a beneficiary 10 minutes ago or less",
     leaf("counterparty.mins_since_beneficiary_add", "lte", 10)),
    # --- features
    ("the number of different MFS agents among the cash-outs from the same account in "
     "the 90 minutes before this one including this one is at least 3",
     leaf("f.agents_90m", "gte", 3)),
    ("the account has made 2 or more bill payments in the 20 minutes before this one",
     leaf("f.bills_20m", "gte", 2)),
    ("the same card has been used for 3 or more card payments in the 5 minutes before this one",
     leaf("f.card_cnt_5m", "gte", 3)),
    ("the same card has been used for 3 or more card payments in the 10 minutes before this one",
     leaf("f.card_count_10m", "gte", 3)),
    ("the same card has been used for 3 or more card payments in the 15 minutes before this one",
     leaf("f.card_txn_15m", "gte", 3)),
    ("the same card has been used for 3 or more card payments in the 30 minutes before this one",
     leaf("f.card_30m", "gte", 3)),
    ("the largest amount among card payments of the same card in the 120 minutes before "
     "this one including this one is 5000 Taka or more", leaf("f.card_max_120m", "gte", 5000)),
    ("the largest amount among card payments of the same card in the 30 minutes before "
     "this one is 5000 Taka or more", leaf("f.card_max_30m", "gte", 5000)),
    ("the customer has made 3 or more MFS cash-outs in the 60 minutes before this one",
     leaf("f.cash_count_60m", "gte", 3)),
    ("the largest amount of MFS cash-outs from the same account in the 45 minutes before "
     "this one is more than 20000 Taka", leaf("f.cash_max_45m", "gt", 20000)),
    ("the account has made 2 or more MFS cash-outs in the 10 minutes before this one",
     leaf("f.cashouts_10m", "gte", 2)),
    ("the number of different accounts that sent transfers to this payee in the 30 minutes "
     "before this one including this one is 3 or more", leaf("f.cp_senders_30m", "gte", 3)),
    ("the total amount of the customer's transfers or logins in the 60 minutes before this "
     "one is 100000 Taka or more", leaf("f.cust_amt_60m", "gte", 100000)),
    ("the same device has made 2 or more transfers or MFS cash-outs of at least 10000 Taka "
     "in the 60 minutes before this one", leaf("f.dev_big_60m", "gte", 2)),
    ("the same device has had 3 or more failed logins in the 30 minutes before this one",
     leaf("f.dev_fail_30m", "gte", 3)),
    ("the number of different customers in the logins or transfers on the same device in "
     "the 60 minutes before this one is at least 2", leaf("f.dev_people_60m", "gte", 2)),
    ("the customer has logged in from 3 or more different devices in the 60 minutes before "
     "this one", leaf("f.devices_60m", "gte", 3)),
    ("the customer has failed to log in 2 or more times in the 25 minutes before this one",
     leaf("f.failed_25m", "gte", 2)),
    ("the customer has failed to log in 2 or more times in the 20 minutes before this one",
     leaf("f.failed_logins_20m", "gte", 2)),
    ("the customer has failed to log in 2 or more times in the 30 minutes before this one",
     leaf("f.failed_logins_30m", "gte", 2)),
    ("the customer has failed to log in 2 or more times in the 45 minutes before this one",
     leaf("f.failed_logins_45m", "gte", 2)),
    ("the customer has failed to log in 2 or more times in the 60 minutes before this one",
     leaf("f.failed_logins_60m", "gte", 2)),
    ('the memo of the latest earlier transfer from the same account contains any of these, '
     'ignoring case: "loan", "bonus"', leaf("f.last_memo", "contains_any", ["loan", "bonus"])),
    ('the memo of the latest earlier transfer or MFS cash-out from the same account is "gift"',
     leaf("f.last_out_memo", "eq", "gift")),
    ('the method of the customer\'s latest password reset is "CALL_CENTER"',
     leaf("f.last_reset_method", "eq", "CALL_CENTER")),
    ("the customer's latest device change was 30 minutes ago or less",
     leaf("f.mins_since_device_change", "lte", 30)),
    ("the customer's latest failed login was 10 minutes ago or less",
     leaf("f.mins_since_fail", "lte", 10)),
    ("the customer's latest successful login was 90 minutes ago or more",
     leaf("f.mins_since_login", "gte", 90)),
    ("the account's latest outgoing payment (transfers, MFS cash-outs, card payments or bill "
     "payments) was 5 minutes ago or less", leaf("f.mins_since_out", "lte", 5)),
    ("the customer's latest password reset was 20 minutes ago or less",
     leaf("f.mins_since_reset", "lte", 20)),
    ("the customer's latest SIM swap was 60 minutes ago or less",
     leaf("f.mins_since_sim_swap", "lte", 60)),
    ('the device the customer moved to in the latest device change is "D-9"',
     leaf("f.new_device", "eq", "D-9")),
    ("the account has made 4 or more outgoing payments (transfers, MFS cash-outs, card "
     "payments or bill payments) in the 60 minutes before this one",
     leaf("f.out_cnt_60m", "gte", 4)),
    ("the total amount of transfers from the same account to payees never paid before in "
     "the 90 minutes before this one is 50000 Taka or more",
     leaf("f.out_new_sum_90m", "gte", 50000)),
    ("the total amount of outgoing payments (transfers, MFS cash-outs, card payments or bill "
     "payments) from the same account in the 30 minutes before this one including this one "
     "is 100000 Taka or more", leaf("f.out_sum_30m_inc", "gte", 100000)),
    ("the number of different accounts that sent transfers to this payee in the 60 minutes "
     "before this one not counting this one is 2 or more", leaf("f.payers_60m", "gte", 2)),
    ("the number of different accounts that sent transfers to this payee in the 15 minutes "
     "before this one including this one is 2 or more", leaf("f.senders_15m", "gte", 2)),
    ("the number of different accounts that sent transfers to this payee in the 60 minutes "
     "before this one including this one is 3 or more", leaf("f.senders_to_cp_60m", "gte", 3)),
    ("the same card has had 3 or more card payments of 100 Taka or less in the 10 minutes "
     "before this one", leaf("f.small_card_10m", "gte", 3)),
    ("the largest amount of transfers from the same account in the 60 minutes before this "
     "one is more than 80000 Taka", leaf("f.tr_max_60m", "gt", 80000)),
]
for _n in (10, 15, 20, 25, 30):
    CLAUSE_CASES.append((
        f"the account has made 2 or more outgoing payments (transfers, MFS cash-outs, card "
        f"payments or bill payments) in the {_n} minutes before this one",
        leaf(f"f.out_count_{_n}m", "gte", 2)))
for _n in (15, 30, 60, 90):
    CLAUSE_CASES.append((
        f"the total amount of outgoing payments (transfers, MFS cash-outs, card payments or "
        f"bill payments) from the same account in the {_n} minutes before this one is "
        f"1000 Taka or more", leaf(f"f.out_sum_{_n}m", "gte", 1000)))


@pytest.mark.parametrize("clause,expected", CLAUSE_CASES)
def test_every_keyword_of_the_table_has_a_wording(clause, expected):
    assert when(clause) == expected


def test_the_cases_cover_every_feature_and_built_in():
    import keywords
    covered = {c[1]["fact"] for c in CLAUSE_CASES}
    assert set(keywords.FEATURES) | set(keywords.BUILTINS) <= covered


EVENT_FIELD_CASES = [
    ("the amount is 500 Taka or more", leaf("event.amount", "gte", 500)),
    ('the customer\'s home city or district is "Rajshahi"',
     leaf("event.customer.home_geo", "eq", "Rajshahi")),
    ("the customer's account is 30 days old or less",
     leaf("event.customer.account_age_days", "lte", 30)),
    ('the payee\'s name is "Rakib Traders"', leaf("event.counterparty.name", "eq", "Rakib Traders")),
    ('the payee\'s account is "X-771"', leaf("event.counterparty.account_id", "eq", "X-771")),
    ('the merchant\'s country is not equal to "BD"',
     leaf("event.merchant.country", "neq", "BD")),
    ('the biller category is "ELECTRICITY"', leaf("event.biller_category", "eq", "ELECTRICITY")),
    ('the device is "D-ff02"', leaf("event.device_id", "eq", "D-ff02")),
    ('the agent is "AG-7"', leaf("event.agent_id", "eq", "AG-7")),
    ('the reset method is "SMS_OTP"', leaf("event.method", "eq", "SMS_OTP")),
]


@pytest.mark.parametrize("clause,expected", EVENT_FIELD_CASES)
def test_event_field_wordings(clause, expected):
    assert when(clause) == expected


# ---------------------------------------------------------------- rulesets
def rs(*rules, version="R-9", default=None):
    return {"version": version,
            "default": default or {"decision": "APPROVE", "reason": "NONE"},
            "rules": list(rules)}


def rule(rid, priority, text, enabled=True):
    return {"id": rid, "priority": priority, "enabled": enabled, "text": text}


GOOD = "If the amount is at least 500 Taka, hold it as mule activity, and keep checking the rest."


def test_multiple_rules_keep_id_priority_enabled_and_order():
    out = compile_ruleset(rs(rule("B", 20, GOOD), rule("A", 10, R2_ATO_03_TEXT, False)))
    assert out["version"] == "R-9"
    assert out["default"] == {"decision": "APPROVE", "reason": "NONE"}
    assert [(r["id"], r["priority"], r["enabled"]) for r in out["rules"]] == \
        [("B", 20, True), ("A", 10, False)]
    assert out["rules"][1]["when"] == PDF_R_ATO_03["when"]      # disabled still compiled


def test_the_input_ruleset_is_not_modified():
    raw = rs(rule("A", 1, GOOD))
    before = copy.deepcopy(raw)
    out = compile_ruleset(raw)
    out["default"]["reason"] = "CHANGED"
    out["rules"][0]["when"]["fact"] = "CHANGED"
    assert raw == before


def test_an_unreadable_enabled_rule_fails_the_ruleset():
    with pytest.raises(CompileError):
        compile_ruleset(rs(rule("A", 1, GOOD), rule("B", 2, "this is not a rule")))


def test_an_unreadable_disabled_rule_is_skipped_not_fatal():
    out = compile_ruleset(rs(rule("A", 1, GOOD), rule("B", 2, "not a rule", enabled=False)))
    assert out["rules"][1]["enabled"] is False
    assert out["rules"][1]["when"] == {"any": []}


@pytest.mark.parametrize("bad", [
    "text", None, [], {"rules": "x"}, {"rules": [None]},
    {"rules": [{"id": 1, "priority": 1, "enabled": True, "text": GOOD}]},
    {"rules": [{"id": "A", "priority": True, "enabled": True, "text": GOOD}]},
    {"rules": [{"id": "A", "priority": 1, "enabled": "yes", "text": GOOD}]}])
def test_structurally_wrong_rulesets_fail(bad):
    with pytest.raises(CompileError):
        compile_ruleset(bad)


def test_compiled_rules_use_the_engine_structure():
    out = compile_ruleset(rs(rule("A", 1, GOOD)))
    r = out["rules"][0]
    assert set(r) == {"id", "priority", "enabled", "when", "then", "stop"}
    assert set(r["then"]) == {"decision", "reason", "freeze"}
    json.dumps(out)                                   # plain JSON only