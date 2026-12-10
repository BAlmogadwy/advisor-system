"""The step-3 pass bar in code (``bench_timetable --compare``, docs/EXACT-OPTIMISE-DOR.md §7).

``core.services.timetable_bench_compare`` reads the JSON of two arms (A: today's optimiser,
B: the same build with the exact seat stage on) and decides each item of the bar. These tests
build both arms by hand: a clean set that passes, then one change per failure the bar must
catch. No engine runs here.
"""

from __future__ import annotations

import io
import json
import re
from fractions import Fraction

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.services import timetable_bench_compare as bar

SCENARIOS = (663, 665, 666, 669)
SEEDS = tuple(range(1, 13))
A_KEY, B_KEY, BEFORE_KEY = (0, 2, 10), (0, 1, 10), (0, 3, 12)
GREEDY = [0, 0, 1, 4, 2000, 3, 0, 0, 0]


def _measure(key, *, gap=1000, idle=100, room_missing=0, score=None):
    high_risk, t1, t2_over = key
    return {
        "exact_high_risk": high_risk,
        "exact_t1": t1,
        "exact_t2_over": t2_over,
        "exact_required": t1 + t2_over,
        "exact_flexible": 3,
        "exact_total": t1 + t2_over + 3,
        "score": list(score or GREEDY),
        "unresolved_students": 5,
        "hard_clashes": 0,
        "required_sections_missing": 0,
        "instructor_overloads": 0,
        "availability_violations": 0,
        "english_access_violations": 0,
        "teachers_on_five_days": 0,
        "student_gap_minutes": gap,
        "teacher_working_days": 8,
        "teacher_idle_minutes": idle,
        "room_missing": room_missing,
        "room_shortages": 1,
    }


def _report(**over):
    report = {
        "ran": True,
        "stop": "converged",
        "seconds": 12.0,
        "ceiling_seconds": 120.0,
        "moves": [{"section": "CS101_S1", "from": "p1", "to": "p2"}],
        "greedy_before": list(GREEDY),
        "greedy_after": [0, 0, 1, 4, 2100, 4, 0, 0, 0],
        "rules_before": dict.fromkeys(bar.STAGE_RULE_KEYS, 0),
        "rules_after": dict.fromkeys(bar.STAGE_RULE_KEYS, 0),
    }
    report.update(over)
    return report


def _run(scenario, seed, arm, *, key=None, repeat=1, **over):
    b = arm == "B"
    row = {
        "scenario_id": scenario,
        "action": "optimise_current",
        "repeat": repeat,
        "seed": seed,
        "outcome": "kept",
        "error": None,
        "blocking_reasons": [],
        "stages_dropped": [],
        "second_try": None,
        "wall_seconds": 320.0 if b else 300.0,
        "board_digest": f"{scenario}-{seed}-{arm}",
        "before": _measure(BEFORE_KEY),
        # B gains one T1 seat for 100 more gap minutes and 10 more idle minutes
        "after": _measure(
            key or (B_KEY if b else A_KEY), gap=1100 if b else 1000, idle=110 if b else 100
        ),
        "frozen": {"sections": ["LOCKED_S1"], "moved": []},
    }
    if b:
        row["exact_stage"] = _report()
    row.update(over)
    return row


def _meta(arm, **over):
    meta = {
        "file": f"{arm}.json",
        "flags_mode": "production",
        "build": {"commit": "abc123", "dirty": False},
        "effective_settings": {"TIMETABLE_CHAIN_TIME_LIMIT_SECONDS": 600, bar.SWITCH: arm == "B"},
        "tuning": {"max_iterations": 4000, "run_cpsat": True},
        "stage_exact": False,
        "python": "3.11.9",
    }
    meta.update(over)
    return meta


def _arms():
    """A clean set: 4 scenarios x 12 seeds; B better by one T1 seat on 10 seeds of each
    scenario and tied on 2; B's seed 1 of 663 run twice, on one board."""
    a = [_run(s, k, "A") for s in SCENARIOS for k in SEEDS]
    b = [_run(s, k, "B", key=B_KEY if k <= 10 else A_KEY) for s in SCENARIOS for k in SEEDS]
    b.append(_run(663, 1, "B", repeat=2))
    return a, b


def _verdict(a, b, meta_a=None, meta_b=None):
    return bar.compare(a, b, meta_a or [_meta("A")], meta_b or [_meta("B")])


def _item(report, number):
    (item,) = [v for k, v in report["items"].items() if k.startswith(f"{number} ")]
    return item


def _swap(rows, scenario, seed, arm, **over):
    """``rows`` with the first run of (scenario, seed) replaced by one built with ``over``."""
    out = list(rows)
    i = next(i for i, r in enumerate(out) if (r["scenario_id"], r["seed"]) == (scenario, seed))
    out[i] = _run(scenario, seed, arm, **over)
    return out


