"""Builders for the Phase 3 tests. They call process_event() directly (no HTTP)."""

from processor import process_event
from session import create_session

CUSTOMER = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35",
            "account_age_days": 100, "last_active_days": 1,
            "avg_monthly_out": 30000, "home_geo": "Rajshahi"}
OTHER_CUSTOMER = dict(CUSTOMER, id="C-2")
ACCOUNTS = [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
            {"account_id": "A-2", "customer_id": "C-2", "balance": 100000}]
DEFAULT = {"decision": "APPROVE", "reason": "NONE"}


def T(hms, day="2026-12-10"):
    return f"{day}T{hms}+06:00"


def ev(sid, seq, typ, hms, **fields):
    e = {"session_id": sid, "seq": seq, "type": typ, "ts": T(hms),
         "received_at": T(hms)}
    e.update(fields)
    return e


def new_session(sid="R1"):
    first = ev(sid, 1, "SESSION_START", "22:30:00", config={
        "night_start": T("22:30:00"), "night_end": T("04:00:00", "2026-12-11"),
        "hold_capacity_per_hour": 50, "gap_timeout_ms": 1500,
        "accounts": ACCOUNTS,
        "rules": {"version": "R-1", "default": DEFAULT, "rules": []}})
    s = create_session(first)
    process_event(s, first)
    return s


def login(sid, seq, hms, success=False, customer=CUSTOMER, device="D-1"):
    return ev(sid, seq, "LOGIN", hms, customer=customer, device_id=device,
              geo="Dhaka", success=success)


def sim_swap(sid, seq, hms, customer=CUSTOMER):
    return ev(sid, seq, "SIM_SWAP", hms, customer=customer)


def cashout(sid, seq, hms, acct="A-1", amount=10, agent="AG-1",
            customer=CUSTOMER, memo=None):
    e = ev(sid, seq, "MFS_CASHOUT", hms, customer=customer, account_id=acct,
           amount=amount, agent_id=agent, geo="Dhaka")
    if memo is not None:
        e["memo"] = memo
    return e


def transfer(sid, seq, hms, amount=100, acct="A-1", first_seen=None,
             to="X-1", memo=None, device="D-1", customer=CUSTOMER, geo="Dhaka"):
    e = ev(sid, seq, "TRANSFER", hms, customer=customer, account_id=acct,
           amount=amount, rail="NPSB", device_id=device, geo=geo,
           counterparty={"account_id": to, "bank": "Other", "name": "P",
                         "first_seen": first_seen})
    if memo is not None:
        e["memo"] = memo
    return e


def card(sid, seq, hms, card_id="K1", amount=50, acct="A-1"):
    return ev(sid, seq, "CARD_TXN", hms, customer=CUSTOMER, account_id=acct,
              amount=amount, card_id=card_id,
              merchant={"id": "M-1", "category": "GROCERY", "country": "BD"},
              entry_mode="POS")


def bill(sid, seq, hms, amount=40, acct="A-1"):
    return ev(sid, seq, "BILL_PAY", hms, customer=CUSTOMER, account_id=acct,
              amount=amount, biller_category="ELECTRICITY")


def device_change(sid, seq, hms, new="D-9", old="D-0"):
    return ev(sid, seq, "DEVICE_CHANGE", hms, customer=CUSTOMER,
              old_device_id=old, new_device_id=new)


def reset(sid, seq, hms, method="SMS_OTP"):
    return ev(sid, seq, "PASSWORD_RESET", hms, customer=CUSTOMER,
              device_id="D-1", method=method)


def beneficiary_add(sid, seq, hms, payee="X-1", customer=CUSTOMER):
    return ev(sid, seq, "BENEFICIARY_ADD", hms, customer=customer,
              beneficiary={"account_id": payee, "bank": "Other", "name": "P"})


def play(s, *events):
    for e in events:
        status, _ = process_event(s, e)
        assert status == 200


def rule(rid, priority, when, decision="HOLD", reason="R", freeze=False,
         stop=False, enabled=True):
    return {"id": rid, "priority": priority, "enabled": enabled, "stop": stop,
            "when": when,
            "then": {"decision": decision, "reason": reason, "freeze": freeze}}


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def ruleset(*rules):
    return {"version": "R-X", "default": DEFAULT, "rules": list(rules)}