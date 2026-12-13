"""Phase 2/3/4 - runs ONE event in its turn. Called once per seq, in seq order.

Money-out pipeline (Problem Statement, in this order):
  1. account frozen?        -> DECLINE ACCOUNT_FROZEN
  2. available < amount?    -> DECLINE INSUFFICIENT_FUNDS
  3. rule engine            -> decision + reasons + facts
  4. HOLD over capacity?    -> APPROVE HOLD_CAPACITY_EXCEEDED
  5. freeze (DECLINE + a matched DECLINE rule with freeze=true)
  6. apply to the ledger (debit / reserve / nothing) and answer
Money-in events are always credited, with no rules.

No `await` anywhere here: the sequencer relies on this running without
being interrupted.
"""

import json
import logging

import rule_compiler
import rule_engine
import rule_stub
from ledger import FREEZE_ACTION

log = logging.getLogger("nightwatch")

MONEY_IN = ("SALARY_CREDIT", "REMITTANCE_IN")
MONEY_OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")


def _ack():
    return {"decision": "ACK", "reason_codes": ["NONE"],
            "matched_rules": [], "actions": []}


def _money_body(decision, reasons, matched, actions, balance, explanation, facts=None):
    body = {
        "decision": decision,
        "reason_codes": reasons,
        "matched_rules": matched,
        "actions": actions,
        "balance_after": balance,
        "explanation": explanation,
    }
    if facts is not None:          # only events that reached the rule engine
        body["facts"] = facts
    return body


def _explanation(decision, reasons, matched, facts, notes):
    who = "by " + ", ".join(matched) if matched else "by the default rule"
    text = f"{decision} {who} ({', '.join(reasons)})"
    for note in notes:
        text += "; " + note
    if facts:
        text += "; facts: " + ", ".join(f"{k}={json.dumps(v)}" for k, v in facts.items())
    return text + "."


def _evaluate_rules(session, event):
    """The one place that chooses the rule evaluator.

    1. session.compiled_rules (hand-written StubRule objects) is a TEST-ONLY
       override from Phase 2. It is always empty in real nights.
    2. Otherwise the live compiled ruleset (set by SESSION_START/RULES_UPDATE).
    3. No ruleset (failed SESSION_START, Rule Language 1.8): the stub path with
       no rules, which gives the ruleset's default.
    """
    if not session.compiled_rules and session.ruleset is not None:
        return rule_engine.evaluate_ruleset(session.ruleset, session, event)
    return rule_stub.evaluate(session, event)


def _install_ruleset(session, event):
    """SESSION_START / RULES_UPDATE: compile and, on success, swap the ruleset.

    Failure (Rule Language 1.8): 422 COMPILATION_FAILED. The event still takes
    its seq (the sequencer stores this answer, so a duplicate gets the same
    422). A failed RULES_UPDATE leaves the previous ruleset in force; a failed
    SESSION_START leaves the night with no ruleset (the default is used).
    """
    raw = event["config"]["rules"] if event["type"] == "SESSION_START" else event["rules"]
    try:
        compiled = rule_compiler.compile_ruleset(raw)
    except rule_compiler.CompileError as exc:
        log.warning("seq %s: ruleset not compiled: %s", event["seq"], exc)
        return 422, {"error": "COMPILATION_FAILED"}
    except Exception:                       # a compiler bug must not kill the night
        log.exception("seq %s: compiler crashed", event["seq"])
        return 422, {"error": "COMPILATION_FAILED"}
    session.ruleset = compiled
    session.default_outcome = compiled["default"]
    return 200, _ack()


