"""The best seating's counts beside the panel's greedy counts (``?best=1``).

On the bench's English access incident board (``tests.test_bench_timetable``): the
greedy seating leaves 31 STAT103 requests unseated (28 over the T2 tolerance), the
best seating 27 (24 over), as worked out by hand there; under the legacy objective,
31 ENG102 requests, the best seating 27. Without the parameter the
quality read is exactly what it was.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from core.models import ScenarioStudentCourseRequest
from core.services import timetable_exact_seating
from core.services import timetable_scenario_quality as quality_module
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.timetable_scenario_quality import build_scenario_quality
from tests._import_guard import load_time_imports
from tests.test_bench_timetable import _incident_board, flags  # noqa: F401 (a fixture)

ROOT = Path(__file__).resolve().parents[1]
GREEDY = {
    "assessed": True,
    "layout": "tiered",
    "high_risk": 0,
    "required": 28,
    "flexible": 3,
    "total": 31,
}
BEST = {**GREEDY, "required": 24, "total": 27}
UNKNOWN = {
    "assessed": False,
    "layout": None,
    "high_risk": None,
    "required": None,
    "flexible": None,
    "total": None,
    "courses": None,
}


def _short(answer, code):
    """The one course the greedy leaves 31 short here, as the Issues rows name it."""
    (course,) = answer["registration_blockers"]["courses"]
    assert (course["course_code"], course["students"]) == (code, 31)
    return course["course_key"]


@pytest.mark.django_db
def test_the_best_seating_comes_only_when_asked_beside_the_greedy_counts(flags):  # noqa: F811
    """Mutations: count on the evaluator's seated copy; always add the key; put it last."""
    sc = _incident_board()
    plain = build_scenario_quality(sc)
    asked = build_scenario_quality(sc, with_best=True)
    assert "best_seats" not in plain
    assert plain["seats"] == GREEDY
    every = build_scenario_quality(sc, with_best=True, with_blockers=True, with_lens=True)
    # Each course's count in the best seating, keyed as the greedy's blockers are.
    assert asked["best_seats"] == {**BEST, "courses": {_short(every, "STAT103"): 27}}
    rest = {key: value for key, value in asked.items() if key != "best_seats"}
    assert json.dumps(rest) == json.dumps(plain)
    # After the quality keys and any blockers, before the board's English band and any lens.
    assert list(asked).index("best_seats") == list(plain).index("assigned_student_clashes") + 1
    assert list(every).index("best_seats") == list(every).index("registration_blockers") + 1
    assert list(every)[-1] == "plan_lens"


@pytest.mark.django_db
def test_under_the_legacy_objective_only_the_total(flags):  # noqa: F811
    flags.TIMETABLE_TIERED_OBJECTIVE_ENABLED = False
    sc = _incident_board()
    asked = build_scenario_quality(sc, with_best=True, with_blockers=True)
    assert asked["seats"] == {"assessed": True, "layout": "legacy", "total": 31}
    assert asked["best_seats"] == {
        "assessed": True,
        "layout": "legacy",
        "total": 27,
        # This objective seats STAT103 and leaves ENG102 short instead.
        "courses": {_short(asked, "ENG102"): 27},
    }


@pytest.mark.django_db
def test_the_best_seating_costs_no_read_and_no_second_seating(flags, monkeypatch):  # noqa: F811
    """It counts on the inputs the greedy seated, within the panel's own budget, the greedy's
    seating as its start. Mutations: build the inputs again; drop the budget or the hint."""
    sc = _incident_board()
    seatings, calls = [], []
    real_seating = quality_module.evaluate_generated_timetable_candidate
    real_exact = timetable_exact_seating.exact_seat_counts

    def counted(*args, **kwargs):
        seatings.append(1)
        return real_seating(*args, **kwargs)

    def spied(*args, **kwargs):
        calls.append(kwargs)
        return real_exact(*args, **kwargs)

    monkeypatch.setattr(quality_module, "evaluate_generated_timetable_candidate", counted)
    monkeypatch.setattr(timetable_exact_seating, "exact_seat_counts", spied)
    build_scenario_quality(sc)  # warm: a cache filled by the first read is not this one's
    with CaptureQueriesContext(connection) as without:
        build_scenario_quality(sc)
    with CaptureQueriesContext(connection) as asked:
        build_scenario_quality(sc, with_best=True)
    assert seatings == [1, 1, 1]
    assert [q["sql"] for q in asked.captured_queries] == [
        q["sql"] for q in without.captured_queries
    ]
    (call,) = calls
    assert call["time_limit"] == quality_module.BEST_SEATS_TIME_LIMIT_SECONDS == 3.0
    assert call["max_weeks"] == quality_module.BEST_SEATS_MAX_WEEKS == 150_000
    assert len(call["hint"]) == 89  # every student's greedy seat


