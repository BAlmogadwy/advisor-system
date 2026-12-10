"""Optimise Current with its exact seat stage (docs/EXACT-OPTIMISE-DOR.md §4.1, §4.4, §6).

On the bench's English access incident board (STAT103 S2 inside the English window), with the
optimiser's search stood in for: off, the stage starts from the saved board and moves S2 out
of the window, and the run saves that board; the bench, measuring the saved board on its own,
counts what the stage proved. With the switch as it ships (off) nothing loads the stage and
the run is the one recorded from today's Optimise, with the real search too. A stage that takes
nothing leaves the run exactly as with the switch off, whatever it did to the board in memory;
it starts from the board today's rule would save (the search's, or the saved board when the
search is not kept); and a stage board the week-closure guard refuses is undone, every report
field the save wrote put back, and today's decision runs on the board the stage was given.
"""

from __future__ import annotations

import copy
import dataclasses
import sys

import pytest
from django.db import transaction

from core.services import section_teacher_assignment as teacher_assignment
from core.services import timetable_benchmark as bench
from core.services import timetable_exact_optimise as teo
from core.services import timetable_local_search_v2 as local_search
from core.services import timetable_optimizer_v2 as optimiser
from tests.test_bench_timetable import TUNING, _incident_board, flags  # noqa: F401 (a fixture)

STAGE_MODULE = "core.services.timetable_exact_optimise"
STAT_S2 = "STAT103::PRINCIPLES_OF_PROBABILITY_AND_STATISTICS_S2"
MATH = "MATH243::LINEAR_ALGEBRA_I_S1"
EXACT = {"high_risk": "exact_high_risk", "t1": "exact_t1", "t2_over": "exact_t2_over"}

# The bench tests' flags: the instructor rules, the priority, the day-off policy, compaction.
pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("flags")]


def _meetings(sections):
    return {
        sid: tuple((m.day, m.start_min, m.end_min) for m in section.meetings)
        for sid, section in sections.items()
    }


def _no_search(monkeypatch):
    monkeypatch.setattr(
        local_search, "diagnostic_driven_local_search", lambda **kw: kw["best_candidate"]
    )


def _search_that_moves_math(monkeypatch, *, kept):
    """A search that moves MATH243's first meeting to Sunday in memory; the run keeps it, or
    does not (the optimiser's ``stage_is_better`` stood in for, as the bench's tests do)."""

    def search(**kwargs):
        sections = kwargs["sections_by_id"]
        section = sections[MATH]
        first = dataclasses.replace(section.meetings[0], day=0)
        sections[MATH] = dataclasses.replace(section, meetings=[first, *section.meetings[1:]])
        return dataclasses.replace(kwargs["best_candidate"])

    monkeypatch.setattr(local_search, "diagnostic_driven_local_search", search)
    monkeypatch.setattr(
        optimiser,
        "stage_is_better",
        (lambda out, inp: out is not inp) if kept else (lambda *a: False),
    )


SEARCHES = {
    "real": lambda _monkeypatch: None,
    "off": _no_search,
    "kept": lambda mp: _search_that_moves_math(mp, kept=True),
    "not kept": lambda mp: _search_that_moves_math(mp, kept=False),
}


@pytest.fixture
def saves(monkeypatch):
    """Every board the optimiser saves, as it hands it to the save."""
    seen = []
    real = optimiser.persist_section_states_to_scenario

    def persist(scenario_id, sections_by_id, *args, **kwargs):
        seen.append(_meetings(sections_by_id))
        return real(scenario_id, sections_by_id, *args, **kwargs)

    monkeypatch.setattr(optimiser, "persist_section_states_to_scenario", persist)
    return seen


