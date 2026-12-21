"""The closing English access pass wired into the pipelines (docs/ENGLISH-ACCESS-DOR.md H).

Scaffold: the incident board of ``test_english_access_repair_pass`` (V = 27, one English
section to the morning cures it). Every test runs for ENG101 and ENG102 with identical numbers.
Each test names the code it pins (the mutation it was checked against).
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.test import override_settings

sys.path.insert(0, str(Path(__file__).parent))

from test_english_access_repair_pass import (  # noqa: E402
    _flags,  # noqa: F401  (autouse fixture)
    _incident,
    _profiles,
    _v,
    _week,
    english,
)

from core.models import PlannerJob  # noqa: E402
from core.services import planner_job_runner as runner  # noqa: E402
from core.services import timetable_optimizer_v2 as v2  # noqa: E402
from core.services.timetable_v2_runner import (  # noqa: E402
    optimiser_english_access_regression,
    run_v2_optimisation_guarded,
)

pytestmark = pytest.mark.django_db

QUICK = dict(max_iterations=0, run_chain=False, run_cpsat=False)


@pytest.fixture(autouse=True)
def _profiles_patch(monkeypatch, request):
    """The scaffold has no students in the database: the profiles are the test's."""
    code = request.node.callspec.params["code"]
    monkeypatch.setattr(
        v2, "build_student_profiles_for_scenario", lambda _sid, **_kw: _profiles(code)
    )


@pytest.fixture(autouse=True)
def _only_the_closing_pass_cures(settings, _flags):  # noqa: F811
    """The clash repair's weekly-pattern search is V-aware too and would cure the incident
    before the closing pass runs: it is off here so the closing pass is what is under test."""
    settings.TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED = False


@pytest.fixture(autouse=True)
def _search_finds_nothing(monkeypatch):
    """The local search would cure the incident itself (it is V-aware): it keeps the board, so
    the closing pass is what is under test."""
    from core.services import timetable_local_search_v2 as search

    monkeypatch.setattr(search, "diagnostic_driven_local_search", lambda **kw: kw["best_candidate"])


@english
def test_full_mode_closes_v_without_a_new_hard_clash(code):
    """Generate/Optimise (full): the closing pass runs after the instructor repairs, V ends 0,
    nothing required goes missing, no clash or overload appears.

    Mutation: drop the full-mode call."""
    scenario = _incident(code)
    _, clashes0, overloads0 = _week(scenario)
    result = run_v2_optimisation_guarded(scenario.id, mode="full", **QUICK)
    assert "error" not in result
    assert _v(scenario, code) == 0
    assert result["english_access_repair"]["mode"] == "full"
    assert result["english_access"]["violations"] == 0
    assert result["english_access"]["raised_by_mandatory_repairs"] == {}
    assert result["required_sections"]["status"] != "incomplete"
    _, clashes, overloads = _week(scenario)
    assert clashes <= clashes0 and overloads <= overloads0


@english
def test_current_mode_keeps_the_pass_and_the_student_gate_does_not_fire(code):
    """Optimise Current: V 27 -> 0, kept (not rolled back), and the refresh records the
    search's own score so the student gate never judges the closing pass's cost.

    Mutation: remove ('english_access_repair', ('moves',)) from _changed_keys."""
    scenario = _incident(code)
    result = run_v2_optimisation_guarded(scenario.id, mode="current", **QUICK)
    assert (result.get("persist_result") or {}).get("action") != "rolled_back_safety_regression"
    assert result["safety_blocked"] is False
    assert result["baseline_english_access"]["violations"] == 27
    report = result["english_access_repair"]
    assert report["applied"] and report["rolled_back"] is None
    assert report["before"]["violations"] == 27 and report["after"]["violations"] == 0
    assert _v(scenario, code) == 0
    assert result["english_access"]["violations"] == 0
    # The search kept nothing here, so its own score is the baseline.
    assert result["score_before_instructor_passes"] == result["baseline_score"]
    assert result["english_access_before_instructor_passes"]["violations"] == 27
    assert not (result.get("safety_regression") or {}).get("regressions")


@english
def test_backstop_blocks_a_v_rise_at_equal_placed_sections(code):
    """The runner's backstop: final V above the baseline's at equal placed sections blocks;
    a rise the mandatory repairs made, or one that places more sections, does not.

    Mutations: drop the placed-sections equality; drop the mandatory allowance; return no row."""

    def result(base, final, placed=(10, 10), raised=None):
        return {
            "baseline_english_access": {"violations": base, "placed_sections": placed[0]},
            "quality_score": {
                "english_access": {"violations": final, "placed_sections": placed[1]}
            },
            "english_access": {"raised_by_mandatory_repairs": raised or {}},
        }

    blocked = optimiser_english_access_regression(result(3, 5))
    assert blocked["blocked"] and blocked["regressions"][0]["delta"] == 2
    assert not optimiser_english_access_regression(result(3, 3))["blocked"]
    assert not optimiser_english_access_regression(result(3, 5, placed=(10, 11)))["blocked"]
    assert not optimiser_english_access_regression(result(3, 5, raised={"x": 2}))["blocked"]
    assert not optimiser_english_access_regression({})["blocked"]


