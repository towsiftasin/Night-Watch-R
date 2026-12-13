"""Night 0 through the real engine (no HTTP).

R1_COMPILED / R2_COMPILED are the compiled rules printed in the Rule Language
PDF (section 1.7), plus priority and enabled from the ruleset JSON. The English
texts are not compiled until Phase 4, so the compiled form is installed right
after the matching event is processed - which is what Phase 4 will do.
Nothing below states the expected decision or facts: they must come out of the
engine, and the whole seq 6 body is compared with the official one.
"""

import json
import pathlib

import pytest

from processor import process_event
from session import create_session
from tests.rule_helpers import DEFAULT

NIGHT0 = pathlib.Path(__file__).parent / "data" / "Night_Watch_Night_0.json"

R_ATO_02 = {
    "id": "R-ATO-02", "priority": 10, "enabled": True,
    "when": {"all": [
        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
        {"fact": "counterparty.is_new", "op": "eq", "value": True},
        {"any": [{"fact": "event.amount", "op": "gte", "value": 50000},
                 {"fact": "f.out_count_10m", "op": "gte", "value": 1}]}]},
    "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
    "stop": True}
R_ATO_03 = {
    "id": "R-ATO-03", "priority": 20, "enabled": True,
    "when": {"all": [
        {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]},
    "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER"},
    "stop": False}

R1_COMPILED = {"version": "R-1", "default": DEFAULT, "rules": [R_ATO_02]}
R2_COMPILED = {"version": "R-2", "default": DEFAULT, "rules": [R_ATO_02, R_ATO_03]}


@pytest.mark.skipif(not NIGHT0.exists(), reason="copy Night 0 JSON into tests/data/")
def test_night0_transfer_is_held_by_r_ato_03():
    night = json.loads(NIGHT0.read_text(encoding="utf-8"))
    deliveries = sorted(night["deliveries"], key=lambda d: d["event"]["seq"])
    session = None
    for d in deliveries:
        event = d["event"]
        if event["seq"] == 1:
            session = create_session(event)
        status, body = process_event(session, event)
        assert status == d["status"]
        if event["seq"] == 1:
            session.ruleset = R1_COMPILED            # Phase 4 will compile R-1
        if event["seq"] == 5:
            session.ruleset = R2_COMPILED            # Phase 4 will compile R-2
        assert body == d["body"], f"seq {event['seq']}"     # incl. seq 6 in full
    assert session.history.get(6)["decision"] == "HOLD"
    assert session.ledger.balance("A-113") == 65000