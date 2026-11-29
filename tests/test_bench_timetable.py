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


@pytest.mark.django_db
@pytest.mark.parametrize("rename", [None, "ENG101"])
def test_g_the_board_measure_reports_english_access_overloads_and_availability(flags, rename):
    """Pins each new field to its source: V and B from the evaluator's band (rule on),
    E_time from the band, unresolved English students from the evaluator's own seating,
    capacity short, the evaluator's overload count. Identical for ENG101 and ENG102.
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
    band = evaluation.quality_score["english_access"]
    assert measured["english_access_violations"] == band["violations"] == 27
    assert measured["english_blocked_students"] == band["blocked_students"] == 0
    assert measured["english_time_unseated"] == band["time_unseated"]
    assert measured["english_time_unseated"] == ea.english_time_unseated(
        evaluation.assignment_states, sections
    )
    unseated = sum(
        1 for s in evaluation.assignment_states.values() if english in s.unresolved_courses
    )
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
    assert list(off) == [*MEASURE_AT_5A642C6, *NEW_FIELDS]
    assert {key: off[key] for key in MEASURE_AT_5A642C6} == MEASURE_AT_5A642C6
    assert repr({key: off[key] for key in MEASURE_AT_5A642C6}) == repr(MEASURE_AT_5A642C6)
    assert {key: off[key] for key in NEW_FIELDS} == {key: on[key] for key in NEW_FIELDS}
    assert off["english_access_violations"] == 27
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
    monkeypatch.setattr(bench, "availability_violations", boom)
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
            "after": {"english_access_violations": 3, "english_unresolved_by_course": {"E": 5}},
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
        "E": {"min": 1, "median": 3.0, "max": 5, "n": 2}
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


def test_i_result_fields_copy_the_engines_english_reports_only_when_present():
    """Pins the copy of result['english_access'] / ['english_access_repair'] and that a result
    without them gives exactly the 5a642c6 fields. Mutation: always add the keys (None)."""
    assert set(bench._result_fields({})) == RESULT_FIELDS_AT_5A642C6
    report = {"violations": 0, "blocked_students": 0}
    repair = {"moves": 2, "evaluations": 5, "seconds": 0.4, "stop_reason": "v_zero"}
    fields = bench._result_fields({"english_access": report, "english_access_repair": repair})
    assert set(fields) == RESULT_FIELDS_AT_5A642C6 | {"english_access", "english_access_repair"}
    assert fields["english_access"] == report and fields["english_access_repair"] == repair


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
