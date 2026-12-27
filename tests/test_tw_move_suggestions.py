"""Suggested single-meeting moves (``timetable_move_suggestions``, "Suggest moves").

On a board built for it: ten students want AI101 (T1) and MATH102 (T2), whose one
section each meet on Sunday at 09:00, so each student is seated in only one of them:
the best seating seats them all in AI101 and leaves MATH102 ten short, seven over
its tolerance of three (seven required, three flexible). Moving either meeting to any
other column seats everyone: the suggestions are those two moves, each to its first free column,
proven by the best seating and checked by the Move dialog's own slot verdict. The
counts are the quality panel's "best" counts before and after the move. Display
only: nothing is written, and the request is laned.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from core.models import (
    DeliveryBoard,
    ScenarioStudentCourseRequest,
    SectionPlacement,
    TermSection,
    TimetableScenario,
)
from core.services import timetable_exact_moves
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.timetable_exact_seating import ExactSeatingUnavailable
from core.services.timetable_move_suggestions import (
    SUGGESTIONS_KEEP,
    SUGGESTIONS_MAX_WEEKS,
    SUGGESTIONS_TIME_LIMIT_SECONDS,
    _Candidates,
    may_suggest,
    suggest_moves,
)
from core.services.timetable_optimizer_v2 import build_section_states_for_scenario
from core.services.timetable_scenario_quality import BEST_SEATS_MAX_WEEKS, build_scenario_quality
from tests.one_teacher_support import budget, place, requirement, scenario, section
from tests.tw_incomplete_english_support import AM
from tests.tw_scenario_seating_support import PRODUCTION
from tests.tw_slot_verdict_support import demand

pytestmark = pytest.mark.django_db

LECTURES = [
    {"label": "L1", "start": "09:00", "end": "10:15"},
    {"label": "L2", "start": "10:30", "end": "11:45"},
    {"label": "L3", "start": "13:00", "end": "14:15"},
]
SUN_9 = ("SUN", "09:00", "10:15")
#: Five days of three columns, less the slot the meeting is in.
COLUMNS = 5 * 3 - 1
NOT_RANKED = {
    "available": False,
    "layout": None,
    "before": None,
    "goals": None,
    "groups": None,
    "keep": 3,
}


@pytest.fixture
def production(settings):
    for name, value in PRODUCTION.items():
        setattr(settings, name, value)
    settings.TIMETABLE_TIERED_T2_TOLERANCE = 3
    return settings


@dataclass
class Clash:
    sc: TimetableScenario
    board: DeliveryBoard
    a: TermSection  # AI101-S1
    b: TermSection  # MATH102-S1
    keys: dict[str, str]

    def placement(self, term_section: TermSection) -> SectionPlacement:
        return SectionPlacement.objects.get(term_section=term_section, board=self.board)

    def gamma(self, start: str, *, room: str, teacher: str = "") -> None:
        """AI103-S1 (wanted by nobody) on Sunday at ``start``."""
        end = {"10:30": "11:45", "13:00": "14:15"}[start]
        ts = section(self.sc, self.keys["AI103"], "S1")
        place(self.board, ts, [("SUN", start, end)], room=room, instructor_name=teacher)


def _clash(*, locked_a=False, a_teacher="", blocked=()) -> Clash:
    names = (("AI101", "ALPHA"), ("MATH102", "BETA"), ("AI103", "GAMMA"))
    keys = {code: requirement("AI", code, name) for code, name in names}
    sc, board = scenario("suggest moves")
    sc.slot_config = LECTURES
    sc.blocked_slots = [{"day": day, "start": start} for day, start in blocked]
    sc.save()
    for key in keys.values():
        budget(sc, key, 1)
    a = section(sc, keys["AI101"], "S1")
    b = section(sc, keys["MATH102"], "S1")
    place(board, a, [SUN_9], room="R1", locked=locked_a, instructor_name=a_teacher)
    place(board, b, [SUN_9], room="R2")
    demand(sc, keys["AI101"], range(1, 11))
    demand(sc, keys["MATH102"], range(1, 11))
    return Clash(sc, board, a, b, keys)


def _moves(rows: list[dict]) -> list[tuple[str, str, str]]:
    return [(row["course_code"], row["to"]["day"], row["to"]["start"]) for row in rows]


# ── the suggestions ────────────────────────────────────────────────────────


def test_the_moves_that_end_a_clash_are_suggested(production) -> None:
    """Mutations: list the groups in another order; count from the wrong goals;
    drop a row's verdict; offer the slot the meeting is in."""
    fx = _clash()
    got = suggest_moves(fx.sc.id)
    assert got["available"] is True and got["layout"] == "tiered"
    assert got["before"] == {"high_risk": 0, "required": 7, "flexible": 3, "total": 10}
    assert got["goals"] == {"high_risk": 0, "t1": 0, "t2_over": 7, "total": 10}
    assert list(got["groups"]) == ["high_risk", "required", "flexible"]
    rows = got["groups"]["required"]["best"]
    assert _moves(rows) == [("AI101", "SUN", "10:30"), ("MATH102", "SUN", "10:30")]
    assert rows[0] == {
        "placement_id": fx.placement(fx.a).id,
        "term_section_id": fx.a.id,
        "board_id": fx.board.id,
        "board_label": "Term 2",
        "course_code": "AI101",
        "course_key": fx.keys["AI101"],
        "section": "S1",
        "from": {"day": "SUN", "start": "09:00", "end": "10:15"},
        "to": {"day": "SUN", "start": "10:30", "end": "11:45"},
        "room": "R1",
        "locked": False,
        "after": {"high_risk": 0, "required": 0, "flexible": 0, "total": 0},
        "change": {"high_risk": 0, "required": -7, "flexible": -3, "total": -10},
        "goals": {"high_risk": 0, "t1": 0, "t2_over": 0, "total": 0},
        "verdict": rows[0]["verdict"],
    }
    assert rows[0]["verdict"]["severity"] == "ok"
    assert got["groups"]["required"]["unlocked"] == rows
    assert got["groups"]["high_risk"] == got["groups"]["flexible"] == {"best": [], "unlocked": []}
    coverage = got["coverage"]
    assert (coverage["meetings"], coverage["moves"], coverage["excluded"]) == (2, 2 * COLUMNS, {})
    assert coverage["complete"] is True and coverage["verdicts"] == 2


