"""Phase 5 - session isolation through HTTP. Problem Statement Sections 6, 10."""

import asyncio

from session import sessions
from tests.helpers import _env, make_client, start, CUSTOMER


def _start(sid, rules=None):
    ev = start(sid)
    if rules is not None:
        ev["config"]["rules"] = rules
    return ev


def _transfer(sid, seq, amount, acct="A-1", to="X-1"):
    e = _env(sid, seq, "TRANSFER")
    e.update(customer=CUSTOMER, account_id=acct, amount=amount, rail="NPSB",
             device_id="D-1", geo="Dhaka",
             counterparty={"account_id": to, "bank": "Other", "name": "P",
                           "first_seen": None})
    return e


def _rules(*texts):
    return {"version": "R-X",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": f"R-{i}", "priority": i, "enabled": True,
                       "text": t} for i, t in enumerate(texts)]}


def test_ten_sessions_have_independent_balances():
    async def go():
        async with make_client() as c:
            sids = [f"ISO-{i}" for i in range(10)]
            for sid in sids:
                await c.post("/decide", json=_start(sid))
            for i, sid in enumerate(sids):
                await c.post("/decide", json=_transfer(sid, 2, 100 * (i + 1)))
            return [(sid, sessions[sid].ledger.balance("A-1")) for sid in sids]
    balances = asyncio.run(go())
    for i, (sid, b) in enumerate(balances):
        assert b == 1000 - 100 * (i + 1)


def test_rules_update_does_not_leak_across_sessions():
    hold = ("If the amount is at least 100 Taka, hold it as mule activity, "
            "and keep checking the rest.")
    approve = ("If the amount is at least 100 Taka, approve it with no fraud "
               "reason, and keep checking the rest.")

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=_start("ISO-A", _rules(hold)))
            await c.post("/decide", json=_start("ISO-B", _rules(approve)))
            rA = await c.post("/decide", json=_transfer("ISO-A", 2, 100))
            rB = await c.post("/decide", json=_transfer("ISO-B", 2, 100))
            # updating A's rules must not affect B
            upd = _env("ISO-A", 3, "RULES_UPDATE")
            upd["rules"] = _rules(approve)
            await c.post("/decide", json=upd)
            rA2 = await c.post("/decide", json=_transfer("ISO-A", 4, 100))
            rB2 = await c.post("/decide", json=_transfer("ISO-B", 3, 100))
            return rA.json(), rB.json(), rA2.json(), rB2.json()
    a, b, a2, b2 = asyncio.run(go())
    assert a["decision"] == "HOLD"
    assert b["decision"] == "APPROVE"
    assert a2["decision"] == "APPROVE"
    assert b2["decision"] == "APPROVE"


def test_fraud_payee_does_not_leak_across_sessions():
    async def go():
        async with make_client() as c:
            await c.post("/decide", json=_start("ISO-C"))
            await c.post("/decide", json=_transfer("ISO-C", 2, 100, to="X-9"))
            v = _env("ISO-C", 3, "ANALYST_VERDICT")
            v.update(ref_seq=2, verdict="FRAUD")
            await c.post("/decide", json=v)

            await c.post("/decide", json=_start("ISO-D"))
            await c.post("/decide", json=_transfer("ISO-D", 2, 100, to="X-9"))
            return sessions["ISO-C"].ledger.fraud_payees, \
                sessions["ISO-D"].ledger.fraud_payees
    c_payees, d_payees = asyncio.run(go())
    assert "X-9" in c_payees
    assert "X-9" not in d_payees


def test_hold_capacity_is_per_session():
    rule = ("If the amount is at least 100 Taka, hold it as mule activity, "
            "and keep checking the rest.")

    async def go():
        async with make_client() as c:
            for sid in ("ISO-E", "ISO-F"):
                st = _start(sid, _rules(rule))
                st["config"]["hold_capacity_per_hour"] = 1
                await c.post("/decide", json=st)
            a1 = await c.post("/decide", json=_transfer("ISO-E", 2, 100))
            a2 = await c.post("/decide", json=_transfer("ISO-E", 3, 100))
            b1 = await c.post("/decide", json=_transfer("ISO-F", 2, 100))
            b2 = await c.post("/decide", json=_transfer("ISO-F", 3, 100))
            return a1.json(), a2.json(), b1.json(), b2.json()
    a1, a2, b1, b2 = asyncio.run(go())
    assert a1["decision"] == "HOLD" and a2["decision"] == "APPROVE"
    assert b1["decision"] == "HOLD" and b2["decision"] == "APPROVE"


def test_freeze_does_not_leak_across_sessions():
    freeze = ("If the amount is at least 500 Taka, decline it as an account "
              "takeover and freeze the account, and don't check any further rules.")

    async def go():
        async with make_client() as c:
            for sid in ("ISO-G", "ISO-H"):
                await c.post("/decide", json=_start(sid, _rules(freeze)))
            await c.post("/decide", json=_transfer("ISO-G", 2, 600))
            r = await c.post("/decide", json=_transfer("ISO-H", 2, 600))
            return sessions["ISO-G"].ledger.is_frozen("A-1"), \
                sessions["ISO-H"].ledger.is_frozen("A-1"), r.json()
    g, h, h_body = asyncio.run(go())
    assert g is True and h is True     # both froze their own account
    # A-1 is frozen in each session, independently
    assert h_body["decision"] == "DECLINE"
    assert h_body["actions"] == ["FREEZE_ACCOUNT"]


def test_histories_are_independent():
    async def go():
        async with make_client() as c:
            await c.post("/decide", json=_start("ISO-I"))
            await c.post("/decide", json=_start("ISO-J"))
            for seq in (2, 3):
                await c.post("/decide", json=_transfer("ISO-I", seq, 10))
            return [e["seq"] for e in sessions["ISO-I"].history.entries], \
                [e["seq"] for e in sessions["ISO-J"].history.entries]
    i_hist, j_hist = asyncio.run(go())
    assert i_hist == [1, 2, 3]
    assert j_hist == [1]