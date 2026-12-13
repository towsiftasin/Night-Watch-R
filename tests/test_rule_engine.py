"""Phase 3 tests: operators, missing/type rules, trees, ordering, stop."""

import pytest

from processor import process_event
from rule_engine import (combine_matches, evaluate_condition,
                         evaluate_ruleset)
from tests.rule_helpers import (leaf, new_session, play, rule, ruleset,
                                transfer)


def run(node, facts=None):
    facts = facts or {}
    return evaluate_condition(node, facts.get)


# ------------------------------------------------------------- operators
def test_eq_exact_json_types():
    assert run(leaf("a", "eq", 5), {"a": 5})
    assert run(leaf("a", "eq", 5), {"a": 5.0})            # both JSON numbers
    assert not run(leaf("a", "eq", 5), {"a": "5"})
    assert not run(leaf("a", "eq", 1), {"a": True})       # bool is not a number
    assert not run(leaf("a", "eq", True), {"a": 1})
    assert run(leaf("a", "eq", True), {"a": True})
    assert run(leaf("a", "eq", "Dhaka"), {"a": "Dhaka"})
    assert not run(leaf("a", "eq", "dhaka"), {"a": "Dhaka"})   # case-sensitive


def test_neq():
    assert run(leaf("a", "neq", 6), {"a": 5})
    assert not run(leaf("a", "neq", 5), {"a": 5})
    assert not run(leaf("a", "neq", 5), {"a": "6"})       # type mismatch -> false
    assert not run(leaf("a", "neq", 5), {})               # missing -> false
    assert not run(leaf("a", "neq", 5), {"a": None})


@pytest.mark.parametrize("op,expect", [
    ("gt", (False, True, False)), ("gte", (True, True, False)),
    ("lt", (False, False, True)), ("lte", (True, False, True))])
def test_ordering_operators_at_the_boundary(op, expect):
    for actual, want in zip((10, 11, 9), expect):
        assert run(leaf("a", op, 10), {"a": actual}) is want


def test_ordering_operators_reject_booleans_and_strings():
    for op in ("gt", "gte", "lt", "lte"):
        assert not run(leaf("a", op, 0), {"a": True})
        assert not run(leaf("a", op, 1), {"a": False})
        assert not run(leaf("a", op, 0), {"a": "5"})


def test_in_and_not_in():
    assert run(leaf("a", "in", [1, 2]), {"a": 2})
    assert not run(leaf("a", "in", [1, 2]), {"a": 3})
    assert not run(leaf("a", "in", [1, 2]), {"a": "2"})   # different type
    assert not run(leaf("a", "in", [1]), {"a": True})     # True is not 1
    assert run(leaf("a", "in", ["NPSB", "RTGS"]), {"a": "RTGS"})
    assert run(leaf("a", "not_in", [1, 2]), {"a": 3})
    assert not run(leaf("a", "not_in", [1, 2]), {"a": 1})
    assert not run(leaf("a", "not_in", [1, 2]), {})       # missing -> false


def test_contains_any_uses_nfc_and_lowercase():
    memo = {"m": "Invest BONUS now"}
    assert run(leaf("m", "contains_any", ["bonus"]), memo)
    assert run(leaf("m", "contains_any", ["x", "INVEST"]), memo)
    assert not run(leaf("m", "contains_any", ["loan"]), memo)
    composed, decomposed = "caf\u00e9", "cafe\u0301"
    assert run(leaf("m", "contains_any", [decomposed]), {"m": composed})
    assert run(leaf("m", "contains_any", [composed]), {"m": decomposed.upper()})
    assert not run(leaf("m", "contains_any", ["a"]), {"m": 5})   # not text
    assert not run(leaf("m", "contains_any", []), memo)          # empty list


def test_is_missing():
    assert run(leaf("a", "is_missing"), {})
    assert run(leaf("a", "is_missing"), {"a": None})
    for present in (0, False, ""):
        assert not run(leaf("a", "is_missing"), {"a": present})


@pytest.mark.parametrize("op,value", [
    ("eq", 1), ("neq", 1), ("gt", 1), ("gte", 1), ("lt", 1), ("lte", 1),
    ("in", [1]), ("not_in", [1]), ("contains_any", ["x"])])
def test_missing_or_null_fact_is_false_for_every_operator(op, value):
    assert not run(leaf("a", op, value), {})
    assert not run(leaf("a", op, value), {"a": None})


def test_unknown_operator_never_matches():
    assert not run(leaf("a", "wat", 1), {"a": 1})


# ------------------------------------------------------------ conditions
def test_all_any_not_and_empty_groups():
    t, f = leaf("a", "eq", 1), leaf("a", "eq", 2)
    facts = {"a": 1}
    assert run({"all": [t, t]}, facts) and not run({"all": [t, f]}, facts)
    assert run({"any": [f, t]}, facts) and not run({"any": [f, f]}, facts)
    assert run({"not": f}, facts) and not run({"not": t}, facts)
    assert run({"all": []}) is True
    assert run({"any": []}) is False
    assert run({"not": {"any": []}}) is True