def test_a_class_with_its_own_time_is_not_offered_the_column_it_is_in(production) -> None:
    """AI101 starts at 09:05 in the 09:00 column. Mutation: compare its start."""
    fx = _clash()
    SectionPlacement.objects.filter(pk=fx.placement(fx.a).pk).update(
        start_time="09:05", end_time="10:20", own_start="09:05", regular_start="09:00"
    )
    got = suggest_moves(fx.sc.id)
    assert got["coverage"]["moves"] == 2 * COLUMNS
    assert _moves(got["groups"]["required"]["best"]) == [
        ("AI101", "SUN", "10:30"),
        ("MATH102", "SUN", "10:30"),
    ]


def test_a_locked_meeting_is_suggested_only_on_the_best_list(production) -> None:
    fx = _clash(locked_a=True)
    lists = suggest_moves(fx.sc.id)["groups"]["required"]
    assert [(row["course_code"], row["locked"]) for row in lists["best"]] == [
        ("AI101", True),
        ("MATH102", False),
    ]
    assert _moves(lists["unlocked"]) == [("MATH102", "SUN", "10:30")]


def test_a_move_the_move_dialog_calls_critical_is_never_suggested(production) -> None:
    """Teachers by their names alone: Dr A teaches AI101 and AI103, which meets on
    Sunday at 10:30, so AI101 there is a teacher clash and its first column left
    is 13:00. MATH102 may still go to 10:30. Mutation: admit every verdict."""
    production.TIMETABLE_INSTRUCTOR_LINKS_ENABLED = False
    production.TIMETABLE_ONE_TEACHER_PER_SECTION = False
    fx = _clash(a_teacher="Dr A")
    fx.gamma("10:30", room="R3", teacher="Dr A")
    rows = suggest_moves(fx.sc.id)["groups"]["required"]["best"]
    assert _moves(rows) == [("AI101", "SUN", "13:00"), ("MATH102", "SUN", "10:30")]


