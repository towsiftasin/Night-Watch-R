"""Phase 4 tests through the real HTTP app: SESSION_START / RULES_UPDATE
compilation, the 422 rules of Rule Language 1.8, and Night 0 end to end.

Every rule below travels as ENGLISH text through the real compiler."""

import asyncio
import json
import pathlib
import time

import pytest

from ledger import FREEZE_ACTION
from session import sessions
from tests.helpers import ACK, _env, make_client, start
from tests.test_ledger_pipeline import transfer
from tests.test_night0_replay import build_steps

NIGHT0 = pathlib.Path(__file__).parent / "data" / "Night_Watch_Night_0.json"
FAILED = {"error": "COMPILATION_FAILED"}
DEFAULT = {"decision": "APPROVE", "reason": "NONE"}

HOLD_BIG = ("If the amount is at least 500 Taka, hold it as mule activity, and keep "
            "checking the rest.")
FREEZE_BIG = ("If the amount is at least 500 Taka, decline it as an account takeover "
              "and freeze the account, and don't check any further rules.")
APPROVE_BIG = ("If the amount is at least 500 Taka, approve it with no fraud reason, "
               "and keep checking the rest.")
HOLD_SMALL = ("If the amount is at least 100 Taka, hold it as mule activity, and keep "
              "checking the rest.")
APPROVE_SMALL = ("If the amount is at least 100 Taka, approve it with no fraud reason, "
                 "and keep checking the rest.")
GARBAGE = "this sentence is not a rule at all"


def ruleset(*rules, version="R-T"):
    return {"version": version, "default": DEFAULT, "rules": [
        {"id": rid, "priority": prio, "enabled": enabled, "text": text}
        for rid, prio, text, enabled in rules]}


def start_with(sid, rules):
    ev = start(sid)
    ev["config"]["rules"] = rules
    return ev


def update(sid, seq, rules):
    ev = _env(sid, seq, "RULES_UPDATE")
    ev["rules"] = rules
    return ev


def post_all(*events):
    """Send events one after another through the app. Returns [(status, body)]."""
    async def go():
        async with make_client() as c:
            out = []
            for e in events:
                r = await c.post("/decide", json=e)
                out.append((r.status_code, r.json()))
            return out
    return asyncio.run(go())


# ------------------------------------------------------ success paths
def test_session_start_compiles_english_and_rules_decide():
    sid = "I1"
    rs = ruleset(("R-HOLD", 10, HOLD_BIG, True))
    r = post_all(start_with(sid, rs), transfer(sid, 2, 600), transfer(sid, 3, 100))
    assert r[0] == (200, ACK)
    status, body = r[1]
    assert (status, body["decision"], body["reason_codes"]) == (200, "HOLD", ["MULE_ACTIVITY"])
    assert body["matched_rules"] == ["R-HOLD"] and body["balance_after"] == 400
    assert body["facts"] == {}                       # event.amount is never echoed
    assert r[2][1]["decision"] == "APPROVE" and r[2][1]["matched_rules"] == []
    assert sessions[sid].ruleset["rules"][0]["id"] == "R-HOLD"


