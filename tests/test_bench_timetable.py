"""The timetable benchmark: a run is measured, then undone; the database copy rule holds.

``bench_timetable`` / ``core.services.timetable_benchmark`` measure Generate and Optimise
Current with the project's own evaluators and report keys. These tests pin the parts a
benchmark can silently get wrong: the guard that keeps it off the repository's database, the
rollback that makes repeats start from the same board, the per-stage recorder (time, "did it
change the board", no double counting, always restored), and the summary over repeats.

The engine itself is the one the week-closure tests use (a small board with one teacher).
"""

from __future__ import annotations

import dataclasses
import io
import json
import os
import sys
import time
import types
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.management.commands import bench_timetable
from core.models import SectionPlacement
from core.services import timetable_benchmark as bench
from tests.one_teacher_support import FLAG_ON
from tests.test_one_teacher_day_off_policy import RUN, _enrol
from tests.test_week_closure_guard import _board, _locked_but_x, _x_day

WEDNESDAY, WED_AFTER_P4 = 3, (555, 630)  # the optimiser's day index; 09:15-10:30
TUNING = {
    "max_iterations": RUN["max_iterations"],
    "run_chain": RUN["run_chain"],
    "run_cpsat": RUN["run_cpsat"],
    "max_chain_iterations": RUN["max_chain_iterations"],
}


@pytest.fixture
def flags(settings):
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    settings.TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED = True
    settings.TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY = True
    settings.TIMETABLE_INSTRUCTOR_COMPACTION_ENABLED = True
    settings.TIMETABLE_INSTRUCTOR_COMPACTION_TIME_BUDGET_SECONDS = 5
    settings.TIMETABLE_SECONDARY_RECOVERY_ENABLED = False
    return settings


def _fixture_board():
    sc, _teacher, x = _board()
    _enrol(sc, x)
    _locked_but_x(sc, x)
    return sc, x


def _search_that_moves_x(monkeypatch, x: str) -> None:
    """The optimiser's search, with a stand-in that moves X to Wednesday after P4 and is
    accepted, so the run really writes to the board."""
    from core.services import timetable_local_search_v2, timetable_optimizer_v2

    real = timetable_local_search_v2.diagnostic_driven_local_search

    def search(**kwargs):
        out = real(**kwargs)
        moved = kwargs["sections_by_id"][f"{x}_S1"]
        meeting = dataclasses.replace(
            moved.meetings[0], day=WEDNESDAY, start_min=WED_AFTER_P4[0], end_min=WED_AFTER_P4[1]
        )
        kwargs["sections_by_id"][f"{x}_S1"] = dataclasses.replace(moved, meetings=(meeting,))
        return dataclasses.replace(out)

    monkeypatch.setattr(timetable_local_search_v2, "diagnostic_driven_local_search", search)
    monkeypatch.setattr(timetable_optimizer_v2, "stage_is_better", lambda out, inp: out is not inp)


# ── the database guard ─────────────────────────────────────────────────────


def test_a_the_repository_database_is_refused_even_through_a_hard_link(tmp_path, settings):
    repo = tmp_path / "repo"
    repo.mkdir()
    real = repo / "db.sqlite3"
    real.write_bytes(b"")
    settings.BASE_DIR = repo
    with pytest.raises(CommandError, match="repository's db.sqlite3"):
        bench_timetable.point_default_database_at(str(real))
    try:
        os.link(real, tmp_path / "alias.sqlite3")
    except OSError:  # a filesystem without hard links
        pytest.skip("no hard links here")
    with pytest.raises(CommandError, match="repository's db.sqlite3"):
        bench_timetable.point_default_database_at(str(tmp_path / "alias.sqlite3"))


