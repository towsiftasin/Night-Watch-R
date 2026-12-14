"""Night Watch — interactive demo client.

Sends real HTTP requests to the live deployed API and prints each
decision with colour-coded output. Every decision you see comes from the
service; nothing is simulated.

Usage (from the repository root, with .venv active):
    python demo/demo_client.py            # interactive menu (default)
    python demo/demo_client.py fraud      # account-takeover scenario
    python demo/demo_client.py night0     # official Night 0 replay
    python demo/demo_client.py verify     # connectivity & contract check
"""
from __future__ import annotations
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE = "https://night-watch-r.onrender.com"
ROOT = Path(__file__).resolve().parent.parent
NIGHT0 = ROOT / "tests" / "data" / "Night_Watch_Night_0.json"

# --------------------------------------------------------------- colours
class C:
    RESET = "\033[0m"; BOLD = "\033[1m"; DIM = "\033[2m"
    RED = "\033[91m"; GREEN = "\033[92m"; YELLOW = "\033[93m"
    BLUE = "\033[94m"; MAGENTA = "\033[95m"; CYAN = "\033[96m"

DECISION_COLOUR = {"APPROVE": C.GREEN, "ACK": C.CYAN,
                   "HOLD": C.YELLOW, "DECLINE": C.RED}

def hr(ch="─", n=72): return ch * n

def banner(title, subtitle=""):
    print(f"\n{C.BOLD}{hr('═')}{C.RESET}")
    print(f"{C.BOLD}  {title}{C.RESET}")
    if subtitle: print(f"{C.DIM}  {subtitle}{C.RESET}")
    print(f"{C.BOLD}{hr('═')}{C.RESET}\n")

def section(title):
    print(f"\n{C.BOLD}{C.BLUE}▶ {title}{C.RESET}")
    print(f"{C.DIM}{hr()}{C.RESET}")

def show_event(event):
    extras = []
    for k in ("amount", "account_id", "rail", "verdict", "ref_seq"):
        if k in event: extras.append(f"{k}={event[k]}")
    if isinstance(event.get("counterparty"), dict):
        extras.append(f"payee={event['counterparty'].get('account_id','?')}")
    extra = "  " + " ".join(extras) if extras else ""
    print(f"{C.DIM}→ POST /decide  {C.RESET}"
          f"{C.BOLD}seq {event['seq']}{C.RESET}  {event['type']}  "
          f"at {event['ts'][11:19]}{C.DIM}{extra}{C.RESET}")

def show_response(status, body):
    colour = DECISION_COLOUR.get(body.get("decision", ""), C.RESET)
    print(f"{C.DIM}← {status}{C.RESET}  "
          f"{colour}{C.BOLD}{body.get('decision','?')}{C.RESET}"
          + (f"  ({', '.join(body.get('reason_codes', []))})"
             if body.get("reason_codes") else ""))
    if body.get("matched_rules"):
        print(f"   {C.MAGENTA}matched:{C.RESET} {', '.join(body['matched_rules'])}")
    if body.get("actions"):
        print(f"   {C.MAGENTA}actions:{C.RESET} {', '.join(body['actions'])}")
    if body.get("balance_after") is not None:
        print(f"   {C.MAGENTA}balance:{C.RESET} {C.BOLD}{body['balance_after']}{C.RESET} Taka")
    if body.get("facts"):
        print(f"   {C.MAGENTA}facts:{C.RESET} "
              + ", ".join(f"{k}={json.dumps(v)}" for k, v in body["facts"].items()))
    if "error" in body:
        print(f"   {C.RED}error:{C.RESET} {body['error']}")
    print()

# ------------------------------------------------------------- builders
CUSTOMER = {"id": "C-901", "segment": "SALARIED", "age_band": "26-35",
            "account_age_days": 720, "last_active_days": 1,
            "avg_monthly_out": 40000, "home_geo": "Dhaka"}