def test_a_the_sign_test_is_exact_and_one_sided():
    """Mutations: two-sided (doubled); start the tail one win late; count ties as losses."""
    assert bar.sign_test_p(9, 1) == float(Fraction(11, 1024))
    assert bar.sign_test_p(5, 0) == 1 / 32 and bar.sign_test_p(4, 0) == 1 / 16
    assert bar.sign_test_p(0, 5) == 1.0 and bar.sign_test_p(0, 0) == 1.0
    assert bar.sign_test_p(7, 3) == float(Fraction(176, 1024))


def test_b_a_clear_gain_on_a_clean_set_passes_every_item():
    """The clean set passes, and the report says why: 40 better pairs, none worse, 4 net-better
    scenarios, the price per seat (100 gap and 10 idle minutes for one T1 seat), B - A wall."""
    a, b = _arms()
    report = _verdict(a, b)
    failing = {k: v["failures"] for k, v in report["items"].items() if not v["passed"]}
    assert failing == {} and report["passed"] is True
    assert report["pairs"] == 48 and report["scenarios"] == list(SCENARIOS)
    gain = _item(report, 1)
    assert (gain["better"], gain["worse"], gain["net_better"]) == (40, 0, list(SCENARIOS))
    assert report["price_per_seat"] == {
        "pairs": 40,
        "seats": 40,
        "gap_seats": 40,
        "gap_minutes_per_seat_median": 100,
        "gap_minutes_per_seat_pooled": 100,
        "idle_seats": 40,
        "idle_minutes_per_seat_median": 10,
        "idle_minutes_per_seat_pooled": 10,
    }
    assert _item(report, 5)["wall_b_minus_a"] == {"median": 20.0, "max": 20.0}
    text = bar.render(report)
    assert text.startswith("VERDICT: PASS — 48 pairs")
    assert "exact required" in text and "price per exact required seat" in text


def test_c_item1_needs_a_significant_gain_on_two_scenarios_and_no_net_loss():
    """Mutations: pass when every pair ties; drop the p test; count one net-better scenario as
    enough; allow a net-worse scenario; rank by the sum of the key, not at-risk first."""
    a, b = _arms()
    ties = [_run(s, k, "B", key=A_KEY) for s in SCENARIOS for k in SEEDS]
    assert _item(_verdict(a, ties), 1)["failures"] == [
        "every pair ties: no gain",
        "net-better on 0 scenario(s); the bar needs 2",
    ]
    # 7 better, 3 worse, all on one scenario: p = 176/1024, one net-better scenario
    few = [_run(663, k, "B", key=B_KEY if k <= 7 else (0, 3, 10)) for k in range(1, 11)]
    item = _item(_verdict(a[:10], few), 1)
    assert item["failures"][0] == "sign test p = 0.1719 > 0.05 (7 better, 3 worse)"
    assert "net-better on 1 scenario(s); the bar needs 2" in item["failures"]
    # a strong gain elsewhere does not hide a scenario B makes worse
    worse = [
        _run(s, k, "B", key=(0, 3, 10) if s == 669 and k <= 7 else B_KEY)
        for s in SCENARIOS
        for k in SEEDS
    ]
    item = _item(_verdict(a, worse), 1)
    assert item["failures"] == ["more B-worse than B-better pairs on scenario(s) [669]"]
    # at-risk first: one at-risk student fewer is better whatever T1 and T2 over do
    risk = [_run(s, k, "B", key=(0, 9, 99)) for s in SCENARIOS for k in SEEDS]
    raised = [_run(s, k, "A", key=(1, 0, 0)) for s in SCENARIOS for k in SEEDS]
    assert _item(_verdict(raised, risk), 1)["better"] == 48


