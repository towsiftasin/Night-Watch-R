"""Phase 3 tests: every built-in fact and every feature of the keyword table."""

import itertools

import keywords
from features import FactContext
from rule_engine import evaluate_ruleset
from tests.rule_helpers import (OTHER_CUSTOMER, beneficiary_add, bill, card,
                                cashout, device_change, ev, leaf, login,
                                new_session, play, reset, rule, ruleset,
                                sim_swap, transfer)

# Section 2 of the Rule Language PDF, families expanded ({N} windows).
EXPECTED_FEATURES = """
f.agents_90m f.bills_20m f.card_30m f.card_cnt_5m f.card_count_10m
f.card_max_120m f.card_max_30m f.card_txn_15m f.cash_count_60m f.cash_max_45m
f.cashouts_10m f.cp_senders_30m f.cust_amt_60m f.dev_big_60m f.dev_fail_30m
f.dev_people_60m f.devices_60m f.failed_25m
f.failed_logins_20m f.failed_logins_30m f.failed_logins_45m f.failed_logins_60m
f.last_memo f.last_out_memo f.last_reset_method f.mins_since_device_change
f.mins_since_fail f.mins_since_login f.mins_since_out f.mins_since_reset
f.mins_since_sim_swap f.new_device f.out_cnt_60m
f.out_count_10m f.out_count_15m f.out_count_20m f.out_count_25m f.out_count_30m
f.out_new_sum_90m f.out_sum_30m_inc
f.out_sum_15m f.out_sum_30m f.out_sum_60m f.out_sum_90m
f.payers_60m f.senders_15m f.senders_to_cp_60m f.small_card_10m f.tr_max_60m
""".split()

EXPECTED_BUILTINS = {
    "account.balance", "txn.hour", "txn.geo_is_home",
    "txn.amount_pct_of_monthly_avg", "counterparty.is_new",
    "counterparty.first_seen_days", "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add"}


def val(s, event, name):
    return FactContext(s, event).get(name)


def check(s, event, expected):
    for name, want in expected.items():
        assert val(s, event, name) == want, name


def world():
    return new_session(), itertools.count(2)


# --------------------------------------------------------- the table itself
def test_keyword_table_matches_the_pdf():
    assert sorted(keywords.FEATURES) == sorted(EXPECTED_FEATURES)
    assert len(EXPECTED_FEATURES) == 49
    assert set(keywords.BUILTINS) == EXPECTED_BUILTINS


def test_windows_the_table_does_not_define_are_missing():
    s, n = world()
    cur = transfer("R1", 99, "23:30:00")
    for name in ("f.out_count_45m", "f.out_count_60m", "f.out_sum_45m",
                 "f.failed_logins_15m", "f.card_count_5m", "f.unknown"):
        assert name not in keywords.ALL_KNOWN
        assert val(s, cur, name) is None
    out = evaluate_ruleset(ruleset(rule("A", 1, leaf("f.out_count_45m", "eq", 0))),
                           s, cur)
    assert out.facts == {} and out.matched_rules == []   # missing -> leaf false


# ------------------------------------------------- outgoing payments family
def test_outgoing_count_sum_max_and_mins_since():
    s, n = world()
    play(s,
         bill("R1", next(n), "22:40:00", amount=40),
         transfer("R1", next(n), "22:50:00", amount=500, first_seen="2026-01-02"),
         card("R1", next(n), "23:05:00", amount=30),
         transfer("R1", next(n), "23:10:00", amount=200),            # first_seen null
         cashout("R1", next(n), "23:20:00", amount=10),
         transfer("R1", next(n), "23:25:00", amount=999, acct="A-2",
                  customer=OTHER_CUSTOMER))                          # other account
    cur = transfer("R1", 99, "23:30:00", amount=7, first_seen="2026-01-01")
    check(s, cur, {
        "f.out_count_10m": 1, "f.out_count_15m": 1, "f.out_count_20m": 2,
        "f.out_count_25m": 3, "f.out_count_30m": 3, "f.out_cnt_60m": 5,
        "f.out_sum_15m": 10, "f.out_sum_30m": 240, "f.out_sum_60m": 780,
        "f.out_sum_90m": 780,
        "f.out_sum_30m_inc": 247,            # current event (7) also counts
        "f.out_new_sum_90m": 200,            # only transfers with null first_seen
        "f.tr_max_60m": 500, "f.mins_since_out": 10,
        "f.bills_20m": 0, "f.cashouts_10m": 1})


