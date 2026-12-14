# Night Watch — Competition Submission

**Team:** towsiftasin
**Event:** RUET CSE Fest 2K27 · Mission 01 — Online Preliminary
**Date:** 10 December 2026

---

## Short description

Night Watch is a real-time fraud-detection service for a fictional bank. It
receives every banking event of a night, keeps the bank's state correct across
thousands of concurrent transactions, evaluates the bank's live fraud rules —
which arrive as spoken English and change mid-night — and returns the exact
decision (APPROVE · HOLD · DECLINE) with reasons, matched rules and the facts
the rule engine read. It is deployed and live at the URL below.

**Deployed:** https://night-watch-r.onrender.com
**Repository:** https://github.com/towsiftasin/Night-Watch-R

---

## Problem

Byte City Bank's busiest night of the year. Salaries, wedding-season spending,
remittances. A fraud crew that has been probing for weeks picks this night to
strike — account takeovers, mule chains, social engineering, stolen cards,
dormant reactivations.

The bank's risk desk writes fraud rules mid-night and pushes them live, in
English. The network is congested: events arrive late, twice, out of order, or
not at all. If a fraudster gets through, the same crew attacks again the same
night. Every Taka saved or lost is scored.

---

## Proposed solution

One HTTP service. Two endpoints.

- `GET /health` — readiness check for the platform and the grader.
- `POST /decide` — one request per event.

For each event the service:

1. **Validates** the envelope and the event-type-specific fields against the
   Problem Statement schema. Rejections return 400 with the exact error code.
2. **Sequences** it into its night. Out-of-order arrivals are buffered; duplicates
   get the original response; stale seqs return `409 STALE_SEQ`; a gap waits up
   to `gap_timeout_ms`, then gives up the missing seq and continues.
3. **Keeps the bank's state**: available balance, open holds, frozen accounts,
   confirmed-fraud payees, and an ordered history of every processed event.
4. **Compiles** the live ruleset from spoken English on `SESSION_START` and
   `RULES_UPDATE`. Compilation failure returns `422 COMPILATION_FAILED` and
   leaves the previous ruleset in force.
5. **Evaluates** the rules on money-out events: 10 operators, 49 history
   features, 8 built-in facts, priority ordering, stop, freeze flag.
6. **Applies** the decision to the ledger — debit, reserve, or nothing — with
   freeze-on-decline, hold-capacity conversion, and INTERNAL-transfer semantics
   per the Problem Statement §10.
7. **Returns** one deterministic JSON response.

---

## Key features

- Every one of the 15 official event types.
- Deterministic sequencing of out-of-order delivery with gap timeout.
- Duplicate handling: identical payload returns the stored response; different
  payload on the same seq returns `409 PAYLOAD_MISMATCH`.
- English rule compiler — no API, no AI, deterministic in ~milliseconds.
- Live rule replacement via `RULES_UPDATE` with rule history preserved.
- Hold capacity enforced per Dhaka hour, never restored on resolve.
- INTERNAL transfers: credit receiver on APPROVE, or on LEGIT verdict after HOLD.
- ANALYST_VERDICT FRAUD / LEGIT with idempotent money effects.
- Freeze for the rest of the night when a matched DECLINE rule says so.
- Facts returned with every money-out decision, exactly what the rules read.

---

## Technical architecture

See `docs/architecture.md` for Mermaid diagrams:

1. Overall system architecture.
2. Banking event processing sequence.
3. Transaction decision pipeline.
4. Rule compilation and evaluation.
5. HOLD / analyst-verdict lifecycle.
6. Deployment architecture.

Modules:

| Module | Role |
|---|---|
| `main.py` | FastAPI app, request entry point |
| `validation.py` | Envelope + event-field checks |
| `sequencer.py` | Ordering, duplicates, gap timer |
| `session.py` | Per-night state container |
| `processor.py` | Money pipeline, verdicts, compilation entry |
| `ledger.py` | Balances, holds, freezes, capacity |
| `history.py` | Ordered processed-event history |
| `rule_engine.py` | Operators, ordering, stop, facts output |
| `features.py` | 49 history features + 8 built-ins |
| `keywords.py` | Keyword table (data) |
| `rule_compiler.py` | Deterministic English → compiled rule |
| `lexicon.py` | Outcome/enum phrase tables |
| `subject_resolver.py` | "What is measured" → keyword |
| `rule_stub.py` | Phase-2 fallback for tests only |

