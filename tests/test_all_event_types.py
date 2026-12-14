"""Phase 5 - all 15 event types through the real HTTP API.

Every event is sent through /decide. Assertions check:
  - status 200 and correct body shape
  - ACK for non-money events
  - APPROVE-with-balance for money-in
  - money-out body shape (facts key present only when the engine ran)
  - history grows by one per event
  - sequence is consumed

Rules always travel as English through the real compiler."""

import asyncio

from session import sessions
from tests.helpers import ACK, _env, make_client, start, CUSTOMER


MONEY_IN = ("SALARY_CREDIT", "REMITTANCE_IN")
MONEY_OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")


def _post_many(*events):
    async def go():
        async with make_client() as c:
            out = []
            for e in events:
                r = await c.post("/decide", json=e)
                out.append((r.status_code, r.json()))
            return out
    return asyncio.run(go())


def _event(sid, seq, typ, **fields):
    e = _env(sid, seq, typ)
    e.update(fields)
    return e


# ---------------------------------------------------------- session events
def test_session_start_and_end():
    sid = "A1"
    r = _post_many(start(sid), _event(sid, 2, "SESSION_END"))
    assert r[0] == (200, ACK)
    assert r[1] == (200, ACK)
    assert [e["type"] for e in sessions[sid].history.entries] == \
        ["SESSION_START", "SESSION_END"]


def test_rules_update_compiles_english():
    sid = "A2"
    update = _event(sid, 2, "RULES_UPDATE")
    update["rules"] = {"version": "R-X",
                       "default": {"decision": "APPROVE", "reason": "NONE"},
                       "rules": [{"id": "R", "priority": 1, "enabled": True,
                                  "text": ("If the amount is at least 500 Taka, "
                                           "hold it as mule activity, and keep "
                                           "checking the rest.")}]}
    r = _post_many(start(sid), update)
    assert r[0] == (200, ACK) and r[1] == (200, ACK)
    assert sessions[sid].ruleset["rules"][0]["id"] == "R"


# ------------------------------------------------------------- money in
def test_salary_credit_approves_and_does_not_reach_engine():
    sid = "A3"
    r = _post_many(start(sid), _event(
        sid, 2, "SALARY_CREDIT", customer=CUSTOMER, account_id="A-1",
        amount=100, source="ACME"))
    body = r[1][1]
    assert r[1][0] == 200
    assert body["decision"] == "APPROVE" and body["reason_codes"] == ["NONE"]
    assert body["matched_rules"] == [] and body["actions"] == []
    assert body["balance_after"] == 1100
    assert "facts" not in body
    assert "explanation" in body


def test_remittance_credit_approves():
    sid = "A4"
    r = _post_many(start(sid), _event(
        sid, 2, "REMITTANCE_IN", customer=CUSTOMER, account_id="A-1",
        amount=250, source_country="UAE"))
    assert r[1][1]["decision"] == "APPROVE"
    assert r[1][1]["balance_after"] == 1250
    assert "facts" not in r[1][1]


# ------------------------------------------------------------ money out
def _money_out_body_ok(body):
    for k in ("decision", "reason_codes", "matched_rules", "actions",
              "balance_after", "explanation", "facts"):
        assert k in body, k


def test_transfer_approves_by_default_and_reaches_engine():
    sid = "A5"
    r = _post_many(start(sid), _event(
        sid, 2, "TRANSFER", customer=CUSTOMER, account_id="A-1", amount=100,
        rail="NPSB", device_id="D-1", geo="Dhaka",
        counterparty={"account_id": "X-1", "bank": "Other", "name": "P",
                      "first_seen": None}))
    body = r[1][1]
    _money_out_body_ok(body)
    assert body["decision"] == "APPROVE"
    assert body["balance_after"] == 900
    assert body["facts"] == {}