def test_outgoing_window_includes_both_ends():
    s, n = world()
    play(s, transfer("R1", next(n), "23:19:59"),
         transfer("R1", next(n), "23:20:00"))
    cur = transfer("R1", 99, "23:30:00")
    assert val(s, cur, "f.out_count_10m") == 1        # 23:20:00 is inside [t-10, t]
    assert val(s, cur, "f.out_count_15m") == 2


def test_empty_history_values_and_current_event_inclusion():
    s, n = world()
    cur = transfer("R1", 99, "23:30:00", amount=100)
    check(s, cur, {
        "f.out_count_10m": 0, "f.out_sum_15m": 0, "f.out_new_sum_90m": 0,
        "f.bills_20m": 0, "f.cashouts_10m": 0, "f.cash_count_60m": 0,
        "f.dev_fail_30m": 0, "f.devices_60m": 0, "f.failed_logins_45m": 0,
        "f.payers_60m": 0, "f.agents_90m": 0,
        "f.tr_max_60m": None, "f.cash_max_45m": None, "f.last_memo": None,
        "f.mins_since_out": None, "f.mins_since_sim_swap": None,
        "f.new_device": None,
        # "the current event also counts if it qualifies" (it is a transfer):
        "f.cp_senders_30m": 1, "f.senders_15m": 1, "f.senders_to_cp_60m": 1,
        "f.out_sum_30m_inc": 100})


def test_current_event_is_excluded_until_it_is_in_history():
    s, n = world()
    first = transfer("R1", next(n), "23:00:00")
    assert val(s, first, "f.out_count_10m") == 0
    play(s, first)
    assert val(s, transfer("R1", 99, "23:01:00"), "f.out_count_10m") == 1


def test_declined_events_stay_in_history_and_count():
    s, n = world()
    s.ruleset = ruleset(rule("D", 1, {"all": []}, "DECLINE", "X"))
    play(s, transfer("R1", next(n), "23:00:00"))
    assert val(s, transfer("R1", 99, "23:01:00"), "f.out_count_10m") == 1


# ----------------------------------------------------------- card features
def test_card_features():
    s, n = world()
    play(s,
         card("R1", next(n), "22:35:00", amount=700),
         card("R1", next(n), "23:00:00", amount=90),
         card("R1", next(n), "23:15:00", amount=300),
         card("R1", next(n), "23:20:00", amount=80),
         card("R1", next(n), "23:25:00", amount=50),
         card("R1", next(n), "23:28:00", amount=5, card_id="K2"),
         card("R1", next(n), "23:25:00", amount=100, card_id="K3"),
         card("R1", next(n), "23:26:00", amount=101, card_id="K3"))
    cur = card("R1", 99, "23:30:00", amount=120)
    check(s, cur, {
        "f.card_cnt_5m": 1, "f.card_count_10m": 2, "f.card_txn_15m": 3,
        "f.card_30m": 4, "f.small_card_10m": 2,
        "f.card_max_30m": 300,               # current (120) does not count
        "f.card_max_120m": 700})             # current counts, but 700 is larger
    big = card("R1", 99, "23:30:00", amount=5000)
    check(s, big, {"f.card_max_120m": 5000,  # current event counts here
                   "f.card_max_30m": 300})
    k3 = card("R1", 99, "23:30:00", card_id="K3")
    assert val(s, k3, "f.small_card_10m") == 1          # 100 counts, 101 does not
    # a transfer has no card_id: the card features are missing
    assert val(s, transfer("R1", 99, "23:30:00"), "f.card_30m") is None