def test_a_room_clash_is_suggested_with_the_verdict_that_says_so(production) -> None:
    """The room can change with the move, so a room clash on the board is the one
    critical item a suggestion may carry. Mutation: refuse every critical item."""
    fx = _clash()
    fx.gamma("10:30", room="R1")
    rows = suggest_moves(fx.sc.id)["groups"]["required"]["best"]
    assert _moves(rows)[0] == ("AI101", "SUN", "10:30")
    verdict = rows[0]["verdict"]
    assert verdict["severity"] == "critical"
    assert [(item["issue_kind"], item["room"]) for item in verdict["items"]] == [("room", "R1")]


def test_blocked_times_are_never_candidates(production) -> None:
    fx = _clash(blocked=[("SUN", "10:30")])
    got = suggest_moves(fx.sc.id)
    assert got["coverage"]["moves"] == 2 * (COLUMNS - 1)
    assert _moves(got["groups"]["required"]["best"]) == [
        ("AI101", "SUN", "13:00"),
        ("MATH102", "SUN", "13:00"),
    ]


def test_a_column_where_the_course_meets_on_the_board_is_never_a_candidate(production) -> None:
    """Its other section's column, and the slot the meeting is in now."""
    fx = _clash()
    other = section(fx.sc, fx.keys["AI101"], "S2")
    place(fx.board, other, [("MON", "10:30", "11:45")], room="R4")
    moves = _Candidates(fx.sc, build_section_states_for_scenario(fx.sc.id)).moves
    mover = fx.placement(fx.a).id
    targets = {(day, start) for pid, day, start, _end in (m.key for m in moves) if pid == mover}
    assert len(targets) == COLUMNS - 1
    assert ("MON", "10:30") not in targets and ("SUN", "09:00") not in targets


def test_english_and_shared_sections_are_never_moved(production) -> None:
    """An English section moves by its own patterns, and MATH102-S1, placed on two
    boards, would be split by moving one copy. Mutation: drop either test."""
    fx = _clash()
    english = section(fx.sc, "ENG101", "S1")
    place(fx.board, english, AM, room="E1")
    second = DeliveryBoard.objects.create(
        scenario=fx.sc, label="Term 4", nominal_term=4, program="AI"
    )
    place(second, fx.b, [SUN_9], room="R2")
    got = suggest_moves(fx.sc.id)
    assert got["coverage"]["excluded"] == {"policy": 4, "shared_boards": 2}
    assert _moves(got["groups"]["required"]["best"]) == [("AI101", "SUN", "10:30")]


def test_a_section_another_scenario_places_is_never_moved(production) -> None:
    fx = _clash()
    _other, elsewhere = scenario("another")
    place(elsewhere, fx.b, [SUN_9], room="R2")
    got = suggest_moves(fx.sc.id)
    assert got["coverage"]["excluded"] == {"external": 1}
    assert _moves(got["groups"]["required"]["best"]) == [("AI101", "SUN", "10:30")]