def _run(sc, monkeypatch, settings, *, stage):
    """One measured run (``bench.run_once``, undone after), and the optimiser's own result.
    ``stage``: the switch (None: as it ships)."""
    if stage is not None:
        settings.TIMETABLE_EXACT_OPTIMISE = stage
    results = []
    real = bench._run_engine

    def engine(*args, **kwargs):
        results.append(real(*args, **kwargs))
        return results[-1]

    monkeypatch.setattr(bench, "_run_engine", engine)
    try:
        row = bench.run_once(sc, "optimise_current", seed=3, tuning=TUNING)
    finally:
        monkeypatch.setattr(bench, "_run_engine", real)
    (result,) = results
    return row, result


def _same_run(off, on):
    """Two runs that ended on the same board with the same measures and decisions."""
    row_off, result_off = off
    row_on, result_on = on
    for key in ("outcome", "board_digest", "after", "blocking_reasons", "stages_dropped"):
        assert row_on[key] == row_off[key], key
    for key in ("final_score", "persist_result", "meeting_sync", "decision_trace"):
        assert result_on.get(key) == result_off.get(key), key
    iterations = "stage_iterations"
    assert result_on["stage_telemetry"][iterations] == result_off["stage_telemetry"][iterations]


# Today's Optimise on the incident board, recorded from 3b06326 (master before the stage) and
# reproduced in a second process: the outcome, the saved board, the score and the save, the
# stages that ran. The real search clears the incident itself; with the search stood in for
# (``off``) the English access repair does. Both boards are proven to seat everyone.
TODAY_TRACE = ["reinstate_required", "search"]
TODAY_REPAIRS = [
    "teacher_swap",
    "cap_repair",
    "clash_repair",
    "english_access_repair",
    "compaction",
    "recovery",
    "teacher_final",
]
RECORDED_TODAY = {
    "real": {
        "outcome": "kept",
        "digest": "e49ab0979de4",
        "final_score": [0, 0, 0, 0, 0, 0, 0, 6000, 0],
        "persist": {"action": "updated_in_place", "skipped": 11, "updated": 4},
        "trace": [*TODAY_TRACE, "persist", "rooming", *TODAY_REPAIRS],
    },
    "off": {
        "outcome": "kept",
        "digest": "ca4d484c102c",
        "final_score": [0, 0, 0, 28, 2385, 3, 5, 0, 0],
        "persist": {"action": "no_change"},
        "trace": [*TODAY_TRACE, *TODAY_REPAIRS],
    },
}


@pytest.mark.parametrize("search", ["real", "off"])
def test_with_the_switch_off_optimise_is_today_s_and_never_loads_the_stage(
    settings, monkeypatch, search
):
    """The switch as it ships (off): Optimise never loads (so never calls) the stage, and the
    run is the one recorded from today's Optimise. The bench's own row (it loads every stage
    it times, the stage too) records the same stages as today. Mutations: take the snapshots
    or run the stage with the switch off; a change of today's acceptance that shows on this
    board. (An import of the stage at the top of the optimiser runs when this file loads it;
    ``test_no_engine_module_loads_the_exact_family`` refuses one.)"""
    from core.services.timetable_run_seed import seeded_timetable_run
    from core.services.timetable_v2_runner import run_v2_optimisation_guarded

    SEARCHES[search](monkeypatch)
    recorded = RECORDED_TODAY[search]
    sc = _incident_board()
    tuning = {key: value for key, value in TUNING.items() if key in bench.DEFAULT_TUNING}
    monkeypatch.delitem(sys.modules, STAGE_MODULE, raising=False)
    with transaction.atomic():
        with seeded_timetable_run(3):
            result = run_v2_optimisation_guarded(sc, mode="current", **tuning)
        loaded = STAGE_MODULE in sys.modules
        digest = bench.digest_of(bench.board_slots(sc))
        after = bench.safe_measure(sc)
        transaction.set_rollback(True)
    assert not loaded and "exact_stage" not in result
    assert not [s for s in result["repeatability"]["searches"] if s["stage"] == teo.STAGE]
    assert set(after[key] for key in (*EXACT.values(), "exact_flexible")) == {0}
    assert {
        "outcome": bench._outcome(result),
        "digest": digest,
        "final_score": result["final_score"],
        "persist": result["persist_result"],
    } == {key: recorded[key] for key in ("outcome", "digest", "final_score", "persist")}

    row, bench_result = _run(sc, monkeypatch, settings, stage=None)
    assert (row["error"], row["blocking_reasons"], row["stages_dropped"]) == (None, [], [])
    assert (row["board_digest"], bench_result["final_score"]) == (digest, result["final_score"])
    assert [c["stage"] for c in row["stage_trace"]] == recorded["trace"]


