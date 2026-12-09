"""The best seating, applied (``/ops/tw/scenarios/<id>/best-seating/``).

The workspace's Best seating toggle shows the strip's seat and clash counts and
Issues' "Students can't register" rows off the proven-best seating instead of
the quick (greedy) one, until the next change. On the bench's English access
incident board (``tests.test_bench_timetable``) the quick seating leaves 31
STAT103 requests unseated (28 over the T2 tolerance) and the best 27 (24 over):
applied, the counts are exactly the best ones the strip already shows beside
the quick ones (``tests.test_tw_best_seats``), and the rows add up to them.
Display only: it writes nothing.
"""

from __future__ import annotations

import logging

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from core.models import ScenarioStudentCourseRequest
from core.services import timetable_exact_seating
from core.services import timetable_scenario_quality as quality_module
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.timetable_scenario_quality import (
    APPLY_BEST_TIME_LIMIT_SECONDS,
    build_best_seating,
    build_scenario_quality,
)
from tests.test_bench_timetable import _incident_board, flags  # noqa: F401 (a fixture)
from tests.test_tw_best_seats import BEST, GREEDY

UNKNOWN_SEATS = {
    "assessed": False,
    "layout": None,
    "high_risk": None,
    "required": None,
    "flexible": None,
    "total": None,
}
UNKNOWN_CLASHES = {"count": None, "students": None, "assessed": False, "source": "best_seating"}
UNKNOWN_BLOCKERS = {"assessed": False, "students": None, "requests": None, "courses": []}
KEYS = [
    "scenario_id",
    "assessed",
    "seats",
    "quick_seats",
    "assigned_student_clashes",
    "registration_blockers",
    "seconds",
]


def _written(queries) -> list[str]:
    return [
        query["sql"]
        for query in queries.captured_queries
        if query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
    ]


def _by_course(blockers) -> dict[str, int]:
    return {row["course_key"]: row["students"] for row in blockers["courses"]}


def _refused(sc, reason, *, quick=GREEDY):
    return {
        "scenario_id": sc,
        "assessed": False,
        "seats": UNKNOWN_SEATS,
        "quick_seats": quick,
        "assigned_student_clashes": UNKNOWN_CLASHES,
        "registration_blockers": UNKNOWN_BLOCKERS,
        "seconds": None,
        "reason": reason,
    }


@pytest.mark.django_db
def test_applied_the_counts_are_the_best_ones_the_strip_shows(flags):  # noqa: F811
    """Mutations: answer the quick seating's counts; name the blockers off the quick
    seating; diagnose a course over sections that do not hold the best seating's
    students (a seat looks free: reason ``unknown``); write anything."""
    sc = _incident_board()
    shown = build_scenario_quality(sc, with_best=True, with_blockers=True)
    with CaptureQueriesContext(connection) as queries:
        applied = build_best_seating(sc)
    assert _written(queries) == []
    assert list(applied) == KEYS
    assert (applied["scenario_id"], applied["assessed"]) == (sc, True)
    assert (
        applied["seats"] == BEST == {k: v for k, v in shown["best_seats"].items() if k != "courses"}
    )
    assert applied["quick_seats"] == GREEDY == shown["seats"]
    assert applied["assigned_student_clashes"] == {
        "count": 0,
        "students": 0,
        "assessed": True,
        "source": "best_seating",
    }
    blockers = applied["registration_blockers"]
    assert blockers["assessed"] is True
    # Each course's stuck students: the best seating's, as the strip's notes count them.
    assert _by_course(blockers) == shown["best_seats"]["courses"]
    assert sum(_by_course(shown["registration_blockers"]).values()) == 31
    assert (blockers["students"], blockers["requests"]) == (27, 27)
    (row,) = blockers["courses"]
    assert sum(row["reasons"].values()) == 27 and "unknown" not in row["reasons"]
    assert applied["seconds"] >= 0


@pytest.mark.django_db
def test_under_the_legacy_objective_only_the_total(flags):  # noqa: F811
    flags.TIMETABLE_TIERED_OBJECTIVE_ENABLED = False
    sc = _incident_board()
    shown = build_scenario_quality(sc, with_best=True, with_blockers=True)
    applied = build_best_seating(sc)
    assert applied["seats"] == {"assessed": True, "layout": "legacy", "total": 27}
    assert (
        applied["quick_seats"]
        == shown["seats"]
        == {
            "assessed": True,
            "layout": "legacy",
            "total": 31,
        }
    )
    # This objective seats STAT103 and leaves ENG102 short instead.
    assert _by_course(applied["registration_blockers"]) == shown["best_seats"]["courses"]