def env(sid, seq, typ, ts):
    return {"session_id": sid, "seq": seq, "type": typ, "ts": ts,
            "received_at": ts}

# ---------------------------------------------------------- scenario A
FRAUD_RULE_TEXT = (
    "If the customer has failed to log in 2 or more times in the 45 minutes "
    "before this event, and their SIM was swapped 60 minutes ago or less, "
    "hold it for the analysts as an account takeover, and keep checking the rest."
)

def fraud_scenario_events():
    sid = f"DEMO-{int(time.time()) % 100000}"
    start = env(sid, 1, "SESSION_START", "2026-12-10T22:30:00+06:00")
    start["config"] = {
        "night_start": "2026-12-10T22:30:00+06:00",
        "night_end":   "2026-12-11T04:00:00+06:00",
        "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
        "accounts": [{"account_id": "A-901", "customer_id": "C-901", "balance": 50000}],
        "rules": {"version": "DEMO-1",
                  "default": {"decision": "APPROVE", "reason": "NONE"},
                  "rules": [{"id": "DEMO-ATO", "priority": 10, "enabled": True,
                             "text": FRAUD_RULE_TEXT}]},
    }
    lo = env(sid, 2, "LOGIN", "2026-12-10T22:35:00+06:00")
    lo.update(customer=CUSTOMER, device_id="D-901", geo="Dhaka", success=True)
    f1 = env(sid, 3, "LOGIN", "2026-12-10T22:58:00+06:00")
    f1.update(customer=CUSTOMER, device_id="D-901", geo="Dhaka", success=False)
    f2 = env(sid, 4, "LOGIN", "2026-12-10T22:59:00+06:00")
    f2.update(customer=CUSTOMER, device_id="D-901", geo="Dhaka", success=False)
    sim = env(sid, 5, "SIM_SWAP", "2026-12-10T23:00:00+06:00"); sim["customer"] = CUSTOMER
    tr = env(sid, 6, "TRANSFER", "2026-12-10T23:05:00+06:00")
    tr.update(customer=CUSTOMER, account_id="A-901", amount=15000, rail="NPSB",
              device_id="D-901", geo="Dhaka",
              counterparty={"account_id": "X-999", "bank": "Eastern Bank",
                            "name": "Rakib Traders", "first_seen": None})
    v = env(sid, 7, "ANALYST_VERDICT", "2026-12-10T23:10:00+06:00")
    v.update(ref_seq=6, verdict="FRAUD")
    probe = env(sid, 8, "SALARY_CREDIT", "2026-12-10T23:15:00+06:00")
    probe.update(customer=CUSTOMER, account_id="A-901", amount=1, source="probe")
    return sid, [
        ("Session opens — a new banking night begins", start),
        ("Customer logs in normally", lo),
        ("Attacker fails login #1", f1),
        ("Attacker fails login #2", f2),
        ("SIM card is swapped — classic account-takeover step", sim),
        ("Attacker tries to send 15,000 Taka to a brand-new payee", tr),
        ("Analyst reviews the transaction and rules it FRAUD", v),
        ("1-Taka probe credit — balance is whole again", probe),
    ]

# ---------------------------------------------------------- scenario B
def night0_events():
    night = json.loads(NIGHT0.read_text(encoding="utf-8"))
    prefix = f"N0-{int(time.time()) % 100000}"
    out = []
    for d in night["deliveries"]:
        ev = dict(d["event"])
        ev["session_id"] = f"{prefix}-{ev['session_id']}"
        out.append((f"Night 0 · seq {ev['seq']} · {ev['type']}",
                    ev, d.get("body")))
    return out

# ------------------------------------------------------------- runners
async def _post(client, event):
    r = await client.post("/decide", json=event)
    return r.status_code, r.json()