def test_a_meeting_parked_off_the_week_is_never_moved(production) -> None:
    """The seating's state builder skips a meeting on Friday or Saturday (or on
    a day it does not read, such as "MON " with a space), so no student is
    seated in it: it is no candidate, its section's Sunday meeting is, and a
    section with no state at all is not either. Each is counted."""
    fx = _clash()
    gamma = section(fx.sc, fx.keys["AI103"], "S1")
    parked = [("FRI", "09:00", "10:15"), ("MON ", "16:00", "17:15")]  # off every column
    place(fx.board, gamma, [("SUN", "13:00", "14:15"), *parked], room="R3")
    delta = section(fx.sc, fx.keys["AI103"], "S2")
    place(fx.board, delta, [("SAT", "09:00", "10:15")], room="R4")
    got = suggest_moves(fx.sc.id)
    assert got["coverage"]["excluded"] == {"parked": 3}
    assert (got["coverage"]["meetings"], got["coverage"]["moves"]) == (3, 3 * COLUMNS)
    assert _moves(got["groups"]["required"]["best"]) == [
        ("AI101", "SUN", "10:30"),
        ("MATH102", "SUN", "10:30"),
    ]
    sunday = SectionPlacement.objects.get(term_section=gamma, day="SUN").id
    sections = build_section_states_for_scenario(fx.sc.id)
    candidates = _Candidates(fx.sc, sections)
    movers = {move.key[0] for move in candidates.moves}
    assert movers == {fx.placement(fx.a).id, fx.placement(fx.b).id, sunday}
    # A section the seating has no state for (none today but parked ones) is
    # counted with them, never moved by a guess at its meeting.
    without = [state for state in sections if "AI103" not in state.course_code]
    candidates = _Candidates(fx.sc, without)
    assert {move.key[0] for move in candidates.moves} == movers - {sunday}
    assert candidates.excluded == {"parked": 4}


def test_under_the_legacy_objective_the_student_and_total_groups(production) -> None:
    production.TIMETABLE_TIERED_OBJECTIVE_ENABLED = False
    fx = _clash()
    got = suggest_moves(fx.sc.id)
    assert got["layout"] == "legacy"
    assert got["before"] == {"tier_a_students": 0, "students": 10, "total": 10}
    assert list(got["groups"]) == ["students", "total"]
    rows = got["groups"]["students"]["best"]
    assert _moves(rows) == [("AI101", "SUN", "10:30"), ("MATH102", "SUN", "10:30")]
    assert rows[0]["change"] == {"tier_a_students": 0, "students": -10, "total": -10}


def test_the_counts_are_the_panels_best_seating_before_and_after_the_move(production) -> None:
    fx = _clash()
    got = suggest_moves(fx.sc.id)
    best = build_scenario_quality(fx.sc.id, with_best=True)["best_seats"]
    assert {key: best[key] for key in got["before"]} == got["before"]
    row = got["groups"]["required"]["best"][0]
    to = row["to"]
    SectionPlacement.objects.filter(id=row["placement_id"]).update(
        day=to["day"], start_time=to["start"], end_time=to["end"]
    )
    after = build_scenario_quality(fx.sc.id, with_best=True)["best_seats"]
    assert {key: after[key] for key in row["after"]} == row["after"]


def test_the_search_gets_the_suggestions_budget(production, monkeypatch) -> None:
    fx = _clash()
    calls = []
    real = timetable_exact_moves.best_single_moves

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(timetable_exact_moves, "best_single_moves", spy)
    suggest_moves(fx.sc.id)
    (call,) = calls
    assert call["time_limit"] == SUGGESTIONS_TIME_LIMIT_SECONDS == 30.0
    assert call["max_weeks"] == SUGGESTIONS_MAX_WEEKS == BEST_SEATS_MAX_WEEKS == 150_000
    assert call["keep"] == SUGGESTIONS_KEEP == 3


# ── when there is nothing to rank ──────────────────────────────────────────


def test_nothing_to_rank_says_why(production) -> None:
    fx = _clash()
    ScenarioStudentCourseRequest.objects.filter(scenario=fx.sc).delete()
    assert suggest_moves(fx.sc.id) == {
        **NOT_RANKED,
        "scenario_id": fx.sc.id,
        "reason": "no_student_demand",
        "coverage": None,
    }
    SectionPlacement.objects.filter(board__scenario=fx.sc).delete()
    assert suggest_moves(fx.sc.id)["reason"] == "no_placements"