def test_d_item2_reads_every_b_runs_stage_report():
    """One failure per rule the stage must keep, each caught on one run (repeats included).
    Mutations: skip each check; accept a stop of error; let a stage that did not run take a
    move; skip the repeat runs; compare a student-gate rollback without A's twin; trust the
    stage's moves over the bench's record of what moved, or blame it for what A's run moved."""
    a, b = _arms()
    cases = {
        "no stage report": dict(exact_stage=None),
        "the stage report lacks ['rules_after']": dict(
            exact_stage={k: v for k, v in _report().items() if k != "rules_after"}
        ),
        "the stage ended on error": dict(exact_stage=_report(stop="error")),
        "the stage ended on dropped_at_boundary": dict(
            exact_stage=_report(stop="dropped_at_boundary")
        ),
        "the stage raised greedy position(s) [2]": dict(
            exact_stage=_report(greedy_after=[0, 0, 2, 4, 2100, 4, 0, 0, 0])
        ),
        "the stage raised english_v 0 -> 1": dict(
            exact_stage=_report(
                rules_after={**dict.fromkeys(bar.STAGE_RULE_KEYS, 0), "english_v": 1}
            )
        ),
        "the stage's five_day_teachers is unread": dict(
            exact_stage=_report(
                rules_after={**dict.fromkeys(bar.STAGE_RULE_KEYS, 0), "five_day_teachers": None}
            )
        ),
        "the stage moved frozen section(s) ['LOCKED_S1']": dict(
            exact_stage=_report(moves=[{"section": "LOCKED_S1"}])
        ),
        "the frozen sections were not read": dict(frozen={"error": "boom"}),
        "frozen section(s) ['LOCKED_S1'] moved; A's run moved none": dict(
            frozen={"sections": ["LOCKED_S1"], "moved": ["LOCKED_S1"]}  # the stage did not say
        ),
        "rolled back by the student gate where A's run was not": dict(
            outcome="rolled_back", blocking_reasons=["t1_unresolved"]
        ),
        "a stage that did not run took 1 move(s)": dict(
            exact_stage=_report(ran=False, stop=None, greedy_before=None, greedy_after=None)
        ),
    }
    for message, over in cases.items():
        broken = [*b[:-1], _run(663, 1, "B", repeat=2, **over)]  # the repeat run only
        item = _item(_verdict(a, broken), 2)
        assert item["failures"] == [f"scenario 663 seed 1 rep 2: {message}"], message
    # a record without the moved sections is not read
    unread = [*b[:-1], _run(663, 1, "B", repeat=2, frozen={"sections": ["LOCKED_S1"]})]
    assert _item(_verdict(a, unread), 2)["failures"] == [
        "scenario 663 seed 1 rep 2: the frozen sections were not read"
    ]
    # a frozen section A's run of the seed moved too is not the stage's doing
    moved = dict(frozen={"sections": ["LOCKED_S1"], "moved": ["LOCKED_S1"]})
    assert _item(_verdict(_swap(a, 666, 3, "A", **moved), _swap(b, 666, 3, "B", **moved)), 2)[
        "passed"
    ]
    # the same student-gate rollback in A's run of that seed is not the stage's doing
    gate = dict(outcome="rolled_back", blocking_reasons=["t1_unresolved"])
    assert _item(_verdict(_swap(a, 665, 4, "A", **gate), _swap(b, 665, 4, "B", **gate)), 2)[
        "passed"
    ]
    # a stage that did not run and took no move has no rule to break
    idle = _report(ran=False, stop="unknown_base", moves=[], greedy_before=None, rules_after=None)
    assert _item(_verdict(a, _swap(b, 666, 2, "B", exact_stage=idle)), 2)["passed"]


def test_e_item3_counts_rule_regressions_per_arm_and_events_per_scenario():
    """Mutations: count A's unread as a rise (or B's as none); compare per pair, not pooled;
    skip one of rollbacks, drops, second tries; judge events pooled, not per scenario."""
    a, b = _arms()
    rise = {**_measure(A_KEY), "hard_clashes": 1}
    both = _swap(_swap(a, 663, 1, "A", after=rise), 665, 1, "A", after=rise)
    b_rises = _swap(_swap(b, 666, 1, "B", after=rise), 669, 1, "B", after=rise)
    assert _item(_verdict(both, b_rises), 3)["passed"]  # 2 rises each: B <= A
    b_more = _swap(b_rises, 663, 2, "B", after=rise)
    assert _item(_verdict(both, b_more), 3)["failures"] == [
        "hard_clashes: 3 B runs ended above their stored board, A 2"
    ]
    unread = {**_measure(B_KEY), "english_access_violations": None}
    assert _item(_verdict(a, _swap(b, 663, 3, "B", after=unread)), 3)["failures"] == [
        "english_access_violations: 1 B runs ended above their stored board, A 0"
    ]
    # an unread A value is no rise: one B rise against an unread A run still fails
    v_rise = {**_measure(B_KEY), "english_access_violations": 1}
    a_unread = _swap(a, 663, 3, "A", after={**_measure(A_KEY), "english_access_violations": None})
    assert _item(_verdict(a_unread, _swap(b, 665, 3, "B", after=v_rise)), 3)["failures"] == [
        "english_access_violations: 1 B runs ended above their stored board, A 0"
    ]
    events = {
        "rollbacks": dict(outcome="rolled_back", blocking_reasons=["instructor_working_days"]),
        "week-closure drops": dict(stages_dropped=["search"]),
        "second tries": dict(second_try={"kept": "second", "second_outcome": "kept"}),
    }
    for name, over in events.items():
        # one each in A on 663 and in B on 665: pooled equal, but B has one more on 665
        item = _item(_verdict(_swap(a, 663, 5, "A", **over), _swap(b, 665, 5, "B", **over)), 3)
        assert item["failures"] == [f"scenario 665: 1 B {name}, A 0"], name


