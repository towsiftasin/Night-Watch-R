---
marp: true
theme: default
paginate: true
---

# Night Watch

**Real-time fraud detection for Byte City Bank**

RUET CSE Fest 2K27 · Mission 01

`https://night-watch-r.onrender.com`

---

## The banking fraud problem

- Salaries land, wedding season peaks, remittances flood in — traffic at its yearly high.
- A crew probes the bank: **account takeovers**, **mule chains**, **social engineering**, **stolen cards**, **dormant reactivations**.
- The risk desk **rewrites its rules mid-night** and pushes them live.
- Enforcing each rule **exactly** is the hard part.
- Delivery is messy: events arrive **late, twice, out of order, or not at all**.
- If a fraudster gets through, **the same crew comes back** the same night.

---

## Our solution

**One HTTP service. Two endpoints.**

- `GET /health` — readiness check.
- `POST /decide` — every event of the night passes through here.

For each event the service:

1. sequences it into its night,
2. keeps the bank's state — balances, holds, freezes, history,
3. reads the **live ruleset**, compiled from spoken English on the spot,
4. evaluates it and returns one deterministic response.

Same night in → same responses out. Every time.

---

## System architecture




┌───────────────┐
│ Grader │
└──────┬────────┘
│ HTTPS
┌──────▼────────┐
│ FastAPI │ /health · /decide
└──────┬────────┘
┌──────────────┼────────────────────┐
│ │ │
┌──▼───┐ ┌───▼───┐ ┌────▼────┐
│Valid.│ ──► │Sequen.│ ──► │Processor│
└──────┘ └───┬───┘ └────┬────┘
│ │
┌───▼───┐ ┌───────────┴───────────┐
│Session│ │ │
└───────┘ ┌─▼──────┐ ┌─────────────▼─┐
│Ledger │ │ Rule engine │
└────────┘ │ + Compiler │
│ + Features │
│ + Keywords │
└───────────────┘


---

## Event processing and sequencing

- Every night has `seq = 1..N`, fully isolated by `session_id`.
- Events may arrive **out of order, duplicated, or never**.
- We sequence by `seq`, **not arrival**.
- Events behind a gap are **buffered**; `gap_timeout_ms` caps the wait.
- Duplicate payload → **identical stored response** (no reprocessing).
- Same seq, different payload → `409 PAYLOAD_MISMATCH`.
- `received_at` is never used for ordering; `ts` is used only for **windowed features**.

---

## Rule engine and feature evaluation

- Rules arrive as **spoken English** and are compiled to a condition tree.
- **10 operators** with strict JSON typing. Missing facts are false (except `is_missing`).
- **49 history features** + **8 built-in facts**, defined by the official keyword table.
- Priority ascending, ties by `id` codepoint. `stop` ends evaluation. Default applies when nothing matched.
- The response includes `facts`: only what the enabled rules actually read.
- Failed compilation → `422 COMPILATION_FAILED`. A failed update keeps the previous ruleset.

---

## Transaction decision pipeline

Exact order per the Problem Statement §10.2.

1. **Frozen?** → `DECLINE ACCOUNT_FROZEN`.
2. **Available < amount?** → `DECLINE INSUFFICIENT_FUNDS`.
3. **Rule engine** evaluates the live ruleset.
4. **HOLD over capacity?** → converted to `APPROVE HOLD_CAPACITY_EXCEEDED`.
5. **DECLINE + a matched DECLINE rule with freeze=true** → account frozen.
6. **Apply** — debit / reserve / nothing. INTERNAL receiver credit only on APPROVE or post-LEGIT.

Money-in events are always credited, with no rules — even into a frozen account.

---

## Analyst verdict and hold management

- A HOLD **reserves** the amount. `balance_after` shows the reduced available.
- `ANALYST_VERDICT FRAUD` → releases the reservation, marks the payee confirmed-fraud.
- `ANALYST_VERDICT LEGIT` → captures the reservation as a final debit.
  - If INTERNAL, credits the receiver once.
- **Repeated verdicts are no-ops.** Money moves once.
- Hold capacity is **per Dhaka hour** and **never** restored when a hold resolves.

---

## Live demonstration

**Scenario A — account takeover**

- login success → 2 failed logins → SIM swap → 15,000 Taka transfer to a brand-new payee.
- Rule fires → **HOLD** (`ACCOUNT_TAKEOVER`). `balance_after` drops.
- Analyst verdict **FRAUD** → amount released; balance restored.

**Scenario B — official Night 0 replay**

- All 7 events of the practice night.
- Every response matches the official expected body, field-by-field.

Both run against the **live deployed URL** — no mocks.

---

## Testing and reliability

- **312 automated tests**, ~6 s locally.
- **26/26 live grader checks** pass against the deployed service.
- **Night 0 replay: 7/7 exact matches** against the deployed service.
- **30-request burst**: all HTTP 200.
- **Session isolation**: 10 concurrent nights, independent state.
- **`pip-audit`**: no known dependency vulnerabilities.

---

## Results and impact

**Verified evidence**

- All 15 official event types handled.
- Sequencing, duplicates, gap timeout, stale seq, invalid events — all correct.
- Money pipeline: approve, hold, decline, freeze, capacity.
- Verdicts: FRAUD, LEGIT, repeated — idempotent.
- Frozen accounts, insufficient funds, internal transfers all correct.

**What we do *not* claim**

- No "Taka saved" figure — that is the grader's to score.
- No accuracy percentage — every decision is deterministic, not statistical.
- No production-traffic numbers — this is a competition submission.

---

## Conclusion and future improvements

**Now**

- Deterministic, spec-compliant, deployed, verified end-to-end.

**Next**

- Widen compiler coverage for alternate wordings (one line each in `lexicon.py`).
- Parameterise the freeze action string.
- Formalise the multi-match combination policy once the spec settles it.
- Add persistent state for horizontal scaling (out of scope for a single-night grader).
- Add authentication on `/decide` for a real deployment.

**Ready to submit.**