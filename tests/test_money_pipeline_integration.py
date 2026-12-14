"""Phase 5 - the money pipeline end-to-end through HTTP, with real English
rules passing through the real compiler.

Covers Problem Statement Section 10.1-10.5."""

import asyncio

from ledger import FREEZE_ACTION
from session import sessions
from tests.helpers import ACK, _env, make_client, start, CUSTOMER


# ---- rule texts, all sent as English through the real compiler ----
HOLD_100 = ("If the amount is at least 100 Taka, hold it as mule activity, "
            "and keep checking the rest.")
FREEZE_500 = ("If the amount is at least 500 Taka, decline it as an account "
              "takeover and freeze the account, and don't check any further rules.")
HOLD_ALL = ("If the event type is transfer, hold it as mule activity, "
            "and keep checking the rest.")


def _rules(*triples):
    return {"version": "R-T",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": i, "priority": p, "enabled": True, "text": t}
                      for i, p, t in triples]}


def _start(sid, texts, capacity=5):
    ev = start(sid)
    ev["config"]["rules"] = _rules(*texts)
    ev["config"]["hold_capacity_per_hour"] = capacity
    return ev


def _transfer(sid, seq, amount, rail="NPSB", to="X-1", acct="A-1"):
    e = _env(sid, seq, "TRANSFER")
    e.update(customer=CUSTOMER, account_id=acct, amount=amount, rail=rail,
             device_id="D-1", geo="Dhaka",
             counterparty={"account_id": to, "bank": "Other", "name": "P",
                           "first_seen": None})
    return e


def _verdict(sid, seq, ref, v):
    e = _env(sid, seq, "ANALYST_VERDICT")
    e.update(ref_seq=ref, verdict=v)
    return e


def _post(*events):
    async def go():
        async with make_client() as c:
            out = []
            for e in events:
                r = await c.post("/decide", json=e)
                out.append((r.status_code, r.json()))
            return out
    return asyncio.run(go())


def test_approve_debits_and_default_rule_is_used():
    sid = "M1"
    r = _post(_start(sid, []), _transfer(sid, 2, 300))
    body = r[1][1]
    assert body["decision"] == "APPROVE"
    assert body["balance_after"] == 700
    assert body["matched_rules"] == []


def test_hold_reserves_money():
    sid = "M2"
    r = _post(_start(sid, [("R-H", 1, HOLD_100)]), _transfer(sid, 2, 300))
    body = r[1][1]
    assert body["decision"] == "HOLD" and body["balance_after"] == 700
    assert body["matched_rules"] == ["R-H"]
    assert sessions[sid].ledger.holds[2]["status"] == "OPEN"


def test_decline_does_nothing():
    sid = "M3"
    r = _post(_start(sid, [("R-F", 1, FREEZE_500)]), _transfer(sid, 2, 600))
    body = r[1][1]
    assert body["decision"] == "DECLINE"
    assert body["balance_after"] == 1000
    assert body["actions"] == [FREEZE_ACTION]


def test_insufficient_funds_declines_without_running_rules():
    sid = "M4"
    r = _post(_start(sid, [("R-H", 1, HOLD_100)]), _transfer(sid, 2, 5000))
    body = r[1][1]
    assert body["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert body["matched_rules"] == []
    assert "facts" not in body
    assert body["balance_after"] == 1000


def test_frozen_account_is_checked_before_funds():
    sid = "M5"
    r = _post(_start(sid, [("R-F", 1, FREEZE_500)]),
              _transfer(sid, 2, 500),
              _transfer(sid, 3, 5000))
    assert r[1][1]["actions"] == [FREEZE_ACTION]
    assert r[2][1]["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert r[2][1]["matched_rules"] == []


def test_salary_credit_still_works_on_frozen_account():
    sid = "M6"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=_start(sid, [("R-F", 1, FREEZE_500)]))
            await c.post("/decide", json=_transfer(sid, 2, 500))
            sal = _env(sid, 3, "SALARY_CREDIT")
            sal.update(customer=CUSTOMER, account_id="A-1", amount=100,
                       source="ACME")
            return (await c.post("/decide", json=sal)).json()
    body = asyncio.run(go())
    assert body["decision"] == "APPROVE"
    assert body["balance_after"] == 1100        # declined did not debit; +100 credit


def test_hold_capacity_is_per_dhaka_hour_and_not_restored():
    sid = "M7"
    r = _post(
        _start(sid, [("R-H", 1, HOLD_100)], capacity=2),
        _transfer(sid, 2, 100),
        _transfer(sid, 3, 100),
        _transfer(sid, 4, 100),                         # over capacity -> APPROVE
        _verdict(sid, 5, 2, "FRAUD"),                   # releases seq 2
        _transfer(sid, 6, 100),                         # still no capacity
    )
    assert [r[i][1]["decision"] for i in (1, 2, 3, 5)] == \
        ["HOLD", "HOLD", "APPROVE", "APPROVE"]
    assert r[3][1]["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert r[3][1]["matched_rules"] == ["R-H"]          # matched but converted
    assert r[5][1]["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]


def test_internal_transfer_credits_receiver_immediately_on_approve():
    sid = "M8"
    r = _post(_start(sid, []), _transfer(sid, 2, 100, rail="INTERNAL", to="A-2"))
    assert r[1][1]["balance_after"] == 900
    assert sessions[sid].ledger.balance("A-2") == 600


def test_internal_transfer_hold_credits_after_legit():
    sid = "M9"
    r = _post(
        _start(sid, [("R-H", 1, HOLD_100)]),
        _transfer(sid, 2, 100, rail="INTERNAL", to="A-2"),
        _verdict(sid, 3, 2, "LEGIT"),
    )
    assert r[1][1]["decision"] == "HOLD"
    assert r[2] == (200, ACK)
    assert sessions[sid].ledger.balance("A-1") == 900
    assert sessions[sid].ledger.balance("A-2") == 600
    assert sessions[sid].ledger.holds[2]["status"] == "CAPTURED"


def test_internal_transfer_hold_never_credits_after_fraud():
    sid = "M10"
    r = _post(
        _start(sid, [("R-H", 1, HOLD_100)]),
        _transfer(sid, 2, 100, rail="INTERNAL", to="A-2"),
        _verdict(sid, 3, 2, "FRAUD"),
    )
    assert sessions[sid].ledger.balance("A-1") == 1000
    assert sessions[sid].ledger.balance("A-2") == 500
    assert "A-2" in sessions[sid].ledger.fraud_payees


def test_freeze_requires_decline_and_matched_decline_rule_with_freeze():
    """A HOLD rule with freeze=True does not freeze (Rule Language 1.2)."""
    sid = "M11"
    text = ("If the amount is at least 500 Taka, hold it as mule activity "
            "and freeze the account, and keep checking the rest.")
    r = _post(_start(sid, [("R-HF", 1, text)]), _transfer(sid, 2, 600))
    # freeze is false in the compiler output because the decision is HOLD
    # (see test_compiler_integration.py for the compiler-level assertion);
    # the money pipeline must not freeze the account.
    assert r[1][1]["decision"] == "HOLD"
    assert r[1][1]["actions"] == []
    assert not sessions[sid].ledger.is_frozen("A-1")