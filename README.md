# Night Watch

Real-time fraud-detection backend for **Byte City Bank** — submitted to
RUET CSE Fest 2K27 · Mission 01.

**Live:** https://night-watch-r.onrender.com
**Repo:** https://github.com/towsiftasin/Night-Watch-R

---

## What it does

For every event of a simulated banking night, Night Watch:

1. sequences it into its night,
2. keeps the bank's state — balances, holds, freezes, history,
3. reads the live ruleset (which arrives as spoken English and can be replaced
   mid-night),
4. evaluates it, and
5. returns one deterministic decision: **APPROVE · HOLD · DECLINE · ACK**.

The rules arrive as English text; the compiler turns them into a condition tree
the engine runs. Every money-out response includes the matched rule ids, the
reason codes, the resulting balance, and the fact values the rules read.

---

## API

Two public endpoints — nothing else.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Readiness. Returns `{"status":"ok"}` |
| `POST` | `/decide` | Every event. Returns a decision body or an error body |

Quick check:

```bash
curl https://night-watch-r.onrender.com/health
# → {"status":"ok"}