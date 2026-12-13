"""Phase 2 tests: ledger + money pipeline.

Most tests call process_event() directly (no HTTP), after building a night
with create_session(). Rules come from hand-written StubRule objects. Two
tests at the end go through the real HTTP app.
"""

import asyncio
import random

from ledger import FREEZE_ACTION
from processor import process_event
from rule_stub import StubRule
from session import create_session, sessions
from tests.helpers import (ACK, CUSTOMER, make_client, start, salary,
                           internal_transfer)

BIG = [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
       {"account_id": "A-2", "customer_id": "C-2", "balance": 500}]

# Stub rules (placeholders for compiled rules)
HOLD_ALL = StubRule("T-HOLD", 10, lambda e: e["type"] == "TRANSFER",
                    "HOLD", "ACCOUNT_TAKEOVER")
DECLINE_BIG = StubRule("T-DEC", 10, lambda e: e["amount"] >= 500,
                       "DECLINE", "SCAM")
DECLINE_FREEZE = StubRule("T-FRZ", 10, lambda e: e["amount"] >= 500,
                          "DECLINE", "ACCOUNT_TAKEOVER", freeze=True)


# ---------------------------------------------------------------- builders
def ev(sid, seq, typ, ts=None, **fields):
    ts = ts or f"2026-12-10T23:{seq:02d}:00+06:00"
    e = {"session_id": sid, "seq": seq, "type": typ, "ts": ts, "received_at": ts}
    e.update(fields)
    return e


def transfer(sid, seq, amount, rail="NPSB", to="X-1", acct="A-1", ts=None):
    return ev(sid, seq, "TRANSFER", ts, customer=CUSTOMER, account_id=acct,
              amount=amount, rail=rail, device_id="D-1", geo="Dhaka",
              counterparty={"account_id": to, "bank": "Other Bank",
                            "name": "Payee", "first_seen": None})


def cashout(sid, seq, amount, acct="A-1"):
    return ev(sid, seq, "MFS_CASHOUT", customer=CUSTOMER, account_id=acct,
              amount=amount, agent_id="AG-1", geo="Dhaka")


def verdict(sid, seq, ref, v):
    return ev(sid, seq, "ANALYST_VERDICT", ref_seq=ref, verdict=v)


def new_night(sid, accounts=None, capacity=5, rules=()):
    first = start(sid, accounts=accounts)
    first["config"]["hold_capacity_per_hour"] = capacity
    s = create_session(first)
    assert process_event(s, first)[0] == 200
    s.compiled_rules = list(rules)
    return s


def run(s, event):
    status, body = process_event(s, event)
    assert status == 200
    return body


# ----------------------------------------------------------------- credits
def test_salary_and_remittance_credit_the_account():
    s = new_night("L1")
    b = run(s, ev("L1", 2, "SALARY_CREDIT", customer=CUSTOMER, account_id="A-1",
                  amount=500, source="ACME"))
    assert b["decision"] == "APPROVE" and b["reason_codes"] == ["NONE"]
    assert b["matched_rules"] == [] and b["actions"] == []
    assert b["balance_after"] == 1500
    assert isinstance(b["explanation"], str) and b["explanation"]
    assert "facts" not in b                      # credits never reach the engine
    b = run(s, ev("L1", 3, "REMITTANCE_IN", customer=CUSTOMER, account_id="A-1",
                  amount=250, source_country="UAE"))
    assert b["balance_after"] == 1750


def test_credit_into_frozen_account_still_applies():
    s = new_night("L2")
    s.ledger.freeze("A-1")
    b = run(s, ev("L2", 2, "SALARY_CREDIT", customer=CUSTOMER, account_id="A-1",
                  amount=100, source="ACME"))
    assert b["decision"] == "APPROVE" and b["balance_after"] == 1100