def test_f_item4_must_not_find_the_panel_numbers_worse():
    """Mutations: test B better instead of worse; read greedy position 1 into the block; ignore
    an unread pair."""
    a, b = _arms()
    worse_block = [0, 0, 1, 5, 2000, 3, 0, 0, 0]  # T2 over +1 in the greedy seating
    some = b
    for seed in range(1, 7):  # 6 worse, none better: p = 1/64
        some = _swap(some, 663, seed, "B", after=_measure(B_KEY, score=worse_block))
    assert _item(_verdict(a, some), 4)["failures"] == [
        "greedy required block: B worse (6 vs 0), p = 0.0156"
    ]
    four = b
    for seed in range(1, 5):  # 4 worse: p = 1/16, not significant
        four = _swap(four, 663, seed, "B", after=_measure(B_KEY, score=worse_block))
    assert _item(_verdict(a, four), 4)["passed"]
    clash_only = [0, 7, 1, 4, 2000, 3, 0, 0, 0]  # position 1 is not in the block
    clashes = [
        _run(s, k, "B", after=_measure(B_KEY, score=clash_only)) for s in SCENARIOS for k in SEEDS
    ]
    assert _item(_verdict(a, clashes), 4)["passed"]
    rooms = b
    for seed in range(1, 7):
        rooms = _swap(rooms, 669, seed, "B", after=_measure(B_KEY, room_missing=2))
    assert _item(_verdict(a, rooms), 4)["failures"] == [
        "unroomed meetings: B worse (6 vs 0), p = 0.0156"
    ]
    unread = _swap(b, 669, 1, "B", after={**_measure(B_KEY), "room_missing": None})
    assert _item(_verdict(a, unread), 4)["failures"] == ["unroomed meetings: 1 pair(s) unread"]


def test_g_item5_time_clean_stops_and_one_board_per_repeated_seed():
    """Mutations: allow the ceiling to be passed; need 12 of 12 (or 10 of 12) clean stops;
    count unknown_base as clean; pass with no repeated seed; ignore a repeat's digest."""
    a, b = _arms()
    slow = _swap(b, 663, 2, "B", exact_stage=_report(seconds=120.5))
    assert _item(_verdict(a, slow), 5)["failures"] == [
        "scenario 663 seed 2 rep 1: the stage took 120.5s, over its 120.0s"
    ]
    one = _swap(b, 665, 2, "B", exact_stage=_report(stop="wall_ceiling"))
    assert _item(_verdict(a, one), 5)["passed"]  # 11 of 12
    two = _swap(one, 665, 3, "B", exact_stage=_report(stop="unknown_base"))
    assert _item(_verdict(a, two), 5)["failures"] == [
        "scenario 665: 10 of 12 B runs stopped cleanly; the bar needs 11"
    ]
    assert _item(_verdict(a, b[:-1]), 5)["failures"] == ["no B seed was run twice"]
    drift = [*b[:-1], _run(663, 1, "B", repeat=2, board_digest="another")]
    assert _item(_verdict(a, drift), 5)["failures"] == [
        "(663, 'optimise_current', 1): 2 runs of one seed ended on 2 boards"
    ]