# ----------------------------------------------------------- cash-out family
def test_cashout_features():
    s, n = world()
    play(s,
         cashout("R1", next(n), "22:50:00", amount=40, agent="AG-1"),
         cashout("R1", next(n), "23:10:00", amount=900, agent="AG-2"),
         cashout("R1", next(n), "23:25:00", amount=10, agent="AG-1"),
         cashout("R1", next(n), "23:26:00", amount=5, agent="AG-9", acct="A-2",
                 customer=OTHER_CUSTOMER))
    t = transfer("R1", 99, "23:30:00")
    check(s, t, {"f.cashouts_10m": 1, "f.cash_count_60m": 3,
                 "f.cash_max_45m": 900, "f.agents_90m": 2})
    cur = cashout("R1", 99, "23:30:00", agent="AG-3")
    assert val(s, cur, "f.agents_90m") == 3             # current agent counts too


def test_distinct_values_of_different_types_differ():
    s, n = world()
    play(s, cashout("R1", next(n), "23:00:00", agent="1"),
         cashout("R1", next(n), "23:01:00", agent=1))
    assert val(s, transfer("R1", 99, "23:30:00"), "f.agents_90m") == 2


# ------------------------------------------------------- login/device family
def test_login_and_device_features():
    s, n = world()
    play(s,
         login("R1", next(n), "22:50:00", device="D-2"),                 # C-1 fail
         transfer("R1", next(n), "23:00:00", amount=10000),
         transfer("R1", next(n), "23:05:00", amount=9999),
         login("R1", next(n), "23:10:00"),                               # C-1 fail
         cashout("R1", next(n), "23:15:00", amount=20000),               # no device
         login("R1", next(n), "23:20:00", customer=OTHER_CUSTOMER),      # C-2 fail
         login("R1", next(n), "23:25:00"),                               # C-1 fail
         login("R1", next(n), "23:28:00", success=True))
    cur = transfer("R1", 99, "23:30:00")                 # C-1 on device D-1
    check(s, cur, {
        "f.dev_fail_30m": 3, "f.failed_25m": 2,
        "f.failed_logins_20m": 2, "f.failed_logins_30m": 2,
        "f.failed_logins_45m": 3, "f.failed_logins_60m": 3,
        "f.devices_60m": 2, "f.dev_people_60m": 2,
        "f.dev_big_60m": 1,          # 10000 counts, 9999 does not, cashout has no device
        "f.cust_amt_60m": 19999,     # transfers only add amount; logins are skipped
        "f.mins_since_fail": 5, "f.mins_since_login": 2})


def test_failed_logins_window_start_is_inclusive_and_customer_scoped():
    s, n = world()
    play(s, login("R1", next(n), "22:34:59"), login("R1", next(n), "22:35:00"),
         login("R1", next(n), "22:50:00", success=True),
         login("R1", next(n), "22:55:00", customer=OTHER_CUSTOMER))
    assert val(s, transfer("R1", 99, "23:20:00"), "f.failed_logins_45m") == 1


# ------------------------------------------------------------ payee features
def test_payee_sender_features_and_current_event_rule():
    s, n = world()
    play(s,
         transfer("R1", next(n), "22:50:00", to="X-1", acct="A-2",
                  customer=OTHER_CUSTOMER),
         transfer("R1", next(n), "23:05:00", to="X-1"),
         transfer("R1", next(n), "23:20:00", to="X-1"),
         transfer("R1", next(n), "23:22:00", to="X-2"))
    cur = transfer("R1", 99, "23:30:00", to="X-1", acct="A-9",
                   customer=OTHER_CUSTOMER)
    check(s, cur, {
        "f.senders_15m": 2,          # A-1 (23:20) + the current sender A-9
        "f.cp_senders_30m": 2,       # A-1 + current
        "f.payers_60m": 2,           # A-2 and A-1; the current one does not count
        "f.senders_to_cp_60m": 3})   # A-2, A-1, current


# ----------------------------------------------------- "latest earlier event"
def test_last_memo_features_use_the_latest_event_even_without_memo():
    s, n = world()
    play(s, transfer("R1", next(n), "22:00:00", memo="first memo"),
         transfer("R1", next(n), "23:10:00"))               # latest has no memo
    cur = transfer("R1", 99, "23:30:00")
    check(s, cur, {"f.last_memo": None, "f.last_out_memo": None})
    play(s, transfer("R1", next(n), "23:20:00", memo="latest memo"),
         cashout("R1", next(n), "23:25:00", memo="cash memo"),
         transfer("R1", next(n), "23:26:00", memo="other acct", acct="A-2",
                  customer=OTHER_CUSTOMER))
    check(s, transfer("R1", 99, "23:30:00"),
          {"f.last_memo": "latest memo", "f.last_out_memo": "cash memo"})