# ------------------------------------------------------------ approve/debit
def test_approve_debits_and_reaches_engine():
    s = new_night("L3")
    b = run(s, transfer("L3", 2, 300))
    assert b["decision"] == "APPROVE" and b["reason_codes"] == ["NONE"]
    assert b["matched_rules"] == [] and b["actions"] == []
    assert b["balance_after"] == 700
    assert b["facts"] == {}                      # key present: it reached the engine
    assert b["explanation"]
    b = run(s, cashout("L3", 3, 200))
    assert b["balance_after"] == 500


# -------------------------------------------------------------------- hold
def test_hold_reserves_and_lowers_available_balance():
    s = new_night("L4", rules=[HOLD_ALL])
    b = run(s, transfer("L4", 2, 300))
    assert b["decision"] == "HOLD" and b["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert b["matched_rules"] == ["T-HOLD"] and b["balance_after"] == 700
    assert s.ledger.holds[2]["status"] == "OPEN"
    s.compiled_rules = []
    b2 = run(s, transfer("L4", 3, 800))          # only 700 is still available
    assert b2["reason_codes"] == ["INSUFFICIENT_FUNDS"]


# ----------------------------------------------------------------- decline
def test_decline_changes_nothing():
    s = new_night("L5", rules=[DECLINE_BIG])
    b = run(s, transfer("L5", 2, 600))
    assert b["decision"] == "DECLINE" and b["reason_codes"] == ["SCAM"]
    assert b["matched_rules"] == ["T-DEC"]
    assert b["balance_after"] == 1000 and b["actions"] == []
    assert not s.ledger.is_frozen("A-1")
    assert run(s, transfer("L5", 3, 100))["decision"] == "APPROVE"


# ------------------------------------------------------------------ freeze
def test_decline_with_freeze_freezes_account_for_the_night():
    s = new_night("L6", rules=[DECLINE_FREEZE])
    b = run(s, transfer("L6", 2, 600))
    assert b["decision"] == "DECLINE" and b["actions"] == [FREEZE_ACTION]
    assert s.ledger.is_frozen("A-1")
    for e in (transfer("L6", 3, 10), cashout("L6", 4, 10)):
        b = run(s, e)
        assert b["decision"] == "DECLINE" and b["reason_codes"] == ["ACCOUNT_FROZEN"]
        assert b["matched_rules"] == [] and b["balance_after"] == 1000
        assert "facts" not in b                  # frozen: engine never ran
    # other accounts are unaffected
    assert run(s, transfer("L6", 5, 100, acct="A-2"))["decision"] == "APPROVE"


def test_freeze_flag_on_a_non_decline_rule_is_ignored():
    hold_freeze = StubRule("T-HF", 10, lambda e: True, "HOLD", "X", freeze=True)
    s = new_night("L7", rules=[hold_freeze])
    b = run(s, transfer("L7", 2, 100))
    assert b["decision"] == "HOLD" and b["actions"] == []
    assert not s.ledger.is_frozen("A-1")


def test_frozen_is_checked_before_funds():
    s = new_night("L8")
    s.ledger.freeze("A-1")
    b = run(s, transfer("L8", 2, 5000))          # also more than the balance
    assert b["reason_codes"] == ["ACCOUNT_FROZEN"]


# ------------------------------------------------------ insufficient funds
def test_insufficient_funds_only_when_balance_is_less_than_amount():
    s = new_night("L9", rules=[HOLD_ALL])
    b = run(s, transfer("L9", 2, 1001))
    assert b["decision"] == "DECLINE" and b["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert b["matched_rules"] == [] and b["balance_after"] == 1000
    assert "facts" not in b                      # engine never ran
    s.compiled_rules = []
    b = run(s, transfer("L9", 3, 1000))          # exactly the balance is fine
    assert b["decision"] == "APPROVE" and b["balance_after"] == 0


# ---------------------------------------------------------- hold capacity
def test_hold_capacity_is_per_dhaka_hour():
    s = new_night("C1", accounts=BIG, capacity=2, rules=[HOLD_ALL])
    r = [run(s, transfer("C1", q, 10)) for q in (2, 3, 4)]
    assert [x["decision"] for x in r] == ["HOLD", "HOLD", "APPROVE"]
    assert r[2]["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert r[2]["matched_rules"] == ["T-HOLD"]           # matches stay listed
    assert r[2]["balance_after"] == 100000 - 30          # converted: debited
    assert 4 not in s.ledger.holds
    # 00:05 is a new Dhaka hour, so capacity is fresh
    nxt = run(s, transfer("C1", 5, 10, ts="2026-12-11T00:05:00+06:00"))
    assert nxt["decision"] == "HOLD"


def test_capacity_is_not_restored_when_a_hold_is_resolved():
    s = new_night("C2", accounts=BIG, capacity=1, rules=[HOLD_ALL])
    assert run(s, transfer("C2", 2, 10))["decision"] == "HOLD"
    run(s, verdict("C2", 3, 2, "FRAUD"))                 # hold released
    b = run(s, transfer("C2", 4, 10))                    # same hour
    assert b["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]


def test_converted_hold_does_not_use_capacity():
    s = new_night("C3", accounts=BIG, capacity=0, rules=[HOLD_ALL])
    b = run(s, transfer("C3", 2, 10))
    assert b["decision"] == "APPROVE" and b["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert s.ledger.hold_counts == {}


# ------------------------------------------------------ INTERNAL transfers
def test_internal_approve_credits_receiver_immediately():
    s = new_night("I1")
    b = run(s, transfer("I1", 2, 100, rail="INTERNAL", to="A-2"))
    assert b["decision"] == "APPROVE" and b["balance_after"] == 900
    assert s.ledger.balance("A-2") == 600


def test_internal_hold_credits_receiver_only_after_legit():
    s = new_night("I2", rules=[HOLD_ALL])
    run(s, transfer("I2", 2, 100, rail="INTERNAL", to="A-2"))
    assert s.ledger.balance("A-1") == 900 and s.ledger.balance("A-2") == 500
    assert run(s, verdict("I2", 3, 2, "LEGIT")) == ACK
    assert s.ledger.balance("A-1") == 900 and s.ledger.balance("A-2") == 600
    assert s.ledger.holds[2]["status"] == "CAPTURED"


# --------------------------------------------------------- analyst verdicts
def test_fraud_verdict_releases_reservation_and_marks_payee():
    s = new_night("V1", rules=[HOLD_ALL])
    run(s, transfer("V1", 2, 300, to="X-9"))
    assert s.ledger.balance("A-1") == 700
    assert run(s, verdict("V1", 3, 2, "FRAUD")) == ACK
    assert s.ledger.balance("A-1") == 1000
    assert s.ledger.holds[2]["status"] == "RELEASED"
    assert "X-9" in s.ledger.fraud_payees


def test_fraud_on_internal_hold_never_credits_receiver():
    s = new_night("V2", rules=[HOLD_ALL])
    run(s, transfer("V2", 2, 100, rail="INTERNAL", to="A-2"))
    run(s, verdict("V2", 3, 2, "FRAUD"))
    assert s.ledger.balance("A-1") == 1000 and s.ledger.balance("A-2") == 500
    assert "A-2" in s.ledger.fraud_payees


def test_legit_verdict_captures_reservation_as_a_debit():
    s = new_night("V3", rules=[HOLD_ALL])
    run(s, transfer("V3", 2, 300))
    assert run(s, verdict("V3", 3, 2, "LEGIT")) == ACK
    assert s.ledger.balance("A-1") == 700          # stays debited
    assert s.ledger.holds[2]["status"] == "CAPTURED"
    assert s.ledger.fraud_payees == set()


def test_repeated_verdicts_apply_their_effect_only_once():
    s = new_night("V4", rules=[HOLD_ALL])
    run(s, transfer("V4", 2, 300))
    run(s, verdict("V4", 3, 2, "FRAUD"))
    run(s, verdict("V4", 4, 2, "FRAUD"))
    assert s.ledger.balance("A-1") == 1000         # not 1300

    s2 = new_night("V5", rules=[HOLD_ALL])
    run(s2, transfer("V5", 2, 100, rail="INTERNAL", to="A-2"))
    run(s2, verdict("V5", 3, 2, "LEGIT"))
    run(s2, verdict("V5", 4, 2, "LEGIT"))
    assert s2.ledger.balance("A-2") == 600         # credited once


def test_a_resolved_hold_ignores_a_different_later_verdict():
    s = new_night("V6", rules=[HOLD_ALL])
    run(s, transfer("V6", 2, 300))
    run(s, verdict("V6", 3, 2, "FRAUD"))
    run(s, verdict("V6", 4, 2, "LEGIT"))           # hold is no longer open
    assert s.ledger.balance("A-1") == 1000

    s2 = new_night("V7", rules=[HOLD_ALL])
    run(s2, transfer("V7", 2, 300))
    run(s2, verdict("V7", 3, 2, "LEGIT"))
    run(s2, verdict("V7", 4, 2, "FRAUD"))          # already captured
    assert s2.ledger.balance("A-1") == 700


def test_verdict_without_an_open_hold_has_no_money_effect():
    s = new_night("V8")                            # no rules: everything approves
    run(s, transfer("V8", 2, 300))
    assert run(s, verdict("V8", 3, 2, "FRAUD")) == ACK     # approved, not held
    assert run(s, verdict("V8", 4, 99, "LEGIT")) == ACK    # unknown ref_seq
    assert s.ledger.balance("A-1") == 700


# ----------------------------------------------------------------- history
def test_history_records_every_processed_event_whatever_the_decision():
    s = new_night("H0", rules=[DECLINE_BIG])
    run(s, transfer("H0", 2, 100))                 # APPROVE
    run(s, transfer("H0", 3, 600))                 # DECLINE
    run(s, transfer("H0", 4, 5000))                # INSUFFICIENT_FUNDS
    run(s, ev("H0", 5, "SIM_SWAP", customer=CUSTOMER))
    assert [e["seq"] for e in s.history.entries] == [1, 2, 3, 4, 5]
    assert s.history.get(3)["decision"] == "DECLINE"
    assert s.history.get(4)["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert s.history.get(5)["decision"] == "ACK"
    assert s.history.get(99) is None


# ------------------------------------------------------------- through HTTP
def test_money_events_over_http_have_the_required_fields():
    sid = "W1"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start(sid))
            r2 = await c.post("/decide", json=salary(sid, 2))            # +100
            r3 = await c.post("/decide", json=internal_transfer(sid, 3))  # -10
            return r2, r3
    r2, r3 = asyncio.run(go())
    b2, b3 = r2.json(), r3.json()
    assert r2.status_code == r3.status_code == 200
    assert set(b2) == {"decision", "reason_codes", "matched_rules", "actions",
                       "balance_after", "explanation"}
    assert set(b3) == set(b2) | {"facts"}
    assert b2["balance_after"] == 1100 and b3["balance_after"] == 1090
    assert sessions[sid].ledger.balance("A-2") == 510


def test_burst_of_withdrawals_never_overspends():
    """30 simultaneous 100-withdrawals on a 1000 balance, delivered in random
    order. Exactly the first 10 by seq must be approved."""
    sid = "W2"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start(sid))
            seqs = list(range(2, 32))
            random.Random(7).shuffle(seqs)
            rs = await asyncio.gather(
                *[c.post("/decide", json=transfer(sid, q, 100)) for q in seqs])
            return {q: r.json() for q, r in zip(seqs, rs)}
    by_seq = asyncio.run(go())
    approved = [q for q in sorted(by_seq) if by_seq[q]["decision"] == "APPROVE"]
    assert approved == list(range(2, 12))
    for q in range(12, 32):
        assert by_seq[q]["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert sessions[sid].ledger.balance("A-1") == 0