def test_h_item6_every_run_counts_and_both_arms_are_one_clean_build():
    """Mutations: drop error rows (as summarise does); accept an unproven before or after;
    pair only what both arms have; let A carry a stage report; skip each meta check; call a
    build git could not judge clean; accept two starting boards, a seed run twice in A, a set
    smaller or larger than the bar's, or files that differ in tuning, --stage-exact or Python."""
    a, b = _arms()
    error = _swap(b, 663, 2, "B", outcome="error", error="RuntimeError: boom")
    assert _item(_verdict(a, error), 6)["failures"] == [
        "B scenario 663 seed 2 rep 1: error RuntimeError: boom"
    ]
    unproven = [
        *b[:-1],
        _run(663, 1, "B", repeat=2, before={**_measure(BEFORE_KEY), "exact_t1": None}),
    ]
    assert _item(_verdict(a, unproven), 6)["failures"] == [
        "B scenario 663 seed 1 rep 2: exact counts before the run not proven"
    ]
    assert _item(_verdict(a[:-1], b), 6)["failures"] == [
        "(669, 'optimise_current', 12): run in one arm only"
    ]
    staged = _swap(a, 663, 2, "A", exact_stage=_report())
    assert _item(_verdict(staged, b), 6)["failures"] == [
        "A scenario 663 seed 2 rep 1: carries a stage report; arm A is today's optimiser"
    ]
    other_start = _swap(b, 663, 2, "B", before=_measure((0, 4, 12)))
    assert _item(_verdict(a, other_start), 6)["failures"] == [
        "(663, 'optimise_current', 2): the arms did not start from one board"
    ]
    other_greedy = _swap(b, 665, 2, "B", before=_measure(BEFORE_KEY, score=[1, *GREEDY[1:]]))
    assert _item(_verdict(a, other_greedy), 6)["failures"] == [
        "(665, 'optimise_current', 2): the arms did not start from one board"
    ]
    twice = [*a, _run(665, 7, "A", repeat=2)]
    assert _item(_verdict(twice, b), 6)["failures"] == [
        "(665, 'optimise_current', 7): run 2 times in arm A, which runs each seed once"
    ]
    # both arms agree on a smaller set, or on a larger one: neither is the bar's
    no_669 = [r for r in a if r["scenario_id"] != 669], [r for r in b if r["scenario_id"] != 669]
    failures = _item(_verdict(*no_669), 6)["failures"]
    assert len(failures) == 12 and failures[0] == (
        "(669, 'optimise_current', 1): in the bar's set, run in neither arm"
    )
    extra = [*a, _run(700, 1, "A")], [*b, _run(700, 1, "B")]
    assert _item(_verdict(*extra), 6)["failures"] == [
        "(700, 'optimise_current', 1): not in the bar's set"
    ]
    generate = _swap(a, 663, 2, "A", action="generate")
    assert (
        "A scenario 663 seed 2 rep 1: a generate run, not Optimise Current"
        in _item(_verdict(generate, b), 6)["failures"]
    )
    unclean = "not a clean build (dirty, or git could not say)"
    metas = [
        (
            "the runs are not from one build",
            [_meta("A")],
            [_meta("B", build={"commit": "def456", "dirty": False})],
        ),
        (unclean, [_meta("A", build={"commit": "abc123", "dirty": True})], [_meta("B")]),
        (unclean, [_meta("A")], [_meta("B", build={"commit": "abc123", "dirty": None})]),
        ("flags 'local', not production", [_meta("A", flags_mode="local")], [_meta("B")]),
        (f"arm A ran with {bar.SWITCH} on", [_meta("B", file="A.json")], [_meta("B")]),
        (
            f"arm B did not run with {bar.SWITCH} on in every file",
            [_meta("A")],
            [_meta("A", file="B.json")],
        ),
        ("the files differ in tuning", [_meta("A", tuning={"max_iterations": 3})], [_meta("B")]),
        ("the files differ in stage_exact", [_meta("A")], [_meta("B", stage_exact=True)]),
        ("the files differ in python", [_meta("A")], [_meta("B", python="3.12.1")]),
        (
            f"the files differ in 2 ways beyond {bar.SWITCH}",
            [_meta("A")],
            [
                _meta(
                    "B",
                    effective_settings={"TIMETABLE_CHAIN_TIME_LIMIT_SECONDS": 0, bar.SWITCH: True},
                )
            ],
        ),
    ]
    for message, meta_a, meta_b in metas:
        failures = _item(_verdict(a, b, meta_a, meta_b), 6)["failures"]
        assert len(failures) == 1 and message in failures[0], (message, failures)


def test_i_the_student_gate_metrics_are_the_runners():
    """The bar's student-gate names are the runner's own, in both score layouts: a regression
    at every gated position names each of them. Mutation: drop a name from the set."""
    from core.services.timetable_v2_runner import optimiser_student_outcome_regression

    named = set()
    for size in (9, 7):  # tiered, legacy
        result = {"baseline_score": [0] * size, "final_score": [1, 1, 1, 1] + [0] * (size - 4)}
        named |= {r["metric"] for r in optimiser_student_outcome_regression(result)["regressions"]}
    assert named == bar.STUDENT_GATE_METRICS