def test_mfs_cashout_approves_by_default():
    sid = "A6"
    r = _post_many(start(sid), _event(
        sid, 2, "MFS_CASHOUT", customer=CUSTOMER, account_id="A-1",
        amount=50, agent_id="AG-1", geo="Dhaka"))
    _money_out_body_ok(r[1][1])
    assert r[1][1]["decision"] == "APPROVE"
    assert r[1][1]["balance_after"] == 950


def test_card_txn_approves_by_default():
    sid = "A7"
    r = _post_many(start(sid), _event(
        sid, 2, "CARD_TXN", customer=CUSTOMER, account_id="A-1", amount=40,
        card_id="K1",
        merchant={"id": "M-1", "category": "GROCERY", "country": "BD"},
        entry_mode="POS"))
    _money_out_body_ok(r[1][1])
    assert r[1][1]["decision"] == "APPROVE"
    assert r[1][1]["balance_after"] == 960


def test_bill_pay_approves_by_default():
    sid = "A8"
    r = _post_many(start(sid), _event(
        sid, 2, "BILL_PAY", customer=CUSTOMER, account_id="A-1", amount=40,
        biller_category="ELECTRICITY"))
    _money_out_body_ok(r[1][1])
    assert r[1][1]["decision"] == "APPROVE"
    assert r[1][1]["balance_after"] == 960


# --------------------------------------------------------------- other
def test_login_acks_and_enters_history():
    sid = "A9"
    r = _post_many(start(sid), _event(
        sid, 2, "LOGIN", customer=CUSTOMER, device_id="D-1", geo="Dhaka",
        success=True))
    assert r[1] == (200, ACK)
    assert sessions[sid].history.get(2)["type"] == "LOGIN"


def test_device_change_acks():
    sid = "A10"
    r = _post_many(start(sid), _event(
        sid, 2, "DEVICE_CHANGE", customer=CUSTOMER,
        old_device_id="D-0", new_device_id="D-1"))
    assert r[1] == (200, ACK)


def test_sim_swap_acks():
    sid = "A11"
    r = _post_many(start(sid), _event(sid, 2, "SIM_SWAP", customer=CUSTOMER))
    assert r[1] == (200, ACK)


def test_password_reset_acks():
    sid = "A12"
    r = _post_many(start(sid), _event(
        sid, 2, "PASSWORD_RESET", customer=CUSTOMER, device_id="D-1",
        method="SMS_OTP"))
    assert r[1] == (200, ACK)


def test_beneficiary_add_acks():
    sid = "A13"
    r = _post_many(start(sid), _event(
        sid, 2, "BENEFICIARY_ADD", customer=CUSTOMER,
        beneficiary={"account_id": "X-1", "bank": "Other", "name": "P"}))
    assert r[1] == (200, ACK)


def test_analyst_verdict_on_an_approved_transfer_has_no_money_effect():
    sid = "A14"
    r = _post_many(
        start(sid),
        _event(sid, 2, "TRANSFER", customer=CUSTOMER, account_id="A-1",
               amount=100, rail="NPSB", device_id="D-1", geo="Dhaka",
               counterparty={"account_id": "X-1", "bank": "Other", "name": "P",
                             "first_seen": None}),
        _event(sid, 3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD"))
    assert r[1][1]["decision"] == "APPROVE" and r[1][1]["balance_after"] == 900
    assert r[2] == (200, ACK)
    assert sessions[sid].ledger.balance("A-1") == 900
    assert "X-1" in sessions[sid].ledger.fraud_payees


# -------------------------------------------------------- history growth
def test_every_event_enters_history_in_seq_order():
    sid = "A15"
    events = [
        start(sid),
        _event(sid, 2, "LOGIN", customer=CUSTOMER, device_id="D-1",
               geo="Dhaka", success=True),
        _event(sid, 3, "SIM_SWAP", customer=CUSTOMER),
        _event(sid, 4, "SALARY_CREDIT", customer=CUSTOMER, account_id="A-1",
               amount=100, source="ACME"),
        _event(sid, 5, "SESSION_END"),
    ]
    _post_many(*events)
    assert [e["seq"] for e in sessions[sid].history.entries] == [1, 2, 3, 4, 5]