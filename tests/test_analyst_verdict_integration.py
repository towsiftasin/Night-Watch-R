"""Phase 5 - analyst verdicts through HTTP.

Covers Problem Statement Section 10.4."""

import asyncio

from session import sessions
from tests.helpers import ACK, _env, make_client, start, CUSTOMER


HOLD_100 = ("If the amount is at least 100 Taka, hold it as mule activity, "
            "and keep checking the rest.")


def _rules(*texts):
    return {"version": "R-T",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": f"R-{i}", "priority": i, "enabled": True,
                       "text": t} for i, t in enumerate(texts)]}


def _start(sid, *texts):
    ev = start(sid)
    ev["config"]["rules"] = _rules(*texts)
    return ev


def _transfer(sid, seq, amount, rail="NPSB", to="X-1"):
    e = _env(sid, seq, "TRANSFER")
    e.update(customer=CUSTOMER, account_id="A-1", amount=amount, rail=rail,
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


def test_fraud_releases_hold_and_marks_payee():
    sid = "V1"
    _post(_start(sid, HOLD_100), _transfer(sid, 2, 300, to="X-9"),
          _verdict(sid, 3, 2, "FRAUD"))
    assert sessions[sid].ledger.balance("A-1") == 1000
    assert sessions[sid].ledger.holds[2]["status"] == "RELEASED"
    assert "X-9" in sessions[sid].ledger.fraud_payees


def test_legit_captures_hold_as_debit():
    sid = "V2"
    _post(_start(sid, HOLD_100), _transfer(sid, 2, 300),
          _verdict(sid, 3, 2, "LEGIT"))
    assert sessions[sid].ledger.balance("A-1") == 700
    assert sessions[sid].ledger.holds[2]["status"] == "CAPTURED"


def test_repeated_fraud_verdict_does_nothing_second_time():
    sid = "V3"
    _post(_start(sid, HOLD_100), _transfer(sid, 2, 300),
          _verdict(sid, 3, 2, "FRAUD"), _verdict(sid, 4, 2, "FRAUD"))
    assert sessions[sid].ledger.balance("A-1") == 1000


def test_repeated_legit_verdict_does_nothing_second_time():
    sid = "V4"
    _post(_start(sid, HOLD_100),
          _transfer(sid, 2, 100, rail="INTERNAL", to="A-2"),
          _verdict(sid, 3, 2, "LEGIT"),
          _verdict(sid, 4, 2, "LEGIT"))
    assert sessions[sid].ledger.balance("A-2") == 600


def test_fraud_then_legit_on_an_already_released_hold():
    sid = "V5"
    _post(_start(sid, HOLD_100), _transfer(sid, 2, 300),
          _verdict(sid, 3, 2, "FRAUD"), _verdict(sid, 4, 2, "LEGIT"))
    assert sessions[sid].ledger.balance("A-1") == 1000


def test_legit_then_fraud_on_an_already_captured_hold():
    sid = "V6"
    _post(_start(sid, HOLD_100), _transfer(sid, 2, 300),
          _verdict(sid, 3, 2, "LEGIT"), _verdict(sid, 4, 2, "FRAUD"))
    assert sessions[sid].ledger.balance("A-1") == 700


def test_verdict_for_unknown_ref_seq_has_no_effect():
    sid = "V7"
    _post(_start(sid), _verdict(sid, 2, 99, "FRAUD"))
    assert sessions[sid].ledger.balance("A-1") == 1000


def test_verdict_for_approved_transfer_has_no_money_effect_but_marks_payee():
    sid = "V8"
    _post(_start(sid), _transfer(sid, 2, 100, to="X-9"),
          _verdict(sid, 3, 2, "FRAUD"))
    assert sessions[sid].ledger.balance("A-1") == 900
    assert "X-9" in sessions[sid].ledger.fraud_payees


def test_verdict_on_a_non_transfer_event_has_no_money_effect():
    sid = "V9"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=_start(sid))
            cash = _env(sid, 2, "MFS_CASHOUT")
            cash.update(customer=CUSTOMER, account_id="A-1", amount=50,
                        agent_id="AG-1", geo="Dhaka")
            await c.post("/decide", json=cash)
            v = _verdict(sid, 3, 2, "FRAUD")
            return (await c.post("/decide", json=v)).json()
    body = asyncio.run(go())
    assert body == ACK
    assert sessions[sid].ledger.balance("A-1") == 950
    # nothing extra was marked because seq 2 is not a TRANSFER