async def run_fraud():
    banner("Scenario A — Account-Takeover Attack",
           "Real HTTP calls against the deployed service")
    print(f"{C.DIM}Rule: failed logins ≥ 2 in 45 min AND SIM swapped ≤ 60 min ago → HOLD (account takeover){C.RESET}")
    sid, events = fraud_scenario_events()
    last_balance = None
    async with httpx.AsyncClient(base_url=BASE, timeout=30.0) as c:
        await c.get("/health")
        for title, event in events:
            section(title); show_event(event)
            status, body = await _post(c, event); show_response(status, body)
            if "balance_after" in body: last_balance = body["balance_after"]
    print(f"{C.BOLD}── Outcome ──{C.RESET}")
    print(f"  Hold raised on 15,000 Taka, analyst ruled FRAUD, amount released.")
    print(f"  Final balance after probe credit: {C.BOLD}{last_balance}{C.RESET} Taka")

async def run_night0():
    banner("Scenario B — Official Night 0 Replay",
           "Every event of the official practice night, sent to the deployed service")
    if not NIGHT0.exists():
        print(f"{C.RED}Missing: {NIGHT0}{C.RESET}"); return
    passed = failed = 0; failed_seqs = []
    async with httpx.AsyncClient(base_url=BASE, timeout=30.0) as c:
        await c.get("/health")
        for title, event, expected in night0_events():
            section(title); show_event(event)
            status, body = await _post(c, event); show_response(status, body)
            if expected is not None:
                same = json.dumps(body, sort_keys=True) == json.dumps(expected, sort_keys=True)
                if same: passed += 1; print(f"   {C.GREEN}✓ matches official expected body{C.RESET}")
                else:    failed += 1; failed_seqs.append(event["seq"])
                print()
    print(f"\n{C.BOLD}Night 0 replay: {passed}/{passed+failed} matched{C.RESET}")
    if failed: print(f"{C.RED}Failed seqs: {failed_seqs}{C.RESET}")

async def run_verify():
    banner("Connectivity & Contract Check")
    async with httpx.AsyncClient(base_url=BASE, timeout=30.0) as c:
        section("GET /health")
        r = await c.get("/health")
        print(f"  {C.DIM}← {r.status_code}{C.RESET}  {r.json()}\n")
        section("Valid SESSION_START")
        ev = env("VERIFY-1", 1, "SESSION_START", "2026-12-10T22:30:00+06:00")
        ev["config"] = {"night_start": "2026-12-10T22:30:00+06:00",
                        "night_end": "2026-12-11T04:00:00+06:00",
                        "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
                        "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 1000}],
                        "rules": {"version": "R-1",
                                  "default": {"decision": "APPROVE", "reason": "NONE"},
                                  "rules": []}}
        show_event(ev); status, body = await _post(c, ev); show_response(status, body)
        section("Malformed JSON must be rejected")
        r = await c.post("/decide", content=b'{"broken":')
        print(f"  {C.DIM}← {r.status_code}{C.RESET}  {r.json()}\n")

def menu():
    while True:
        banner("Night Watch — Demo Menu", "Backend: " + BASE)
        print("  1)  Scenario A — account-takeover attack + FRAUD verdict")
        print("  2)  Scenario B — official Night 0 replay")
        print("  3)  Connectivity & contract check")
        print("  q)  Quit")
        choice = input(f"\n{C.BOLD}Choose: {C.RESET}").strip().lower()
        if choice == "1": asyncio.run(run_fraud())
        elif choice == "2": asyncio.run(run_night0())
        elif choice == "3": asyncio.run(run_verify())
        elif choice in ("q", "quit", "exit"): return
        else: print(f"{C.RED}Unknown.{C.RESET}"); continue
        input(f"\n{C.DIM}Press Enter…{C.RESET}")

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "menu"
    if   cmd == "fraud":   asyncio.run(run_fraud())
    elif cmd == "night0":  asyncio.run(run_night0())
    elif cmd == "verify":  asyncio.run(run_verify())
    elif cmd == "menu":    menu()
    else:
        print("Usage: python demo/demo_client.py [menu|fraud|night0|verify]")
        sys.exit(2)

if __name__ == "__main__":
    main()