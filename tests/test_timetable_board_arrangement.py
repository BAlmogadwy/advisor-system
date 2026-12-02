"""Programme lanes by hand (owner 2026-12-01; PR 2, display only).

A section goes into a programme lane of one board by hand: a guarded, audited
write of its own table that changes nothing else. The lanes put it there
before any other rule and still say where the rule would; a copy carries it;
it outlives its section being made again (the scheduler's write-back); and
nothing in Generate, Optimise, seating, the scheduler, the planner or the
exports names the table.
"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    AuditLog,
    BoardSectionArrangement,
    DeliveryBoard,
    PlannerJob,
    SectionPlacement,
    TermSection,
    TimetableScenario,
)
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_STUDENT
from core.services.timetable_board_arrangement import section_key
from core.services.timetable_board_lanes import SHARED, build_board_lanes
from core.services.timetable_scenario_copy import copy_timetable_scenario
from tests import one_teacher_support as fx
from tests._import_guard import load_time_imports

pytestmark = pytest.mark.django_db
ROOT = Path(__file__).resolve().parents[1]
MEETINGS = (("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15"))
#: Nobody seated and no marks: the rule puts the section in Shared.
LENS = {"sections": {}, "courses": {}}


def _client(role: str, name: str) -> Client:
    user = User.objects.create_user(username=name)
    user.groups.add(Group.objects.get_or_create(name=role)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def http() -> Client:
    return _client(ROLE_GENERAL_ADVISOR, "lanes-advisor")


@pytest.fixture
def board():
    sc, board = fx.scenario("Lanes by hand", programs=("AI", "AI2"))
    key = fx.requirement("AI", "CS289", "Software engineering")
    fx.budget(sc, key, 2)
    section = fx.section(sc, key, "S1")
    fx.place(board, section, MEETINGS, room="R101")
    return sc, board, section


def _lane(client: Client, board, section, lane, **extra):
    body = {"board_id": board.id, "term_section_id": section.id, "lane": lane, **extra}
    return client.post("/ops/tw/section-lane/", json.dumps(body), content_type="application/json")


def _row(sc, board, section) -> dict:
    lanes = build_board_lanes(sc.pk, seating=None, lens=LENS)[str(board.pk)]
    return {**lanes["sections"][str(section.pk)], "programmes": lanes["programmes"]}


def test_a_section_goes_into_a_lane_by_hand_and_back_to_automatic(http, board) -> None:
    sc, board, section = board
    course_key, label = section_key(section)
    answer = _lane(http, board, section, "AI2")
    assert answer.status_code == 200
    assert answer.json() == {
        "ok": True,
        "board_id": board.id,
        "term_section_id": section.id,
        "course_key": course_key,
        "section": "S1",
        "lane": "AI2",
        "before": "",
        "changed": True,
        "group_before": None,
    }
    assert list(
        BoardSectionArrangement.objects.values_list("course_key", "section_label", "lane")
    ) == [(course_key, label, "AI2")]
    row = _row(sc, board, section)
    assert (row["lane"], row["reason"], row["placed"]) == ("AI2", "placed", "AI2")
    assert row["auto"] == {"lane": SHARED, "reason": "unseated"}, "where the rule would put it"
    # The same lane again: nothing written, nothing audited.
    again = _lane(http, board, section, "AI2").json()
    assert (again["changed"], again["before"]) == (False, "AI2")
    # Back to automatic: the row goes, the rule decides again.
    back = _lane(http, board, section, "").json()
    assert (back["lane"], back["before"], back["changed"]) == ("", "AI2", True)
    assert not BoardSectionArrangement.objects.exists()
    row = _row(sc, board, section)
    assert (row["lane"], row["reason"], row["placed"]) == (SHARED, "unseated", "")
    assert "auto" not in row
    audits = AuditLog.objects.filter(action="tw.board.section_lane").order_by("pk")
    assert [
        (json.loads(a.details_json)["from"], json.loads(a.details_json)["to"]) for a in audits
    ] == [("", "AI2"), ("AI2", "")]


def test_shared_is_a_lane_and_codes_read_as_the_seaters_read_them(http, board) -> None:
    sc, board, section = board
    assert _lane(http, board, section, " shared ").json()["lane"] == SHARED
    assert _row(sc, board, section)["lane"] == SHARED
    assert _lane(http, board, section, "ai").json()["lane"] == "AI"


def test_a_programme_lane_not_yet_on_the_board_joins_its_lanes(http, board) -> None:
    sc, board, section = board
    board.program = "AI"
    board.save(update_fields=["program"])
    assert _row(sc, board, section)["programmes"] == ["AI"]
    _lane(http, board, section, "AI2")
    assert _row(sc, board, section)["programmes"] == ["AI", "AI2"]


def test_refusals_write_nothing(http, board) -> None:
    sc, board, section = board
    other = fx.section(sc, section.course_key, "S2")  # not on the board

    def refused(response, status: int, code: str) -> dict:
        assert response.status_code == status, response.content
        assert response.json()["error"]["code"] == code
        return response.json()["error"]

    error = refused(_lane(http, board, section, "CYB"), 400, "INVALID_LANE")
    assert error["details"]["allowed"] == ["AI", "AI2", SHARED]
    refused(_lane(http, board, section, 5), 400, "INVALID_LANE")
    refused(
        http.post(
            "/ops/tw/section-lane/",
            json.dumps({"board_id": True, "term_section_id": section.id, "lane": "AI"}),
            content_type="application/json",
        ),
        400,
        "INVALID_INPUT",
    )
    refused(
        http.post(
            "/ops/tw/section-lane/",
            json.dumps({"term_section_id": section.id, "lane": "AI"}),
            content_type="application/json",
        ),
        400,
        "INVALID_INPUT",
    )
    # Ids int() refuses although str.isdigit() passes them ("²", past Python's
    # digit limit), and an infinite JSON number: a 400 each, never a 500.
    for bad_id in ("²", "1" * 4301, float("inf"), 2**63):
        for body in (
            {"board_id": bad_id, "term_section_id": section.id, "lane": "AI"},
            {"board_id": board.id, "term_section_id": bad_id, "lane": "AI"},
        ):
            refused(
                http.post(
                    "/ops/tw/section-lane/", json.dumps(body), content_type="application/json"
                ),
                400,
                "INVALID_INPUT",
            )
    missing = type("Missing", (), {"id": board.id + 999})()
    refused(_lane(http, missing, section, "AI"), 404, "NOT_FOUND")
    refused(_lane(http, board, other, "AI"), 404, "SECTION_NOT_ON_BOARD")
    refused(
        _lane(_client(ROLE_STUDENT, "lanes-student"), board, section, "AI"), 403, "ROLE_REQUIRED"
    )
    TimetableScenario.objects.filter(pk=sc.pk).update(status="published")
    refused(_lane(http, board, section, "AI"), 400, "SCENARIO_PUBLISHED")
    assert not BoardSectionArrangement.objects.exists()
    assert not AuditLog.objects.filter(action="tw.board.section_lane").exists()


def test_a_running_planner_job_holds_lanes_too(http, board) -> None:
    sc, board, section = board
    PlannerJob.objects.create(
        id=uuid4(), scenario_id=sc.pk, mode="optimise_current", status="running"
    )
    response = _lane(http, board, section, "AI2")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SCENARIO_BUSY"
    assert not BoardSectionArrangement.objects.exists()


def test_a_lane_by_hand_changes_nothing_else(http, board) -> None:
    sc, board, section = board

    def state():
        return (
            list(TimetableScenario.objects.filter(pk=sc.pk).values()),
            list(TermSection.objects.filter(scenario=sc).values()),
            list(SectionPlacement.objects.filter(board=board).values()),
        )

    before = state()
    assert _lane(http, board, section, "AI2").json()["changed"] is True
    assert state() == before


def test_a_lane_outlives_its_section_made_again(http, board) -> None:
    """The scheduler's write-back deletes and recreates sections; the lane is
    keyed by course and number, so it holds the new row."""
    sc, board, section = board
    _lane(http, board, section, "AI2")
    course_key = section.course_key
    SectionPlacement.objects.filter(term_section=section).delete()
    section.delete()
    again = fx.section(sc, course_key, "S1")
    fx.place(board, again, MEETINGS, room="R101")
    assert _row(sc, board, again)["lane"] == "AI2"


def test_a_copy_of_the_scenario_carries_its_lanes(http, board) -> None:
    sc, board, section = board
    _lane(http, board, section, "AI2")
    copy = copy_timetable_scenario(sc.pk, name="Lanes by hand (copy)")
    rows = BoardSectionArrangement.objects.filter(board__scenario=copy.scenario)
    assert list(rows.values_list("course_key", "section_label", "lane")) == [
        (*section_key(section), "AI2")
    ]
    new_section = TermSection.objects.get(scenario=copy.scenario, section="S1")
    new_board = copy.boards[0]
    assert _row(copy.scenario, new_board, new_section)["lane"] == "AI2"


def test_nothing_in_the_engine_names_the_lanes_by_hand() -> None:
    """Owner 2026-12-01: "never change the optimiser or the planner, it's only
    display". The table is named by its model, its migration, its one writer,
    the lanes that read it and the copy that carries it; nothing in Generate,
    Optimise, seating, the scheduler, the planner or the exports."""
    allowed = {
        "core/models.py",
        "core/migrations/0087_board_section_arrangement.py",
        "core/services/timetable_board_arrangement.py",
        "core/services/timetable_board_lanes.py",
        "core/services/timetable_scenario_copy.py",
    }
    # By the model, its related name or its table (``board_section_arrangements``
    # holds ``section_arrangements``), anywhere in the code but the tests.
    names = ("BoardSectionArrangement", "section_arrangements")
    skip = {"tests", ".git", "node_modules", ".venv", "venv"}
    found = set()
    for path in ROOT.rglob("*.py"):
        relative = path.relative_to(ROOT)
        if relative.parts[0] in skip:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(name in text for name in names):
            found.add(relative.as_posix())
    assert found == allowed
    # The endpoint imports its writer lazily: loading the views never loads it
    # (no import outside a function, anywhere in the file).
    views = (ROOT / "core/timetable_workspace_views.py").read_text(encoding="utf-8")
    assert not [name for name in load_time_imports(views) if "timetable_board_arrangement" in name]


def test_the_write_guard_leaves_an_out_of_range_id_to_the_endpoint(http, board) -> None:
    """No row has an id past a 64-bit column, and an ``__in`` lookup on one
    raises: the guard locks nothing for it and the endpoint answers, never a
    500 (a scenario id on board create, a section id on a lane move)."""
    _sc, board, _section = board
    for url, body in (
        ("/ops/tw/boards/create/", {"scenario_id": 2**63, "label": "x"}),
        ("/ops/tw/section-lane/", {"board_id": board.id, "term_section_id": 2**63, "lane": "AI"}),
    ):
        response = http.post(url, json.dumps(body), content_type="application/json")
        assert 400 <= response.status_code < 500, (url, response.status_code, response.content)


def test_board_create_answers_a_malformed_scenario_id_with_a_400(http, board) -> None:
    """Board create reads its scenario id as the section endpoints read theirs:
    "²", "x", 1e999 and 2**63 were a 500; true and 2.5 named scenario 1 and 2."""
    sc, _board, _section = board
    before = DeliveryBoard.objects.count()
    for bad in ("²", "x", float("inf"), 2**63, True, 2.5, 0, -1):
        response = http.post(
            "/ops/tw/boards/create/",
            json.dumps({"scenario_id": bad, "label": "x"}),
            content_type="application/json",
        )
        assert response.status_code == 400, (bad, response.status_code, response.content)
        assert response.json()["error"]["code"] == "VALIDATION_BOARD"
    assert DeliveryBoard.objects.count() == before
    made = http.post(
        "/ops/tw/boards/create/",
        json.dumps({"scenario_id": str(sc.pk), "label": "x"}),
        content_type="application/json",
    )
    assert made.status_code in (200, 201), made.content
