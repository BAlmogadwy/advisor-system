"""The student groups on the workspace's boards (docs/STUDENT-GROUPS.md).

BG1 which board shows a level   BG2 what a board is told of its groups
BG3 the meetings other boards hold   BG4 the endpoint   BG5 the plans kept in memory
"""

from __future__ import annotations

import logging

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from core.models import (
    DeliveryBoard,
    ProgrammeRequirement,
    ScenarioStudentCourseRequest,
    SectionPlacement,
    TermSection,
)
from core.services import timetable_student_groups as groups_module
from core.services.course_identity import planner_course_key
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR
from core.services.timetable_board_groups import scenario_board_groups
from core.services.timetable_student_groups import scenario_groups
from tests.student_groups_support import GroupScenario

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _nothing_kept():
    groups_module._kept.clear()
    yield
    groups_module._kept.clear()


def _client(role: str) -> Client:
    user = User.objects.create_user(username=f"groups-{role}")
    user.groups.add(Group.objects.get_or_create(name=role)[0])
    client = Client(raise_request_exception=False)
    client.force_login(user)
    return client


def _term_2() -> GroupScenario:
    """27 regular students of AI2 Term 2: two groups by CS112, one English section."""
    fx = GroupScenario(2, 6, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15", "S2": "MON 09:00-10:15"}, limit=20)
    fx.course(2, "ENG102", {"S1": "TUE 09:00-12:00"}, limit=60)
    fx.plan("AI2", 2, "CS112", "ENG102")
    fx.students("AI2", 2, 27, "CS112", "ENG102")
    return fx


def _shown(fx: GroupScenario) -> dict[str, list[tuple[str, int]]]:
    """Board label → the levels it shows."""
    answer, _elsewhere = scenario_board_groups(fx.scenario)
    labels = {str(board.id): board.label for board in fx.boards.values()}
    return {
        labels[board_id]: [(level["program"], level["term"]) for level in board["levels"]]
        for board_id, board in answer["boards"].items()
    }


# ── BG1: which board shows a level ───────────────────────────────────────────


def test_a_level_is_on_the_board_of_its_term() -> None:
    fx = GroupScenario(2, 4, programs=("AI2", "DS2"))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.course(4, "CS114", {"S1": "MON 09:00-10:15"})
    for program in ("AI2", "DS2"):
        fx.plan(program, 2, "CS112")
        fx.plan(program, 4, "CS114")
        fx.students(program, 2, 5, "CS112")
    fx.students("DS2", 4, 5, "CS114")
    assert _shown(fx) == {"Term 2": [("AI2", 2), ("DS2", 2)], "Term 4": [("DS2", 4)]}


def test_two_boards_of_one_term_each_show_their_own_programme() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.boards[20] = DeliveryBoard.objects.create(
        scenario=fx.scenario, label="Data 2", nominal_term=2, program="DS2", display_order=9
    )
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    for program in ("AI2", "DS2"):
        fx.plan(program, 2, "CS112")
        fx.students(program, 2, 5, "CS112")
    # DS2's only section is on AI2's board: the level is still its own board's.
    assert _shown(fx) == {"Term 2": [("AI2", 2)], "Data 2": [("DS2", 2)]}


def test_of_two_boards_that_could_show_a_level_the_one_with_its_sections_does() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.boards[20] = DeliveryBoard.objects.create(
        scenario=fx.scenario, label="Term 2 b", nominal_term=2, program="", display_order=9
    )
    fx.course(20, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.plan("AI2", 2, "CS112")
    fx.students("AI2", 2, 5, "CS112")
    assert _shown(fx) == {"Term 2 b": [("AI2", 2)]}
    # As many on both: the first one.
    fx.course(2, "ENG102", {"S1": "MON 09:00-10:15"})
    fx.plan("AI2", 2, "ENG102")
    fx.ask("AI2", "ENG102")
    assert _shown(fx) == {"Term 2": [("AI2", 2)]}


def test_boards_that_name_no_term_show_the_levels_they_hold() -> None:
    fx = GroupScenario(2, 4, programs=("AI2",))
    DeliveryBoard.objects.filter(scenario=fx.scenario).update(nominal_term=None)
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.course(4, "CS114", {"S1": "MON 09:00-10:15"})
    fx.course(4, "CS116", {"S1": ""})
    fx.plan("AI2", 2, "CS112")
    fx.plan("AI2", 4, "CS114")
    fx.plan("AI2", 6, "CS116")
    fx.students("AI2", 2, 5, "CS112")
    fx.students("AI2", 4, 5, "CS114")
    fx.students("AI2", 6, 5, "CS116")  # its course is placed nowhere: no board
    assert _shown(fx) == {"Term 2": [("AI2", 2)], "Term 4": [("AI2", 4)]}


# ── BG2: what a board is told of its groups ──────────────────────────────────


def test_a_board_is_told_every_course_of_each_group() -> None:
    fx = _term_2()
    fx.course(2, "STAT103", {"S1": ""}, limit=40)
    fx.plan("AI2", 2, "STAT103")
    fx.ask("AI2", "STAT103")
    answer, elsewhere = scenario_board_groups(fx.scenario)
    board = answer["boards"][str(fx.boards[2].id)]
    [level] = board["levels"]
    head = {key: level[key] for key in ("program", "term", "regular", "limit_course", "limit")}
    assert head == {
        "program": "AI2",
        "term": 2,
        "regular": 27,
        "limit_course": "CS112",
        "limit": 20,
    }
    assert level["counted_with"] == []
    assert [(g["number"], g["students"]) for g in level["groups"]] == [(1, 14), (2, 13)]
    first = {c["code"]: (c["section"], c["students"]) for c in level["groups"][0]["courses"]}
    # A course with no section placed is in the week, said to be missing.
    assert first == {"CS112": ("S1", 14), "ENG102": ("S1", 14), "STAT103": (None, 14)}
    assert [c["section_id"] for c in level["groups"][0]["courses"] if c["code"] == "STAT103"] == [
        None
    ]
    assert answer["known"] and answer["programmes"] == ["AI2"]
    placed = set(
        SectionPlacement.objects.filter(board__scenario=fx.scenario).values_list(
            "term_section_id", flat=True
        )
    )
    assert answer["placed"] == sorted(placed) and len(placed) == 3
    assert elsewhere == {fx.boards[2].id: []}


def test_a_course_is_shown_by_its_code() -> None:
    """A course is its code and its name (CS112 is two courses)."""
    fx = _term_2()
    name = "Programming 2"
    key = planner_course_key("CS112", name)
    ProgrammeRequirement.objects.filter(course_code="CS112").update(course_name=name)
    for rows in (
        fx.scenario.section_budgets,
        TermSection.objects,
        ScenarioStudentCourseRequest.objects,
    ):
        rows.filter(course_code="CS112").update(course_name=name, course_key=key)
    answer, _elsewhere = scenario_board_groups(fx.scenario)
    [level] = answer["boards"][str(fx.boards[2].id)]["levels"]
    assert "::" in key and (level["limit_course"], level["limit"]) == ("CS112", 20)
    first = level["groups"][0]["courses"][0]
    assert (first["key"], first["code"], first["name"]) == (key, "CS112", name)


def test_a_level_no_week_was_found_for_is_not_shown(monkeypatch) -> None:
    fx = _term_2()
    monkeypatch.setattr(
        groups_module,
        "choose_weeks",
        lambda levels, *_args: ({level.key: [] for level in levels}, False),
    )
    answer, elsewhere = scenario_board_groups(fx.scenario)
    assert (answer["known"], answer["boards"], elsewhere) == (True, {}, {})


def test_levels_counted_together_say_so() -> None:
    fx = GroupScenario(2, programs=("AI2", "DS2"))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15", "S2": "MON 09:00-10:15"}, limit=20)
    for program, count in (("AI2", 12), ("DS2", 20)):
        fx.plan(program, 2, "CS112")
        fx.students(program, 2, count, "CS112")
    answer, _elsewhere = scenario_board_groups(fx.scenario)
    levels = answer["boards"][str(fx.boards[2].id)]["levels"]
    assert [(level["program"], level["counted_with"]) for level in levels] == [
        ("AI2", [["DS2", 2]]),
        ("DS2", [["AI2", 2]]),
    ]


def test_a_timetable_with_no_stored_demand_is_not_known() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.plan("AI2", 2, "CS112")
    answer, elsewhere = scenario_board_groups(fx.scenario)
    assert (answer["known"], answer["boards"], elsewhere) == (False, {}, {})


# ── BG3: the meetings other boards hold ──────────────────────────────────────


def _rows(rows) -> set[tuple[str, str, str, str]]:
    return {(p.term_section.course_code, p.term_section.section, p.day, p.start_time) for p in rows}


def test_a_board_gets_its_courses_meetings_from_other_boards_each_once() -> None:
    fx = GroupScenario(2, 4, 6, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    # A Term 2 course taught on the Term 4 board: two sections, one group.
    made = fx.course(
        4, "ENG102", {"S1": "MON 09:00-10:15, WED 09:00-10:15", "S2": "TUE 09:00-10:15"}
    )
    fx.course(4, "CS114", {"S1": "THU 09:00-10:15"})
    fx.plan("AI2", 2, "CS112", "ENG102")
    fx.students("AI2", 2, 10, "CS112", "ENG102")
    fx.place(6, made["S1"], "MON 09:00-10:15")  # the same meeting on a third board
    fx.place(2, made["S1"], "WED 09:00-10:15")  # one the board holds itself
    _answer, elsewhere = scenario_board_groups(fx.scenario)
    assert list(elsewhere) == [fx.boards[2].id]
    rows = elsewhere[fx.boards[2].id]
    # Every section of the course (S2 is in no group), never another course's.
    assert _rows(rows) == {("ENG102", "S1", "MON", "09:00"), ("ENG102", "S2", "TUE", "09:00")}
    assert len(rows) == 2 and {row.board_id for row in rows} == {fx.boards[4].id}


# ── BG4: the endpoint ────────────────────────────────────────────────────────


def _url(scenario_id: int) -> str:
    return f"/ops/tw/scenarios/{scenario_id}/student-groups/"


def test_the_endpoint_describes_a_meeting_as_its_own_board_does(settings) -> None:
    settings.TIMETABLE_INSTRUCTOR_LINKS_ENABLED = True
    settings.TIMETABLE_ONE_TEACHER_PER_SECTION = True
    settings.TIMETABLE_SECTION_PROGRAMME_PREFERENCE = True
    fx = GroupScenario(2, 4, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.course(4, "ENG102", {"S1": "MON 09:00-10:15"}, marks={"S1": "AI2"})
    fx.plan("AI2", 2, "CS112", "ENG102")
    fx.students("AI2", 2, 10, "CS112", "ENG102")
    client = _client(ROLE_GENERAL_ADVISOR)

    answer = client.get(_url(fx.scenario.id))

    assert answer.status_code == 200
    groups = answer.json()["student_groups"]
    board = groups["boards"][str(fx.boards[2].id)]
    assert [g["students"] for g in board["levels"][0]["groups"]] == [10]
    other = client.get(f"/ops/tw/boards/{fx.boards[4].id}/").json()
    assert board["elsewhere"] == other["placements"] and len(board["elsewhere"]) == 1
    # With its teacher and the programme it is mainly for.
    assert "teacher" in board["elsewhere"][0]
    assert board["elsewhere"][0]["preferred_programme"] == "AI2"
    assert groups == {**groups, "known": True, "programmes": ["AI2"]}


def test_the_endpoint_is_the_workspaces_own() -> None:
    fx = _term_2()
    assert _client(ROLE_ADVISOR).get(_url(fx.scenario.id)).status_code == 403
    client = _client(ROLE_GENERAL_ADVISOR)
    assert client.get(_url(fx.scenario.id + 1000)).status_code == 404
    assert client.post(_url(fx.scenario.id)).status_code == 405
    assert Client().get(_url(fx.scenario.id)).status_code == 302


def test_groups_that_cannot_be_planned_are_null_and_logged(monkeypatch, caplog) -> None:
    fx = _term_2()
    monkeypatch.setattr(
        groups_module, "plan_groups", lambda *_args: (_ for _ in ()).throw(RuntimeError("no plan"))
    )
    with caplog.at_level(logging.ERROR, logger="core.timetable_workspace_views"):
        answer = _client(ROLE_GENERAL_ADVISOR).get(_url(fx.scenario.id))
    assert (answer.status_code, answer.json()["student_groups"]) == (200, None)
    assert f"scenario {fx.scenario.id} could not be planned" in caplog.text


def test_reading_the_groups_writes_nothing() -> None:
    fx = _term_2()
    client = _client(ROLE_GENERAL_ADVISOR)
    with CaptureQueriesContext(connection) as queries:
        assert client.get(_url(fx.scenario.id)).status_code == 200
    statements = {query["sql"].split(None, 1)[0].upper() for query in queries}
    assert statements == {"SELECT"}


# ── BG5: the plans kept in memory ────────────────────────────────────────────


@pytest.fixture
def planned(monkeypatch) -> list[int]:
    """How many times the weeks were chosen."""
    calls: list[int] = []
    choose = groups_module.plan_groups
    monkeypatch.setattr(
        groups_module, "plan_groups", lambda *args: calls.append(1) or choose(*args)
    )
    return calls


def test_the_same_timetable_is_planned_once(planned) -> None:
    fx = _term_2()
    first = scenario_groups(fx.scenario)
    # A room or a time lock changes no group.
    SectionPlacement.objects.filter(board__scenario=fx.scenario).update(room="A1", is_locked=True)
    assert scenario_groups(fx.scenario) is first
    assert len(planned) == 1


@pytest.mark.parametrize("change", ["time", "student", "limit", "mark"])
def test_whatever_the_groups_read_makes_them_be_chosen_again(planned, settings, change) -> None:
    settings.TIMETABLE_SECTION_PROGRAMME_PREFERENCE = True
    fx = _term_2()
    scenario_groups(fx.scenario)
    placement = SectionPlacement.objects.filter(term_section__course_code="CS112").first()
    if change == "time":
        SectionPlacement.objects.filter(id=placement.id).update(day="THU")
    elif change == "student":
        fx.students("AI2", 2, 1, "CS112", "ENG102")
    elif change == "limit":
        fx.scenario.section_budgets.filter(course_code="CS112").update(max_per_section=25)
    else:
        type(placement.term_section).objects.filter(id=placement.term_section_id).update(
            preferred_programme="AI2"
        )
    after = scenario_groups(fx.scenario)
    assert len(planned) == 2
    groups_module._kept.clear()
    assert scenario_groups(fx.scenario) == after


def test_a_student_with_another_elective_makes_them_be_chosen_again(planned) -> None:
    fx = GroupScenario(8, 10, programs=("DS",))
    fx.course(10, "IS482", {"S1": "MON 09:00-10:15", "S2": "MON 10:30-11:45"})
    fx.course(10, "DS482", {"S1": "TUE 09:00-10:15"})
    fx.course(8, "DS484", {"S1": "WED 09:00-10:15"})
    fx.plan("DS", 8, "DS1")
    fx.plan("DS", 10, "IS482", "DS2")
    fx.elective("DS", "DS2", "DS482")
    fx.elective("DS", "DS1", "DS484")
    fx.students("DS", 10, 30, "IS482", "DS482")
    [changed, *_others] = fx.students("DS", 10, 30, "IS482", "DS484")
    scenario_groups(fx.scenario)
    ScenarioStudentCourseRequest.objects.filter(student_id=changed, course_code="DS484").update(
        course_code="DS482", course_key="DS482"
    )
    after = scenario_groups(fx.scenario)
    assert len(planned) == 2
    groups_module._kept.clear()
    assert scenario_groups(fx.scenario) == after


def test_a_timetable_too_large_for_the_solver_is_kept_too(planned, monkeypatch) -> None:
    """No clock chose its groups: asked again, they would be the same."""
    monkeypatch.setattr(groups_module, "SOLVER_WEEKS", 0)
    fx = _term_2()
    first = scenario_groups(fx.scenario)
    assert first.settled and scenario_groups(fx.scenario) is first
    assert len(planned) == 1


def test_a_plan_the_clock_cut_is_not_kept(planned, monkeypatch) -> None:
    fx = _term_2()
    choose = groups_module.choose_weeks
    monkeypatch.setattr(groups_module, "choose_weeks", lambda *args: (choose(*args)[0], False))
    plan = scenario_groups(fx.scenario)
    assert not plan.settled and not groups_module._kept
    scenario_groups(fx.scenario)
    assert len(planned) == 2


def test_a_goal_not_proven_in_time_says_so(monkeypatch) -> None:
    from ortools.sat.python import cp_model

    fx = _term_2()
    solve = cp_model.CpSolver.Solve
    monkeypatch.setattr(
        cp_model.CpSolver, "Solve", lambda *args: solve(*args) and cp_model.FEASIBLE
    )
    assert not scenario_groups(fx.scenario).settled
    monkeypatch.undo()
    assert scenario_groups(fx.scenario).settled


def test_the_plan_asked_for_longest_ago_leaves_a_full_memory(planned, monkeypatch) -> None:
    monkeypatch.setattr(groups_module, "KEPT_PLANS", 2)
    fx = _term_2()
    english = SectionPlacement.objects.filter(term_section__course_code="ENG102")

    def asked(day: str) -> int:
        """The timetable with English on ``day``; how many times weeks were chosen."""
        english.update(day=day)
        scenario_groups(fx.scenario)
        return len(planned)

    assert [asked("TUE"), asked("WED")] == [1, 2]
    assert asked("TUE") == 2  # kept, and now the newer of the two
    assert asked("THU") == 3  # WED leaves
    assert [asked("TUE"), asked("WED")] == [3, 4]