def test_the_stage_takes_its_move_and_the_run_saves_it(settings, monkeypatch, saves):
    """The saved board is the stage's (STAT103 S2 out of the English window), carried forward:
    the score the student gate reads is the stage board's, the run is kept with nothing
    blocking, and the bench's own proof of the saved board is the stage's last proof.
    Mutations: drop the overlay of the score; save the board the stage was given."""
    _no_search(monkeypatch)
    sc = _incident_board()
    off = _run(sc, monkeypatch, settings, stage=False)
    saves.clear()
    row, result = _run(sc, monkeypatch, settings, stage=True)
    stage = result["exact_stage"]
    assert (stage["start"], stage["stop"]) == ("baseline", teo.CONVERGED)
    assert [m["section"] for m in stage["moves"]] == [STAT_S2]
    assert stage["before"]["t2_over"] > 0 and stage["after"]["required"] == 0
    assert (row["outcome"], row["blocking_reasons"], row["stages_dropped"]) == ("kept", [], [])
    assert {goal: row["after"][key] for goal, key in EXACT.items()} == {
        goal: stage["after"][goal] for goal in EXACT
    }
    # What the student gate reads (``optimiser_student_outcome_regression``).
    gated = result.get("score_before_instructor_passes") or result["final_score"]
    assert gated == stage["greedy_after"]
    assert result["persist_result"]["action"] == "updated_in_place"
    (saved,) = saves
    assert (
        saved[STAT_S2]
        != _meetings({s.section_id: s for s in optimiser.build_section_states_for_scenario(sc)})[
            STAT_S2
        ]
    )
    assert row["board_digest"] != off[0]["board_digest"]  # the English repair does it otherwise


def _scrambling_stage(monkeypatch, seen):
    """The stage, stood in for: it records what it was given, moves every section a day
    later in memory, and keeps nothing (as a stage that dropped its moves)."""

    def stage(**kwargs):
        sections = kwargs["sections_by_id"]
        seen.append((kwargs["start"], _meetings(sections)))
        for sid, section in list(sections.items()):
            later = [dataclasses.replace(m, day=(m.day + 1) % 5) for m in section.meetings]
            sections[sid] = dataclasses.replace(section, meetings=later)
        return teo.ExactStageOutcome({"stop": "error", "moves": []})

    monkeypatch.setattr(teo, "run_exact_seat_stage", stage)


@pytest.mark.parametrize("search", ["real", "off", "kept", "not kept"])
def test_a_stage_that_keeps_nothing_leaves_the_run_as_with_the_switch_off(
    settings,
    monkeypatch,
    saves,
    search,
):
    """Whatever it did to the board in memory, and whichever board it started from: it starts
    from the board today's rule would save, and the run is the switch-off run. Mutations:
    skip the restore after the stage; start from the searched board when it was not kept."""
    SEARCHES[search](monkeypatch)
    sc = _incident_board()
    saved_board = _meetings(
        {s.section_id: s for s in optimiser.build_section_states_for_scenario(sc)}
    )
    off = _run(sc, monkeypatch, settings, stage=False)
    saved_off = list(saves)
    saves.clear()
    seen = []
    _scrambling_stage(monkeypatch, seen)
    on = _run(sc, monkeypatch, settings, stage=True)
    _same_run(off, on)
    assert saves == saved_off
    ((start, given),) = seen
    if search == "kept":
        assert start == "search" and given[MATH][0][0] == 0 and given != saved_board
    elif search == "real":
        assert start == "search" and given != saved_board
    else:
        assert start == "baseline" and given == saved_board