---

## Technology stack

- **Python 3.13+**
- **FastAPI** (HTTP, async ASGI)
- **Uvicorn** (ASGI server)
- **httpx** (tests, demo client)
- **pytest** (test suite)
- **Render** (deployment, free tier, Singapore region)
- **pip-audit** (dependency audit — ran clean)
- **Marp** (presentation source)

No database, no queue, no external API. State is in-process, which is safe
because the grader isolates each night by `session_id`.

---

## Implementation details worth pointing at

- **No `await` inside the money pipeline.** The sequencer relies on this — it
  never takes a per-session lock while advancing, so 30 simultaneous events on
  one account still process in correct order without corrupting balances.
- **Compiled rules keep `priority` and `enabled` on the rule**, even though the
  Rule Language's compiled form doesn't show them, because the engine orders
  and skips by them.
- **The compiler emits `freeze: false` explicitly**, which is content-equivalent
  to the PDF's omission and keeps the engine's code uniform.
- **Undefined keywords compile to `unknown.<slug>`**, which the engine reads as
  missing per Rule Language §1.6 item 5. No fabricated number.

---

## Testing evidence

- **312 automated tests**, all passing in ~6 seconds on Windows / Python 3.13.
- **26 live grader checks** against the deployed URL, all passing.
- **Official Night 0 replay: 7/7 exact matches** against the deployed URL.
- **30-request burst**: all HTTP 200, no overspend.
- **10 parallel sessions**: independent balances, rulesets, freezes, holds.
- **`pip-audit -r requirements.txt`**: `No known vulnerabilities found`.

---

## Deployment

- **Platform:** Render — free web service, Singapore region.
- **Runtime:** Python 3.
- **Build:** `pip install -r requirements.txt`
- **Start:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
- **Health check path:** `/health`
- **Live URL:** https://night-watch-r.onrender.com

Free tier sleeps after 15 minutes idle. First request after idle takes 30–60 s;
the Problem Statement's 90-second health readiness window absorbs this.

---

## Expected impact

- Reduces loss from missed fraud by applying every rule exactly as spoken,
  every time, with no ambiguity.
- Preserves analyst capacity: HOLD reserves the amount rather than releasing it,
  and capacity is counted per Dhaka hour so the desk can plan.
- Makes every decision auditable — the response names the matched rules and the
  fact values that made them fire.
- Enforces the bank's available-balance invariant even under 30-request bursts:
  no overspend, no double-debit, no lost hold.

---

## Current limitations

1. **Multi-match combination policy** for conflicting decisions is a documented
   placeholder (most severe wins). The Rule Language PDF does not specify one.
   Isolated in `rule_engine.combine_matches()`.
2. **Freeze action string** is a single constant (`FREEZE_ACTION` in `ledger.py`).
   Matches Night 0 exactly. Would need a one-line change if a future round
   specifies a different string.
3. **Rule compiler coverage** is anchored to the three sample texts in the
   Rule Language PDF and the 49 keyword cases in the tests. A wording that
   breaks §1.7 conventions will return `422 COMPILATION_FAILED`, per the spec.
   The fix is a one-line addition to `lexicon.py` or `subject_resolver.py`.
4. **State is in-process.** Horizontal scaling would need a shared store; not
   in scope for the single-instance grader.
5. **No authentication on `/decide`.** The grader is the only intended caller.

---

## Future development opportunities

- Broader compiler coverage — probe wordings from the PDF's own examples.
- Multi-instance state with a shared queue and per-session affinity.
- Persistent history and ledger for post-night analysis.
- Parameterise the freeze action, hold-capacity defaults, and gap timeout.
- Add an audit endpoint that exposes history for a finished night (off the
  grading path).