@english
def test_current_mode_rolls_back_when_the_backstop_fires(code, monkeypatch):
    """A run whose final V is above the saved board's is rolled back whole.

    Mutation: leave optimiser_english_access_regression out of blocking_regressions."""
    from core.services import timetable_english_access_repair as ear
    from core.services import timetable_v2_runner as runner_mod

    scenario = _incident(code)
    monkeypatch.setattr(ear, "repair_english_access", lambda *a, **k: {"ran": False, "moves": []})
    real = runner_mod.optimiser_english_access_regression

    def forced(result):
        result = {
            **result,
            "quality_score": {"english_access": {"violations": 99, "placed_sections": 2}},
        }
        result["baseline_english_access"] = {"violations": 27, "placed_sections": 2}
        return real(result)

    monkeypatch.setattr(runner_mod, "optimiser_english_access_regression", forced)
    result = run_v2_optimisation_guarded(scenario.id, mode="current", **QUICK)
    assert result["persist_result"]["action"] == "rolled_back_safety_regression"
    assert any(
        row["metric"] == "english_access_violations"
        for row in result["safety_regression"]["regressions"]
    )
    assert _v(scenario, code) == 27  # the saved board is back
    assert result["english_access"]["violations"] == 27  # re-measured on the restored board


@pytest.mark.parametrize("branch", ["scheduler", "full_rebuild", "compact"])
@english
def test_builds_run_the_pass_after_the_engine(code, branch, monkeypatch):
    """The planner jobs' builds close with the pass and report it.

    Mutation: drop the enforce call in _execute_engine."""
    scenario = _incident(code)
    built = {"calls": 0}

    def build(*_a, **_k):
        built["calls"] += 1
        return {"built": True}

    import scheduler.bridge as bridge
    from core.services import timetable_autoplace

    monkeypatch.setattr(bridge, "build_into_scenario", build)
    monkeypatch.setattr(timetable_autoplace, "auto_place_scenario", build)
    monkeypatch.setattr(runner, "is_one_teacher_active", lambda: False)
    mode = {
        "scheduler": PlannerJob.MODE_SCHEDULER_BUILD,
        "full_rebuild": PlannerJob.MODE_FULL_REBUILD,
        "compact": PlannerJob.MODE_OPTIMISE_CURRENT,
    }[branch]
    job = SimpleNamespace(id="j", mode=mode, scenario_id=scenario.id, params={})
    result = runner._execute_engine(job)
    assert built["calls"] == 1 and result["built"] is True
    report = result["english_access_repair"]
    assert report["ran"] and report["applied"] and report["mode"] == "current"
    assert report["before"]["violations"] == 27 and _v(scenario, code) == 0


def _never(*_a, **_k):
    raise AssertionError("the closing pass ran with the rule off")


@english
def test_rule_off_adds_no_key_and_changes_nothing(code, monkeypatch):
    """TIMETABLE_ENGLISH_ACCESS_RULE off (D4): no English key on either mode's result, no
    build report, and the closing pass is never called.

    Mutation: drop the rule check in _record_and_close_english_access."""
    from core.services import timetable_english_access_repair as ear

    scenario = _incident(code)
    monkeypatch.setattr(ear, "repair_english_access", _never)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
        result = run_v2_optimisation_guarded(scenario.id, mode="current", **QUICK)
        assert "error" not in result
        assert not [k for k in result if "english" in k]
        result = run_v2_optimisation_guarded(scenario.id, mode="full", **QUICK)
        assert "error" not in result
        assert not [k for k in result if "english" in k]
        job = SimpleNamespace(
            id="j", mode=PlannerJob.MODE_SCHEDULER_BUILD, scenario_id=scenario.id, params={}
        )
        import scheduler.bridge as bridge

        monkeypatch.setattr(bridge, "build_into_scenario", lambda *_a, **_k: {"built": True})
        assert runner._execute_engine(job) == {"built": True}


@english
def test_full_mode_call_order_and_the_reinstatement_rerun(code, monkeypatch, settings):
    """Full mode calls the pass once after the instructor repairs and before the schedule
    capture, with the profiles it holds; a reinstatement that places a section runs it again.
    One run's order: the English bundle choice (D19) would run the whole Generate again
    under other arrangements, so its tries are off here.

    Mutations: drop the call; drop the re-run in the reinstatement branch."""
    from core.services import timetable_english_access_repair as ear
    from core.services import timetable_required_sections as required

    settings.TIMETABLE_ENGLISH_BUNDLE_CHOICE_FINALISTS = 0
    scenario = _incident(code)
    events = []
    real = ear.repair_english_access

    def spy_repair(sid, **kwargs):
        events.append(("ear", kwargs["mode"], kwargs["profiles"] is not None))
        return real(sid, **kwargs)

    real_capture = v2.capture_instructor_schedule_after_hard_repairs

    def spy_capture(*args, **kwargs):
        events.append(("capture",))
        return real_capture(*args, **kwargs)

    monkeypatch.setattr(ear, "repair_english_access", spy_repair)
    monkeypatch.setattr(v2, "capture_instructor_schedule_after_hard_repairs", spy_capture)
    monkeypatch.setattr(
        required,
        "maybe_reinstate_missing_required_sections",
        lambda _sid: {"newly_placed": 1},
    )
    result = run_v2_optimisation_guarded(scenario.id, mode="full", **QUICK)
    assert events[:2] == [("ear", "full", True), ("capture",)]
    assert events.count(("ear", "full", True)) == 2
    assert "english_access_repair_after_reinstatement" in result