def test_reset_and_device_change_features():
    s, n = world()
    cur = transfer("R1", 99, "23:30:00")
    check(s, cur, {"f.last_reset_method": None, "f.mins_since_reset": None,
                   "f.new_device": None, "f.mins_since_device_change": None})
    play(s, reset("R1", next(n), "22:00:00", "SMS_OTP"),
         reset("R1", next(n), "23:00:00", "CALL_CENTER"),
         device_change("R1", next(n), "22:00:00", new="D-9"),
         device_change("R1", next(n), "23:00:00", new="D-7"))
    check(s, transfer("R1", 99, "23:30:00"), {
        "f.last_reset_method": "CALL_CENTER", "f.mins_since_reset": 30,
        "f.new_device": "D-7", "f.mins_since_device_change": 30})
    bare = device_change("R1", next(n), "23:10:00")
    del bare["new_device_id"]
    play(s, bare)
    assert val(s, transfer("R1", 99, "23:30:00"), "f.new_device") is None


def test_mins_since_sim_swap_rounds_down_and_is_customer_scoped():
    s, n = world()
    play(s, sim_swap("R1", next(n), "22:00:00"), sim_swap("R1", next(n), "23:05:01"),
         sim_swap("R1", next(n), "23:19:00", customer=OTHER_CUSTOMER))
    assert val(s, transfer("R1", 99, "23:20:00"), "f.mins_since_sim_swap") == 14
    assert val(s, transfer("R1", 99, "23:20:01"), "f.mins_since_sim_swap") == 15


# ------------------------------------------------------------ built-in facts
def test_account_balance_hour_geo_and_pct():
    s, n = world()
    play(s, transfer("R1", next(n), "23:00:00", amount=500))
    t = transfer("R1", 99, "23:20:00", amount=15000)
    check(s, t, {"account.balance": 99500, "txn.hour": 23,
                 "txn.geo_is_home": False,                  # Dhaka vs Rajshahi
                 "txn.amount_pct_of_monthly_avg": 50})
    after_midnight = transfer("R1", 99, "23:20:00")
    after_midnight["ts"] = "2026-12-11T00:05:00+06:00"
    assert val(s, after_midnight, "txn.hour") == 0
    assert val(s, transfer("R1", 99, "23:20:00", geo="Rajshahi"),
               "txn.geo_is_home") is True
    assert val(s, transfer("R1", 99, "23:20:00", geo="rajshahi"),
               "txn.geo_is_home") is False                  # exact comparison
    assert val(s, card("R1", 99, "23:20:00"), "txn.geo_is_home") is None   # no geo
    assert val(s, bill("R1", 99, "23:20:00"), "txn.geo_is_home") is None
    assert val(s, cashout("R1", 99, "23:20:00"), "txn.geo_is_home") is False
    assert val(s, card("R1", 99, "23:20:00", amount=30001),
               "txn.amount_pct_of_monthly_avg") == 100
    assert val(s, card("R1", 99, "23:20:00", amount=7),
               "txn.amount_pct_of_monthly_avg") == 0        # floor
    zero_avg = transfer("R1", 99, "23:20:00", amount=7)
    zero_avg["customer"] = dict(zero_avg["customer"], avg_monthly_out=0)
    assert val(s, zero_avg, "txn.amount_pct_of_monthly_avg") == 700   # max(1, 0)


def test_money_out_only_built_ins_are_missing_on_other_events():
    s, n = world()
    for e in (login("R1", 99, "23:20:00"), sim_swap("R1", 99, "23:20:00"),
              ev("R1", 99, "SALARY_CREDIT", "23:20:00", account_id="A-1",
                 amount=5, customer={}, source="X")):
        for name in ("account.balance", "txn.hour", "txn.geo_is_home",
                     "txn.amount_pct_of_monthly_avg"):
            assert val(s, e, name) is None, (e["type"], name)