def test_the_report_fields_an_undone_save_wrote_are_put_back():
    """As ``_persist_search`` writes them: the persist record, the rooming trace (in place),
    the rooming telemetry (added to in place) and the meeting sync. The incident board's
    rooming writes no trace, so the run tests cannot see a trace kept by reference.
    Mutations: keep the trace or the telemetry by reference; leave the meeting sync."""
    result = {
        "persist_result": None,
        "decision_trace": {"A_S1": "search"},
        "stage_telemetry": {
            "stage_ms": {"rooming_repair": 5},
            "stage_iterations": {"rooming_repair": 1},
        },
    }
    before = copy.deepcopy(result)
    saved = optimiser._persist_report_fields(result)
    result["persist_result"] = {"action": "updated_in_place", "updated": 1, "skipped": 0}
    result["decision_trace"]["A_S1"] = "rooming"
    result["decision_trace"]["B_S1"] = "rooming"
    result["stage_telemetry"]["stage_ms"]["rooming_repair"] += 7
    result["stage_telemetry"]["stage_iterations"]["rooming_repair"] += 2
    result["meeting_sync"] = {"sections": 1, "written": 2}
    optimiser._restore_persist_report_fields(result, saved)
    assert result == before


BREACH = {"label": "a stand-in breach", "sections": []}


def _week_closure_refuses_saves(monkeypatch, refuse=1):
    """The guard, stood in for: the optimiser's first ``refuse`` saves (the stage's board
    first) are written in a savepoint, rolled back and reported breached, as the real guard
    does; every later save and every other stage it guards is judged as it is."""
    real = teacher_assignment.run_stage_under_week_closure
    saves = []

    def guard(scenario_id, stage, *, score=()):
        if getattr(stage, "__name__", "") != "_persist_search":
            return real(scenario_id, stage, score=score)
        saves.append(score)
        if len(saves) > refuse:
            return real(scenario_id, stage, score=score)
        with transaction.atomic():
            stage()
            transaction.set_rollback(True)
        return None, dict(BREACH)

    monkeypatch.setattr(teacher_assignment, "run_stage_under_week_closure", guard)
    return saves


@pytest.mark.parametrize("search, kept", [("off", "baseline"), ("kept", "search")])
def test_a_stage_board_the_week_closure_refuses_is_undone_and_today_decides(
    settings,
    monkeypatch,
    saves,
    search,
    kept,
):
    """The stage's breach is its own (never a dropped search: no second try), every report
    field the undone save wrote is put back, and today's decision runs on the board the stage
    was given: the run is the switch-off run. Mutations: restore the stage's input board only
    in the report; leave the rooming telemetry of the undone save; record the breach as the
    search's."""
    SEARCHES[search](monkeypatch)
    sc = _incident_board()
    original = _meetings({s.section_id: s for s in optimiser.build_section_states_for_scenario(sc)})
    off = _run(sc, monkeypatch, settings, stage=False)
    saved_off = list(saves)
    saves.clear()
    calls = _week_closure_refuses_saves(monkeypatch)
    on = _run(sc, monkeypatch, settings, stage=True)
    row, result = on
    assert result["exact_stage"]["moves"] and len(calls) == 1 + (search == "kept")
    # The stage's board was written (and undone), STAT103 S2 moved from the board the stage
    # was given; then the run saves what it saves with the switch off.
    given = saved_off[0] if saved_off else original
    assert saves[0][STAT_S2] != given[STAT_S2] and saves[1:] == saved_off
    assert result["exact_stage"]["week_closure"] == {"breach": BREACH, "kept": kept}
    assert result["week_closure_dropped"] == [{"stage": "exact_seats", **BREACH}]
    assert "second_try" not in result and "search_reverted_by_week_closure" not in result
    row_off, _result_off = off
    assert row["stages_dropped"] == ["exact_seats"] and row_off["stages_dropped"] == []
    _same_run(
        (dict(row_off, stages_dropped=row["stages_dropped"]), off[1]),
        (row, {k: v for k, v in result.items() if k != "week_closure_dropped"}),
    )