def test_j_one_arm_reports_the_headroom_and_the_stage_verdicts():
    """The baseline mode: per scenario how many runs end with an exact at-risk/T1/T2-over miss
    (item 1 needs 2 such scenarios), errors and unproven runs listed, and the --stage-exact
    verdicts summed, the bar's runs it lacks, and any run whose frozen sections moved (or
    whose record is unread). Mutations: count flexible misses as headroom; need 1 scenario;
    drop a run's tallies; skip the missing runs or a frozen move."""
    rows = [_run(663, k, "A", key=(0, 0, 0)) for k in (1, 2)]
    rows += [_run(665, 1, "A", key=(0, 0, 2)), _run(665, 2, "A", key=(0, 0, 0))]
    rows[0]["stage_exact_verdicts"] = {
        "search": {"better": 1, "same": 0, "worse": 0, "unknown": 0, "phantom": 0}
    }
    rows[3]["stage_exact_verdicts"] = {
        "search": {"better": 1, "same": 0, "worse": 0, "unknown": 0, "phantom": 0}
    }
    rows[2]["stage_exact_verdicts"] = {
        "search": {"better": 0, "same": 1, "worse": 0, "unknown": 0, "phantom": 1}
    }
    report = bar.one_arm(rows)
    assert report["headroom"]["scenarios_with_misses"] == [665] and not report["headroom"]["enough"]
    assert report["headroom"]["per_scenario"][665] == {"runs": 2, "missing": 1, "unread": 0}
    assert report["stage_verdicts"][665]["search"] == {
        "better": 1,
        "same": 1,
        "worse": 0,
        "unknown": 0,
        "phantom": 1,
    }
    assert report["stage_verdicts"][663]["search"]["better"] == 1
    rows.append(_run(666, 1, "A", key=(1, 0, 0), outcome="error", error="boom"))
    rows[1]["frozen"] = {"sections": ["LOCKED_S1"], "moved": ["LOCKED_S1"]}
    rows[2]["frozen"] = {"error": "boom"}
    report = bar.one_arm(rows)
    assert report["headroom"]["enough"] and report["errors"] == ["scenario 666 seed 1 rep 1"]
    assert len(report["missing"]) == 48 - 5 and (669, "optimise_current", 1) in report["missing"]
    assert report["frozen_moved"] == {
        "scenario 663 seed 2 rep 1": ["LOCKED_S1"],
        "scenario 665 seed 1 rep 1": None,
    }
    text = bar.render_one_arm(report)
    assert "headroom: 2 scenario(s)" in text and "enough for item 1" in text and "phantom" in text
    assert "missing from the bar's set 43" in text
    assert "frozen sections moved (or unread): scenario 663 seed 2 rep 1: ['LOCKED_S1']" in text


def _cells(text, first):
    """The cells of the gains-table line that starts with ``first``."""
    (line,) = [ln for ln in text.splitlines() if ln.split("  ")[0] == first]
    return re.split(r"\s{2,}", line.strip())


def test_l_the_gains_table_keeps_at_risk_and_required_seats_apart():
    """§7: per scenario and in all, the seats B gains over A by the exact count, at-risk and
    required (T1 + T2 over) in separate columns, flexible beside them, and a verdict line on
    whether B gained required seats. Mutations: read at-risk as required (or the reverse);
    subtract the wrong way; count a tie as fewer or more; let an unread pair add seats; leave a
    scenario out of all; call no change, or a net loss, a gain."""
    a = [
        _run(s, k, "A", key=(1, 2, 10) if s in (665, 666) else A_KEY)
        for s in SCENARIOS
        for k in SEEDS
    ]

    def arm_b(keys, over=None):
        """B: A's key except where ``keys`` names another; ``over`` replaces whole runs."""
        over = over or {}
        rows = [
            _run(s, k, "B", **over[s, k])
            if (s, k) in over
            else _run(s, k, "B", key=keys.get((s, k), (1, 2, 10) if s in (665, 666) else A_KEY))
            for s in SCENARIOS
            for k in SEEDS
        ]
        return [*rows, _run(663, 1, "B", key=A_KEY, repeat=2)]

    at_risk = {(665, k): (0, 2, 10) for k in (1, 2, 3)}  # one at-risk seat each, no required one
    trade = {(666, 1): (0, 2, 12)}  # one at-risk seat bought with two required seats
    keys = {**at_risk, **trade, **{(669, k): (0, 1, 8) for k in (1, 2, 3, 4)}}  # 3 required each
    keys[669, 5] = (0, 2, 11)  # one required seat lost
    over = {
        (663, 2): dict(after={**_measure(A_KEY), "exact_flexible": 1, "exact_total": 13}),
        (669, 12): dict(after={**_measure(A_KEY), "exact_required": None}),
    }
    b = arm_b(keys, over)
    report = _verdict(a, b)
    gain = report["gains"]

    def cell(seats=0, fewer=0, more=0, unread=0):
        return {"seats": seats, "fewer": fewer, "more": more, "unread": unread}

    assert gain["per_scenario"] == {
        663: {"pairs": 12, "at-risk": cell(), "required": cell(), "flexible": cell(2, 1)},
        665: {"pairs": 12, "at-risk": cell(3, 3), "required": cell(), "flexible": cell()},
        666: {"pairs": 12, "at-risk": cell(1, 1), "required": cell(-2, 0, 1), "flexible": cell()},
        669: {"pairs": 12, "at-risk": cell(), "required": cell(11, 4, 1, 1), "flexible": cell()},
    }
    assert gain["all"] == {
        "pairs": 48,
        "at-risk": cell(4, 4),
        "required": cell(9, 4, 2, 1),
        "flexible": cell(2, 1),
    }
    text = bar.render(report)
    assert (
        "required seats (T1 + T2 over): GAINED, 9 net: B leaves fewer unseated in 4 pair(s)"
        " (scenario(s) [669]) and more in 2; 1 pair(s) unread"
    ) in text.splitlines()
    assert _cells(text, "669") == ["669", "12", "4/1/7", "0 [0/0]", "+11 [4/1] 1 unread", "0 [0/0]"]
    assert _cells(text, "666") == ["666", "12", "1/0/11", "+1 [1/0]", "-2 [0/1]", "0 [0/0]"]
    assert _cells(text, "all") == [
        "all",
        "48",
        "8/1/39",
        "+4 [4/0]",
        "+9 [4/2] 1 unread",
        "+2 [1/0]",
    ]
    # at-risk seats alone are no required seat, and neither is a net loss
    text = bar.render(_verdict(a, arm_b(at_risk)))
    assert (
        "required seats (T1 + T2 over): NONE GAINED: B leaves fewer unseated in 0 pair(s) and"
        " more in 0"
    ) in text.splitlines()
    assert "price per exact required seat: no required seat gained" in text.splitlines()
    assert (
        "required seats (T1 + T2 over): NONE GAINED, net -2: B leaves fewer unseated in 0 pair(s)"
        " and more in 1"
    ) in bar.render(_verdict(a, arm_b({**at_risk, **trade}))).splitlines()