@pytest.mark.django_db
@pytest.mark.parametrize("reason", ["too_large", "out_of_time", "not_proven"])
def test_counts_that_cannot_be_proven_say_why_and_cost_nothing_else(
    flags,  # noqa: F811
    monkeypatch,
    reason,
):
    sc = _incident_board()
    plain = build_scenario_quality(sc)

    def refuse(*args, **kwargs):
        raise timetable_exact_seating.ExactSeatingUnavailable("refused", reason=reason)

    monkeypatch.setattr(timetable_exact_seating, "exact_seat_counts", refuse)
    asked = build_scenario_quality(sc, with_best=True)
    assert asked["best_seats"] == {**UNKNOWN, "reason": reason}
    assert {key: value for key, value in asked.items() if key != "best_seats"} == plain


@pytest.mark.django_db
def test_an_error_is_logged_and_never_costs_the_panel(flags, monkeypatch, caplog):  # noqa: F811
    sc = _incident_board()

    def boom(*args, **kwargs):
        raise RuntimeError("solver missing")

    monkeypatch.setattr(timetable_exact_seating, "exact_seat_counts", boom)
    with caplog.at_level(logging.ERROR, logger="core.services.timetable_scenario_quality"):
        asked = build_scenario_quality(sc, with_best=True, with_blockers=True)
    assert asked["best_seats"] == {**UNKNOWN, "reason": "assessment_failed"}
    assert asked["seats"] == GREEDY and asked["registration_blockers"]["assessed"] is True
    assert any("best seating" in record.getMessage() for record in caplog.records)


@pytest.mark.django_db
def test_without_a_seating_the_best_is_unknown_for_the_seatings_reason(
    flags,  # noqa: F811
    monkeypatch,
):
    sc = _incident_board()

    def boom(*args, **kwargs):
        raise RuntimeError("seating failed")

    with monkeypatch.context() as patch:
        patch.setattr(quality_module, "evaluate_generated_timetable_candidate", boom)
        failed = build_scenario_quality(sc, with_best=True)
    assert failed["seats"]["reason"] == "assessment_failed"
    assert failed["best_seats"] == {**UNKNOWN, "reason": "assessment_failed"}

    ScenarioStudentCourseRequest.objects.filter(scenario_id=sc).delete()
    nobody = build_scenario_quality(sc, with_best=True)
    assert nobody["seats"]["reason"] == "no_student_demand"
    assert nobody["best_seats"] == {**UNKNOWN, "reason": "no_student_demand"}


@pytest.fixture
def http():
    user = User.objects.create_user(username="best-seats-admin")
    user.groups.add(Group.objects.get_or_create(name=ROLE_SUPER_ADMIN)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.django_db
def test_the_endpoint_adds_the_best_seating_only_for_exactly_best_1(flags, http):  # noqa: F811
    sc = _incident_board()
    url = f"/ops/tw/scenarios/{sc}/quality/"
    assert "best_seats" not in http.get(url).json()
    for other in ("?best=0", "?best=true", "?best="):
        assert "best_seats" not in http.get(url + other).json(), other
    asked = http.get(url + "?blockers=1&best=1").json()
    assert asked["ok"] is True
    assert asked["best_seats"] == {**BEST, "courses": {_short(asked, "STAT103"): 27}}
    assert list(asked).index("best_seats") == list(asked).index("registration_blockers") + 1


#: The exact family, display and measure only, with one exception: the best seating, the
#: best moves by it, the suggested moves, and Optimise Current's exact seat stage, the one
#: engine stage that reads them, behind TIMETABLE_EXACT_OPTIMISE (docs/EXACT-OPTIMISE-DOR.md
#: §6). Its members load each other.
EXACT_FAMILY = (
    "timetable_exact_seating",
    "timetable_exact_moves",
    "timetable_move_suggestions",
    "timetable_exact_optimise",
)
#: Outside it, the only modules that name a member, and the members each names: the optimiser
#: names the stage alone (Optimise Current's Step 5b), the bench the stage too (its recorder).
EXACT_READERS = {
    "core/services/timetable_scenario_quality.py": {"timetable_exact_seating"},
    "core/services/timetable_benchmark.py": {"timetable_exact_seating", "timetable_exact_optimise"},
    "core/timetable_workspace_views.py": {"timetable_move_suggestions"},
    "core/services/timetable_optimizer_v2.py": {"timetable_exact_optimise"},
}


def test_no_engine_module_loads_the_exact_family():
    """Display and measure only, but for Optimise Current's exact seat stage: outside the
    family only the quality read, the bench, the views and the optimiser (the stage alone)
    name a member, and each imports it lazily, so Generate, seating, the scheduler, the
    planner and exports never load any of it, and the optimiser only when it runs the stage.
    Mutations: import the exact seating at the top of the quality read; import the
    suggestions at the top of the views; name the best moves in an engine module; import the
    stage at the top of the optimiser."""
    family = {f"core/services/{module}.py" for module in EXACT_FAMILY}
    sources = {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
        for folder in ("core", "scheduler")
        for path in (ROOT / folder).rglob("*.py")
    }
    assert family <= set(sources)
    named = {
        name: {module for module in EXACT_FAMILY if module in source}
        for name, source in sources.items()
        if name not in family
    }
    assert {name: members for name, members in named.items() if members} == EXACT_READERS
    for name in sorted(EXACT_READERS):
        loaded = load_time_imports(sources[name])
        assert not [m for m in loaded if any(module in m for module in EXACT_FAMILY)], name
