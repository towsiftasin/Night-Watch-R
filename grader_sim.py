"""Phase 7 - grader simulation against the live deployed URL.

Run:  python grader_sim.py
Exit code 0 on success, 1 on failure."""
import asyncio
import sys
import time
import httpx

BASE = "https://night-watch-r.onrender.com"
ACK = {"decision": "ACK", "reason_codes": ["NONE"],
       "matched_rules": [], "actions": []}
DEFAULT = {"decision": "APPROVE", "reason": "NONE"}
CUST = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35",
        "account_age_days": 100, "last_active_days": 1,
        "avg_monthly_out": 30000, "home_geo": "Rajshahi"}
ACC = [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000},
       {"account_id": "A-2", "customer_id": "C-2", "balance": 500}]


def env(sid, seq, typ, ts=None):
    ts = ts or f"2026-12-10T23:{seq:02d}:00+06:00"
    return {"session_id": sid, "seq": seq, "type": typ,
            "ts": ts, "received_at": ts}


def start(sid, rules=None, gap=1500):
    e = env(sid, 1, "SESSION_START")
    e["config"] = {
        "night_start": "2026-12-10T22:30:00+06:00",
        "night_end": "2026-12-11T04:00:00+06:00",
        "hold_capacity_per_hour": 5,
        "gap_timeout_ms": gap,
        "accounts": ACC,
        "rules": rules or {"version": "R-1", "default": DEFAULT, "rules": []},
    }
    return e


def money(sid, seq, typ, amount, **extra):
    e = env(sid, seq, typ)
    e.update(customer=CUST, account_id="A-1", amount=amount)
    e.update(extra)
    return e


def ruleset(*texts):
    return {"version": "R-X", "default": DEFAULT,
            "rules": [{"id": f"R-{i}", "priority": i, "enabled": True, "text": t}
                      for i, t in enumerate(texts)]}


results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  {detail}" if not ok else ""))