def test_m_the_price_counts_every_seat_and_no_idle_minutes_where_no_teacher_works():
    """O10 on boards with no teacher assigned (665, 666 and 669 locally): their 0 idle minutes
    measure nothing, so their pairs count in the seats and the gap price but never in the idle
    price. Mutations: read those 0 minutes as a price; leave such a pair out of the seats; divide
    by every seat, not the measured ones; price a pair where B lost required seats."""
    a, b = _arms()  # B gains one T1 seat on seeds 1-10 of each scenario: +100 gap, +10 idle

    def no_teachers(rows):
        quiet = {"teacher_working_days": 0, "teacher_idle_minutes": 0}
        return [
            r if r["scenario_id"] == 663 else {**r, "after": {**r["after"], **quiet}} for r in rows
        ]

    report = _verdict(no_teachers(a), no_teachers(b))
    assert report["price_per_seat"] == {
        "pairs": 40,
        "seats": 40,
        "gap_seats": 40,
        "gap_minutes_per_seat_median": 100,
        "gap_minutes_per_seat_pooled": 100,
        "idle_seats": 10,
        "idle_minutes_per_seat_median": 10,
        "idle_minutes_per_seat_pooled": 10,
    }
    assert (
        "price per exact required seat (40 seats in 40 pairs): student gap 100.0 min (median;"
        " pooled 100.0); teacher idle 10.0 min (median; pooled 10.0) over 10 of the 40 seats"
    ) in bar.render(report).splitlines()
    # only 669 gains, where no teacher works: 1 seat on seeds 1-4 and 2 on seeds 5-11, each for
    # 100 more gap minutes (100 or 50 a seat); seed 12 loses a seat, which has no price
    only_669 = [
        _run(s, k, "B", key=(B_KEY if k <= 4 else (0, 0, 10)) if s == 669 else A_KEY)
        for s in SCENARIOS
        for k in SEEDS
    ]
    only_669 = _swap(only_669, 669, 12, "B", after=_measure((0, 3, 10), gap=5000))
    report = _verdict(no_teachers(a), no_teachers(only_669))
    assert report["price_per_seat"] == {
        "pairs": 11,
        "seats": 18,
        "gap_seats": 18,
        "gap_minutes_per_seat_median": 50,
        "gap_minutes_per_seat_pooled": pytest.approx(1100 / 18),
        "idle_seats": 0,
        "idle_minutes_per_seat_median": None,
        "idle_minutes_per_seat_pooled": None,
    }
    assert (
        "price per exact required seat (18 seats in 11 pairs): student gap 50.0 min (median;"
        " pooled 61.1); teacher idle not measured: no teacher assigned on those boards (or"
        " unread)"
    ) in bar.render(report).splitlines()


