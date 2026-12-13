"""Phase 2 placeholder, kept so the Phase 2 tests keep working unchanged.

Used by processor.py ONLY when a session has no compiled ruleset
(session.ruleset is None). Tests put StubRule objects in
session.compiled_rules. The combine policy lives in rule_engine.combine_matches.
"""

from dataclasses import dataclass
from typing import Callable

from rule_engine import RuleOutcome, combine_matches


@dataclass
class StubRule:
    id: str
    priority: int
    when: Callable          # function(event) -> bool
    decision: str           # "APPROVE" | "HOLD" | "DECLINE"
    reason: str
    freeze: bool = False
    stop: bool = False
    enabled: bool = True


def evaluate(session, event):
    rules = [r for r in session.compiled_rules if r.enabled]
    rules.sort(key=lambda r: (r.priority, r.id))
    matches = []
    for rule in rules:
        if rule.when(event):
            matches.append(rule)
            if rule.stop:
                break
    outcomes = [{"decision": m.decision, "reason": m.reason} for m in matches]
    decision, reasons = combine_matches(outcomes, session.default_outcome)
    freeze_requested = any(m.decision == "DECLINE" and m.freeze for m in matches)
    return RuleOutcome(decision, reasons, [m.id for m in matches],
                       freeze_requested, facts={})