async def main():
    async with httpx.AsyncClient(base_url=BASE, timeout=30.0) as c:
        print("Warming /health...")
        r = await c.get("/health")
        assert r.status_code == 200, "service not reachable"
        print(f"/health -> {r.json()}\n")

        # 1. Multi-session isolation
        print("== multi-session ==")
        for i in range(10):
            await c.post("/decide", json=start(f"GS-{i}"))
        for i in range(10):
            e = money(f"GS-{i}", 2, "SALARY_CREDIT", 100 * (i + 1), source="ACME")
            await c.post("/decide", json=e)
        for i in range(10):
            e = money(f"GS-{i}", 3, "TRANSFER", 10)
            e.update(rail="NPSB", device_id="D-1", geo="Dhaka",
                     counterparty={"account_id": "X-1", "bank": "b",
                                   "name": "n", "first_seen": None})
            r = await c.post("/decide", json=e)
            expected = 1000 + 100 * (i + 1) - 10
            check(f"session GS-{i} balance",
                  r.json()["balance_after"] == expected,
                  f"got {r.json()['balance_after']}, expected {expected}")

        # 2. Out-of-order wave
        print("\n== out-of-order ==")
        sid = "GS-OOO"
        await c.post("/decide", json=start(sid))
        e2 = env(sid, 2, "LOGIN", ts="2026-12-10T23:02:00+06:00")
        e2.update(customer=CUST, device_id="D-1", geo="Dhaka", success=True)
        await c.post("/decide", json=e2)
        e4 = env(sid, 4, "LOGIN", ts="2026-12-10T23:04:00+06:00")
        e4.update(customer=CUST, device_id="D-1", geo="Dhaka", success=True)
        t4 = asyncio.create_task(c.post("/decide", json=e4))
        await asyncio.sleep(0.1)
        e3 = env(sid, 3, "LOGIN", ts="2026-12-10T23:03:00+06:00")
        e3.update(customer=CUST, device_id="D-1", geo="Dhaka", success=True)
        await c.post("/decide", json=e3)
        r4 = await t4
        check("out-of-order seq 4", r4.status_code == 200 and r4.json() == ACK)

        # 3. Duplicates
        print("\n== duplicates ==")
        sid = "GS-DUP"
        await c.post("/decide", json=start(sid))
        e = env(sid, 2, "LOGIN")
        e.update(customer=CUST, device_id="D-1", geo="Dhaka", success=True)
        r1 = await c.post("/decide", json=e)
        r2 = await c.post("/decide", json=e)
        check("duplicate identical", r1.json() == r2.json() == ACK)
        changed = dict(e, geo="Khulna")
        r3 = await c.post("/decide", json=changed)
        check("duplicate different payload", r3.status_code == 409 and
              r3.json() == {"error": "PAYLOAD_MISMATCH"})

        # 4. Gap timeout
        print("\n== gap timeout ==")
        sid = "GS-GAP"
        await c.post("/decide", json=start(sid, gap=300))
        t0 = time.monotonic()
        e = env(sid, 3, "LOGIN")
        e.update(customer=CUST, device_id="D-1", geo="Dhaka", success=True)
        r = await c.post("/decide", json=e)
        elapsed = time.monotonic() - t0
        check("gap timeout fires", r.status_code == 200 and 0.2 <= elapsed < 5.0,
              f"elapsed={elapsed:.2f}s")
        e2 = env(sid, 2, "LOGIN")
        e2.update(customer=CUST, device_id="D-1", geo="Dhaka", success=True)
        late = await c.post("/decide", json=e2)
        check("stale seq after gap", late.status_code == 409 and
              late.json() == {"error": "STALE_SEQ"})

        # 5. Invalid events
        print("\n== invalid events ==")
        r = await c.post("/decide", content=b"{not json")
        check("malformed JSON", r.status_code == 400 and
              r.json() == {"error": "MALFORMED_JSON"})
        r = await c.post("/decide", json={"bad": "json"})
        check("missing fields", r.status_code == 400 and
              r.json().get("error") in ("MISSING_FIELD", "MALFORMED_JSON"))

        # 6. Compilation failure
        print("\n== compilation failure ==")
        sid = "GS-CF"
        bad = start(sid, rules=ruleset("complete nonsense here"))
        r = await c.post("/decide", json=bad)
        check("SESSION_START 422", r.status_code == 422 and
              r.json() == {"error": "COMPILATION_FAILED"})

        # 7. Rules update + verdicts
        print("\n== rules update and verdicts ==")
        sid = "GS-HOLD"
        hold = ("If the amount is at least 100 Taka, hold it as mule activity, "
                "and keep checking the rest.")
        await c.post("/decide", json=start(sid, rules=ruleset(hold)))
        e = money(sid, 2, "TRANSFER", 300)
        e.update(rail="NPSB", device_id="D-1", geo="Dhaka",
                 counterparty={"account_id": "X-1", "bank": "b", "name": "n",
                               "first_seen": None})
        r = await c.post("/decide", json=e)
        check("HOLD applied", r.json()["decision"] == "HOLD" and
              r.json()["balance_after"] == 700)
        v = env(sid, 3, "ANALYST_VERDICT")
        v.update(ref_seq=2, verdict="FRAUD")
        r = await c.post("/decide", json=v)
        check("FRAUD verdict ACK", r.json() == ACK)
        e2 = money(sid, 4, "TRANSFER", 50)
        e2.update(rail="NPSB", device_id="D-1", geo="Dhaka",
                  counterparty={"account_id": "X-2", "bank": "b", "name": "n",
                                "first_seen": None})
        r = await c.post("/decide", json=e2)
        check("FRAUD released balance", r.json()["balance_after"] == 950)

        # 8. Frozen + insufficient funds
        print("\n== frozen and insufficient ==")
        sid = "GS-FR"
        freeze = ("If the amount is at least 500 Taka, decline it as an account "
                  "takeover and freeze the account, and don't check any further rules.")
        await c.post("/decide", json=start(sid, rules=ruleset(freeze)))
        e = money(sid, 2, "TRANSFER", 600)
        e.update(rail="NPSB", device_id="D-1", geo="Dhaka",
                 counterparty={"account_id": "X-1", "bank": "b", "name": "n",
                               "first_seen": None})
        r = await c.post("/decide", json=e)
        check("DECLINE with freeze", r.json()["actions"] == ["FREEZE_ACCOUNT"])
        e2 = money(sid, 3, "TRANSFER", 10)
        e2.update(rail="NPSB", device_id="D-1", geo="Dhaka",
                  counterparty={"account_id": "X-1", "bank": "b", "name": "n",
                                "first_seen": None})
        r = await c.post("/decide", json=e2)
        check("frozen account declined", r.json()["reason_codes"] == ["ACCOUNT_FROZEN"])

        # 9. Internal transfer + LEGIT
        print("\n== internal transfer ==")
        sid = "GS-INT"
        await c.post("/decide", json=start(sid, rules=ruleset(hold)))
        e = money(sid, 2, "TRANSFER", 100)
        e.update(rail="INTERNAL", device_id="D-1", geo="Dhaka",
                 counterparty={"account_id": "A-2", "bank": "Byte City Bank",
                               "name": "n", "first_seen": None})
        r = await c.post("/decide", json=e)
        check("internal HOLD", r.json()["decision"] == "HOLD")
        v = env(sid, 3, "ANALYST_VERDICT")
        v.update(ref_seq=2, verdict="LEGIT")
        await c.post("/decide", json=v)
        e2 = money(sid, 4, "TRANSFER", 50, account_id="A-2")
        e2.update(rail="NPSB", device_id="D-1", geo="Dhaka",
                  counterparty={"account_id": "X-1", "bank": "b", "name": "n",
                                "first_seen": None})
        r = await c.post("/decide", json=e2)
        check("internal LEGIT credited receiver",
              r.json()["balance_after"] == 550)

        # 10. Burst of 30 (large gap so no gap timeouts on Render latency)
        print("\n== 30-request burst ==")
        sid = "GS-BURST"
        await c.post("/decide", json=start(sid, gap=5000, rules=ruleset(hold)))
        t0 = time.monotonic()
        tasks = []
        for seq in range(2, 32):
            e = money(sid, seq, "TRANSFER", 1)
            e.update(rail="NPSB", device_id="D-1", geo="Dhaka",
                     counterparty={"account_id": "X-1", "bank": "b", "name": "n",
                                   "first_seen": None})
            tasks.append(c.post("/decide", json=e))
        rs = await asyncio.gather(*tasks)
        elapsed = time.monotonic() - t0
        check("burst all 200", all(r.status_code == 200 for r in rs),
              f"elapsed={elapsed:.2f}s")

    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{'=' * 60}\n{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:", ", ".join(failed))
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    asyncio.run(main())