def test_n_the_idle_price_reads_either_arms_teachers_and_an_unread_gap_is_named():
    """O10's edges. A pair joins the idle price when either arm has a teacher at work (a bool
    is no day count), and a gap that no pair measures is named, never priced. Mutations:
    ``or`` -> ``and``; read only A's teachers, or only B's; ``> 0`` -> ``>= 0``; count True as
    a working day; price an unread gap; drop the unread-gap label."""
    key = (669, "optimise_current", 1)

    def pair(days_a, days_b):
        a, b = _run(669, 1, "A"), _run(669, 1, "B")  # B gains one T1 seat: +100 gap, +10 idle
        a["after"]["teacher_working_days"] = days_a
        b["after"]["teacher_working_days"] = days_b
        return key, a, b

    assert bar.price_per_seat([pair(8, 0), pair(0, 8), pair(0, 0), pair(True, True)]) == {
        "pairs": 4,
        "seats": 4,
        "gap_seats": 4,
        "gap_minutes_per_seat_median": 100,
        "gap_minutes_per_seat_pooled": 100,
        "idle_seats": 2,
        "idle_minutes_per_seat_median": 10,
        "idle_minutes_per_seat_pooled": 10,
    }
    a, b = _arms()  # B gains one T1 seat on seeds 1-10 of each scenario
    unread = [{**r, "after": {**r["after"], "student_gap_minutes": None}} for r in b]
    report = _verdict(a, unread)
    price = report["price_per_seat"]
    assert (price["seats"], price["gap_seats"], price["idle_seats"]) == (40, 0, 40)
    assert price["gap_minutes_per_seat_median"] is None
    assert price["gap_minutes_per_seat_pooled"] is None
    assert (
        "price per exact required seat (40 seats in 40 pairs): student gap unread; teacher idle"
        " 10.0 min (median; pooled 10.0)"
    ) in bar.render(report).splitlines()


def test_k_the_command_reads_files_and_globs_and_needs_no_database(tmp_path):
    """Mutations: read one file per arm only; drop the glob; accept a pattern matching nothing;
    read a file named twice; glob an existing name; exit 0 on a FAIL verdict."""
    a, b = _arms()
    for arm, rows, meta in (("a", a, _meta("A")), ("b", b, _meta("B"))):
        for scenario in SCENARIOS:
            payload = {"meta": meta, "rows": [r for r in rows if r["scenario_id"] == scenario]}
            (tmp_path / f"{arm}-{scenario}.json").write_text(json.dumps(payload), encoding="utf-8")
    out, verdict = io.StringIO(), tmp_path / "verdict.json"
    call_command(
        "bench_timetable",
        compare=True,
        arm_a=[str(tmp_path / "a-*.json")],
        arm_b=[str(tmp_path / f"b-{s}.json") for s in SCENARIOS],
        json_path=str(verdict),
        stdout=out,
        stderr=io.StringIO(),
    )
    assert out.getvalue().startswith("VERDICT: PASS — 48 pairs")
    assert json.loads(verdict.read_text(encoding="utf-8"))["passed"] is True
    out = io.StringIO()
    call_command(
        "bench_timetable", compare=True, arm_a=[str(tmp_path / "a-66[35].json")], stdout=out
    )
    assert "24 runs" in out.getvalue() and "headroom" in out.getvalue()
    with pytest.raises(CommandError, match="matches no file"):
        call_command("bench_timetable", compare=True, arm_a=[str(tmp_path / "z-*.json")])
    with pytest.raises(CommandError, match="named twice"):
        call_command(
            "bench_timetable",
            compare=True,
            arm_a=[str(tmp_path / "a-*.json"), str(tmp_path / "a-663.json")],
        )
    literal = tmp_path / "a[663].json"  # an existing file is read as named
    literal.write_text((tmp_path / "a-663.json").read_text(encoding="utf-8"), encoding="utf-8")
    out = io.StringIO()
    call_command("bench_timetable", compare=True, arm_a=[str(literal)], stdout=out)
    assert out.getvalue().startswith("12 runs")
    # a FAIL verdict is written and printed, then the command fails
    ties = tmp_path / "ties.json"
    tied = [_run(s, k, "B", key=A_KEY) for s in SCENARIOS for k in SEEDS]
    tied.append(_run(663, 1, "B", key=A_KEY, repeat=2))
    ties.write_text(json.dumps({"meta": _meta("B"), "rows": tied}), encoding="utf-8")
    out, verdict = io.StringIO(), tmp_path / "fail.json"
    with pytest.raises(CommandError, match="the pass bar is not met: 1 proven gain"):
        call_command(
            "bench_timetable",
            compare=True,
            arm_a=[str(tmp_path / "a-*.json")],
            arm_b=[str(ties)],
            json_path=str(verdict),
            stdout=out,
            stderr=io.StringIO(),
        )
    assert out.getvalue().startswith("VERDICT: FAIL — 48 pairs")
    assert json.loads(verdict.read_text(encoding="utf-8"))["passed"] is False
    (tmp_path / "junk.json").write_text("[]", encoding="utf-8")
    with pytest.raises(CommandError, match="not a bench_timetable --json result"):
        call_command("bench_timetable", compare=True, arm_a=[str(tmp_path / "junk.json")])