@pytest.mark.django_db
def test_the_best_seating_gets_the_full_budget_and_the_quick_seating_as_its_start(
    flags,  # noqa: F811
    monkeypatch,
):
    """Mutations: the panel's 3 s or its week cap; drop the hint."""
    sc = _incident_board()
    calls = []
    real = timetable_exact_seating.exact_seating

    def spied(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(timetable_exact_seating, "exact_seating", spied)
    assert build_best_seating(sc)["assessed"] is True
    (call,) = calls
    assert call["time_limit"] == APPLY_BEST_TIME_LIMIT_SECONDS == 20.0
    assert "max_weeks" not in call  # every week listed (the module's own cap)
    assert len(call["hint"]) == 89  # every student's quick seat


@pytest.mark.django_db
def test_out_of_time_it_says_so_and_keeps_the_quick_seating(flags):  # noqa: F811
    sc = _incident_board()
    assert build_best_seating(sc, time_limit=0.0) == _refused(sc, "out_of_time")


@pytest.mark.django_db
@pytest.mark.parametrize("reason", ["too_large", "out_of_time", "not_proven"])
def test_a_best_seating_that_cannot_be_proven_says_why(
    flags,  # noqa: F811
    monkeypatch,
    reason,
):
    sc = _incident_board()

    def refuse(*args, **kwargs):
        raise timetable_exact_seating.ExactSeatingUnavailable("refused", reason=reason)

    monkeypatch.setattr(timetable_exact_seating, "exact_seating", refuse)
    assert build_best_seating(sc) == _refused(sc, reason)


@pytest.mark.django_db
def test_a_seating_that_does_not_leave_its_own_counts_is_never_shown(
    flags,  # noqa: F811
    monkeypatch,
    caplog,
):
    """The seating's unseated requests are checked against the counts it was proven
    with: a mismatch is logged and nothing is shown. Mutation: drop the check."""
    sc = _incident_board()
    real = timetable_exact_seating.exact_seating

    def off_by_one(*args, **kwargs):
        answer = real(*args, **kwargs)
        (course,) = answer["courses"]
        return {**answer, "courses": {course: answer["courses"][course] - 1}}

    monkeypatch.setattr(timetable_exact_seating, "exact_seating", off_by_one)
    with caplog.at_level(logging.ERROR, logger="core.services.timetable_scenario_quality"):
        assert build_best_seating(sc) == _refused(sc, "assessment_failed")
    assert any("best seating" in record.getMessage() for record in caplog.records)


@pytest.mark.django_db
def test_an_error_is_logged_and_answered(flags, monkeypatch, caplog):  # noqa: F811
    sc = _incident_board()

    def boom(*args, **kwargs):
        raise RuntimeError("seating failed")

    with monkeypatch.context() as patch:
        patch.setattr(quality_module, "evaluate_generated_timetable_candidate", boom)
        with caplog.at_level(logging.ERROR, logger="core.services.timetable_scenario_quality"):
            failed = build_best_seating(sc)
    assert failed == _refused(sc, "assessment_failed", quick=UNKNOWN_SEATS)
    assert any("best seating" in record.getMessage() for record in caplog.records)

    with monkeypatch.context() as patch:
        patch.setattr(quality_module, "build_student_profiles_for_scenario", boom)
        assert build_best_seating(sc) == _refused(sc, "assessment_failed", quick=UNKNOWN_SEATS)


@pytest.mark.django_db
def test_with_no_students_there_is_nothing_to_seat(flags):  # noqa: F811
    sc = _incident_board()
    ScenarioStudentCourseRequest.objects.filter(scenario_id=sc).delete()
    assert build_best_seating(sc) == _refused(sc, "no_student_demand", quick=UNKNOWN_SEATS)


# ── the endpoint ───────────────────────────────────────────────────────────


@pytest.fixture
def http():
    user = User.objects.create_user(username="best-seating-admin")
    user.groups.add(Group.objects.get_or_create(name=ROLE_SUPER_ADMIN)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.django_db
def test_the_endpoint_answers_the_best_seating_and_writes_nothing(flags, http):  # noqa: F811
    sc = _incident_board()
    with CaptureQueriesContext(connection) as queries:
        response = http.get(f"/ops/tw/scenarios/{sc}/best-seating/")
    assert response.status_code == 200, response.content[:300]
    body = response.json()
    assert body["ok"] is True
    assert {key: body[key] for key in KEYS} | {"seconds": None} == {
        **build_best_seating(sc),
        "seconds": None,
    }
    assert _written(queries) == []


@pytest.mark.django_db
def test_the_endpoint_refuses_what_it_should(flags, http):  # noqa: F811
    sc = _incident_board()
    url = f"/ops/tw/scenarios/{sc}/best-seating/"
    assert http.get("/ops/tw/scenarios/987654/best-seating/").status_code == 404
    assert http.post(url).status_code == 405
    plain = Client()
    plain.force_login(User.objects.create_user(username="not-an-advisor"))
    assert plain.get(url).status_code == 403
    assert Client().get(url).status_code == 302  # to the login page