def process_event(session, event):
    """Returns (status, body)."""
    session.processing_log.append(event["seq"])    # lets tests see the order
    etype = event["type"]

    if etype in MONEY_IN:
        body = _credit(session, event)
    elif etype in MONEY_OUT:
        body = _money_out(session, event)
    elif etype == "ANALYST_VERDICT":
        _apply_verdict(session, event)
        body = _ack()
    elif etype in ("SESSION_START", "RULES_UPDATE"):
        status, body = _install_ruleset(session, event)
        session.history.add(event, body.get("decision"), body.get("reason_codes"))
        return status, body
    else:
        # SESSION_END, LOGIN, DEVICE_CHANGE, SIM_SWAP, PASSWORD_RESET,
        # BENEFICIARY_ADD
        body = _ack()

    # Every valid, non-duplicate processed event goes into the history,
    # whatever its decision. The history is never cleared.
    session.history.add(event, body["decision"], body["reason_codes"])
    return 200, body


# ------------------------------------------------------------- money in
def _credit(session, event):
    acct, amount = event["account_id"], event["amount"]
    balance = session.ledger.credit(acct, amount)
    return _money_body(
        "APPROVE", ["NONE"], [], [], balance,
        f"APPROVE (NONE): credited {amount} to {acct}; balance is now {balance}.")


# ------------------------------------------------------------ money out
def _money_out(session, event):
    ledger = session.ledger
    acct, amount, ts = event["account_id"], event["amount"], event["ts"]

    # 1. frozen
    if ledger.is_frozen(acct):
        return _money_body(
            "DECLINE", ["ACCOUNT_FROZEN"], [], [], ledger.balance(acct),
            f"DECLINE (ACCOUNT_FROZEN): account {acct} is frozen.")

    # 2. funds
    if not ledger.has_funds(acct, amount):
        return _money_body(
            "DECLINE", ["INSUFFICIENT_FUNDS"], [], [], ledger.balance(acct),
            f"DECLINE (INSUFFICIENT_FUNDS): {amount} requested but only "
            f"{ledger.balance(acct)} is available in {acct}.")

    # 3. rule engine
    outcome = _evaluate_rules(session, event)
    decision, reasons = outcome.decision, outcome.reason_codes
    notes = []

    # 4. hold capacity: only a FINAL hold uses capacity
    if decision == "HOLD":
        if ledger.capacity_left(ts):
            ledger.count_hold(ts)
        else:
            decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            notes.append("hold capacity for this Dhaka hour is used up, "
                         "so the hold became an approval")

    # 5. freeze
    actions = []
    if decision == "DECLINE" and outcome.freeze_requested:
        ledger.freeze(acct)
        actions.append(FREEZE_ACTION)
        notes.append(f"account {acct} is now frozen")

    # 6. apply
    receiver = None
    if event["type"] == "TRANSFER" and event["rail"] == "INTERNAL":
        receiver = event["counterparty"]["account_id"]

    if decision == "APPROVE":
        balance = ledger.debit(acct, amount)
        if receiver is not None:
            ledger.credit(receiver, amount)       # approved: credited at once
    elif decision == "HOLD":
        balance = ledger.reserve(event["seq"], acct, amount, receiver)
    else:                                          # DECLINE: nothing changes
        balance = ledger.balance(acct)

    return _money_body(
        decision, reasons, outcome.matched_rules, actions, balance,
        _explanation(decision, reasons, outcome.matched_rules, outcome.facts, notes),
        facts=outcome.facts)


# -------------------------------------------------------- analyst verdict
def _apply_verdict(session, event):
    """FRAUD releases an open hold, LEGIT captures it. A hold can only be
    resolved once (Ledger checks status == OPEN), so repeats do nothing."""
    ref = event["ref_seq"]
    if event["verdict"] == "FRAUD":
        session.ledger.release_hold(ref)
        # ASSUMPTION: the payee is marked whenever the referenced event is a
        # processed TRANSFER, whether or not it was held. Marking twice is harmless.
        referenced = session.history.get(ref)
        if referenced is not None and referenced["type"] == "TRANSFER":
            payee = referenced["event"]["counterparty"]["account_id"]
            session.ledger.mark_fraud_payee(payee)
    else:
        session.ledger.capture_hold(ref)