def test_a2_a_main_checkout_database_is_refused_from_a_worktree(tmp_path, settings):
    """A worktree has no db.sqlite3 of its own; the real one sits in the main checkout."""
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    real = main / "db.sqlite3"
    real.write_bytes(b"")
    work = tmp_path / "work"
    work.mkdir()
    (work / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n", encoding="utf-8")
    settings.BASE_DIR = work
    with pytest.raises(CommandError, match="repository's db.sqlite3"):
        bench_timetable.point_default_database_at(str(real))
    # and a db.sqlite3 next to a manage.py is a repository database whichever checkout it is
    other = tmp_path / "other"
    other.mkdir()
    (other / "manage.py").write_text("", encoding="utf-8")
    (other / "db.sqlite3").write_bytes(b"")
    with pytest.raises(CommandError, match="next to a manage.py"):
        bench_timetable.point_default_database_at(str(other / "db.sqlite3"))


def test_a2b_a_relative_gitdir_is_read_against_the_worktree(tmp_path, settings):
    """Newer git writes the worktree's gitdir relative to the worktree."""
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    real = main / "db.sqlite3"
    real.write_bytes(b"")
    work = tmp_path / "work"
    work.mkdir()
    (work / ".git").write_text("gitdir: ../main/.git/worktrees/wt" + chr(10), encoding="utf-8")
    settings.BASE_DIR = work
    assert real.resolve() in [p.resolve() for p in bench_timetable._repository_databases()]
    with pytest.raises(CommandError, match="repository's db.sqlite3"):
        bench_timetable.point_default_database_at(str(real))


def test_a2c_the_repository_databases_side_files_are_refused_in_every_spelling(
    tmp_path, settings, monkeypatch
):
    """SQLite's -wal, -shm and -journal files are part of the live database: opening one as
    a database would write beside the repository's own. Each is refused like the database:
    this checkout's, the settings' default (whatever its name), the main checkout's from a
    worktree, through a hard link, a '..' path, a relative path, and (Windows) backslashes
    and another case; and next to a manage.py. Mutation: guard the database file only."""
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    work = tmp_path / "work"
    (work / "core").mkdir(parents=True)
    (work / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n", encoding="utf-8")
    live = tmp_path / "live-data.sqlite3"
    settings.BASE_DIR = work
    monkeypatch.setitem(settings.DATABASES["default"], "NAME", str(live))
    side = []
    for database in (work / "db.sqlite3", main / "db.sqlite3", live):
        database.write_bytes(b"")
        for suffix in ("-wal", "-shm", "-journal"):
            path = database.with_name(database.name + suffix)
            path.write_bytes(b"")
            side.append(path)
    refused = "repository's db.sqlite3"
    monkeypatch.chdir(work)
    for path in side:
        (path.parent / "core").mkdir(exist_ok=True)
        spellings = [str(path), str(path.parent / "core" / ".." / path.name)]
        if path.parent == work:
            spellings.append(os.path.relpath(path))
        if os.name == "nt":
            spellings += [str(path).replace("/", "\\"), str(path).upper()]
        for spelling in spellings:
            with pytest.raises(CommandError, match=refused):
                bench_timetable.point_default_database_at(spelling)
    try:
        os.link(main / "db.sqlite3-wal", tmp_path / "alias.sqlite3")
    except OSError:
        pass  # a filesystem without hard links
    else:
        with pytest.raises(CommandError, match=refused):
            bench_timetable.point_default_database_at(str(tmp_path / "alias.sqlite3"))
    other = tmp_path / "other"
    other.mkdir()
    (other / "manage.py").write_text("", encoding="utf-8")
    for name in ("db.sqlite3-wal", "db.sqlite3-shm", "db.sqlite3-journal"):
        (other / name).write_bytes(b"")
        with pytest.raises(CommandError, match="next to a manage.py"):
            bench_timetable.point_default_database_at(str(other / name))


def test_a3_a_missing_file_is_refused_and_the_command_stops_before_running(tmp_path):
    with pytest.raises(CommandError, match="not an existing file"):
        call_command("bench_timetable", database=str(tmp_path / "nope.sqlite3"), scenarios=[1])


# ── flags ──────────────────────────────────────────────────────────────────


def test_b_production_flags_are_the_timetable_values_render_yaml_sets():
    flags = bench.production_flags()
    assert flags["TIMETABLE_ONE_TEACHER_PER_SECTION"] is True
    assert flags["TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY"] is True
    assert flags["TIMETABLE_INSTRUCTOR_AVAILABILITY"] is True
    assert isinstance(flags["TIMETABLE_CPSAT_WORKERS"], int)
    assert flags["TIMETABLE_WORKSPACE_JSON_GZIP"] is False
    assert all(key.startswith("TIMETABLE_") for key in flags)
    assert "DJANGO_SECRET_KEY" not in flags


def test_b2_overrides_are_typed_and_a_malformed_one_is_refused():
    assert bench.parse_overrides(["A=true", "B=3", "C=2.5", "D=x"]) == {
        "A": True,
        "B": 3,
        "C": 2.5,
        "D": "x",
    }
    with pytest.raises(ValueError):
        bench.parse_overrides(["no-equals-sign"])


# ── the stage recorder ─────────────────────────────────────────────────────


@pytest.fixture
def fake_stages(monkeypatch):
    module = types.ModuleType("bench_fake_stages")
    monkeypatch.setitem(sys.modules, "bench_fake_stages", module)

    def improving(*, best_candidate):
        return types.SimpleNamespace(lexicographic_score=(0, 1))

    def idle(*, best_candidate):
        return best_candidate

    def outer():
        return sys.modules["bench_fake_stages"].inner()  # through the module, as the engine does

    def inner():
        return "inner"

    def boom():
        raise RuntimeError("stage failed")

    def slow():
        time.sleep(0.05)

    module.improving, module.idle, module.outer, module.inner, module.boom, module.slow = (
        improving,
        idle,
        outer,
        inner,
        boom,
        slow,
    )
    monkeypatch.setattr(
        bench,
        "STAGE_FUNCTIONS",
        (
            ("bench_fake_stages", "improving", "search", "score"),
            ("bench_fake_stages", "idle", "chain", "score"),
            ("bench_fake_stages", "outer", "outer", "time"),
            ("bench_fake_stages", "inner", "inner", "time"),
            ("bench_fake_stages", "boom", "boom", "time"),
            ("bench_fake_stages", "slow", "slow", "time"),
        ),
    )
    return module


@pytest.mark.django_db
def test_c_the_recorder_times_each_stage_and_says_whether_it_changed_the_board(fake_stages):
    candidate = types.SimpleNamespace(lexicographic_score=(0, 5))
    with bench.StageRecorder(1) as recorder:
        assert fake_stages.improving(best_candidate=candidate).lexicographic_score == (0, 1)
        assert fake_stages.idle(best_candidate=candidate) is candidate
    totals = recorder.totals()
    assert totals["search"]["changed"] is True
    assert totals["chain"]["changed"] is False  # ran, changed nothing
    assert totals["search"]["calls"] == totals["chain"]["calls"] == 1
    with bench.StageRecorder(1) as slow:
        fake_stages.slow()
    assert slow.totals()["slow"]["seconds"] >= 0.04  # the stage's own time is what is reported


@pytest.mark.django_db
def test_c2_a_stage_inside_another_is_not_counted_twice_and_a_timed_only_stage_is_not_judged(
    fake_stages,
):
    with bench.StageRecorder(1) as recorder:
        assert fake_stages.outer() == "inner"
    totals = recorder.totals()
    assert set(totals) == {"outer"}
    assert totals["outer"]["changed"] is None  # timed only: neither changed nor not


@pytest.mark.django_db
def test_c3_every_function_is_restored_even_when_a_stage_raises(fake_stages):
    originals = {name: getattr(fake_stages, name) for name in ("improving", "idle", "boom")}
    from core.services import timetable_v2_runner

    swap = timetable_v2_runner._RunTeachers.swap
    with pytest.raises(RuntimeError, match="stage failed"):
        with bench.StageRecorder(1) as recorder:
            assert fake_stages.boom is not originals["boom"]  # patched inside
            fake_stages.boom()
    assert recorder.calls[-1]["stage"] == "boom" and recorder.calls[-1]["changed"] is None
    for name, original in originals.items():
        assert getattr(fake_stages, name) is original
    assert timetable_v2_runner._RunTeachers.swap is swap


@pytest.mark.django_db
def test_c4_a_probe_that_fails_never_reaches_the_engine_or_blinds_later_stages(fake_stages):
    """A stage whose input the probe cannot read still runs, returns what it returns, and is
    timed (not judged); the recorder is not left 'inside' that stage."""
    with bench.StageRecorder(1) as recorder:
        # no `lexicographic_score` on the input: the "score" probe raises before the call
        assert fake_stages.idle(best_candidate=object()) is not None
        assert fake_stages.outer() == "inner"  # a later stage is still recorded
    totals = recorder.totals()
    assert totals["chain"]["calls"] == 1 and totals["chain"]["changed"] is None
    assert "outer" in totals


def test_c5_every_instrumented_stage_exists_on_the_real_modules():
    """A renamed engine stage must fail here, not silently drop out of the timings."""
    import importlib

    from core.services import timetable_v2_runner

    for module_name, attribute, stage, _probe in bench.STAGE_FUNCTIONS:
        assert hasattr(importlib.import_module(module_name), attribute), (stage, attribute)
    for method, stage, _mode in bench.TEACHER_STAGES:
        assert hasattr(timetable_v2_runner._RunTeachers, method), (stage, method)


# ── one run on a real board ────────────────────────────────────────────────


@pytest.mark.django_db
def test_d_a_run_is_measured_and_the_database_is_left_as_it_was(flags, monkeypatch):
    sc, x = _fixture_board()
    _search_that_moves_x(monkeypatch, x)
    day_before = _x_day(sc, x)
    placements_before = sorted(
        SectionPlacement.objects.filter(board__scenario=sc).values_list("id", "day", "start_time")
    )

    row = bench.run_once(sc.id, "optimise_current", seed=7, tuning=TUNING, repeat=2)

    assert row["scenario_id"] == sc.id and row["action"] == "optimise_current"
    assert row["repeat"] == 2 and row["seed"] == 7
    assert row["error"] is None and row["outcome"] in ("kept", "rolled_back")
    assert row["flags"]["one_teacher_per_section"] is True
    # the run really wrote (a meeting moved) ... and the benchmark undid it
    assert row["board_changed"] is True and row["meetings_moved"] >= 1
    assert _x_day(sc, x) == day_before
    assert (
        sorted(
            SectionPlacement.objects.filter(board__scenario=sc).values_list(
                "id", "day", "start_time"
            )
        )
        == placements_before
    )
    assert row["rolled_back_to_saved_board"] is True
    # the stage columns are filled from the run itself
    assert row["stage_calls"]["search"] == 1
    assert row["stage_seconds"]["search"] >= 0
    # a board stage that wrote says so, one that found nothing to do says that too
    assert row["stage_changed"]["persist"] is True
    assert row["stage_changed"]["clash_repair"] is False
    assert row["stage_applied"]["local_search_ran"] is True
    assert row["wall_seconds"] >= sum(row["stage_seconds"].values()) - 0.01
    # before/after are the project's own evaluator on the stored board
    before = row["before"]
    assert before["measurable"] is True and before["students"] == 3
    assert before["placed_meetings"] == 5 and before["teachers"] == 1
    assert before["required_sections_missing"] == 0
    assert row["delta"]["teacher_working_days"] == (
        row["after"]["teacher_working_days"] - before["teacher_working_days"]
    )


@pytest.mark.django_db
def test_d2_teacher_numbers_are_the_projects_instructor_schedule_metrics(flags):
    from core.services import section_teacher_assignment as sta
    from core.services.timetable_optimisation_policy import instructor_schedule_metrics
    from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

    sc, _x = _fixture_board()
    measured = bench.measure_board(sc.id)
    expected = instructor_schedule_metrics(
        build_section_states_for_scenario(sc.id), sta.load_assignment(sc.id).v2_map()
    )
    assert measured["teacher_working_days"] == expected["working_days"]
    assert measured["teacher_idle_minutes"] == expected["idle_minutes"]
    assert measured["teachers_on_five_days"] == sum(
        1 for days in expected["working_days_by_instructor"].values() if days >= 5
    )


@pytest.mark.django_db
def test_d3_a_rolled_back_run_is_reported_with_its_blocking_reasons(flags, monkeypatch):
    from core.services import timetable_v2_runner

    sc, x = _fixture_board()
    _search_that_moves_x(monkeypatch, x)
    real = timetable_v2_runner.optimiser_student_outcome_regression

    def blocked(result):
        out = real(result)
        return {
            "blocked": True,
            "regressions": [*out["regressions"], {"metric": "bench_forced", "label": "forced"}],
        }

    monkeypatch.setattr(timetable_v2_runner, "optimiser_student_outcome_regression", blocked)
    row = bench.run_once(sc.id, "optimise_current", seed=1, tuning=TUNING)
    assert row["outcome"] == "rolled_back"
    assert "bench_forced" in row["blocking_reasons"]
    assert row["persist_action"] == "rolled_back_safety_regression"
    assert "rolled_back [" in bench.render_table([row])


@pytest.mark.django_db
def test_d4_an_engine_exception_is_a_row_not_a_crash_and_still_rolls_back(flags, monkeypatch):
    from core.services import timetable_v2_runner

    sc, x = _fixture_board()
    placements_before = SectionPlacement.objects.filter(board__scenario=sc).count()

    def explode(*args, **kwargs):
        SectionPlacement.objects.filter(board__scenario=sc).delete()  # written, THEN fails
        raise RuntimeError("engine blew up")

    monkeypatch.setattr(timetable_v2_runner, "run_v2_optimisation_guarded", explode)
    row = bench.run_once(sc.id, "optimise_current", seed=1, tuning=TUNING)
    assert row["outcome"] == "error" and "engine blew up" in row["error"]
    assert row["rolled_back_to_saved_board"] is None  # an error row makes no such claim
    assert SectionPlacement.objects.filter(board__scenario=sc).count() == placements_before


@pytest.mark.django_db
def test_d3b_hard_clashes_do_not_count_an_instructor_clash_twice(flags, monkeypatch):
    """The scenario-wide instructor count already includes the per-board ones."""
    from core.services import timetable_workspace

    sc, _x = _fixture_board()
    real = timetable_workspace.compute_scenario_safety_summary

    def summary(scenario_id, **kwargs):
        return {
            **real(scenario_id, **kwargs),
            "same_board_conflicts": {
                "overlaps": 9,
                "same_course_overlaps": 1,
                "instructors": 3,
                "rooms": 2,
            },
            "instructor_clashes_scenario": 4,
        }

    monkeypatch.setattr(timetable_workspace, "compute_scenario_safety_summary", summary)
    measured = bench.measure_board(sc.id)
    assert measured["hard_clashes"] == 1 + 2 + 4  # not 1 + 2 + 3 + 4
    assert measured["hard_clash_parts"]["instructor_clashes"] == 3


@pytest.mark.django_db
def test_d4b_a_board_the_evaluators_cannot_read_still_gets_its_engine_run(flags, monkeypatch):
    """A scenario that raises while being measured (IncompletePolicyPattern) is a measured-nothing
    row with the reason, and the engine's own outcome is still reported."""
    sc, x = _fixture_board()
    _search_that_moves_x(monkeypatch, x)

    def unreadable(scenario_id):
        raise ValueError("English board copies must each use the same complete weekly pattern")

    monkeypatch.setattr(bench, "measure_board", unreadable)
    row = bench.run_once(sc.id, "optimise_current", seed=1, tuning=TUNING)
    assert (
        row["before"]["measurable"] is False
        and "English board copies" in row["before"]["errors"][0]
    )
    assert row["after"]["measurable"] is False
    assert row["outcome"] in ("kept", "rolled_back")  # the engine ran
    assert row["stage_calls"]["search"] == 1
    assert row["delta"]["unresolved_students"] is None


@pytest.mark.django_db
def test_d5_generate_starts_from_an_empty_board_and_the_copy_is_unchanged(flags, monkeypatch):
    from core.services import timetable_v2_runner

    sc, _x = _fixture_board()
    placements_before = sorted(
        SectionPlacement.objects.filter(board__scenario=sc).values_list("id", "day", "start_time")
    )
    seen: list[tuple[str, int]] = []
    real = timetable_v2_runner.run_v2_optimisation_guarded

    def spy(scenario_id, **kwargs):
        seen.append((kwargs["mode"], SectionPlacement.objects.filter(board__scenario=sc).count()))
        return real(scenario_id, **kwargs)

    monkeypatch.setattr(timetable_v2_runner, "run_v2_optimisation_guarded", spy)
    row = bench.run_once(sc.id, "generate", seed=3, tuning=TUNING)
    assert row["outcome"] in ("kept", "rolled_back"), row.get("error")  # the engine really ran
    bench.run_once(sc.id, "optimise_current", seed=3, tuning=TUNING)
    # Generate hands the engine an empty board in "full" mode; Optimise Current the stored one
    assert seen == [("full", 0), ("current", 5)]
    assert row["action"] == "generate"
    assert row["before"]["placed_meetings"] == 5  # the stored board, measured before clearing
    assert (
        sorted(
            SectionPlacement.objects.filter(board__scenario=sc).values_list(
                "id", "day", "start_time"
            )
        )
        == placements_before
    )
    with pytest.raises(ValueError):
        bench.run_once(sc.id, "bogus", seed=1)


@pytest.mark.django_db
def test_d6_the_scheduler_comparison_row_goes_through_the_bridge_and_is_undone(flags, monkeypatch):
    import scheduler.bridge as bridge

    sc, _x = _fixture_board()
    calls: list[dict] = []

    def fake_build(scenario_id, **kwargs):
        from core.models import TermSection

        calls.append(
            {
                **kwargs,
                "scenario_id": scenario_id,
                "placed": SectionPlacement.objects.count(),
                "sections": TermSection.objects.filter(scenario_id=scenario_id).count(),
            }
        )
        SectionPlacement.objects.filter(board__scenario=sc).delete()  # it rebuilds the week
        return {"engine": "scheduler"}

    monkeypatch.setattr(bridge, "build_into_scenario", fake_build)
    row = bench.run_once(
        sc.id,
        "scheduler_generate",
        seed=5,
        tuning={"scheduler_seconds": 2.0, "scheduler_runs": 1, **TUNING},
    )
    (call,) = calls
    assert call["placed"] == 0 and call["seed"] == 5  # a fresh board; the run's seed
    assert call["sections"] == 0  # a new scaffold has no sections for the bridge to collide with
    assert isinstance(call["meeting_patterns"], dict) and call["meeting_patterns"]  # the budget's
    assert call["seconds"] == 2.0 and call["runs"] == 1
    assert call["gender"] == "M" and call["programs"]  # the scenario's own cohort
    assert row["action"] == "scheduler_generate" and row["outcome"] == "kept"
    assert row["after"]["placed_meetings"] == 0 and row["before"]["placed_meetings"] == 5
    assert row["rolled_back_to_saved_board"] is True
    assert "scheduler_generate" in bench.ALL_ACTIONS and "scheduler_generate" not in bench.ACTIONS


# ── the summary over repeats ───────────────────────────────────────────────


def _row(repeat, outcome, unresolved, wall, score, search_changed, *, dropped=()):
    return {
        "scenario_id": 5,
        "action": "optimise_current",
        "repeat": repeat,
        "outcome": outcome,
        "blocking_reasons": ["instructor_working_days"] if outcome == "rolled_back" else [],
        "stages_dropped": list(dropped),
        "second_try": {"kept": "first", "second_outcome": "not_better"} if repeat == 3 else None,
        "wall_seconds": wall,
        "meetings_moved": repeat,
        "before": {"score": [9], "unresolved_students": 10},
        "after": {"score": score, "unresolved_students": unresolved, "student_gap_minutes": 100},
        "stage_seconds": {"search": wall / 2, "chain": 4.0},
        "stage_changed": {"search": search_changed, "chain": False},
    }


def test_e_the_summary_reports_the_spread_not_one_number():
    rows = [
        _row(1, "kept", 2, 10.0, [1], True),
        _row(2, "kept", 4, 30.0, [2], True),
        _row(3, "rolled_back", 10, 20.0, [9], False, dropped=["search"]),
        {**_row(4, "error", 999, 999.0, [], False), "second_try": None},  # restored board
    ]
    (entry,) = bench.summarise(rows)
    assert entry["runs"] == 4 and entry["outcomes"] == {"kept": 2, "rolled_back": 1, "error": 1}
    assert entry["spread"]["unresolved_students"] == {"min": 2, "median": 4, "max": 10, "n": 3}
    assert entry["spread"]["wall_seconds"]["median"] == 20.0
    assert entry["runs_with_stage_dropped"] == 1 and entry["runs_with_second_try"] == 1
    assert entry["blocking_reasons"] == ["instructor_working_days"]
    assert entry["distinct_final_scores"] == 3  # no two of the three runs ended alike
    assert entry["stages"]["search"]["runs_changed"] == 2
    assert entry["stages"]["chain"]["runs_changed"] == 0  # ran in every run, changed nothing
    assert entry["stages"]["chain"]["runs_judged"] == 4  # stage tallies keep the errored run
    assert "chain" in bench.render_stage_table([entry])


# ── the command ────────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_f_the_command_runs_the_repeats_and_writes_json(flags, monkeypatch, tmp_path, capsys):
    sc, x = _fixture_board()
    _search_that_moves_x(monkeypatch, x)
    # the real command repoints the connection at a copy; here the test database stays put
    monkeypatch.setattr(bench_timetable, "point_default_database_at", lambda path: Path(path))
    out = tmp_path / "out.json"
    call_command(
        "bench_timetable",
        database=str(tmp_path / "copy.sqlite3"),
        scenarios=[sc.id],
        action="optimise_current",
        flags="local",
        repeats=2,
        vary_seed=True,
        seed=10,
        max_iterations=3,
        max_chain_iterations=2,
        no_chain=True,
        no_cpsat=True,
        json_path=str(out),
    )
    shown = capsys.readouterr().out
    assert "optimise_current" in shown and "search" in shown
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [row["seed"] for row in data["rows"]] == [10, 11]  # --vary-seed: seed + repeat
    assert [row["repeat"] for row in data["rows"]] == [1, 2]
    assert data["summary"][0]["runs"] == 2
    assert data["meta"]["tuning"]["run_chain"] is False and data["meta"]["flags_mode"] == "local"
    assert data["meta"]["effective_flags"]["one_teacher_per_section"] is True
    # every TIMETABLE_* setting in force is recorded, not only the ones render.yaml names
    settings_in_force = data["meta"]["effective_settings"]
    assert settings_in_force["TIMETABLE_ONE_TEACHER_PER_SECTION"] is True
    assert "TIMETABLE_INSTRUCTOR_DAILY_CAP" in settings_in_force
    # the teaching-time rules flag is covered by this dump, not by a named read of its own
    assert isinstance(settings_in_force["TIMETABLE_INSTRUCTOR_AVAILABILITY"], bool)
    assert set(data["meta"]["effective_flags"]) == {
        "one_teacher_per_section",
        "day_off_policy",
        "instructor_priority",
        "tiered_objective",
    }
    assert _x_day(sc, x) == "SUN"  # both repeats were undone
    # production flags are render.yaml's, applied to the run; --set wins over them
    call_command(
        "bench_timetable",
        database=str(tmp_path / "copy.sqlite3"),
        scenarios=[sc.id],
        flags="production",
        overrides=["TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY=false"],
        max_iterations=3,
        no_chain=True,
        no_cpsat=True,
        json_path=str(out),
    )
    meta = json.loads(out.read_text(encoding="utf-8"))["meta"]
    assert meta["flags"]["TIMETABLE_ONE_TEACHER_PER_SECTION"] is True  # from render.yaml
    assert meta["flags"]["TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY"] is False  # the override
    assert meta["effective_flags"]["day_off_policy"] is False
    assert meta["stage_exact"] is False
    with pytest.raises(CommandError, match="--repeats"):
        call_command(
            "bench_timetable", database=str(tmp_path / "c.sqlite3"), scenarios=[1], repeats=0
        )
    with pytest.raises(CommandError, match="--scenarios"):
        call_command("bench_timetable", database=str(tmp_path / "c.sqlite3"))


# ── English access and the rule fields (docs/ENGLISH-ACCESS-DOR.md, bench item 9) ──

#: What measure_board returned at 5a642c6 (the commit before these fields), recorded from that
#: commit's module on the incident board below under the ``flags`` fixture, with the rule off
#: and on alike. The board measure must still return exactly this, in this key order, with the
#: new fields only appended.
MEASURE_AT_5A642C6 = {
    "measurable": True,
    "errors": [],
    "placed_meetings": 15,
    "sections": 6,
    "students": 89,
    "score": [0, 0, 0, 28, 2385, 3, 5, 0, 0],
    "unresolved_students": 31,
    "student_gap_minutes": 2025,
    "student_assigned_clashes": 0,
    "cross_board_conflicts": 0,
    "hard_clashes": 0,
    "hard_clash_parts": {
        "same_course_overlaps": 0,
        "instructor_clashes": 0,
        "room_clashes": 0,
        "instructor_clashes_scenario": 0,
    },
    "required_sections_missing": 0,
    "teachers": 1,
    "teacher_working_days": 2,
    "teacher_idle_minutes": 0,
    "teachers_on_five_days": 0,
}
NEW_FIELDS = (
    "english_access_violations",
    "english_blocked_students",
    "english_time_unseated",
    "english_unresolved_by_course",
    "english_capacity_short",
    "instructor_overloads",
    "availability_violations",
)
#: The proven-best seat counts (``timetable_exact_seating``), appended after NEW_FIELDS.
EXACT_FIELDS = ("exact_high_risk", "exact_required", "exact_total")
#: The exact key's split (docs/EXACT-OPTIMISE-DOR.md PR-A), appended after EXACT_FIELDS, and
#: the panel's room counts after them.
EXACT_SPLIT_FIELDS = ("exact_t1", "exact_t2_over", "exact_flexible")
ROOM_FIELDS = ("room_missing", "room_shortages")
RESULT_FIELDS_AT_5A642C6 = {
    "outcome",
    "error",
    "blocking_reasons",
    "stages_dropped",
    "repeatable",
    "search_stops",
    "second_try",
    "persist_action",
    "engine_seconds",
    "reported_baseline_score",
    "reported_final_score",
    "candidate_final_score",
    "stage_applied",
}


def _incident_board(rename: str | None = None) -> int:
    """The English access incident (ENG 2 x 50 both PM; STAT103 one teacher, S2 inside the
    English window; 77 shared students), built by ``bench_english_fixture`` on the test DB."""
    import io

    from core.management.commands import bench_timetable as command
    from tests.test_bench_english_fixture import source_scenario

    real = command.point_default_database_at
    command.point_default_database_at = lambda path: Path(path)
    try:
        out = io.StringIO()
        call_command(
            "bench_english_fixture",
            database="copy.sqlite3",
            from_scenario=source_scenario().pk,
            shape="incident",
            rename=rename,
            stdout=out,
            stderr=io.StringIO(),
        )
    finally:
        command.point_default_database_at = real
    return int(out.getvalue().strip())


def _seating(scenario_id: int):
    """The evaluator's own seating of the stored board, judged independently of the bench."""
    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
    from core.services.timetable_flags import is_tiered_objective_enabled
    from core.services.timetable_optimizer_v2 import (
        build_course_rigidity_for_scenario,
        build_course_tier_map_for_scenario,
        build_section_states_for_scenario,
        build_student_profiles_for_scenario,
    )

    sections = build_section_states_for_scenario(scenario_id)
    evaluation = evaluate_generated_timetable_candidate(
        candidate_id="independent",
        generated_sections=sections,
        student_profiles=build_student_profiles_for_scenario(scenario_id),
        course_rigidity=build_course_rigidity_for_scenario(scenario_id),
        # the tiers order the seating, as measure_board passes them
        course_tiers=build_course_tier_map_for_scenario(scenario_id)
        if is_tiered_objective_enabled()
        else None,
    )
    return sections, evaluation


ENG102 = "ENG102::ENGLISH_LANGUAGE_SKILLS_II"
ENG101 = "ENG101::ENGLISH_LANGUAGE_SKILLS_I"
STAT103 = "STAT103::PRINCIPLES_OF_PROBABILITY_AND_STATISTICS"


def _reasons(evaluation) -> dict[tuple[str, str], int]:
    """``{(course, seating reason): students}`` of every request the seating left unresolved."""
    out: dict[tuple[str, str], int] = {}
    for state in evaluation.assignment_states.values():
        for course, why in state.unresolved_courses.items():
            key = (course, getattr(why, "reason", why))
            out[key] = out.get(key, 0) + 1
    return out


@pytest.mark.django_db
@pytest.mark.parametrize("rename", [None, "ENG101"])
def test_g_the_board_measure_reports_english_access_overloads_and_availability(flags, rename):
    """Pins each new field to its source: V and B from the evaluator's band (rule on),
    E_time from the band, unresolved English students from the evaluator's own seating,
    capacity short, the evaluator's overload count. Identical for ENG101 and ENG102.
    E_time is 31: the seating loses 31 STAT103 students, every one ``mixed_blockers`` (S1
    full, S2 inside their English section's hours), and phase 1e counts such a co-course
    loss. No English student is lost (100 PM seats for 81).
    Mutations: read V from another key; count every unresolved course; drop the overloads."""
    from core.services import timetable_english_access as ea

    sc = _incident_board(rename)
    english = (
        "ENG102::ENGLISH_LANGUAGE_SKILLS_II"
        if rename is None
        else "ENG101::ENGLISH_LANGUAGE_SKILLS_I"
    )
    measured = bench.measure_board(sc)
    assert measured["measurable"] is True and measured["errors"] == []
    sections, evaluation = _seating(sc)
    assert _reasons(evaluation) == {(STAT103, "mixed_blockers"): 31}
    band = evaluation.quality_score["english_access"]
    assert measured["english_access_violations"] == band["violations"] == 27
    assert measured["english_blocked_students"] == band["blocked_students"] == 0
    assert measured["english_time_unseated"] == band["time_unseated"] == 31
    assert measured["english_time_unseated"] == ea.english_time_unseated(
        evaluation.assignment_states, sections
    )
    unseated = sum(
        1 for s in evaluation.assignment_states.values() if english in s.unresolved_courses
    )
    assert unseated == 0
    assert measured["english_unresolved_by_course"] == {english: unseated}
    assert measured["english_capacity_short"] == {english: 0}
    assert measured["instructor_overloads"] == 0 and measured["availability_violations"] == 0
    # the STAT103 teacher has two sessions on MON and on WED: a cap of 1 is broken twice
    flags.TIMETABLE_INSTRUCTOR_DAILY_CAP = 1
    assert bench.measure_board(sc)["instructor_overloads"] == 2
    # 81 English students on 2 x 50 seats are no capacity loss; on 2 x 30 they are 21 short
    from core.models import ScenarioSectionBudget

    ScenarioSectionBudget.objects.filter(scenario_id=sc, course_key=english).update(
        max_per_section=30
    )
    assert bench.measure_board(sc)["english_capacity_short"] == {english: 21}


@pytest.mark.django_db
def test_g2_with_the_rule_off_the_board_is_measured_alike_and_the_old_keys_are_unchanged(
    flags,
):
    """FLAG-OFF IDENTITY. With TIMETABLE_ENGLISH_ACCESS_RULE off the evaluator carries no
    band; the bench measures the same V, B, E_time from the stored board and the demand rows
    (the control arm of a comparison is measured), and every key measure_board returned at
    5a642c6 is returned exactly as then, in the same order, the new fields appended after.
    Mutations: skip the board path when the band is absent (V None); measure with the
    profiles' demand under the rule's flag; reorder or rewrite an old key."""
    sc = _incident_board()
    on = bench.measure_board(sc)
    flags.TIMETABLE_ENGLISH_ACCESS_RULE = False
    _sections, evaluation = _seating(sc)
    assert "english_access" not in evaluation.quality_score  # the board path is the one read
    off = bench.measure_board(sc)
    assert list(off) == [
        *MEASURE_AT_5A642C6,
        *NEW_FIELDS,
        *EXACT_FIELDS,
        *EXACT_SPLIT_FIELDS,
        *ROOM_FIELDS,
    ]
    assert {key: off[key] for key in MEASURE_AT_5A642C6} == MEASURE_AT_5A642C6
    assert repr({key: off[key] for key in MEASURE_AT_5A642C6}) == repr(MEASURE_AT_5A642C6)
    assert {key: off[key] for key in NEW_FIELDS} == {key: on[key] for key in NEW_FIELDS}
    assert off["english_access_violations"] == 27
    assert off["english_time_unseated"] == 31  # the control arm's E_time, read, not a 0
    assert {key: on[key] for key in MEASURE_AT_5A642C6} == MEASURE_AT_5A642C6


@pytest.mark.django_db
def test_g3_a_field_that_cannot_be_read_is_none_with_its_reason_never_a_lost_board(
    flags, monkeypatch
):
    """Pins the isolation of the new fields: an English measure or an availability read that
    raises leaves every other key measured. Mutation: let the error escape measure_board."""
    sc = _incident_board()

    def boom(*args, **kwargs):
        raise RuntimeError("unreadable")

    monkeypatch.setattr(bench, "english_access_fields", boom)
    monkeypatch.setattr(bench, "availability_reading", boom)
    measured = bench.measure_board(sc)
    assert measured["measurable"] is True
    assert {key: measured[key] for key in MEASURE_AT_5A642C6 if key != "errors"} == {
        key: value for key, value in MEASURE_AT_5A642C6.items() if key != "errors"
    }
    assert all(measured[key] is None for key in NEW_FIELDS if key != "instructor_overloads")
    assert measured["errors"] == [
        "english access: RuntimeError: unreadable",
        "availability: RuntimeError: unreadable",
    ]


def test_g4_availability_is_the_persisted_board_report_and_no_rule_is_zero(monkeypatch):
    """Pins the reading of ``scenario_instructor_availability_report``: its count when it
    checked, 0 when no rule binds a teacher, None when the read failed (never a clean board).
    Mutations: 0 for a failed read; ignore ``checked``."""
    from core.services import timetable_instructor_availability_report as report_module

    answers = iter(
        [
            {"checked": True, "count": 3, "rows": []},
            {"checked": False, "count": 0, "reason": "no_rules"},
            {"checked": False, "count": 0, "reason": "report_error"},
        ]
    )
    monkeypatch.setattr(
        report_module, "scenario_instructor_availability_report", lambda sid: next(answers)
    )
    assert [bench.availability_violations(1) for _ in range(3)] == [3, 0, None]
    answers = iter(
        [
            {"checked": True, "count": 3, "rows": []},
            {"checked": False, "count": 0, "reason": "no_rules"},
            {"checked": False, "count": 0, "reason": "report_error"},
            {"checked": False, "count": 0},
        ]
    )
    assert [bench.availability_reading(1) for _ in range(4)] == [
        (3, None),
        (0, None),
        (None, "report_error"),
        (None, "unchecked"),
    ]


def _without_english_sections(scenario_id: int) -> None:
    from core.models import TermSection

    TermSection.objects.filter(scenario_id=scenario_id, course_key=ENG102).delete()


def _english101_demand_without_a_section(scenario_id: int, students: int) -> None:
    """``students`` of the STAT103-only students also need ENG101, which has no section."""
    from core.models import ScenarioStudentCourseRequest
    from tests.test_bench_english_fixture import ENGLISH_ONLY, FIRST_STUDENT, SHARED

    first = FIRST_STUDENT + SHARED + ENGLISH_ONLY
    for sid in range(first, first + students):
        ScenarioStudentCourseRequest.objects.create(
            scenario_id=scenario_id, student_id=sid, course_key=ENG101, course_code="ENG101"
        )


@pytest.mark.django_db
def test_g5_english_losses_are_counted_alike_with_the_rule_off_and_on(flags):
    """Pins E_time and the English unresolved count on boards where the seating LOSES English
    students, with exact non-zero numbers in BOTH arms (the rule-off control arm is read from
    the board, never a 0):

    * ENG102 on 2 x 30 seats for its 81 students: the seating loses 21 ENG102 students, every
      one ``mixed_blockers`` (one section full, the other inside the hours of their STAT103
      S2), and 10 STAT103 students the same way: E_time 31, V 10, capacity short 21;
    * ENG101, which 3 students need and which has no section at all: its key carries its
      whole demand (3, reason ``no_sections``), no capacity short (no section);
    * with no ENG102 section either (no band even with the rule on): ENG102 carries its whole
      demand, 81, and nothing is a time loss.

    Mutations: X01 (rule-off E_time read as 0), X05 (only ``all_clash`` English losses
    counted), X09 (the English courses taken from the placed sections)."""
    sc = _incident_board()
    from core.models import ScenarioSectionBudget

    ScenarioSectionBudget.objects.filter(scenario_id=sc, course_key=ENG102).update(
        max_per_section=30
    )
    _english101_demand_without_a_section(sc, 3)
    reasons = {
        (ENG102, "mixed_blockers"): 21,
        (STAT103, "mixed_blockers"): 10,
        (ENG101, "no_sections"): 3,
    }
    expected = {
        "english_access_violations": 10,
        "english_blocked_students": 0,
        "english_time_unseated": 31,
        "english_unresolved_by_course": {ENG101: 3, ENG102: 21},
        "english_capacity_short": {ENG102: 21},
    }
    for rule in (True, False):
        flags.TIMETABLE_ENGLISH_ACCESS_RULE = rule
        _sections, evaluation = _seating(sc)
        assert ("english_access" in evaluation.quality_score) is rule  # off: the board path
        assert _reasons(evaluation) == reasons
        measured = bench.measure_board(sc)
        assert measured["errors"] == []
        assert {key: measured[key] for key in expected} == expected, rule

    _without_english_sections(sc)
    for rule in (True, False):
        flags.TIMETABLE_ENGLISH_ACCESS_RULE = rule
        _sections, evaluation = _seating(sc)
        assert "english_access" not in evaluation.quality_score  # no English section placed
        assert _reasons(evaluation) == {(ENG102, "no_sections"): 81, (ENG101, "no_sections"): 3}
        measured = bench.measure_board(sc)
        assert {key: measured[key] for key in expected} == {
            "english_access_violations": 0,
            "english_blocked_students": 0,
            "english_time_unseated": 0,
            "english_unresolved_by_course": {ENG101: 3, ENG102: 81},
            "english_capacity_short": {},
        }, rule


@pytest.mark.django_db
def test_g6_an_unreadable_teacher_map_or_availability_report_is_none_with_its_reason(
    flags, monkeypatch
):
    """Pins two reads that fail INSIDE the project's own code, not in the bench:

    * the availability report never raises (a failure is its ``checked: False`` with reason
      ``report_error``): the field is None and ``availability: report_error`` is in errors;
    * an unreadable teacher map: ``instructor_overloads`` is None (the evaluator counts no
      overload without a map, which would read as a clean board), with its reason.

    Mutations: X02 (overloads read when the map failed); the report's reason dropped; a
    failed report read as 0."""
    from core.services import timetable_instructor_availability_report as report_module
    from core.services import timetable_optimizer_v2

    sc = _incident_board()
    flags.TIMETABLE_INSTRUCTOR_DAILY_CAP = 1  # the one STAT103 teacher is over it twice
    measured = bench.measure_board(sc)
    assert (measured["instructor_overloads"], measured["availability_violations"]) == (2, 0)
    assert measured["errors"] == []

    def boom(*args, **kwargs):
        raise RuntimeError("unreadable")

    with monkeypatch.context() as patch:
        patch.setattr(report_module, "availability_for", boom)
        measured = bench.measure_board(sc)
    assert measured["availability_violations"] is None
    assert measured["errors"] == ["availability: report_error"]
    assert (measured["instructor_overloads"], measured["english_access_violations"]) == (2, 27)

    with monkeypatch.context() as patch:
        patch.setattr(timetable_optimizer_v2, "build_section_instructor_map_for_scenario", boom)
        measured = bench.measure_board(sc)
    assert measured["measurable"] is True
    assert measured["instructor_overloads"] is None
    assert measured["errors"] == ["teacher map: RuntimeError: unreadable"]
    assert (measured["availability_violations"], measured["english_access_violations"]) == (
        0,
        27,
    )


def test_h_delta_and_spread_keys_carry_the_new_fields_per_course_for_mappings():
    """Pins DELTA_KEYS/_SPREAD_KEYS and the per-course arithmetic of the mapping fields.
    Mutations: drop a field from either tuple; subtract mappings key-blind."""
    for key in NEW_FIELDS:
        assert key in bench.DELTA_KEYS and key in bench._SPREAD_KEYS
    assert bench.DELTA_KEYS[:8] == (
        "unresolved_students",
        "student_gap_minutes",
        "cross_board_conflicts",
        "hard_clashes",
        "required_sections_missing",
        "teacher_working_days",
        "teacher_idle_minutes",
        "teachers_on_five_days",
    )
    before = {
        "english_access_violations": 27,
        "english_unresolved_by_course": {"ENG102::X": 5, "ENG101::Y": 1},
        "english_capacity_short": {"ENG102::X": 0},
    }
    after = {
        "english_access_violations": 0,
        "english_unresolved_by_course": {"ENG102::X": 2, "ENG101::Y": 1},
        "english_capacity_short": {"ENG101::Y": 4},
    }
    assert bench._delta(before, after, "english_access_violations") == -27
    assert bench._delta(before, after, "english_unresolved_by_course") == {
        "ENG101::Y": 0,
        "ENG102::X": -3,
    }
    assert bench._delta(before, after, "english_capacity_short") == {
        "ENG101::Y": None,
        "ENG102::X": None,
    }
    assert bench._delta(before, {}, "english_access_violations") is None
    rows = [
        {
            **_row(1, "kept", 2, 10.0, [1], True),
            "after": {"english_access_violations": 0, "english_unresolved_by_course": {"E": 1}},
        },
        {
            **_row(2, "kept", 2, 12.0, [1], True),
            # a course the first row does not carry: its spread is over the rows that do
            "after": {
                "english_access_violations": 3,
                "english_unresolved_by_course": {"E": 5, "F": 2},
            },
        },
    ]
    (entry,) = bench.summarise(rows)
    assert entry["spread"]["english_access_violations"] == {
        "min": 0,
        "median": 1.5,
        "max": 3,
        "n": 2,
    }
    assert entry["spread"]["english_unresolved_by_course"] == {
        "E": {"min": 1, "median": 3.0, "max": 5, "n": 2},
        "F": {"min": 2, "median": 2, "max": 2, "n": 1},
    }
    assert entry["spread"]["unresolved_students"] is None  # the old keys: as before


def test_h2_the_table_shows_the_new_columns_before_and_after():
    """Pins the table columns. Mutation: drop a column or show a mapping unsummed."""
    base = _row(1, "kept", 2, 10.0, [1], True)
    row = {
        **base,
        "before": {
            **base["before"],
            "english_access_violations": 27,
            "english_blocked_students": 0,
            "english_time_unseated": 4,
            "english_unresolved_by_course": {"A": 3, "B": 1},
            "english_capacity_short": {"A": 0},
            "instructor_overloads": 2,
            "availability_violations": 1,
        },
        "after": {
            **base["after"],
            "english_access_violations": 0,
            "english_blocked_students": 0,
            "english_time_unseated": 0,
            "english_unresolved_by_course": {"A": 0, "B": 1},
            "english_capacity_short": {"A": 6},
            "instructor_overloads": 0,
            "availability_violations": None,
        },
    }
    header, line = bench.render_table([row]).splitlines()
    cells = dict(zip(header.split(), line.split(), strict=False))
    assert cells["V"] == "27>0" and cells["B"] == "0>0" and cells["E_time"] == "4>0"
    assert cells["eng_unres"] == "4>1" and cells["eng_short"] == "0>6"
    assert cells["overload"] == "2>0" and cells["avail"] == "1>-"
    assert cells["unres"] == "10>2"  # an old column, as before


#: render_table at 5a642c6 (= master) of the two rows below, recorded from that commit.
TABLE_AT_5A642C6 = (
    "scn  action            rep  outcome                                unres  gap_min  xboard"
    "  clash  missing  t_days  t_idle  t_5day  moved  dropped  2nd               wall_s",
    "5    optimise_current  1    kept                                   10>2   ->100    ->-  "
    "   ->-    ->-      ->-     ->-     ->-     1      -        -                 10.0",
    "5    optimise_current  3    rolled_back [instructor_working_days]  10>10  ->100    ->-  "
    "   ->-    ->-      ->-     ->-     ->-     3      search   first/not_better  20.0",
)


def test_h3_the_old_columns_keep_their_places_and_the_rule_columns_come_after():
    """Pins that a reader of the 5a642c6 table reads the same text at the same positions:
    every line of the new table starts with the old line, character for character (an outcome
    with a space in it included), and the 7 rule columns, then the 3 exact columns, follow
    ``wall_s`` in a fixed order. Mutation: put the rule columns back between ``missing`` and
    ``t_days``."""
    rows = [
        _row(1, "kept", 2, 10.0, [1], True),
        _row(3, "rolled_back", 10, 20.0, [9], False, dropped=["search"]),
    ]
    lines = bench.render_table(rows).splitlines()
    assert len(lines) == len(TABLE_AT_5A642C6)
    for new, old in zip(lines, TABLE_AT_5A642C6, strict=True):
        assert new.startswith(old + "  "), (new, old)
    assert lines[0][len(TABLE_AT_5A642C6[0]) :].split() == [
        "overload",
        "avail",
        "V",
        "B",
        "E_time",
        "eng_unres",
        "eng_short",
        "x_risk",
        "x_req",
        "x_total",
        "x_t1",
        "x_t2o",
        "x_flex",
        "no_room",
        "room_short",
    ]
    assert lines[1][len(TABLE_AT_5A642C6[1]) :].split() == ["->-"] * 15


def test_i_result_fields_copy_the_engines_english_reports_only_when_present():
    """Pins the copy of result['english_access'] / ['english_access_repair'] and that a result
    without them gives exactly the 5a642c6 fields. A report that is present but empty is
    copied too (present is not the same as absent). Mutations: always add the keys (None);
    copy only a non-empty report (X08)."""
    assert set(bench._result_fields({})) == RESULT_FIELDS_AT_5A642C6
    report = {"violations": 0, "blocked_students": 0}
    repair = {"moves": 2, "evaluations": 5, "seconds": 0.4, "stop_reason": "v_zero"}
    fields = bench._result_fields({"english_access": report, "english_access_repair": repair})
    assert set(fields) == RESULT_FIELDS_AT_5A642C6 | {"english_access", "english_access_repair"}
    assert fields["english_access"] == report and fields["english_access_repair"] == repair
    fields = bench._result_fields({"english_access": {}})
    assert set(fields) == RESULT_FIELDS_AT_5A642C6 | {"english_access"}
    assert fields["english_access"] == {}


# ── the proven-best seat counts (timetable_exact_seating) ──────────────────


@pytest.mark.django_db
def test_j_the_exact_fields_are_the_best_seating_the_stored_board_allows(flags):
    """Pins each exact field to the best seating of the stored incident board, which can be
    read off by hand: STAT103 S2 (MON/WED 14:45-16:00) lies inside both ENG102 sections' hours,
    so the 77 students who need both can take STAT103 only in S1, 50 seats. 27 of them lose
    STAT103 (T2; losing ENG102, T1, instead is worse) and nothing else need be lost: the 8
    STAT103-only students fit in S2 (MATH243 and ENG102A meet on Tuesday), English seats its 81
    on 100. So 27 unseated, 24 required (27 over the T2 tolerance of 3), no high-risk student,
    where the greedy seating loses 31 (``score`` t2_over 28). ENG102 is T1, so the English
    rule's tolerance does not apply and both arms read alike; under the legacy objective only
    the total is reported.
    Mutations: read the greedy's numbers; count on the sections the evaluator seated; drop the
    tiers; swap two fields."""
    sc = _incident_board()
    for rule in (True, False):
        flags.TIMETABLE_ENGLISH_ACCESS_RULE = rule
        measured = bench.measure_board(sc)
        assert measured["errors"] == []
        assert measured["score"][2:4] == [0, 28] and measured["unresolved_students"] == 31
        assert [measured[key] for key in EXACT_FIELDS] == [0, 24, 27], rule
    flags.TIMETABLE_TIERED_OBJECTIVE_ENABLED = False
    measured = bench.measure_board(sc)
    assert measured["errors"] == [] and measured["score"][1:3] == [31, 31]
    assert [measured[key] for key in EXACT_FIELDS] == [None, None, 27]


@pytest.mark.django_db
def test_j2_counts_that_cannot_be_proven_are_none_with_the_reason_never_a_lost_board(
    flags, monkeypatch
):
    """Pins the isolation of the exact fields: a board the exact seating refuses (too many
    weeks, out of time) leaves every other key as measured, the reason in ``errors``.
    Mutation: let the refusal escape measure_board."""
    from core.services import timetable_exact_seating as exact

    sc = _incident_board()
    proven = bench.measure_board(sc)
    assert None not in [proven[key] for key in EXACT_FIELDS]

    def refuse(*args, **kwargs):
        raise exact.ExactSeatingUnavailable("out of time")

    monkeypatch.setattr(exact, "exact_seat_counts", refuse)
    measured = bench.measure_board(sc)
    assert [measured[key] for key in (*EXACT_FIELDS, *EXACT_SPLIT_FIELDS)] == [None] * 6
    assert measured["errors"] == ["exact seating: ExactSeatingUnavailable: out of time"]
    others = [key for key in proven if key not in (*EXACT_FIELDS, *EXACT_SPLIT_FIELDS, "errors")]
    assert list(measured) == list(proven)
    assert {key: measured[key] for key in others} == {key: proven[key] for key in others}


def test_j3_the_exact_fields_are_deltas_spreads_and_the_last_three_columns():
    """Pins the exact fields after every older key of DELTA_KEYS/_SPREAD_KEYS (then the split
    and room fields) and their columns after the rule columns, before > after. Mutations: drop
    a field from either tuple; show one field in another's column."""
    newest = (*EXACT_FIELDS, *EXACT_SPLIT_FIELDS, *ROOM_FIELDS)
    assert bench.DELTA_KEYS[-8:] == newest and bench._SPREAD_KEYS[-8:] == newest
    base = _row(1, "kept", 2, 10.0, [1], True)
    exact_before = {"exact_high_risk": 2, "exact_required": 26, "exact_total": 40}
    exact_after = {"exact_high_risk": 0, "exact_required": 22, "exact_total": None}
    row = {
        **base,
        "before": {**base["before"], **exact_before},
        "after": {**base["after"], **exact_after},
    }
    header, line = bench.render_table([row]).splitlines()
    assert header.split()[-8:-5] == ["x_risk", "x_req", "x_total"]
    assert line.split()[-8:-5] == ["2>0", "26>22", "40>-"]
    rows = [{**row, "repeat": n, "after": {**row["after"], "exact_total": n}} for n in (3, 5, 4)]
    (entry,) = bench.summarise(rows)
    assert entry["spread"]["exact_total"] == {"min": 3, "median": 4, "max": 5, "n": 3}
    assert entry["spread"]["exact_required"] == {"min": 22, "median": 22, "max": 22, "n": 3}


# ── the phase-3 hooks ──────────────────────────────────────────────────────


@pytest.fixture
def repair_module(monkeypatch):
    """A stand-in for the phase-3 module, in place of the one that does not exist yet."""
    module = types.ModuleType(bench.ENGLISH_ACCESS_REPAIR_MODULE)
    calls: list[tuple] = []

    def repair_english_access(*args, **kwargs):
        calls.append(("repair", args))
        return {"moves": 1}

    def enforce_english_access_after_build(scenario_id, result):
        calls.append(("enforce", scenario_id))
        return {**result, "english_access_repair": {"moves": 1}}

    module.repair_english_access = repair_english_access
    module.enforce_english_access_after_build = enforce_english_access_after_build
    module.calls = calls
    monkeypatch.setitem(sys.modules, bench.ENGLISH_ACCESS_REPAIR_MODULE, module)
    return module


@pytest.mark.django_db
def test_j_the_pending_repair_stage_is_timed_once_it_exists_and_skipped_until_then(
    repair_module, monkeypatch
):
    """Pins the STAGE hook: a pending stage whose module exists is recorded under its name
    and restored; one whose module does not exist is skipped without importing it.
    Mutations: import pending modules unconditionally; never patch them."""
    original = repair_module.repair_english_access
    with bench.StageRecorder(1) as recorder:
        assert repair_module.repair_english_access is not original
        assert repair_module.repair_english_access(1) == {"moves": 1}
    assert repair_module.repair_english_access is original
    assert recorder.totals()["english_access_repair"]["calls"] == 1
    missing = "core.services.no_such_module_for_the_bench_test"
    monkeypatch.setattr(bench, "PENDING_STAGE_FUNCTIONS", ((missing, "repair", "never", "board"),))
    with bench.StageRecorder(1) as recorder:
        pass
    assert missing not in sys.modules and "never" not in recorder.totals()


def test_j2_a_pending_stage_that_exists_has_its_function():
    """Once phase 3 adds the module, a renamed stage function must fail here (as test_c5
    does for STAGE_FUNCTIONS), not silently drop out of the timings."""
    for module_name, attribute, stage, _probe in bench.PENDING_STAGE_FUNCTIONS:
        module = bench.existing_module(module_name)
        if module is not None:
            assert hasattr(module, attribute), (stage, attribute)


@pytest.mark.django_db
def test_j3_the_scheduler_path_runs_the_post_build_pass_only_with_the_rule_on(
    flags, monkeypatch, repair_module
):
    """Pins the scheduler hook (design H.36): after ``build_into_scenario`` the post-build
    pass runs with the rule on and its report reaches the row; with the rule OFF it is
    never looked up (the rule-off path is the one before); with no phase-3 module the
    result is the bridge's own. Mutations: drop the flag check; drop the call."""
    import scheduler.bridge as bridge

    sc, _x = _fixture_board()
    monkeypatch.setattr(bridge, "build_into_scenario", lambda scenario_id, **kw: {"built": True})
    options = {**bench.SCHEDULER_TUNING, "meeting_patterns": {}}

    assert bench._run_engine(sc.id, "scheduler_generate", 1, options) == {
        "built": True,
        "english_access_repair": {"moves": 1},
    }
    assert repair_module.calls == [("enforce", sc.id)]
    row = bench.run_once(sc.id, "scheduler_generate", seed=1, tuning=TUNING)
    assert row["english_access_repair"] == {"moves": 1}

    flags.TIMETABLE_ENGLISH_ACCESS_RULE = False
    repair_module.calls.clear()
    assert bench._run_engine(sc.id, "scheduler_generate", 1, options) == {"built": True}
    row = bench.run_once(sc.id, "scheduler_generate", seed=1, tuning=TUNING)
    assert repair_module.calls == [] and "english_access_repair" not in row

    flags.TIMETABLE_ENGLISH_ACCESS_RULE = True
    monkeypatch.delitem(sys.modules, bench.ENGLISH_ACCESS_REPAIR_MODULE)
    monkeypatch.setattr(bench, "ENGLISH_ACCESS_REPAIR_MODULE", "core.services.no_such_ear")
    assert bench._run_engine(sc.id, "scheduler_generate", 1, options) == {"built": True}


#: A real phase-3 stand-in, written to disk and found the way the real module will be: by
#: ``importlib.util.find_spec`` before anything has imported it.
PHASE3_STANDIN = '''"""Test stand-in for core/services/timetable_english_access_repair.py (phase 3)."""
from core.models import SectionPlacement

calls = []


def repair_english_access(scenario_id, *, room=None):
    """With ``room``: moves every meeting into it and returns None (an in-place pass).
    Without: changes nothing and returns a truthy report."""
    calls.append(("repair", scenario_id, room))
    if room is None:
        return {"moves": 0}
    SectionPlacement.objects.filter(board__scenario_id=scenario_id).update(room=room)
    return None


def enforce_english_access_after_build(scenario_id, result):
    """Attaches its report to ``result`` in place and returns None."""
    calls.append(("enforce", scenario_id))
    result["english_access_repair"] = {"moves": 1, "stop_reason": "v_zero"}
'''


@pytest.fixture
def phase3_module_on_disk(tmp_path, monkeypatch):
    """The phase-3 module as a real file on ``sys.path``, NOT in ``sys.modules``; the bench
    looks for it under this name in place of the real one (which does not exist yet)."""
    name = "bench_phase3_english_access_repair_standin"
    (tmp_path / f"{name}.py").write_text(PHASE3_STANDIN, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(bench, "ENGLISH_ACCESS_REPAIR_MODULE", name)
    monkeypatch.setattr(
        bench,
        "PENDING_STAGE_FUNCTIONS",
        tuple((name, *entry) for _module, *entry in bench.PENDING_STAGE_FUNCTIONS),
    )
    assert name not in sys.modules
    try:
        yield name
    finally:
        sys.modules.pop(name, None)


@pytest.mark.django_db
def test_j4_a_phase3_module_on_disk_is_found_before_it_is_imported_and_timed_by_its_probe(
    flags, phase3_module_on_disk
):
    """Pins the hook the phase-3 module activates on its own: a module that exists on disk
    but that nothing imported yet is found (``find_spec``), imported and patched by the
    recorder, and its stage is judged by the pending entry's own ``board`` probe: a call that
    moves the board in place (returning None) changed it, a call that returns a report but
    leaves the board alone did not, and each call's digest is the stored board's.
    Mutations: X03 (only modules already in ``sys.modules``); X10 (the pending stage
    judged ``truthy`` instead of by its probe)."""
    name = phase3_module_on_disk
    sc, _x = _fixture_board()
    (entry,) = bench.PENDING_STAGE_FUNCTIONS
    assert entry[1:] == ("repair_english_access", "english_access_repair", "board")
    with bench.StageRecorder(sc.id) as recorder:
        module = sys.modules[name]  # imported on demand by the recorder
        assert module.repair_english_access(sc.id, room="BENCH-R9") is None
        moved = bench.digest_of(bench.board_slots(sc.id))
        assert module.repair_english_access(sc.id) == {"moves": 0}
    assert module.calls == [("repair", sc.id, "BENCH-R9"), ("repair", sc.id, None)]
    assert module.repair_english_access.__name__ == "repair_english_access"
    assert not hasattr(module.repair_english_access, "__wrapped__")  # restored
    assert [(c["stage"], c["changed"], c["digest"]) for c in recorder.calls] == [
        ("english_access_repair", True, moved),
        ("english_access_repair", False, moved),
    ]


@pytest.mark.django_db
def test_j5_an_in_place_post_build_pass_reaches_the_row(flags, monkeypatch, phase3_module_on_disk):
    """Pins the in-place contract of the scheduler hook (design H.36): a post-build pass that
    attaches its report to the result and returns None leaves the run with that result,
    report included, and the row carries it. Mutation: X07 (the pass's None returned)."""
    import scheduler.bridge as bridge

    sc, _x = _fixture_board()
    monkeypatch.setattr(bridge, "build_into_scenario", lambda scenario_id, **kw: {"built": True})
    options = {**bench.SCHEDULER_TUNING, "meeting_patterns": {}}
    report = {"moves": 1, "stop_reason": "v_zero"}
    assert bench._run_engine(sc.id, "scheduler_generate", 1, options) == {
        "built": True,
        "english_access_repair": report,
    }
    row = bench.run_once(sc.id, "scheduler_generate", seed=1, tuning=TUNING)
    assert row["outcome"] == "kept" and row["english_access_repair"] == report
    assert sys.modules[phase3_module_on_disk].calls == [("enforce", sc.id)] * 2


# ── PR-A of the step-3 DoR (docs/EXACT-OPTIMISE-DOR.md §8): measure first ──


def _seat_inputs(scenario_id: int):
    from core.services.timetable_optimizer_v2 import (
        build_course_tier_map_for_scenario,
        build_student_profiles_for_scenario,
    )

    return (
        build_student_profiles_for_scenario(scenario_id),
        build_course_tier_map_for_scenario(scenario_id),
    )


def _proven(sections, scenario_id: int) -> dict:
    """The exact counts of ``sections``, proven here, independently of the recorder."""
    from core.services.timetable_exact_seating import exact_seat_counts

    profiles, tiers = _seat_inputs(scenario_id)
    return bench.exact_summary(exact_seat_counts(list(sections), profiles, tiers))


STAT103_S2 = f"{STAT103}_S2"


#: STAT103 S2's new days, out of the English window (English: Sun/Mon/Wed/Thu 13:00-16:00;
#: MATH243 and the lab meet on Tuesday): Sunday and Thursday 08:00-09:15.
OFF_ENGLISH = ((0, "SUN"), (4, "THU"))


def _on_sunday(section):
    """STAT103 S2 out of the English window: the 77 students who need both ENG102 and STAT103
    can then take either STAT103 section, so the board seats everyone."""
    meetings = [
        dataclasses.replace(m, day=day, start_min=480, end_min=555)
        for m, (day, _name) in zip(section.meetings, OFF_ENGLISH, strict=True)
    ]
    return dataclasses.replace(section, meetings=meetings)


def _register(monkeypatch, **stages) -> types.ModuleType:
    """Fake engine stages ``name=(function, probe)``, the recorder's only stages."""
    module = types.ModuleType("bench_exact_stages")
    monkeypatch.setitem(sys.modules, "bench_exact_stages", module)
    entries = []
    for name, (function, probe) in stages.items():
        setattr(module, name, function)
        entries.append(("bench_exact_stages", name, name, probe))
    monkeypatch.setattr(bench, "STAGE_FUNCTIONS", tuple(entries))
    monkeypatch.setattr(bench, "PENDING_STAGE_FUNCTIONS", ())
    return module


@pytest.mark.django_db
def test_k_the_split_fields_are_the_proofs_goals_and_add_up(flags):
    """Pins exact_t1, exact_t2_over, exact_flexible on the incident board (test_j: 27 unseated,
    all STAT103, a T2 course over its tolerance of 3: 24 required, 3 flexible, no T1): they are
    the proof's own goals, t1 + t2_over is exact_required and required + flexible is
    exact_total; under the legacy objective only the total is proven. Mutations: swap t1 and
    t2_over; read flexible as the total; fill the split under the legacy layout."""
    sc = _incident_board()
    measured = bench.measure_board(sc)
    assert [measured[key] for key in EXACT_SPLIT_FIELDS] == [0, 24, 3]
    assert measured["exact_t1"] + measured["exact_t2_over"] == measured["exact_required"]
    assert measured["exact_required"] + measured["exact_flexible"] == measured["exact_total"]
    flags.TIMETABLE_TIERED_OBJECTIVE_ENABLED = False
    legacy = bench.measure_board(sc)
    assert [legacy[key] for key in EXACT_SPLIT_FIELDS] == [None, None, None]
    assert legacy["exact_total"] == 27


@pytest.mark.django_db
def test_k2_the_room_fields_are_the_panels_own_room_audit(flags, monkeypatch):
    """Pins room_missing / room_shortages to the panel's rooms block (``_rooms``), and that a
    meeting losing its room is counted: the audit's 7 physical meetings (the English sections
    are not in it) all sit in rooms the test catalogue does not hold, so the incident board
    reads 0 missing of 7 shortages; STAT103 S1 losing its room turns its 2 meetings from
    "wrong type" to "no room": 2 missing, still 7 shortages. A stand-in audit whose counts all
    differ pins which count each field reads. An audit that fails is None with its reason,
    never a lost board. Mutations: swap the two fields; count physical meetings; let the
    audit's failure escape."""
    from core.services import timetable_scenario_quality as quality

    sc = _incident_board()
    measured = bench.measure_board(sc)
    rooms = quality._rooms(sc)
    assert [measured["room_missing"], measured["room_shortages"]] == [
        rooms["missing"],
        rooms["shortages"],
    ]
    assert [measured["room_missing"], measured["room_shortages"]] == [0, 7]
    SectionPlacement.objects.filter(
        board__scenario_id=sc, term_section__course_key=STAT103, term_section__section="S1"
    ).update(room="")
    unroomed = bench.measure_board(sc)
    assert [unroomed["room_missing"], unroomed["room_shortages"]] == [2, 7]

    def distinct(scenario_id):  # every count different, so no field can read another
        return {
            "missing": 1,
            "shortages": 2,
            "undersized": 3,
            "incompatible": 4,
            "clashes": 5,
            "physical_meetings": 6,
            "details": [],
        }

    monkeypatch.setattr(quality, "_rooms", distinct)
    assert [bench.measure_board(sc)[key] for key in ROOM_FIELDS] == [1, 2]

    def broken(scenario_id):
        raise RuntimeError("no rooms")

    monkeypatch.setattr(quality, "_rooms", broken)
    failed = bench.measure_board(sc)
    assert [failed["room_missing"], failed["room_shortages"]] == [None, None]
    assert failed["errors"] == ["rooms: RuntimeError: no rooms"]
    assert {k: v for k, v in failed.items() if k not in (*ROOM_FIELDS, "errors")} == {
        k: v for k, v in unroomed.items() if k not in (*ROOM_FIELDS, "errors")
    }


def test_k3_the_exact_verdict_ranks_at_risk_then_t1_then_t2_over():
    """Pins the exact key's order (docs/EXACT-OPTIMISE-DOR.md §2): one at-risk student fewer
    beats any T1 or T2 change, one T1 request fewer beats any T2-over change; an error, a
    legacy summary or a missing side is "unknown". Mutations: compare the sum; compare
    ``required``; call a missing side "same"."""

    def summary(high_risk, t1, t2_over):
        return {"high_risk": high_risk, "t1": t1, "t2_over": t2_over, "required": t1 + t2_over}

    assert bench.exact_verdict(summary(1, 0, 0), summary(0, 5, 50)) == "better"
    assert bench.exact_verdict(summary(0, 1, 0), summary(0, 0, 9)) == "better"
    assert bench.exact_verdict(summary(0, 1, 9), summary(0, 2, 0)) == "worse"
    assert bench.exact_verdict(summary(0, 1, 9), summary(0, 1, 9)) == "same"
    assert bench.exact_verdict(summary(0, 1, 9), {"error": "out of time"}) == "unknown"
    assert bench.exact_verdict({"total": 4}, {"total": 3}) == "unknown"
    assert bench.exact_verdict(summary(0, 1, 9), None) == "unknown"


@pytest.mark.django_db
def test_k4_each_probe_proves_the_board_its_stage_reads_and_the_board_it_leaves(flags, monkeypatch):
    """Pins which board the --stage-exact probe proves, per probe (the DoR's PR-A): the search
    changes ``sections_by_id`` in place, so its board after the call is its output; the polish
    returns rebuilt ``improved_sections`` that the optimiser overlays (and None when nothing
    is adopted); a board stage leaves the stored board. Each side equals a proof made here.
    Mutations: prove the search's input copy after it; skip the polish's overlay; prove the
    stored board for the in-memory stages; prove the board stage's input after it."""
    from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

    sc = _incident_board()
    stored = build_section_states_for_scenario(sc)
    moved = [_on_sunday(s) if s.section_id == STAT103_S2 else s for s in stored]
    before, after = _proven(stored, sc), _proven(moved, sc)
    assert bench.exact_key(after) < bench.exact_key(before)  # the move seats more

    def search(*, best_candidate, sections_by_id):  # changes its board in place
        sections_by_id[STAT103_S2] = _on_sunday(sections_by_id[STAT103_S2])
        return types.SimpleNamespace(lexicographic_score=(0, 1))

    def polish(*, scenario_id, current_sections, current_eval):  # rebuilds what it moves
        (s2,) = [s for s in current_sections if s.section_id == STAT103_S2]
        return {
            "eval": types.SimpleNamespace(lexicographic_score=(0, 1)),
            "improved_sections": [_on_sunday(s2)],
        }

    def idle_polish(*, scenario_id, current_sections, current_eval):
        return None

    def write(scenario_id):  # a board stage: the stored placements move
        rows = SectionPlacement.objects.filter(
            board__scenario_id=scenario_id,
            term_section__course_key=STAT103,
            term_section__section="S2",
        ).order_by("id")
        for placement, (_day, name) in zip(rows, OFF_ENGLISH, strict=True):
            placement.day, placement.start_time, placement.end_time = name, "08:00", "09:15"
            placement.save()

    fake = _register(
        monkeypatch,
        search=(search, "score"),
        polish=(polish, "cpsat"),
        idle_polish=(idle_polish, "cpsat"),
        write=(write, "board"),
    )
    candidate = types.SimpleNamespace(lexicographic_score=(0, 5))
    with bench.StageRecorder(sc, exact=True) as recorder:
        fake.search(best_candidate=candidate, sections_by_id={s.section_id: s for s in stored})
        fake.polish(scenario_id=sc, current_sections=list(stored), current_eval=candidate)
        fake.idle_polish(scenario_id=sc, current_sections=list(stored), current_eval=candidate)
        fake.write(sc)
    sides = [(c["stage"], c["exact_before"], c["exact_after"]) for c in recorder.calls]
    assert sides == [
        ("search", before, after),
        ("polish", before, after),
        ("idle_polish", before, before),
        ("write", before, after),
    ]
    assert after == {
        goal: bench.measure_board(sc)[f"exact_{goal}"]
        for goal in ("high_risk", "t1", "t2_over", "required", "flexible", "total")
    }  # the stored board after the write, as the row's measure reads it
    verdicts = recorder.totals()
    assert verdicts["search"]["exact"] == {
        "better": 1,
        "same": 0,
        "worse": 0,
        "unknown": 0,
        "phantom": 0,
    }
    assert verdicts["idle_polish"]["exact"]["same"] == 1


@pytest.mark.django_db
def test_k14_a_proof_reads_the_course_tiers_in_force_when_it_is_made(flags, monkeypatch):
    """Pins that each proof reads the tiers of its moment, not the run's first: a stage that
    places a missing section (``reinstate_required``) may add a course the tier map lacked,
    which would otherwise default to T1. Here the same board is proven twice, the second time
    with STAT103 read as T1, and each proof equals one made here with that moment's tiers.
    Mutations: read the tiers once per run; key the proof cache on the board alone."""
    from core.services import timetable_optimizer_v2
    from core.services.timetable_exact_seating import exact_seat_counts

    sc = _incident_board()
    board = {s.section_id: s for s in timetable_optimizer_v2.build_section_states_for_scenario(sc)}
    profiles, tiers = _seat_inputs(sc)
    as_t1 = {key: "T1" if key.split("::")[0] == "STAT103" else tier for key, tier in tiers.items()}
    assert as_t1 != tiers

    def idle(*, best_candidate, sections_by_id=None):
        return best_candidate

    fake = _register(monkeypatch, idle=(idle, "score"))
    candidate = types.SimpleNamespace(lexicographic_score=(0, 5))
    with bench.StageRecorder(sc, exact=True) as recorder:
        fake.idle(best_candidate=candidate, sections_by_id=board)
        monkeypatch.setattr(
            timetable_optimizer_v2, "build_course_tier_map_for_scenario", lambda sid: as_t1
        )
        fake.idle(best_candidate=candidate, sections_by_id=board)
    first, second = recorder.calls
    then = bench.exact_summary(exact_seat_counts(list(board.values()), profiles, tiers))
    now = bench.exact_summary(exact_seat_counts(list(board.values()), profiles, as_t1))
    assert first["exact_before"] == first["exact_after"] == then
    assert second["exact_before"] == second["exact_after"] == now != then


@pytest.mark.django_db
def test_k5_a_board_is_proven_once_and_a_proof_never_reaches_the_engine(flags, monkeypatch):
    """Pins the proof cache (one proof per distinct board, keyed by what the seating reads)
    and the isolation of the probes: a proof that raises, or a stage whose board cannot be
    read, is recorded as an error while the stage runs and returns as it would. Mutations:
    drop the cache; let a failed proof or an unreadable board raise."""
    from core.services import timetable_exact_seating as exact
    from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

    sc = _incident_board()
    board = {s.section_id: s for s in build_section_states_for_scenario(sc)}
    proofs = []
    real = exact.exact_seat_counts

    def counted(*args, **kwargs):
        proofs.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(exact, "exact_seat_counts", counted)

    def idle(*, best_candidate, sections_by_id=None):
        return best_candidate

    fake = _register(monkeypatch, idle=(idle, "score"))
    candidate = types.SimpleNamespace(lexicographic_score=(0, 5))
    with bench.StageRecorder(sc, exact=True) as recorder:
        assert fake.idle(best_candidate=candidate, sections_by_id=board) is candidate
        assert fake.idle(best_candidate=candidate, sections_by_id=dict(board)) is candidate
    assert len(proofs) == 1  # four sides, one board
    assert recorder.exact_seconds > 0

    refusals = []

    def refuse(*args, **kwargs):
        refusals.append(1)
        raise exact.ExactSeatingUnavailable("out of time", reason="out_of_time")

    monkeypatch.setattr(exact, "exact_seat_counts", refuse)
    with bench.StageRecorder(sc, exact=True) as failing:
        assert fake.idle(best_candidate=candidate, sections_by_id=board) is candidate
        assert fake.idle(best_candidate=candidate) is candidate  # no board to read at all
    first, second = failing.calls
    assert (
        first["exact_before"]
        == first["exact_after"]
        == {"error": "ExactSeatingUnavailable: out of time"}
    )
    assert len(refusals) == 1  # a refused board is not asked again
    assert second["exact_before"]["error"].startswith("IndexError")
    assert failing.totals()["idle"]["exact"]["unknown"] == 2


def test_k6_phantoms_are_greedy_judged_changes_the_exact_key_does_not_call_better():
    """Pins the tallies of a --stage-exact run: a search or chain call that changed its score
    but not for the better by the exact key is a phantom; a board stage that changed only
    rooms is not (its probe is not a greedy judgement); an unproven side is "unknown", never
    a phantom. Mutations: count phantoms on every stage; count a better or an unknown call as
    a phantom."""
    recorder = bench.StageRecorder(1, exact=True)

    def call(stage, changed, before, after):
        keys = ("high_risk", "t1", "t2_over")
        return {
            "stage": stage,
            "seconds": 0.1,
            "changed": changed,
            "digest": None,
            "exact_before": dict(zip(keys, before, strict=True)),
            "exact_after": dict(zip(keys, after, strict=True)) if after else {"error": "x"},
        }

    recorder.calls = [
        call("search", True, (0, 1, 5), (0, 1, 5)),  # greedy better, exact same: phantom
        call("search", True, (0, 1, 5), (0, 1, 3)),  # truly better
        call("chain", True, (0, 1, 5), (0, 2, 0)),  # exact worse: phantom
        call("chain", True, (0, 1, 5), None),  # changed, but its board unproven: no phantom
        call("rooming", True, (0, 0, 0), (0, 0, 0)),  # rooms only: same, no phantom
        call("cpsat", None, (0, 0, 1), None),  # unproven after
    ]
    totals = recorder.totals()
    assert totals["search"]["exact"] == {
        "better": 1,
        "same": 1,
        "worse": 0,
        "unknown": 0,
        "phantom": 1,
    }
    assert totals["chain"]["exact"] == {
        "better": 0,
        "same": 0,
        "worse": 1,
        "unknown": 1,
        "phantom": 1,
    }
    assert totals["rooming"]["exact"] == {
        "better": 0,
        "same": 1,
        "worse": 0,
        "unknown": 0,
        "phantom": 0,
    }
    assert totals["cpsat"]["exact"]["unknown"] == 1 and totals["cpsat"]["exact"]["phantom"] == 0


@pytest.mark.django_db
def test_k7_a_stage_exact_run_traces_every_judged_stage_and_changes_nothing(flags):
    """A real Optimise Current run on the incident board: with --stage-exact every stage whose
    probe is score, cpsat or board carries its board's exact counts before and after it, a
    timed-only or teacher stage none; the first judged call starts from the row's before
    board, the search's output is what persist stores, the last call ends on the row's after
    board. The same seed without the flag ends on the same board with the same measures, and
    its row has no stage-exact key. Mutations: attach counts to a teacher stage; leave the
    probes' seconds in other_seconds; add the keys without the flag; perturb the engine's
    board from a probe."""
    sc = _incident_board()
    plain = bench.run_once(sc, "optimise_current", seed=3, tuning=TUNING)
    row = bench.run_once(sc, "optimise_current", seed=3, tuning=TUNING, stage_exact=True)
    assert row["outcome"] == plain["outcome"] == "kept"
    assert row["board_digest"] == plain["board_digest"] and row["after"] == plain["after"]
    assert [c["digest"] for c in row["stage_trace"]] == [c["digest"] for c in plain["stage_trace"]]
    probes = {
        stage: probe
        for _m, _a, stage, probe in (*bench.STAGE_FUNCTIONS, *bench.PENDING_STAGE_FUNCTIONS)
    }
    for call in row["stage_trace"]:
        proven = probes.get(call["stage"]) in ("score", "cpsat", "board")  # the DoR's, not ours
        assert ("exact_before" in call) == ("exact_after" in call) == proven, call["stage"]
    traced = [c for c in row["stage_trace"] if "exact_before" in c]
    key = ("exact_high_risk", "exact_t1", "exact_t2_over")
    assert bench.exact_key(traced[0]["exact_before"]) == tuple(row["before"][k] for k in key)
    assert bench.exact_key(traced[-1]["exact_after"]) == tuple(row["after"][k] for k in key)
    (search,) = [c for c in traced if c["stage"] == "search"]
    (persist,) = [c for c in traced if c["stage"] == "persist"]
    assert search["exact_after"] == persist["exact_after"] != search["exact_before"]
    assert row["stage_exact_verdicts"]["search"]["better"] == 1
    assert row["stage_exact_seconds"] > 0
    staged = sum(row["stage_seconds"].values())
    assert (
        row["other_seconds"]
        <= round(row["wall_seconds"] - staged - row["stage_exact_seconds"], 3) + 0.002
    )
    assert "stage_exact_verdicts" not in plain and "stage_exact_seconds" not in plain
    assert not any("exact_before" in c for c in plain["stage_trace"])


def test_k8_the_summary_sums_the_verdicts_and_the_stage_table_shows_them_only_when_run():
    """Pins exact_calls in the summary (summed over runs) and the stage table's last column,
    which appears only when a run carries verdicts, so a plain run's table is unchanged.
    Mutations: always add the column; take one run's tallies only."""
    plain = [_row(1, "kept", 2, 10.0, [1], True), _row(2, "kept", 3, 12.0, [1], True)]
    tally = {"better": 1, "same": 2, "worse": 0, "unknown": 0, "phantom": 1}
    exact = [{**r, "stage_exact_verdicts": {"search": tally}} for r in plain]
    (entry,) = bench.summarise(exact)
    assert entry["stages"]["search"]["exact_calls"] == {
        "better": 2,
        "same": 4,
        "worse": 0,
        "unknown": 0,
        "phantom": 2,
    }
    assert "exact_calls" not in entry["stages"]["chain"]
    header, *lines = bench.render_stage_table([entry]).splitlines()
    assert header.split()[-2:] == ["exact", "b/s/w/?/ph"]
    assert [line.split()[-1] for line in lines] == ["-", "2/4/0/0/2"]  # chain, search
    (old,) = bench.summarise(plain)
    assert "exact" not in bench.render_stage_table([old])
    assert bench.render_stage_table([old]).splitlines()[0].split() == [
        "scn",
        "action",
        "stage",
        "runs",
        "sec_median",
        "sec_max",
        "changed",
    ]


@pytest.mark.django_db
def test_k9_a_run_records_the_sections_it_may_not_move_and_any_it_moved(flags, monkeypatch):
    """Pins the row's ``frozen`` record (item 2 of the bar reads it): the fixture board locks
    every section but X, so the four P sections are frozen and X, which the search moves, is
    not; nothing frozen moved. A build has no record. ``frozen_reading`` adds the online
    sections (physical delivery or the gap flag) to the locked and external ones, and a
    frozen section whose times differ after the run is reported. Mutations: drop the locked
    set; drop the online sections; compare days only; record a Generate run."""
    from core.services import timetable_optimizer_v2

    sc, x = _fixture_board()
    _search_that_moves_x(monkeypatch, x)
    row = bench.run_once(sc.id, "optimise_current", seed=7, tuning=TUNING)
    assert row["meetings_moved"] >= 1
    locked = sorted(timetable_optimizer_v2.build_locked_section_ids_for_scenario(sc.id))
    assert len(locked) == 4 and f"{x}_S1" not in locked
    assert row["frozen"] == {"sections": locked, "moved": []}
    assert bench.run_once(sc.id, "generate", seed=7, tuning=TUNING)["frozen"] is None

    states = timetable_optimizer_v2.build_section_states_for_scenario(sc.id)
    real = timetable_optimizer_v2.build_section_states_for_scenario
    online = {f"{x}_S1": "delivery_is_online", locked[0]: "is_online"}

    def with_online(scenario_id, **kwargs):
        return [
            dataclasses.replace(s, **{online[s.section_id]: True}) if s.section_id in online else s
            for s in real(scenario_id, **kwargs)
        ]

    monkeypatch.setattr(timetable_optimizer_v2, "build_section_states_for_scenario", with_online)
    frozen, times = bench.frozen_reading(sc.id)
    assert frozen == sorted({*locked, f"{x}_S1"})
    assert times == {s.section_id: bench._meeting_times(s) for s in states}
    shifted = {**times, locked[1]: tuple((d, s + 5, e + 5) for d, s, e in times[locked[1]])}
    assert bench._frozen_moved(sc.id, frozen, shifted) == {"sections": frozen, "moved": [locked[1]]}


@pytest.mark.django_db
def test_k10_the_json_records_the_build_and_the_settings_the_runs_read(
    flags, monkeypatch, tmp_path
):
    """Pins the meta a comparison needs (item 6): the build (commit, dirty), --stage-exact,
    and the TIMETABLE_* settings read INSIDE the run's flag scope, so an override is recorded
    as the runs saw it. Mutations: read the settings after the scope; drop the build."""
    sc, x = _fixture_board()
    _search_that_moves_x(monkeypatch, x)
    monkeypatch.setattr(bench_timetable, "point_default_database_at", lambda path: Path(path))
    monkeypatch.setattr(bench, "build_state", lambda: {"commit": "c0ffee", "dirty": False})
    out = tmp_path / "out.json"
    call_command(
        "bench_timetable",
        database=str(tmp_path / "copy.sqlite3"),
        scenarios=[sc.id],
        flags="production",
        overrides=["TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY=false"],
        max_iterations=3,
        no_chain=True,
        no_cpsat=True,
        stage_exact=True,
        json_path=str(out),
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    meta = data["meta"]
    assert meta["effective_settings"]["TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY"] is False
    assert meta["build"] == {"commit": "c0ffee", "dirty": False}
    assert meta["stage_exact"] is True and "stage_exact_verdicts" in data["rows"][0]


def test_k11_the_build_state_is_the_commit_and_tracked_changes_only(monkeypatch):
    """Pins build_state: HEAD's commit; dirty only for a tracked change (untracked files, such
    as bench results, are not the build); no git = unknown, never a guess. Mutations: count
    untracked files; return a commit when git fails."""
    import subprocess

    seen = []

    def run(args, **kwargs):
        seen.append(args)
        out = "abc123\n" if args[1] == "rev-parse" else " M core/x.py\n"
        return types.SimpleNamespace(stdout=out)

    monkeypatch.setattr(subprocess, "run", run)
    assert bench.build_state() == {"commit": "abc123", "dirty": True}
    assert ["git", "status", "--porcelain", "--untracked-files=no"] in seen

    def no_git(args, **kwargs):
        raise OSError("git not found")

    monkeypatch.setattr(subprocess, "run", no_git)
    assert bench.build_state() == {"commit": None, "dirty": None}


def test_k12_a_server_dump_is_compared_with_what_a_production_run_reads(tmp_path, settings):
    """Pins the production-flags check: the server's TIMETABLE_* settings (JSON or KEY=VALUE)
    against render.yaml's values over this machine's settings, with the run's --set overrides
    on top; a differing value, a setting either side lacks, and a True for a 1 are each listed;
    the command fails on any. Mutations: compare against render.yaml alone; ignore a key the
    server lacks; let True equal 1; ignore the --set overrides."""
    assert bench.read_settings_dump('{"TIMETABLE_A": true, "OTHER": 1}') == {"TIMETABLE_A": True}
    assert bench.read_settings_dump("TIMETABLE_A=true\nTIMETABLE_B=600\nHOME=/x\n") == {
        "TIMETABLE_A": True,
        "TIMETABLE_B": 600,
    }
    assert bench.flag_mismatches({"TIMETABLE_A": "60"}, {"TIMETABLE_A": 60.0}) == []
    assert bench.flag_mismatches({"TIMETABLE_A": [1, 2]}, {"TIMETABLE_A": (1, 2)}) == []
    assert bench.flag_mismatches({"TIMETABLE_A": [True]}, {"TIMETABLE_A": [1]}) == [
        {"key": "TIMETABLE_A", "server": [True], "bench": [1]}
    ]
    assert bench.flag_mismatches({"TIMETABLE_A": {"x": 1}}, {"TIMETABLE_A": {"x": True}}) != []
    assert bench.flag_mismatches(
        {"TIMETABLE_A": 1, "TIMETABLE_B": 2}, {"TIMETABLE_A": True, "TIMETABLE_C": 3}
    ) == [
        {"key": "TIMETABLE_A", "server": 1, "bench": True},
        {"key": "TIMETABLE_B", "server": 2, "bench": bench.ABSENT},
        {"key": "TIMETABLE_C", "server": bench.ABSENT, "bench": 3},
    ]
    settings.TIMETABLE_BENCH_ONLY_LOCAL = 7  # a setting render.yaml does not name
    production = bench.bench_production_settings()
    for key, value in bench.production_flags().items():
        assert production[key] == value
    assert production["TIMETABLE_BENCH_ONLY_LOCAL"] == 7
    dump = tmp_path / "server.json"
    dump.write_text(json.dumps(production, default=str), encoding="utf-8")
    out = io.StringIO()
    call_command("bench_timetable", check_flags=str(dump), stdout=out)
    assert "every TIMETABLE_* setting matches" in out.getvalue()
    dump.write_text(
        json.dumps({**production, "TIMETABLE_BENCH_ONLY_LOCAL": 8}, default=str), encoding="utf-8"
    )
    out = io.StringIO()
    with pytest.raises(CommandError, match="1 TIMETABLE_"):
        call_command("bench_timetable", check_flags=str(dump), stdout=out)
    assert "TIMETABLE_BENCH_ONLY_LOCAL: server 8, bench 7" in out.getvalue()
    # the run's --set overrides count: they are what makes a run read the server's settings
    out = io.StringIO()
    call_command(
        "bench_timetable",
        check_flags=str(dump),
        overrides=["TIMETABLE_BENCH_ONLY_LOCAL=8"],
        stdout=out,
    )
    assert "matches: --flags production with 1 --set reads the server's" in out.getvalue()
    with pytest.raises(CommandError, match="--set expects KEY=VALUE"):
        call_command("bench_timetable", check_flags=str(dump), overrides=["8"])


def test_k13_the_comparison_modes_need_no_database_and_a_run_still_does(tmp_path):
    """Mutations: keep --database required; run a benchmark without one."""
    with pytest.raises(CommandError, match="--database"):
        call_command("bench_timetable", scenarios=[1])
    with pytest.raises(CommandError, match="--arm-a"):
        call_command("bench_timetable", compare=True)
