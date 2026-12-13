"""Phase 3 - the rule engine: operators, condition trees, rule ordering.

COMPILED RULE SHAPE (Rule Language PDF 1.1). priority and enabled are not part
of the compiled rule in the PDF; they come from the ruleset JSON and are kept
on the same dict here:
  rule = {"id", "priority", "enabled", "stop",
          "when": <node>,
          "then": {"decision", "reason", "freeze"}}   # freeze may be absent
  node = {"all": [node...]} | {"any": [node...]} | {"not": node}
       | {"fact": "<name>", "op": "<operator>", "value": <json>}
"""

import unicodedata
from dataclasses import dataclass

from features import FactContext, is_known_fact

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


@dataclass
class RuleOutcome:
    decision: str
    reason_codes: list
    matched_rules: list
    freeze_requested: bool
    facts: dict


# ------------------------------------------------------------- operators
def _is_number(v):                      # JSON booleans are NOT numbers
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _same_json_type(a, b):
    if _is_number(a) and _is_number(b):
        return True
    return type(a) is type(b)


def _equal(a, b):
    return _same_json_type(a, b) and a == b


def _norm(text):
    return unicodedata.normalize("NFC", text).lower()


def evaluate_leaf(leaf, lookup):
    """Missing / null / wrong-type fact -> False for every operator except
    is_missing (including neq and not_in)."""
    op, expected = leaf["op"], leaf.get("value")
    actual = lookup(leaf["fact"])
    if op == "is_missing":
        return actual is None
    if actual is None:
        return False
    if op == "eq":
        return _equal(actual, expected)
    if op == "neq":
        return _same_json_type(actual, expected) and actual != expected
    if op in ("gt", "gte", "lt", "lte"):
        if not (_is_number(actual) and _is_number(expected)):
            return False
        return {"gt": actual > expected, "gte": actual >= expected,
                "lt": actual < expected, "lte": actual <= expected}[op]
    if op in ("in", "not_in"):
        if not isinstance(expected, list):
            return False
        found = any(_equal(actual, item) for item in expected)
        return found if op == "in" else not found
    if op == "contains_any":
        if not isinstance(actual, str) or not isinstance(expected, list):
            return False
        text = _norm(actual)
        return any(isinstance(x, str) and _norm(x) in text for x in expected)
    return False                         # unknown operator: never matches


def evaluate_condition(node, lookup):
    """all/any/not/leaf. Empty all = True, empty any = False (Python's own)."""
    if "all" in node:
        return all(evaluate_condition(c, lookup) for c in node["all"])
    if "any" in node:
        return any(evaluate_condition(c, lookup) for c in node["any"])
    if "not" in node:
        return not evaluate_condition(node["not"], lookup)
    return evaluate_leaf(node, lookup)


def _facts_read_by(node, out):
    if "all" in node or "any" in node:
        for child in node.get("all", node.get("any")):
            _facts_read_by(child, out)
    elif "not" in node:
        _facts_read_by(node["not"], out)
    else:
        out.append(node["fact"])


# --------------------------------------------------- combining matches
def combine_matches(outcomes, default):
    """Turn the matched rules' outcomes into ONE decision + reason codes.

    !!! NOT SPECIFIED in the Rule Language PDF (the Problem Statement was not
    available to me; check its section on the rule engine) !!!
    PLACEHOLDER policy, not an official rule: most severe decision wins
    (DECLINE > HOLD > APPROVE); reasons are the matched rules' reasons in
    evaluation order without repeats. If nothing matched: the default.
    Change ONLY this function when the real rule is known.
    """
    if not outcomes:
        return default.get("decision", "APPROVE"), [default.get("reason", "NONE")]
    decision = max((o["decision"] for o in outcomes), key=lambda d: SEVERITY[d])
    reasons = []
    for o in outcomes:
        if o["reason"] not in reasons:
            reasons.append(o["reason"])
    return decision, reasons


# ------------------------------------------------------------- ruleset
def evaluate_ruleset(ruleset, session, event):
    """Run the live ruleset against one money-out event."""
    rules = [r for r in ruleset.get("rules", []) if r.get("enabled", True)]
    rules.sort(key=lambda r: (r["priority"], r["id"]))   # id: codepoint order
    ctx = FactContext(session, event)

    # facts output: every feature/built-in read by ANY enabled rule
    names = []
    for r in rules:
        _facts_read_by(r["when"], names)
    facts = {}
    for name in names:
        if name not in facts and is_known_fact(name):
            facts[name] = ctx.get(name)

    matches = []
    for r in rules:
        if evaluate_condition(r["when"], ctx.get):
            matches.append(r)
            if r.get("stop", False):
                break
    outcomes = [r["then"] for r in matches]
    decision, reasons = combine_matches(outcomes, ruleset.get("default", {}))
    freeze = any(o["decision"] == "DECLINE" and o.get("freeze", False)
                 for o in outcomes)
    return RuleOutcome(decision, reasons, [r["id"] for r in matches], freeze, facts)