def test_counterparty_built_ins():
    s, n = world()
    t = transfer("R1", 99, "23:30:00")
    assert val(s, t, "counterparty.is_new") is True
    old = transfer("R1", 99, "23:30:00", first_seen="2026-12-07")
    check(s, old, {"counterparty.is_new": False,
                   "counterparty.first_seen_days": 3})
    assert val(s, t, "counterparty.first_seen_days") is None        # null first_seen
    yesterday = transfer("R1", 99, "23:30:00", first_seen="2026-12-09")
    yesterday["ts"] = "2026-12-10T00:30:00+06:00"       # just after Dhaka midnight
    assert val(s, yesterday, "counterparty.first_seen_days") == 1
    for name in ("counterparty.is_new", "counterparty.first_seen_days",
                 "counterparty.confirmed_fraud",
                 "counterparty.mins_since_beneficiary_add"):
        assert val(s, cashout("R1", 99, "23:30:00"), name) is None  # transfers only


def test_confirmed_fraud_comes_from_a_fraud_verdict_on_an_earlier_transfer():
    s, n = world()
    to_x1 = transfer("R1", 5, "23:00:00", to="X-1")
    play(s, to_x1)
    assert val(s, transfer("R1", 99, "23:10:00", to="X-1"),
               "counterparty.confirmed_fraud") is False
    play(s, ev("R1", 6, "ANALYST_VERDICT", "23:05:00", ref_seq=5, verdict="FRAUD"))
    assert val(s, transfer("R1", 99, "23:10:00", to="X-1"),
               "counterparty.confirmed_fraud") is True
    assert val(s, transfer("R1", 99, "23:10:00", to="X-2"),
               "counterparty.confirmed_fraud") is False


def test_mins_since_beneficiary_add():
    s, n = world()
    play(s, beneficiary_add("R1", next(n), "23:00:00", "X-1"),
         beneficiary_add("R1", next(n), "23:10:00", "X-1", OTHER_CUSTOMER),
         beneficiary_add("R1", next(n), "23:15:00", "X-2"),
         beneficiary_add("R1", next(n), "23:20:31", "X-1"))
    name = "counterparty.mins_since_beneficiary_add"
    assert val(s, transfer("R1", 99, "23:30:00", to="X-1"), name) == 9   # last add
    assert val(s, transfer("R1", 99, "23:30:00", to="X-2"), name) == 15
    assert val(s, transfer("R1", 99, "23:30:00", to="X-3"), name) is None
    assert val(s, transfer("R1", 99, "23:30:00", to="X-1",
                           customer=OTHER_CUSTOMER), name) == 20


# ----------------------------------------------------------- event.<path>
def test_event_paths():
    s, n = world()
    e = transfer("R1", 99, "23:00:00", amount=777, memo="")
    assert val(s, e, "event.amount") == 777
    assert val(s, e, "event.counterparty.account_id") == "X-1"
    assert val(s, e, "event.memo") == ""                    # "" is present
    assert val(s, e, "event.counterparty.first_seen") is None   # null -> missing
    assert val(s, e, "event.nothing.here") is None
    assert val(s, e, "event.customer.segment") == "SALARIED"


# -------------------------------------- history across RULES_UPDATE
def test_history_persists_across_ruleset_replacement():
    s, n = world()
    s.ruleset = ruleset(rule("OLD", 1, {"any": []}))        # reads no features
    play(s, login("R1", next(n), "22:40:00"), login("R1", next(n), "23:03:00"),
         sim_swap("R1", next(n), "23:05:00"))
    play(s, ev("R1", next(n), "RULES_UPDATE", "23:10:00", rules={}))
    s.ruleset = ruleset(rule("NEW", 1, leaf("f.failed_logins_45m", "gte", 2)))
    out = evaluate_ruleset(s.ruleset, s, transfer("R1", 99, "23:20:00"))
    assert out.facts == {"f.failed_logins_45m": 2}
    assert out.matched_rules == ["NEW"]
    assert len(s.history) == 5      # start + 2 logins + sim swap + RULES_UPDATE