def test_compiled_freeze_rule_freezes_the_account():
    sid = "I2"
    r = post_all(start_with(sid, ruleset(("R-F", 1, FREEZE_BIG, True))),
                 transfer(sid, 2, 600), transfer(sid, 3, 10))
    assert r[1][1]["decision"] == "DECLINE" and r[1][1]["actions"] == [FREEZE_ACTION]
    assert r[2][1]["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert r[1][1]["balance_after"] == 1000


def test_disabled_rule_is_skipped_end_to_end():
    sid = "I3"
    r = post_all(start_with(sid, ruleset(("R-OFF", 1, HOLD_BIG, False))),
                 transfer(sid, 2, 600))
    assert r[1][1]["decision"] == "APPROVE" and r[1][1]["matched_rules"] == []


def test_rules_update_replaces_the_ruleset_completely():
    sid = "I4"
    r = post_all(start_with(sid, ruleset(("R-HOLD", 1, HOLD_SMALL, True))),
                 transfer(sid, 2, 300),
                 update(sid, 3, ruleset(("R-OK", 1, APPROVE_SMALL, True), version="R-2")),
                 transfer(sid, 4, 200))
    assert r[1][1]["decision"] == "HOLD"
    assert r[2] == (200, ACK)
    assert r[3][1]["decision"] == "APPROVE" and r[3][1]["matched_rules"] == ["R-OK"]


# ------------------------------------------------ failure rules (PDF 1.8)
def test_failed_rules_update_keeps_the_previous_ruleset_and_consumes_its_seq():
    sid = "I5"
    bad = update(sid, 3, ruleset(("R-X", 1, GARBAGE, True), version="R-bad"))

    async def go():
        async with make_client() as c:
            await c.post("/decide", json=start_with(sid, ruleset(("R-HOLD", 1, HOLD_SMALL, True))))
            await c.post("/decide", json=transfer(sid, 2, 300))
            t0 = time.monotonic()
            failed = await c.post("/decide", json=bad)
            after = await c.post("/decide", json=transfer(sid, 4, 400))
            elapsed = time.monotonic() - t0
            dup = await c.post("/decide", json=bad)              # duplicate
            return failed, after, dup, elapsed
    failed, after, dup, elapsed = asyncio.run(go())
    assert (failed.status_code, failed.json()) == (422, FAILED)
    assert after.json()["decision"] == "HOLD"                    # old rules still in force
    assert after.json()["matched_rules"] == ["R-HOLD"]
    assert (dup.status_code, dup.json()) == (422, FAILED)        # identical 422
    assert elapsed < 1.0                                         # seq 3 was consumed, no gap wait
    assert sessions[sid].processing_log == [1, 2, 3, 4]
    assert sessions[sid].given_up == set()


def test_failed_session_start_creates_the_night_without_rules():
    sid = "I6"
    bad = start_with(sid, ruleset(("R-X", 1, GARBAGE, True)))

    async def go():
        async with make_client() as c:
            first = await c.post("/decide", json=bad)
            dup = await c.post("/decide", json=bad)
            t0 = time.monotonic()
            money = await c.post("/decide", json=transfer(sid, 2, 600))
            return first, dup, money, time.monotonic() - t0
    first, dup, money, elapsed = asyncio.run(go())
    assert (first.status_code, first.json()) == (422, FAILED)
    assert (dup.status_code, dup.json()) == (422, FAILED)
    s = sessions[sid]
    assert s.ruleset is None and s.account_ids == {"A-1", "A-2"}   # night + accounts exist
    body = money.json()
    assert money.status_code == 200 and elapsed < 1.0
    assert (body["decision"], body["reason_codes"], body["matched_rules"]) == \
        ("APPROVE", ["NONE"], [])                                  # the ruleset's default
    assert body["facts"] == {} and body["balance_after"] == 400


def test_failed_session_start_default_is_used_even_when_it_is_not_approve():
    sid = "I7"
    ev = start_with(sid, ruleset(("R-X", 1, GARBAGE, True)))
    ev["config"]["rules"]["default"] = {"decision": "DECLINE", "reason": "MULE_ACTIVITY"}
    r = post_all(ev, transfer(sid, 2, 100))
    assert r[0] == (422, FAILED)
    assert (r[1][1]["decision"], r[1][1]["reason_codes"]) == ("DECLINE", ["MULE_ACTIVITY"])
    assert r[1][1]["balance_after"] == 1000


def test_rules_update_can_repair_a_night_whose_start_failed():
    sid = "I8"
    r = post_all(start_with(sid, ruleset(("R-X", 1, GARBAGE, True))),
                 update(sid, 2, ruleset(("R-HOLD", 1, HOLD_BIG, True), version="R-2")),
                 transfer(sid, 3, 600))
    assert r[0] == (422, FAILED) and r[1] == (200, ACK)
    assert r[2][1]["decision"] == "HOLD"


def test_an_undefined_thing_in_a_text_is_not_a_compilation_failure():
    sid = "I9"
    text = ("If the customer's risk score is 700 or more, decline it as mule activity, "
            "and keep checking the rest.")
    r = post_all(start_with(sid, ruleset(("R-RISK", 1, text, True))), transfer(sid, 2, 100))
    assert r[0] == (200, ACK)                         # compiles
    assert r[1][1]["decision"] == "APPROVE"           # missing fact -> leaf false
    assert r[1][1]["facts"] == {}                     # not a table keyword


def test_compiling_is_fast():
    texts = [("R-%d" % i, i, HOLD_BIG, True) for i in range(200)]
    t0 = time.monotonic()
    r = post_all(start_with("I10", ruleset(*texts)))
    assert r[0] == (200, ACK) and time.monotonic() - t0 < 2.0


# ------------------------------------------------------------- Night 0
@pytest.mark.skipif(not NIGHT0.exists(), reason="copy Night 0 JSON into tests/data/")
def test_night0_through_the_api_with_exact_bodies():
    """The original English texts travel through the real compiler and the
    real engine. Every status and every body must equal the official ones."""
    night = json.loads(NIGHT0.read_text(encoding="utf-8"))

    async def go():
        seen = []
        async with make_client() as c:
            for step in build_steps(night):                 # honours waves[].order
                tasks = []
                for d in step:
                    tasks.append(asyncio.create_task(c.post("/decide", json=d["event"])))
                    await asyncio.sleep(0.02)
                for d, r in zip(step, await asyncio.gather(*tasks)):
                    seen.append((d, r.status_code, r.json()))
        return seen
    for d, status, body in asyncio.run(go()):
        assert status == d["status"], f"seq {d['event']['seq']}"
        assert body == d["body"], f"seq {d['event']['seq']}"