def test_surrounding_not_flips_a_missing_leaf():
    missing = leaf("a", "eq", 1)
    assert not run(missing, {})
    assert run({"not": missing}, {})


def test_nested_conditions():
    t, f = leaf("a", "eq", 1), leaf("a", "eq", 2)
    node = {"all": [t, {"any": [f, {"not": {"all": [f, t]}}]}]}
    assert run(node, {"a": 1})


# ------------------------------------------------------- rule evaluation
def _event_and_session():
    s = new_session()
    return s, transfer("R1", 2, "23:00:00", amount=100)


ALWAYS = {"all": []}
NEVER = {"any": []}


def test_priority_then_id_codepoint_order():
    s, e = _event_and_session()
    rs = ruleset(rule("B", 10, ALWAYS), rule("A", 10, ALWAYS),
                 rule("C", 5, ALWAYS), rule("a", 10, ALWAYS),
                 rule("Z", 10, ALWAYS))
    out = evaluate_ruleset(rs, s, e)
    assert out.matched_rules == ["C", "A", "B", "Z", "a"]   # 'Z' < 'a'


def test_disabled_rules_are_skipped_and_their_facts_not_reported():
    s, e = _event_and_session()
    rs = ruleset(
        rule("ON", 1, leaf("f.out_count_10m", "gte", 0)),
        rule("OFF", 2, leaf("f.failed_logins_45m", "gte", 0), enabled=False))
    out = evaluate_ruleset(rs, s, e)
    assert out.matched_rules == ["ON"]
    assert list(out.facts) == ["f.out_count_10m"]


def test_stop_rule_ends_evaluation_only_when_it_matches():
    s, e = _event_and_session()
    stopper = rule("S", 1, ALWAYS, stop=True)
    later = rule("L", 2, ALWAYS)
    assert evaluate_ruleset(ruleset(stopper, later), s, e).matched_rules == ["S"]
    idle_stop = rule("S", 1, NEVER, stop=True)
    assert evaluate_ruleset(ruleset(idle_stop, later), s, e).matched_rules == ["L"]
    nonstop = rule("N", 1, ALWAYS, stop=False)
    assert evaluate_ruleset(ruleset(nonstop, later), s, e).matched_rules == ["N", "L"]


def test_default_is_used_only_when_nothing_matches():
    s, e = _event_and_session()
    out = evaluate_ruleset(ruleset(rule("N", 1, NEVER)), s, e)
    assert (out.decision, out.reason_codes, out.matched_rules) == \
        ("APPROVE", ["NONE"], [])


def test_outcome_decision_reason_and_freeze():
    s, e = _event_and_session()
    out = evaluate_ruleset(ruleset(rule("D", 1, ALWAYS, "DECLINE", "SCAM",
                                        freeze=True)), s, e)
    assert (out.decision, out.reason_codes, out.freeze_requested) == \
        ("DECLINE", ["SCAM"], True)
    out = evaluate_ruleset(ruleset(rule("H", 1, ALWAYS, "HOLD", "X",
                                        freeze=True)), s, e)
    assert out.freeze_requested is False            # freeze needs a DECLINE rule


def test_facts_output_shape():
    s, e = _event_and_session()
    rs = ruleset(rule("A", 1, {"all": [
        leaf("event.amount", "gte", 1),                 # event.* never echoed
        leaf("f.mins_since_sim_swap", "lte", 60),       # known, no swap -> null
        leaf("txn.hour", "eq", 23),                     # built-in -> 23
        leaf("f.out_count_45m", "eq", 0),               # window not in the table
        leaf("f.totally_unknown", "eq", 1)]}))          # unknown name -> omitted
    out = evaluate_ruleset(rs, s, e)
    assert out.facts == {"f.mins_since_sim_swap": None, "txn.hour": 23}
    assert out.matched_rules == []


def test_combine_matches_placeholder_is_one_isolated_function():
    default = {"decision": "APPROVE", "reason": "NONE"}
    assert combine_matches([], default) == ("APPROVE", ["NONE"])
    one = [{"decision": "HOLD", "reason": "X"}]
    assert combine_matches(one, default) == ("HOLD", ["X"])


def test_then_freeze_may_be_absent_like_the_pdf_example():
    s, e = _event_and_session()
    r = rule("H", 1, ALWAYS, "HOLD", "ACCOUNT_TAKEOVER")
    del r["then"]["freeze"]                      # PDF's R-ATO-03 has no freeze
    out = evaluate_ruleset(ruleset(r), s, e)
    assert out.decision == "HOLD" and out.freeze_requested is False


def test_processor_uses_the_engine_when_a_ruleset_is_set():
    s = new_session()
    s.ruleset = ruleset(rule("H", 1, leaf("event.amount", "gte", 50)))
    status, body = process_event(s, transfer("R1", 2, "23:00:00", amount=100))
    assert body["decision"] == "HOLD" and body["matched_rules"] == ["H"]
    assert body["balance_after"] == 100000 - 100 and body["facts"] == {}
    status, body = process_event(s, transfer("R1", 3, "23:01:00", amount=10))
    assert body["decision"] == "APPROVE"