def test_when_the_search_board_breaches_too_the_run_keeps_the_baseline(
    settings,
    monkeypatch,
    saves,
):
    """The stage's board breaches and is undone; the searched board, saved next as with the
    switch off, breaches too and is today's drop. The run is the switch-off run whose search
    board breaches, with the stage's breach recorded first. Mutations: report the stage's
    breach as kept on the search; skip today's save after the stage's breach."""
    SEARCHES["kept"](monkeypatch)
    sc = _incident_board()
    real_guard = teacher_assignment.run_stage_under_week_closure
    _week_closure_refuses_saves(monkeypatch)
    off = _run(sc, monkeypatch, settings, stage=False)
    saved_off = list(saves)
    saves.clear()
    monkeypatch.setattr(teacher_assignment, "run_stage_under_week_closure", real_guard)
    calls = _week_closure_refuses_saves(monkeypatch, refuse=2)
    row, result = _run(sc, monkeypatch, settings, stage=True)
    row_off, result_off = off
    assert result["exact_stage"]["moves"] and len(calls) >= 2
    assert result_off["search_reverted_by_week_closure"] == BREACH
    assert result["exact_stage"]["week_closure"] == {"breach": BREACH, "kept": "baseline"}
    assert result["week_closure_dropped"] == [
        {"stage": "exact_seats", **BREACH},
        {"stage": "search", **BREACH},
    ]
    assert result_off["week_closure_dropped"] == [{"stage": "search", **BREACH}]
    assert saves[0][STAT_S2] != saved_off[0][STAT_S2] and saves[1:] == saved_off
    assert row["stages_dropped"] == ["exact_seats", "search"]
    assert row_off["stages_dropped"] == ["search"]
    _same_run(
        (dict(row_off, stages_dropped=row["stages_dropped"]), result_off),
        (row, {k: v for k, v in result.items() if k != "week_closure_dropped"}),
    )


def _share_with_another_scenario(sc, section_id):
    """Places the section's first meeting on another scenario's board too: an external
    section, which ``build_locked_section_ids_for_scenario`` freezes."""
    from core.models import DeliveryBoard, SectionPlacement, TimetableScenario

    course_key, section = section_id.rsplit("_", 1)
    placement = (
        SectionPlacement.objects.filter(
            board__scenario_id=sc,
            term_section__course_key=course_key,
            term_section__section=section,
        )
        .order_by("pk")
        .first()
    )
    other = TimetableScenario.objects.create(
        academic_year="1448", term="1", name="External", gender="M", programs=["AI"]
    )
    board = DeliveryBoard.objects.create(
        scenario=other, label="External", nominal_term=1, program="AI"
    )
    SectionPlacement.objects.create(
        board=board,
        term_section=placement.term_section,
        day=placement.day,
        start_time=placement.start_time,
        end_time=placement.end_time,
        room=placement.room,
    )


def test_an_external_section_never_moves_in_the_stage(settings, monkeypatch, saves):
    """The optimiser hands the stage the run's frozen set, as it hands the search: with
    STAT103 S2 also placed on another scenario's board (external, so frozen), the stage never
    moves it, though without the share its move is the stage's one move (above). Mutations:
    hand the stage no frozen set; drop the frozen ids from the stage's candidates."""
    _no_search(monkeypatch)
    sc = _incident_board()
    original = _meetings({s.section_id: s for s in optimiser.build_section_states_for_scenario(sc)})
    _share_with_another_scenario(sc, STAT_S2)
    assert STAT_S2 in optimiser.build_locked_section_ids_for_scenario(sc)
    _row, result = _run(sc, monkeypatch, settings, stage=True)
    stage = result["exact_stage"]
    assert stage["start"] == "baseline" and stage["stop"] in (teo.CONVERGED, teo.MOVE_LIMIT)
    assert STAT_S2 not in [m["section"] for m in stage["moves"]], stage["moves"]
    assert all(board[STAT_S2] == original[STAT_S2] for board in saves)