@pytest.mark.parametrize("reason", ["too_large", "out_of_time", "not_proven"])
def test_a_board_that_cannot_be_proven_says_why(production, monkeypatch, reason) -> None:
    fx = _clash()

    def refuse(*args, **kwargs):
        raise ExactSeatingUnavailable("refused", reason=reason)

    monkeypatch.setattr(timetable_exact_moves, "best_single_moves", refuse)
    assert suggest_moves(fx.sc.id) == {
        **NOT_RANKED,
        "scenario_id": fx.sc.id,
        "reason": reason,
        "coverage": {"meetings": 2, "moves": 2 * COLUMNS, "excluded": {}},
    }


def test_an_error_is_logged_and_answered(production, monkeypatch, caplog) -> None:
    fx = _clash()

    def boom(*args, **kwargs):
        raise RuntimeError("solver missing")

    monkeypatch.setattr(timetable_exact_moves, "best_single_moves", boom)
    with caplog.at_level(logging.ERROR, logger="core.services.timetable_move_suggestions"):
        got = suggest_moves(fx.sc.id)
    assert (got["available"], got["reason"]) == (False, "assessment_failed")
    assert any("move suggestions" in record.getMessage() for record in caplog.records)


# ── the verdict's rule ─────────────────────────────────────────────────────


def _item(kind: str, severity: str) -> dict:
    return {"issue_kind": kind, "severity": severity, "room": None}


def _candidate(*items: dict, critical: int | None = None, **extra) -> dict:
    counts = {"critical": 0, "warning": 0, "info": 0}
    for item in items:
        counts[item["severity"]] += 1
    if critical is not None:
        counts["critical"] = critical
    return {
        "verdict": {"counts": counts, "items": list(items), **extra.pop("verdict", {})},
        **extra,
    }


@pytest.mark.parametrize(
    ("candidate", "suggested"),
    [
        (_candidate(), True),
        (_candidate(_item("crossBoard", "warning"), _item("softOverlap", "info")), True),
        (_candidate(_item("room", "critical")), True),
        (_candidate(_item("time", "critical")), False),
        (_candidate(_item("instructor", "critical"), _item("room", "critical")), False),
        (_candidate(_item("blocked", "critical")), False),
        # Eight rooms shown and a ninth critical item that is not: not a room.
        (_candidate(*[_item("room", "critical")] * 8, critical=9), False),
        (_candidate(_item("teacherRule", "warning")), False),
        (_candidate(teacher_rule_blocked=True), False),
        (_candidate(verdict={"own_section_meeting": True}), False),
        (_candidate(verdict={"own_section_meeting": False}), True),
    ],
)
def test_what_the_verdict_lets_through(candidate, suggested) -> None:
    assert may_suggest(candidate) is suggested


# ── the endpoint ───────────────────────────────────────────────────────────


@pytest.fixture
def http() -> Client:
    user = User.objects.create_user(username="suggest-moves-admin")
    user.groups.add(Group.objects.get_or_create(name=ROLE_SUPER_ADMIN)[0])
    client = Client()
    client.force_login(user)
    return client


def test_the_endpoint_answers_the_suggestions_and_writes_nothing(production, http) -> None:
    fx = _clash()
    with CaptureQueriesContext(connection) as queries:
        response = http.get(f"/ops/tw/scenarios/{fx.sc.id}/move-suggestions/")
    assert response.status_code == 200, response.content[:300]
    body = response.json()
    assert body["ok"] is True and body["available"] is True
    assert _moves(body["groups"]["required"]["best"]) == [
        ("AI101", "SUN", "10:30"),
        ("MATH102", "SUN", "10:30"),
    ]
    written = [
        query["sql"]
        for query in queries.captured_queries
        if query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
    ]
    assert written == []


def test_the_endpoint_refuses_what_it_should(production, http) -> None:
    fx = _clash()
    url = f"/ops/tw/scenarios/{fx.sc.id}/move-suggestions/"
    assert http.get("/ops/tw/scenarios/987654/move-suggestions/").status_code == 404
    assert http.post(url).status_code == 405
    plain = Client()
    plain.force_login(User.objects.create_user(username="not-an-advisor"))
    assert plain.get(url).status_code == 403
    assert Client().get(url).status_code == 302  # to the login page
