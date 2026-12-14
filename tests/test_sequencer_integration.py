"""Phase 5 - delivery reliability through HTTP.

Covers Problem Statement Section 6, 7.2, and assumptions A1 and A9."""

import asyncio
import time

from session import sessions
from tests.helpers import ACK, call_seq, make_client, login, start


def test_out_of_order_arrival_processes_in_seq_order():
    sid = "S1"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start(sid))
            t4 = asyncio.create_task(c.post("/decide", json=login(sid, 4)))
            t3 = asyncio.create_task(c.post("/decide", json=login(sid, 3)))
            await asyncio.sleep(0.05)
            await c.post("/decide", json=login(sid, 2))
            return await t3, await t4
    r3, r4 = asyncio.run(go())
    assert r3.status_code == r4.status_code == 200
    assert sessions[sid].processing_log == [1, 2, 3, 4]


def test_duplicate_after_gap_given_up_is_stale():
    sid = "S2"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start(sid, gap_ms=200))
            await c.post("/decide", json=login(sid, 3))
            late = await c.post("/decide", json=login(sid, 2))
            dup = await c.post("/decide", json=login(sid, 3))
            return late, dup
    late, dup = asyncio.run(go())
    assert late.status_code == 409 and late.json() == {"error": "STALE_SEQ"}
    assert dup.status_code == 200 and dup.json() == ACK


def test_received_at_earlier_than_ts_rejected():
    sid = "S3"
    bad = login(sid, 2)
    bad["received_at"] = "2026-12-10T23:01:59+06:00"
    r = call_seq(start(sid), bad, login(sid, 2))
    assert r[1] == (400, {"error": "INVALID_FIELD"})
    assert r[2] == (200, ACK)


def test_ts_must_strictly_increase_in_seq_order():
    sid = "S4"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start(sid))
            t3 = asyncio.create_task(c.post("/decide", json=login(sid, 3)))
            await asyncio.sleep(0.05)
            bad2 = login(sid, 2)
            bad2["ts"] = "2026-12-10T23:04:00+06:00"
            bad2["received_at"] = bad2["ts"]
            r_bad = await c.post("/decide", json=bad2)
            assert (r_bad.status_code, r_bad.json()) == \
                (400, {"error": "INVALID_FIELD"})
            r2 = await c.post("/decide", json=login(sid, 2))
            r3 = await t3
            return r2, r3
    r2, r3 = asyncio.run(go())
    assert (r2.status_code, r3.status_code) == (200, 200)
    assert sessions[sid].processing_log == [1, 2, 3]


def test_gap_timeout_under_official_default_1500ms():
    sid = "S5"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start(sid))   # helpers.start uses 1500
            t0 = time.monotonic()
            r = await c.post("/decide", json=login(sid, 3))
            return time.monotonic() - t0, r
    elapsed, r = asyncio.run(go())
    assert r.status_code == 200
    assert 1.3 <= elapsed < 3.0
    assert sessions[sid].processing_log == [1, 3]
    assert sessions[sid].given_up == {2}


def test_two_sessions_do_not_block_each_other():
    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start("SA", gap_ms=600))
            await c.post("/decide", json=start("SB"))
            blocked = asyncio.create_task(c.post("/decide", json=login("SA", 3)))
            await asyncio.sleep(0.05)
            for seq in (2, 3, 4):
                r = await c.post("/decide", json=login("SB", seq))
                assert r.status_code == 200
            assert not blocked.done()
            assert (await blocked).status_code == 200
    asyncio.run(go())


def test_concurrent_duplicates_processed_once():
    sid = "S6"

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start(sid))
            rs = await asyncio.gather(*[c.post("/decide", json=login(sid, 2))
                                        for _ in range(5)])
            return rs
    rs = asyncio.run(go())
    assert all((r.status_code, r.json()) == (200, ACK) for r in rs)
    assert sessions[sid].processing_log == [1, 2]