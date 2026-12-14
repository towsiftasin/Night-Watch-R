"""Phase 5 - performance and stability.

Covers Problem Statement Section 6.2 (8 s per request) and Section 11
(rush hour up to ~30). Timing thresholds are deliberately generous to avoid
flaky failures on slow CI machines; the *hard* limit is the 8 s per request."""

import asyncio
import time

import pytest

from session import sessions
from tests.helpers import _env, make_client, start, CUSTOMER


HOLD_100 = ("If the amount is at least 100 Taka, hold it as mule activity, "
            "and keep checking the rest.")


def _rules(*texts):
    return {"version": "R-X",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": f"R-{i}", "priority": i, "enabled": True,
                       "text": t} for i, t in enumerate(texts)]}


def _start(sid, texts, capacity=1000):
    ev = start(sid)
    ev["config"]["rules"] = _rules(*texts)
    ev["config"]["hold_capacity_per_hour"] = capacity
    return ev


def _transfer(sid, seq, amount, to="X-1"):
    e = _env(sid, seq, "TRANSFER")
    e.update(customer=CUSTOMER, account_id="A-1", amount=amount, rail="NPSB",
             device_id="D-1", geo="Dhaka",
             counterparty={"account_id": to, "bank": "Other", "name": "P",
                           "first_seen": None})
    return e


def test_thirty_request_burst_completes_within_8_seconds_each():
    """Rush hour is ~30 requests. Each must answer inside the HTTP limit."""
    sid = "P1"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=_start(sid, [HOLD_100]))
            starts = [time.monotonic() for _ in range(30)]
            tasks = [c.post("/decide", json=_transfer(sid, seq, 10))
                     for seq in range(2, 32)]
            rs = await asyncio.gather(*tasks)
            ends = [time.monotonic() for _ in range(30)]
            return rs, [e - s for s, e in zip(starts, ends)]
    rs, deltas = asyncio.run(go())
    assert all(r.status_code == 200 for r in rs)
    assert max(deltas) < 8.0       # per-request limit from the Problem Statement
    assert sessions[sid].processing_log == list(range(1, 32))


def test_hundred_events_do_not_slow_features():
    """Feature computation is history-based; 100 events must stay fast."""
    sid = "P2"

    def _minute_ts(i):
        hh = 23 + (i // 60)
        mm = i % 60
        day = 11 if hh >= 24 else 10
        return f"2026-12-{day:02d}T{hh % 24:02d}:{mm:02d}:00+06:00"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=_start(sid, []))
            t0 = time.monotonic()
            for i, seq in enumerate(range(2, 102), start=2):
                e = _env(sid, seq, "TRANSFER")
                e["ts"] = e["received_at"] = _minute_ts(i)
                e.update(customer=CUSTOMER, account_id="A-1", amount=1,
                         rail="NPSB", device_id="D-1", geo="Dhaka",
                         counterparty={"account_id": "X-1", "bank": "Other",
                                       "name": "P", "first_seen": None})
                r = await c.post("/decide", json=e)
                assert r.status_code == 200, (seq, r.status_code, r.json())
            return time.monotonic() - t0
    elapsed = asyncio.run(go())
    assert elapsed < 10.0           # generous; 100 events at <100ms each

def test_repeated_rules_update_does_not_degrade():
    """Many RULES_UPDATEs in one night must not slow later events."""
    sid = "P3"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=_start(sid, [HOLD_100]))
            for seq in range(2, 12):        # 10 updates
                upd = _env(sid, seq, "RULES_UPDATE")
                upd["rules"] = _rules(HOLD_100)
                r = await c.post("/decide", json=upd)
                assert r.status_code == 200
            t0 = time.monotonic()
            r = await c.post("/decide", json=_transfer(sid, 12, 100))
            return time.monotonic() - t0, r
    elapsed, r = asyncio.run(go())
    assert r.status_code == 200 and elapsed < 1.0
    assert r.json()["decision"] == "HOLD"


def test_long_history_feature_computation_is_consistent():
    """A feature computed over a long history must remain correct."""
    sid = "P4"

    async def go():
        async with make_client() as c:
            rule = ("If the number of outgoing payments (transfers, MFS "
                    "cash-outs, card payments or bill payments) from the same "
                    "account in the 10 minutes before this one is 5 or more, "
                    "hold it as mule activity, and keep checking the rest.")
            await c.post("/decide", json=_start(sid, [rule]))
            ts = "2026-12-10T23:00:00+06:00"
            for seq in range(2, 5):
                await c.post("/decide", json=_transfer(sid, seq, 1))
            body = (await c.post("/decide", json=_transfer(sid, 5, 1))).json()
            return body
    body = asyncio.run(go())
    # 3 prior transfers in the 10-minute window: below threshold
    assert body["decision"] == "APPROVE"
    assert body["facts"]["f.out_count_10m"] == 3