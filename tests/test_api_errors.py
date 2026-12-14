"""Phase 5 - API contract and error behavior through the real HTTP app.

Covers Problem Statement Section 5.1, 8.4 and Rule Language Section 1.8.

Nothing here modifies any Phase 1-4 file. Every assertion is against the
HTTP status and JSON body that the live app returns."""

import asyncio
import json

from session import sessions
from tests.helpers import ACK, CUSTOMER, _env, call_seq, make_client, login, start, salary


# -------------------------------------------------------------- /health
def test_health_endpoint():
    async def go():
        async with make_client() as c:
            r = await c.get("/health")
            return r.status_code, r.json()
    status, body = asyncio.run(go())
    assert (status, body) == (200, {"status": "ok"})


# ------------------------------------------------------- shape and errors
def test_malformed_json_is_400():
    results = call_seq(b"{not json", b"", b"null", b"[1,2,3]")
    for s, b in results:
        assert (s, b) == (400, {"error": "MALFORMED_JSON"})


def test_unknown_event_type_is_400():
    bad = login("E1", 2)
    bad["type"] = "TELEPORT"
    r = call_seq(start("E1"), bad)
    assert r[1] == (400, {"error": "UNKNOWN_TYPE"})


def test_missing_and_invalid_fields():
    absent = login("E2", 2)
    del absent["success"]
    null = login("E2", 2)
    null["geo"] = None
    wrong_type = login("E2", 2)
    wrong_type["success"] = "yes"
    bad_ts = login("E2", 2)
    bad_ts["ts"] = "2026-12-10 23:00:00"
    r = call_seq(start("E2"), absent, null, wrong_type, bad_ts)
    assert r[1] == r[2] == (400, {"error": "MISSING_FIELD"})
    assert r[3] == r[4] == (400, {"error": "INVALID_FIELD"})


def test_unknown_session_is_400():
    r = call_seq(login("NO-SUCH-NIGHT", 2))
    assert r[0] == (400, {"error": "UNKNOWN_SESSION"})


def test_unknown_account_and_internal_counterparty():
    r = call_seq(start("E3"),
                 salary("E3", 2, account_id="A-999"),
                 {"session_id": "E3", "seq": 3, "type": "TRANSFER",
                  "ts": "2026-12-10T23:03:00+06:00",
                  "received_at": "2026-12-10T23:03:00+06:00",
                  "customer": {"id": "C-1", "segment": "SALARIED",
                               "age_band": "26-35", "account_age_days": 100,
                               "last_active_days": 1, "avg_monthly_out": 30000,
                               "home_geo": "Rajshahi"},
                  "account_id": "A-1", "amount": 10, "rail": "INTERNAL",
                  "device_id": "D-1", "geo": "Dhaka",
                  "counterparty": {"account_id": "A-999", "bank": "x",
                                   "name": "y", "first_seen": None}})
    assert r[1] == (400, {"error": "UNKNOWN_ACCOUNT"})
    assert r[2] == (400, {"error": "UNKNOWN_ACCOUNT"})


def test_first_seen_key_required_but_null_allowed():
    sid = "E4"
    first = _env(sid, 2, "TRANSFER")
    first.update(customer=CUSTOMER, account_id="A-1", amount=10, rail="NPSB",
                 device_id="D-1", geo="Dhaka",
                 counterparty={"account_id": "X-1", "bank": "b", "name": "n",
                               "first_seen": None})
    bad = _env(sid, 3, "TRANSFER")
    bad.update(customer=CUSTOMER, account_id="A-1", amount=10, rail="NPSB",
               device_id="D-1", geo="Dhaka",
               counterparty={"account_id": "X-1", "bank": "b", "name": "n"})
    r = call_seq(start(sid), first, bad)
    assert r[1][0] == 200
    assert r[2] == (400, {"error": "MISSING_FIELD"})


def test_payload_mismatch_is_409_and_duplicate_is_identical():
    sid = "E5"
    first = login(sid, 2)
    changed = dict(first, geo="Khulna")
    r = call_seq(start(sid), first, first, changed)
    assert r[1] == r[2] == (200, ACK)
    assert r[3] == (409, {"error": "PAYLOAD_MISMATCH"})


def test_stale_seq_after_gap_given_up():
    sid = "E6"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start(sid, gap_ms=200))
            await c.post("/decide", json=login(sid, 3))
            late = await c.post("/decide", json=login(sid, 2))
            return late
    late = asyncio.run(go())
    assert (late.status_code, late.json()) == (409, {"error": "STALE_SEQ"})


def test_invalid_event_does_not_consume_its_sequence():
    sid = "E7"
    bad = login(sid, 2)
    del bad["success"]
    r = call_seq(start(sid), bad, login(sid, 2))
    assert r[1] == (400, {"error": "MISSING_FIELD"})
    assert r[2] == (200, ACK)
    assert sessions[sid].processing_log == [1, 2]


def test_compilation_failure_consumes_sequence():
    sid = "E8"
    start_ev = start(sid)
    start_ev["config"]["rules"] = {"version": "R-BAD",
                                    "default": {"decision": "APPROVE",
                                                "reason": "NONE"},
                                    "rules": [{"id": "X", "priority": 1,
                                               "enabled": True,
                                               "text": "complete nonsense"}]}
    r = call_seq(start_ev, login(sid, 2))
    assert r[0] == (422, {"error": "COMPILATION_FAILED"})
    assert r[1] == (200, ACK)
    assert sessions[sid].processing_log == [1, 2]
    assert sessions[sid].given_up == set()