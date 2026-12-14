# Night Watch — Demo Script

Target length: **5–7 minutes**. Backup: **2 minutes**.

## Pre-demo checklist (do this once, 30 seconds)

1. Open a terminal at `E:\Night-Watch`.
2. Activate the venv: `.\.venv\Scripts\Activate.ps1`
3. Warm the free-tier instance: `curl.exe https://night-watch-r.onrender.com/health`
4. Confirm it prints `{"status":"ok"}`.

---

## 5-minute version

### 0:00 – 0:30 — The problem

> "Byte City Bank's busiest night of the year. Salaries, weddings, remittances.
> A crew that's been probing for weeks chooses tonight to strike — account
> takeovers, mule chains, social engineering. The risk desk rewrites the fraud
> rules mid-night. My job is to enforce those rules exactly, on every event,
> while events arrive late, twice, out of order, or not at all."

### 0:30 – 1:30 — The solution

Show the architecture diagram.

> "One HTTP service, two endpoints. `GET /health` for readiness, `POST /decide`
> for every event. For each event I sequence it into its night, keep the bank's
> state — balances, holds, freezes, history — read the live ruleset which arrives
> as spoken English and is compiled on the spot, and return one deterministic
> response. Same night in, same answers out, every time."

### 1:30 – 3:30 — Scenario A — live account takeover

Run: `python demo/demo_client.py fraud`

Narrate each block:

- **Session opens** — a new night begins. Rule is installed: failed logins ≥ 2 in 45 minutes AND SIM swapped ≤ 60 minutes ago → HOLD.
- **Login succeeds** — normal banking.
- **Failed login #1, #2** — the attacker probes.
- **SIM_SWAP** — classic account-takeover step. Now they control the phone.
- **15,000 Taka transfer to a brand-new payee** — this is where the rule fires.
  - Point at the response: `HOLD`, `ACCOUNT_TAKEOVER`, matched rule, balance dropped from 50,000 to 35,000. The amount is *reserved*, not spent.
- **Analyst verdict FRAUD** — the analyst confirms the pattern.
- **1-Taka probe credit** — balance back at 50,001. The 15,000 was released, not lost.

> "Notice the response body: not just a decision, but the matched rule id,
> reason code, balance, and the facts the rule engine actually looked at —
> two failed logins, five minutes since the SIM swap. Every field is auditable."

### 3:30 – 4:30 — Scenario B — official Night 0 replay

Run: `python demo/demo_client.py night0`

> "The official practice night, 7 events, sent to the live URL. Every response
> is compared against the expected body the organisers published. All seven
> match exactly — including the HOLD at seq 6 that comes from the two compiled
> rules R-ATO-02 and R-ATO-03."

### 4:30 – 5:00 — Results

Show `docs/submission.md` "Testing evidence" section.

> "312 automated tests pass in about 6 seconds. 26 live grader checks pass
> against the deployed service. `pip-audit` finds no known dependency
> vulnerabilities. Everything you've just seen ran against the actual
> deployment, not a mock."

### 5:00 – 5:30 — Close

> "Night Watch is deployed, deterministic, spec-compliant, and demoable. The
> submission includes the deployed URL, the repo, and all the evidence."

---

## 2-minute backup

### 0:00 – 0:20 — The problem

> "Fraud detection for Byte City Bank. A crew attacks on the busiest night of the year.
> I enforce the bank's live fraud rules on every banking event — even when
> events arrive out of order or twice."

### 0:20 – 1:30 — Live fraud scenario

Run: `python demo/demo_client.py fraud`

Narrate short:

- Two failed logins + SIM swap.
- 15,000 Taka transfer → **HOLD** by the compiled rule.
- Balance drops to 35,000 — the money is reserved, not spent.
- Analyst verdict **FRAUD** → amount released.
- Balance restored.

### 1:30 – 1:50 — Results

> "312 tests pass locally. 26 live checks pass against the deployed service.
> Official Night 0 replays 7 out of 7, exact match."

### 1:50 – 2:00 — Close

> "Live at night-watch-r.onrender.com. Every decision comes from the real
> service, no mocks."

---

## Troubleshooting during the demo

| Symptom | Cause | Fix |
|---|---|---|
| First `/decide` takes 30–60 s | Free-tier cold start | The script warms `/health` first; retry once |
| A response shows `PAYLOAD_MISMATCH` | Reran the demo within the same second — SID collision | Script uses `int(time.time())` suffix; wait 1 s and rerun |
| `failed to connect` | Service asleep | Open `/health` in a browser first, then rerun |
| `httpx.ConnectError` | No internet | Check the browser can reach the URL |