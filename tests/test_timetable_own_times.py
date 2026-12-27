"""A class's own time: a few minutes off its regular slot (``timetable_own_times``).

The owner's rule (2026-12-27): a user may start one class a little earlier or later
and it keeps its length; the students' seating and every clash count its real time;
the optimiser works as before and puts the class back unless it is locked.

* OT1 the column a class with its own time is in, and the one a new start gets;
* OT2 the change: which classes it takes, the lock, the refusals, undo and redo;
* OT3 what it says before it is saved: clashes that come and go, missing seats;
* OT4 what is found by the column and not by the time: a blocked cell, a change of
  the columns, the moves on offer, a section's move, an evening window;
* OT5 an optimiser run: unlocked classes first go back, locked ones stay;
* OT6 a copy of the timetable keeps it, and no engine reads it.

The Excel files: ``tests/test_timetable_excel_times.py`` (XT7).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.db import transaction
from django.test import Client

from core.models import DeliveryBoard, SectionPlacement, TermSection, TimetableScenario
from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN
from core.services.timetable_board_persistence import restore_scenario, snapshot_scenario
from core.services.timetable_own_times import Columns, put_back_unlocked, unlocked_count
from core.services.timetable_repair import _build_move_scope_payload, _repair_pattern_source_rows
from core.services.timetable_scenario_copy import copy_timetable_scenario
from core.services.timetable_scenario_quality import build_scenario_quality
from core.services.timetable_section_policy import create_policy_section_bundle
from core.services.timetable_v2_runner import run_v2_optimisation_guarded
from core.services.timetable_workspace import check_publish_readiness, detect_board_conflicts
from tests.one_teacher_support import budget, requirement, scenario
from tests.tw_incomplete_english_support import AM
from tests.tw_slot_verdict_support import demand

LECTURES = [
    {"label": "L1", "start": "09:00", "end": "10:15"},
    {"label": "L2", "start": "10:30", "end": "11:45"},
    {"label": "L3", "start": "13:00", "end": "14:15"},
]
LABS = [
    {"label": "Lab 1", "start": "09:00", "end": "10:40"},
    {"label": "Lab 2", "start": "13:00", "end": "14:40"},
    {"label": "Online 1", "start": "16:00", "end": "17:40", "online_only": True},
]
QUICK = {"max_iterations": 2, "run_chain": False, "run_cpsat": False}


class Week:
    """A draft timetable with one board, and someone who may change it."""

    def __init__(self, **fields: Any) -> None:
        self.sc, self.board = scenario("own times")
        self.sc.slot_config, self.sc.lab_slot_config = LECTURES, LABS
        for name, value in fields.items():
            setattr(self.sc, name, value)
        self.sc.save()
        self.http = _signed_in(ROLE_SUPER_ADMIN)

    def section(
        self, code: str, *meetings: str, label="S1", room="R1", board=None, owner=None
    ) -> TermSection:
        """``code``'s section with its classes, each as "SUN 09:00-10:15"."""
        key = f"{code}::{code}"
        ts, _ = TermSection.objects.get_or_create(
            scenario=owner or self.sc,
            course_key=key,
            section=label,
            defaults={"course_code": code, "course_number": code, "source_tag": "tw_auto"},
        )
        for meeting in meetings:
            day, time = meeting.split()
            start, end = time.split("-")
            SectionPlacement.objects.create(
                board=board or self.board,
                term_section=ts,
                day=day,
                start_time=start,
                end_time=end,
                room=room,
            )
        return ts

    def second_board(self) -> DeliveryBoard:
        return DeliveryBoard.objects.create(
            scenario=self.sc, label="Term 4", nominal_term=4, program="AI", display_order=9
        )

    def row(self, ts: TermSection, day="SUN", board=None) -> SectionPlacement:
        return SectionPlacement.objects.get(term_section=ts, day=day, board=board or self.board)

    def post(self, row: SectionPlacement, path: str, **body: Any) -> tuple[int, dict]:
        response = self.http.post(
            f"/ops/tw/placements/{row.pk}/{path}/", json.dumps(body), "application/json"
        )
        return response.status_code, response.json()

    def change(self, row: SectionPlacement, start: str, **body: Any) -> dict:
        status, answer = self.post(row, "own-time", start_time=start, **body)
        assert status == 200, answer
        return answer

    def preview(self, row: SectionPlacement, start: str, **body: Any) -> dict:
        before = self.stored()
        status, answer = self.post(row, "own-time/preview", start_time=start, **body)
        assert status == 200, answer
        assert self.stored() == before, "a preview writes nothing"
        return answer

    def refused(self, row: SectionPlacement, path="own-time", **body: Any) -> tuple[int, str]:
        before = self.stored()
        status, answer = self.post(row, path, **body)
        assert self.stored() == before, "a refused change writes nothing"
        return status, answer["error"]["code"]

    def stored(self) -> list[tuple]:
        fields = ("id", "day", "start_time", "end_time", "room", "is_locked")
        return list(SectionPlacement.objects.order_by("id").values_list(*fields, *_TEXTS))

    def rows(self, board=None) -> list[tuple[str, dict]]:
        """A board's classes as the page gets them, each with its name: "AI101 S1 SUN"."""
        board = board or self.board
        rows = self.http.get(f"/ops/tw/boards/{board.pk}/").json()["placements"]
        return [(f"{row['course_code']} {row['section']} {row['day']}", row) for row in rows]

    def shown(self, board=None) -> dict[str, str]:
        """...in words: "AI101 S1 SUN" -> "08:50-10:05 in 09:00-10:15"."""
        return {name: _words(row) for name, row in self.rows(board)}

    def goes_back(self) -> dict[str, bool]:
        """Whether the page says that the next optimiser run puts a class back, for
        each one with its own time."""
        own = [(name, row["regular_slot"]) for name, row in self.rows() if "regular_slot" in row]
        return {name: regular["goes_back"] for name, regular in own}

    def block(self, **body: Any) -> int:
        """Block cells: how many classes the page is told are in them."""
        url = f"/ops/tw/scenarios/{self.sc.pk}/blocked-slots/"
        answer = self.http.post(url, json.dumps(body), "application/json").json()
        assert answer["blocked"] is True, answer
        return answer["occupied"]

    def publish(self) -> set[str]:
        """The codes of what stops the timetable from being published."""
        return {item["code"] for item in check_publish_readiness(self.sc.pk)["blocker_items"]}


_TEXTS = ("own_start", "regular_start")


def _signed_in(role: str) -> Client:
    user = User.objects.create_user(username=f"own-times {role}")
    user.groups.add(Group.objects.get_or_create(name=role)[0])
    client = Client()
    client.force_login(user)
    return client


def _words(row: dict) -> str:
    regular = row.get("regular_slot")
    column = f" in {regular['start']}-{regular['end']}" if regular else ""
    return f"{row['start_time']}-{row['end_time']}{column}{' locked' if row['is_locked'] else ''}"


@pytest.fixture
def week(db) -> Week:
    return Week()


# ── OT1: the column ──────────────────────────────────────────────────────────


def _class(start: str, end: str, own: str = "", regular: str = "") -> SimpleNamespace:
    return SimpleNamespace(start_time=start, end_time=end, own_start=own, regular_start=regular)


@pytest.mark.parametrize(
    ("placed", "column"),
    (
        pytest.param(_class("08:50", "10:05"), "08:50-10:05", id="never had its own time"),
        pytest.param(_class("08:50", "10:05", "08:50", "09:00"), "09:00-10:15", id="has one"),
        pytest.param(_class("13:20", "15:00", "13:20", "13:00"), "13:00-14:40", id="a lab"),
        pytest.param(_class("13:00", "14:15", "08:50", "09:00"), "13:00-14:15", id="moved since"),
        pytest.param(_class("10:30", "11:45", "10:30", "09:00"), "10:30-11:45", id="a column now"),
        pytest.param(_class("08:50", "10:05", "08:50", "08:00"), "08:50-10:05", id="column gone"),
        # 13:00 is a lecture column too, but this lab belongs to the lab columns.
        pytest.param(_class("10:50", "12:30", "10:50", "10:30"), "10:50-12:30", id="other kind"),
    ),
)
def test_the_column_a_class_is_in(placed, column) -> None:
    assert "-".join(Columns(LECTURES, LABS).times(placed)) == column


@pytest.mark.parametrize(
    ("start", "home"),
    (
        ("08:45", "09:00"),
        ("09:15", "09:00"),
        ("09:45", "09:00"),  # as near to 10:30: the earlier one
        ("09:50", "10:30"),
        ("12:00", "13:00"),
        ("16:55", "13:00"),  # as far as it is, the last column is the nearest
        ("10:30", ""),  # a column's own start: a regular class
    ),
)
def test_the_column_a_new_start_belongs_to(start, home) -> None:
    assert Columns(LECTURES, LABS).home(_class("09:00", "10:15"), start) == home


def test_a_class_stays_in_its_column_while_half_of_it_does() -> None:
    columns = Columns([{"start": "09:00", "end": "10:15"}, {"start": "09:50", "end": "11:05"}], [])
    placed = _class("09:00", "10:15")
    assert columns.home(placed, "09:35") == "09:00"  # 09:50 is nearer
    assert columns.home(placed, "09:40") == "09:50"
    # The column is the one it is in now, not the time it starts at.
    assert columns.home(_class("09:35", "10:50", "09:35", "09:00"), "09:30") == "09:00"


def test_no_class_is_given_a_column_it_could_not_be_moved_to() -> None:
    columns = Columns(LECTURES, LABS)
    lab = _class("13:00", "14:40")
    assert columns.home(lab, "15:55") == "13:00", "16:00 is for online classes only"
    online = _class("16:00", "17:40")
    assert columns.home(online, "15:55") == "16:00", "a class that is already there keeps it"


# ── OT2: the change ──────────────────────────────────────────────────────────


def test_a_class_starts_earlier_and_keeps_its_length_and_its_column(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15", "TUE 09:00-10:15", "WED 13:00-14:40")
    answer = week.change(week.row(ai), "08:55", whole_section=True)

    # Both classes at that time, and not the lab at another.
    assert week.shown() == {
        "AI101 S1 SUN": "08:55-10:10 in 09:00-10:15",
        "AI101 S1 TUE": "08:55-10:10 in 09:00-10:15",
        "AI101 S1 WED": "13:00-14:40",
    }
    assert [_words(row) for row in answer["placements"]] == ["08:55-10:10 in 09:00-10:15"] * 2
    assert _words(answer["placement"]) == "08:55-10:10 in 09:00-10:15"
    assert (answer["locked"], answer["placement"]["id"]) == ([], week.row(ai).pk)


def test_one_class_alone(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15", "TUE 09:00-10:15")
    week.change(week.row(ai, "TUE"), "9:20")
    assert week.shown() == {
        "AI101 S1 SUN": "09:00-10:15",
        "AI101 S1 TUE": "09:20-10:35 in 09:00-10:15",
    }
    # Its Sunday is at another time now: "the whole section" is this class alone.
    week.change(week.row(ai, "TUE"), "09:10", whole_section=True)
    assert week.shown()["AI101 S1 SUN"] == "09:00-10:15"


def test_every_copy_of_the_class_changes_with_it(week) -> None:
    other = week.second_board()
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.section("AI101", "SUN 09:00-10:15", board=other)
    answer = week.change(week.row(ai), "09:10")
    assert week.shown() == week.shown(other) == {"AI101 S1 SUN": "09:10-10:25 in 09:00-10:15"}
    assert len(answer["placements"]) == 2


def test_a_columns_start_makes_it_a_regular_class_again(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.change(week.row(ai), "08:45")
    week.change(week.row(ai), "09:00")
    assert week.shown() == {"AI101 S1 SUN": "09:00-10:15"}
    week.change(week.row(ai), "10:20")
    assert week.shown() == {"AI101 S1 SUN": "10:20-11:35 in 10:30-11:45"}
    week.change(week.row(ai), "10:30")
    assert week.shown() == {"AI101 S1 SUN": "10:30-11:45"}
    assert set(SectionPlacement.objects.values_list(*_TEXTS)) == {("", "")}


def test_it_can_be_locked_as_it_is_saved_and_a_lock_keeps_its_time(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15", "TUE 09:00-10:15")
    week.change(week.row(ai), "09:05", lock=True)
    assert week.shown() == {
        "AI101 S1 SUN": "09:05-10:20 in 09:00-10:15 locked",
        "AI101 S1 TUE": "09:00-10:15",
    }
    assert week.refused(week.row(ai), start_time="09:10") == (400, "PLACEMENT_LOCKED")
    # The class at the same time that is locked keeps its time; the others change.
    SectionPlacement.objects.filter(day="SUN").update(
        start_time="09:00", end_time="10:15", own_start="", regular_start=""
    )
    answer = week.change(week.row(ai, "TUE"), "09:15", whole_section=True)
    assert answer["locked"] == [{"day": "SUN", "start": "09:00"}]
    assert week.shown() == {
        "AI101 S1 SUN": "09:00-10:15 locked",
        "AI101 S1 TUE": "09:15-10:30 in 09:00-10:15",
    }


def test_a_change_is_not_refused_for_a_clash(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.section("MATH102", "SUN 10:30-11:45")
    week.change(week.row(ai), "09:20")  # the same room, 09:20-10:35
    assert week.shown()["AI101 S1 SUN"] == "09:20-10:35 in 09:00-10:15"


@pytest.mark.parametrize("path", ("own-time", "own-time/preview"))
def test_what_is_refused(week, path) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15", "SUN 13:00-14:15")
    row = SectionPlacement.objects.get(term_section=ai, start_time="09:00")
    for start in ("09:03", "9.20", "24:00", "", None, 540, "23:00"):  # 23:00 ends after midnight
        refused = week.refused(row, path, start_time=start)
        assert refused == (400, "VALIDATION_PLACEMENT"), start
    assert week.refused(row, path) == (400, "VALIDATION_PLACEMENT")

    # An English section moves by its own weekly patterns.
    english = week.section("ENG101")
    create_policy_section_bundle(
        week.board,
        english,
        meetings=[{"day": d, "start_time": s, "end_time": e, "room": ""} for d, s, e in AM],
    )
    refused = week.refused(week.row(english), path, start_time="09:10")
    assert refused == (400, "COURSE_SECTION_PATTERN_REQUIRED")

    # Another timetable places this section too, and owns its time.
    theirs = TimetableScenario.objects.create(name="Owner")
    shared = week.section("CS201", "MON 09:00-10:15", owner=theirs)
    week.section("CS201", "MON 09:00-10:15", owner=theirs, board=_board_of(theirs))
    refused = week.refused(week.row(shared, "MON"), path, start_time="09:10")
    assert refused == (409, "PLACEMENT_EXTERNALLY_OWNED")

    TimetableScenario.objects.filter(pk=week.sc.pk).update(status="published")
    assert week.refused(row, path, start_time="09:10") == (400, "SCENARIO_PUBLISHED")
    row.delete()
    row.pk = 9_999_999
    assert week.refused(row, path, start_time="09:10") == (404, "NOT_FOUND")
    week.http = _signed_in(ROLE_STUDENT)
    status, _answer = week.post(week.row(ai), path, start_time="13:10")
    assert status == 403


def _board_of(sc: TimetableScenario) -> DeliveryBoard:
    return DeliveryBoard.objects.create(scenario=sc, label="Theirs", nominal_term=2, program="AI")


def test_two_classes_of_a_section_cannot_start_together(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15", "SUN 13:00-14:15")
    row = SectionPlacement.objects.get(term_section=ai, start_time="09:00")
    [one] = week.preview(row, "13:00")["classes"]
    assert one["own_section_meeting"] is True
    assert week.refused(row, start_time="13:00") == (409, "PLACEMENT_DUPLICATE")
    [one] = week.preview(row, "13:05")["classes"]
    assert one["own_section_meeting"] is False


def test_undo_and_redo_put_back_exactly_what_was_there(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15", "TUE 09:00-10:15")
    week.change(week.row(ai), "09:10")
    was = week.stored()
    answer = week.change(week.row(ai, "TUE"), "08:50", lock=True)
    then = week.stored()
    assert then != was

    # The change locked the class itself: its own undo says so.
    row = week.row(ai, "TUE")
    assert week.refused(row, restore=answer["before"]) == (400, "PLACEMENT_LOCKED")
    status, undone = week.post(row, "own-time", restore=answer["before"], override=True)
    assert (status, week.stored()) == (200, was)
    assert _words(undone["placement"]) == "09:00-10:15"
    status, _redone = week.post(row, "own-time", restore=answer["after"])
    assert (status, week.stored()) == (200, then)

    sunday = week.row(ai)
    states = week.change(sunday, "08:45")["before"]
    week.post(sunday, "lock")
    assert week.refused(sunday, restore=states) == (400, "PLACEMENT_LOCKED")


def test_a_restore_takes_only_what_the_page_was_given(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    stranger = week.row(week.section("AI102", "SUN 09:00-10:15"))
    row = week.row(ai)
    [state] = week.change(row, "09:10")["after"]
    for wrong, refused in (
        ({"placement_id": stranger.pk}, (404, "NOT_FOUND")),
        ({"start_time": "25:00"}, (400, "VALIDATION_PLACEMENT")),
        ({"own_start": "soon"}, (400, "VALIDATION_PLACEMENT")),
        ({"placement_id": "x"}, (400, "VALIDATION_PLACEMENT")),
    ):
        assert week.refused(row, restore=[{**state, **wrong}]) == refused, wrong
    for shape in ("abc", [{"placement_id": row.pk}], [5]):
        assert week.refused(row, restore=shape) == (400, "VALIDATION_PLACEMENT"), shape


def test_a_move_ends_its_own_time_and_the_moves_undo_brings_it_back(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.change(week.row(ai), "09:10")
    week.post(week.row(ai), "move", day="MON", start_time="13:00", end_time="14:15")
    assert week.shown() == {"AI101 S1 MON": "13:00-14:15"}
    week.post(week.row(ai, "MON"), "move", day="SUN", start_time="09:10", end_time="10:25")
    assert week.shown() == {"AI101 S1 SUN": "09:10-10:25 in 09:00-10:15"}


def test_putting_a_removed_class_back_gives_it_its_own_time_again(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    row = week.change(week.row(ai), "09:10")["placement"]
    assert (row["own_start"], row["regular_start"]) == ("09:10", "09:00")
    week.post(week.row(ai), "remove")
    assert week.shown() == {}
    body = {
        "board_id": week.board.pk,
        "term_section_id": ai.pk,
        **{name: row[name] for name in ("day", "start_time", "end_time", "room", *_TEXTS)},
    }
    create = "/ops/tw/placements/create/"
    response = week.http.post(create, json.dumps({**body, "own_start": "x"}), "application/json")
    assert response.status_code == 400
    response = week.http.post(create, json.dumps(body), "application/json")
    assert response.status_code == 201, response.content
    assert week.shown() == {"AI101 S1 SUN": "09:10-10:25 in 09:00-10:15"}


# ── OT3: before it is saved ──────────────────────────────────────────────────


@pytest.fixture
def both_needed(week) -> Week:
    """25 students need AI101 (Sunday 09:00) and MATH102 (Sunday 10:30), one section
    each, in one room."""
    for code in ("AI101", "MATH102"):
        requirement("AI", code, code)
        budget(week.sc, f"{code}::{code}", 1)
        demand(week.sc, f"{code}::{code}", range(1, 26))
    week.section("AI101", "SUN 09:00-10:15")
    week.section("MATH102", "SUN 10:30-11:45")
    return week


def _met(verdict: dict) -> list[tuple[str, str]]:
    return sorted((item["issue_kind"], item["other"]["course_code"]) for item in verdict["items"])


def test_the_preview_says_which_clashes_come_and_which_end(both_needed) -> None:
    week = both_needed
    row = SectionPlacement.objects.get(term_section__course_code="AI101")
    clashes = [("room", "MATH102"), ("time", "MATH102")]

    [one] = week.preview(row, "09:10")["classes"]  # 09:10-10:25: still before 10:30
    assert (_met(one["new"]), _met(one["gone"]), sum(one["staying"].values())) == ([], [], 0)
    [one] = week.preview(row, "09:20")["classes"]
    assert (_met(one["new"]), _met(one["gone"]), sum(one["staying"].values())) == (clashes, [], 0)
    assert one["new"]["items"][0]["other"]["start"] == "10:30"
    assert (one["new_start"], one["new_end"]) == ("09:20", "10:35")
    assert one["regular_slot"] == {"start": "09:00", "end": "10:15"}

    week.change(row, "09:20")
    [one] = week.preview(row, "09:25")["classes"]
    assert (_met(one["new"]), _met(one["gone"]), sum(one["staying"].values())) == ([], [], 2)
    [one] = week.preview(row, "09:00")["classes"]
    assert (_met(one["new"]), _met(one["gone"])) == ([], clashes)
    assert one["regular_slot"] is None


def test_a_clash_that_gets_worse_is_a_new_one(both_needed) -> None:
    """MATH102's second section meets at 10:40. While AI101 ends before that, the
    students who need both can take it; once it does not, no pair is left."""
    week = both_needed
    row = SectionPlacement.objects.get(term_section__course_code="AI101")
    SectionPlacement.objects.filter(pk=row.pk).update(room="R7")
    week.section("MATH102", "SUN 10:40-11:55", label="S2", room="R8")
    week.change(row, "09:20")  # ends at 10:35

    def sections(verdict: dict) -> list[tuple[str, str, str]]:
        return sorted(
            (item["other"]["section"], item["issue_kind"], item["severity"])
            for item in verdict["items"]
        )

    blocked = [("S1", "time", "critical"), ("S2", "time", "critical")]
    [one] = week.preview(row, "09:30")["classes"]  # ends at 10:45
    assert (sections(one["new"]), sections(one["gone"])) == (blocked, [])
    assert sum(one["staying"].values()) == 0
    week.change(row, "09:30")
    [one] = week.preview(row, "09:20")["classes"]
    assert (sections(one["new"]), sections(one["gone"])) == ([], blocked)
    assert one["staying"] == {"critical": 0, "warning": 1, "info": 0}, "S1's, lighter now"


def test_classes_that_change_together_are_judged_at_their_new_times(both_needed) -> None:
    week = both_needed
    SectionPlacement.objects.filter(term_section__course_code="MATH102").update(day="TUE")
    ai = week.section("AI101", "TUE 09:00-10:15")
    answer = week.preview(week.row(ai), "09:20", whole_section=True)
    assert [(one["day"], _met(one["new"])) for one in answer["classes"]] == [
        ("SUN", []),
        ("TUE", [("room", "MATH102"), ("time", "MATH102")]),
    ]
    assert [(m["day"], m["start"], m["end"]) for m in answer["moves"]] == [
        ("SUN", "09:20", "10:35"),
        ("TUE", "09:20", "10:35"),
    ]
    week.post(week.row(ai, "TUE"), "lock")
    answer = week.preview(week.row(ai), "09:20", whole_section=True)
    assert [one["day"] for one in answer["classes"]] == ["SUN"]
    assert answer["locked"] == [{"day": "TUE", "start": "09:00"}]


def test_each_class_that_changes_says_its_own_clashes_once(both_needed) -> None:
    """AI101's Tuesday class already meets MATH102's second section; students take
    the first. Twenty minutes later Sunday's meets that one, and no pair is left:
    Tuesday's clash blocks them too now, and it is Tuesday's to say."""
    week = both_needed
    SectionPlacement.objects.update(room="")
    ai = week.section("AI101", "TUE 09:00-10:15")
    week.section("MATH102", "TUE 10:00-11:15", label="S2")
    answer = week.preview(week.row(ai), "09:20", whole_section=True)
    assert [
        (one["day"], [(i["other"]["section"], i["severity"]) for i in one["new"]["items"]])
        for one in answer["classes"]
    ] == [("SUN", [("S1", "critical")]), ("TUE", [("S2", "critical")])]


def test_a_clash_the_change_causes_elsewhere_is_said_once(both_needed) -> None:
    """AI101's second section already meets MATH102 on Wednesday; students take the
    first. Twenty minutes later its Sunday class meets MATH102 too and no pair is left:
    Wednesday's clash blocks them now. It is neither Sunday's nor Tuesday's."""
    week = both_needed
    SectionPlacement.objects.update(room="")
    ai = week.section("AI101", "TUE 09:00-10:15", room="")
    week.section("MATH102", "WED 10:30-11:45", room="")
    week.section("AI101", "WED 10:30-11:45", label="S2", room="")
    answer = week.preview(week.row(ai), "09:20", whole_section=True)
    assert [
        (one["day"], sorted((i["source"], i["other"]["day"]) for i in one["new"]["items"]))
        for one in answer["classes"]
    ] == [("SUN", [("h15_effect", "WED"), ("students", "SUN")]), ("TUE", [])]


def test_a_class_never_clashes_with_its_own_copy(week) -> None:
    other = week.second_board()
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.section("AI101", "SUN 09:00-10:15", board=other)
    answer = week.preview(week.row(ai), "09:10")
    [one] = answer["classes"]
    assert (_met(one["new"]), _met(one["gone"]), sum(one["staying"].values())) == ([], [], 0)
    assert len(answer["moves"]) == 2


def test_the_midday_break_is_named_when_a_class_would_start_in_it(week) -> None:
    ai = week.section("AI101", "SUN 10:30-11:45")
    assert week.preview(week.row(ai), "11:25")["in_break"] is None
    assert week.preview(week.row(ai), "11:30")["in_break"] == ["11:30", "13:00"]
    assert week.preview(week.row(ai), "13:00")["in_break"] is None
    TimetableScenario.objects.filter(pk=week.sc.pk).update(
        slot_config=[*LECTURES, {"label": "Noon", "start": "12:00", "end": "13:15"}]
    )
    assert week.preview(week.row(ai), "11:30")["in_break"] is None, "its columns start there too"


def test_the_students_are_seated_by_the_real_time(both_needed, settings) -> None:
    week = both_needed
    settings.TIMETABLE_TIERED_OBJECTIVE_ENABLED = True
    row = SectionPlacement.objects.get(term_section__course_code="AI101")

    def missing() -> int:
        quality = build_scenario_quality(week.sc.pk, with_best=True)
        return quality["best_seats"]["total"]

    def expected(start: str) -> tuple[int, int]:
        """What the window shows: the seats missing now and after the change."""
        answer = week.preview(row, start)
        [move] = answer["moves"]
        response = week.http.post(
            f"/ops/tw/placements/{row.pk}/student-outcome-candidates/?best=1",
            json.dumps({"candidates": [{**move, "moves": answer["moves"]}]}),
            "application/json",
        )
        [candidate] = response.json()["candidates"]
        best = candidate["student_outcome"]["best"]
        return best["before"]["total"], best["after"]["total"]

    assert (missing(), expected("09:10"), expected("09:20")) == (0, (0, 0), (0, 25))
    week.change(row, "09:20")
    assert (missing(), expected("09:15")) == (25, (25, 0))
    week.change(row, "09:15")  # 09:15-10:30: MATH102 starts as it ends
    assert missing() == 0


# ── OT4: found by the column ─────────────────────────────────────────────────


def test_a_blocked_cell_is_the_column_whatever_the_time(week) -> None:
    week.sc.blocked_slots = [{"day": "SUN", "start": "09:00"}]
    week.sc.save()
    ai = week.section("AI101", "MON 09:00-10:15")
    week.change(week.row(ai, "MON"), "08:50")
    assert "board_blocked_slot_placements" not in week.publish()
    SectionPlacement.objects.update(day="SUN")
    assert "board_blocked_slot_placements" in week.publish()
    [one] = week.preview(week.row(ai), "09:10")["classes"]
    assert one["staying"]["critical"] == 1, "still in the blocked cell"
    [one] = week.preview(week.row(ai), "10:30")["classes"]
    assert [item["issue_kind"] for item in one["gone"]["items"]] == ["blocked"]


def test_blocking_counts_the_classes_in_the_column(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15", "SUN 13:00-14:15")
    early, late = SectionPlacement.objects.filter(term_section=ai).order_by("start_time")
    week.change(early, "08:50")
    week.change(late, "16:00")  # a column of labs starts then: not this lecture's
    assert week.block(day="SUN", start="09:00") == 1
    assert week.block(day="SUN", start="16:00") == 0
    assert week.block(scope="period", start="13:00") == 1
    assert week.block(scope="day", day="SUN") == 2
    assert week.block(scope="day", day="MON") == 0


def test_a_change_of_the_columns_hides_it_only_with_its_own_column(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.change(week.row(ai), "08:50")

    def save(columns: list[dict]) -> Any:
        return week.http.post(
            f"/ops/tw/scenarios/{week.sc.pk}/slots/update/",
            json.dumps({"slot_config": columns}),
            "application/json",
        )

    hides = save(LECTURES[1:])
    assert hides.status_code == 409, hides.content
    assert [row["placement_id"] for row in hides.json()["error"]["details"]["hidden"]] == [
        week.row(ai).pk
    ]
    assert save(LECTURES[:2]).status_code == 200


def test_it_is_not_offered_a_move_to_the_column_it_is_in(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.change(week.row(ai), "09:10")
    url = f"/ops/tw/placements/{week.row(ai).pk}/slot-candidates/?verdict=1&offer=manual"
    offered = {(row["day"], row["start"]) for row in week.http.get(url).json()["candidates"]}
    assert len(offered) == 5 * 3 - 1
    assert ("SUN", "09:00") not in offered


def test_another_class_of_its_section_may_move_into_its_column_and_the_clash_shows(week) -> None:
    """Two classes of a section cannot start together; any other clash is only shown."""
    ai = week.section("AI101", "SUN 09:00-10:15", "MON 09:00-10:15", "TUE 09:00-10:15")
    week.change(week.row(ai), "09:10")
    row = week.row(ai, "TUE")
    offered = week.http.get(
        f"/ops/tw/placements/{row.pk}/slot-candidates/?verdict=1&offer=manual"
    ).json()["candidates"]
    told = {(c["day"], c["start"]): c["verdict"] for c in offered}
    assert [cell for cell in told if told[cell]["own_section_meeting"]] == [("MON", "09:00")]
    [clash] = [i for i in told["SUN", "09:00"]["items"] if i["source"] == "same_course"]
    assert (clash["severity"], clash["other"]["start"]) == ("critical", "09:10")

    assert week.post(row, "move", day="MON", start_time="09:00", end_time="10:15")[0] == 409
    assert week.post(row, "move", day="SUN", start_time="09:00", end_time="10:15")[0] == 200
    assert detect_board_conflicts(week.board.pk)["summary"]["critical"] == 1


def test_moving_its_section_puts_it_in_a_column(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15", "TUE 09:00-10:15")
    week.change(week.row(ai), "09:10")
    rows = [week.row(ai), week.row(ai, "TUE")]
    there = [("MON", "10:30", "11:45"), ("WED", "10:30", "11:45")]
    for anchor in rows:  # the class with its own time, and the one without
        at = {"day": there[rows.index(anchor)][0], "start": "10:30", "end": "11:45"}
        payload, _rooms, _room = _build_move_scope_payload(
            anchor=anchor,
            scoped_placements=rows,
            excluded_placements=[],
            move_scope="all_sessions",
            planning_scope=None,
            read_shape=lambda: None,
            **at,
        )
        moves = [(move["day"], move["start"], move["end"]) for move in payload["moves"]]
        assert (moves, payload["time_delta_minutes"]) == (there, 90)
        # And the patterns a repair tries: every one on the columns.
        patterns = _repair_pattern_source_rows(anchor, rows, [], [at])
        starts = {cell[1] for row in patterns for cell in row["targets"].values()}
        assert starts == {"09:00", "10:30", "13:00"}


def test_an_evening_window_is_the_column_too(week) -> None:
    """A class of a course that is not online stands in an online-only window: the
    publish check says so, by its column, wherever in it the class starts."""
    row = week.row(week.section("AI101", "SUN 16:00-17:40"))

    def windows() -> list[str]:
        found = check_publish_readiness(week.sc.pk)["warning_items"]
        return [i["params"]["start"] for i in found if i["code"] == "online_window_room_class"]

    assert windows() == ["16:00"]
    week.change(row, "15:50")
    assert week.shown() == {"AI101 S1 SUN": "15:50-17:30 in 16:00-17:40"}
    assert windows() == ["16:00"]


# ── OT5: an optimiser run ────────────────────────────────────────────────────


def _unlocked(week: Week) -> int:
    """What the pages say before a run."""
    return week.http.get(f"/ops/tw/scenarios/{week.sc.pk}/").json()["own_times_unlocked"]


def test_unlocked_classes_go_back_and_locked_ones_stay(week) -> None:
    other = week.second_board()
    plain = week.section("AI101", "SUN 09:00-10:15", "TUE 09:00-10:15")
    week.section("AI101", "SUN 09:00-10:15", board=other)
    kept = week.section("AI102", "MON 09:00-10:15", "WED 09:00-10:15")
    week.section("AI103", "MON 13:00-14:15")
    assert (_unlocked(week), put_back_unlocked(week.sc.pk)) == (0, 0)

    week.change(week.row(plain), "09:10", whole_section=True)
    week.change(week.row(kept, "MON"), "09:10", whole_section=True)
    week.post(week.row(kept, "WED"), "lock")  # one locked class keeps its whole section
    assert _unlocked(week) == 2  # AI101's Sunday (on two boards) and its Tuesday
    assert week.goes_back() == {
        "AI101 S1 SUN": True,
        "AI101 S1 TUE": True,
        "AI102 S1 MON": False,
        "AI102 S1 WED": False,
    }

    assert (put_back_unlocked(week.sc.pk), _unlocked(week)) == (2, 0)
    assert week.shown() == {
        "AI101 S1 SUN": "09:00-10:15",
        "AI101 S1 TUE": "09:00-10:15",
        "AI102 S1 MON": "09:10-10:25 in 09:00-10:15",
        "AI102 S1 WED": "09:10-10:25 in 09:00-10:15 locked",
        "AI103 S1 MON": "13:00-14:15",
    }
    assert week.shown(other) == {"AI101 S1 SUN": "09:00-10:15"}
    assert SectionPlacement.objects.exclude(own_start="").count() == 2


def test_a_class_that_cannot_go_back_stays(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.change(week.row(ai), "09:10")
    week.section("AI101", "SUN 09:00-10:15")  # its section has another class there by now

    # Another timetable came to place this section too: its time is not ours to change.
    theirs = TimetableScenario.objects.create(name="Owner")
    cs = week.section("CS201", "MON 09:00-10:15")
    week.change(week.row(cs, "MON"), "09:10")
    week.section("CS201", "MON 09:10-10:25", board=_board_of(theirs))

    was = week.stored()
    assert (unlocked_count(week.sc.pk), put_back_unlocked(week.sc.pk)) == (0, 0)
    assert week.stored() == was
    assert week.goes_back() == {"AI101 S1 SUN": False, "CS201 S1 MON": False}


class _Undo(Exception):
    pass


@pytest.mark.parametrize("mode", ("current", "full"))
def test_the_optimiser_works_as_if_no_unlocked_class_had_changed(both_needed, mode) -> None:
    week = both_needed
    for code, days in (("CS201", "MON"), ("CS202", "WED")):
        requirement("AI", code, code)
        budget(week.sc, f"{code}::{code}", 1)
        demand(week.sc, f"{code}::{code}", range(5, 25))
        week.section(code, f"{days} 13:00-14:15", room="R2")
    locked = week.row(TermSection.objects.get(course_code="CS202"), "WED")
    week.change(locked, "13:15", lock=True)

    def run(*starts: str) -> tuple[dict, dict]:
        """The timetable after a run on it, with AI101 first at each of ``starts``."""
        try:
            with transaction.atomic():
                for start in starts:
                    week.change(
                        SectionPlacement.objects.get(term_section__course_code="AI101"), start
                    )
                result = run_v2_optimisation_guarded(week.sc.pk, mode=mode, **QUICK)
                shown = week.shown()
                raise _Undo
        except _Undo:
            return shown, result

    without, plain = run()
    after, result = run("09:20")
    assert after == without
    assert (plain.get("own_times_put_back"), result.get("own_times_put_back")) == (None, 1)
    # The locked class keeps its time, and still belongs to its column.
    assert after["CS202 S1 WED"] == "13:15-14:30 in 13:00-14:15 locked"
    columns = {"09:00", "10:30", "13:00"}
    assert {words[:5] for name, words in after.items() if "CS202" not in name} <= columns


# ── OT6: copies, and who may read it ─────────────────────────────────────────


def test_a_copy_and_a_snapshot_keep_it(week) -> None:
    ai = week.section("AI101", "SUN 09:00-10:15")
    week.change(week.row(ai), "09:10", lock=True)
    shown = week.shown()

    [copied] = copy_timetable_scenario(week.sc.pk, name="A copy").boards
    assert week.shown(copied) == shown

    snapshot = snapshot_scenario(week.sc.pk)
    SectionPlacement.objects.filter(board=week.board).delete()
    restore_scenario(week.sc.pk, snapshot)
    assert week.shown() == shown


#: Who may name the two texts or their module. An engine or a seating reader must not:
#: what an own time does to them is the class's real time and nothing else.
READERS = {
    "core/models.py",
    "core/services/timetable_board_persistence.py",
    "core/services/timetable_edit_values.py",
    "core/services/timetable_export.py",
    "core/services/timetable_group_sheet.py",
    "core/services/timetable_move_suggestions.py",
    "core/services/timetable_own_times.py",
    "core/services/timetable_per_plan_export.py",
    "core/services/timetable_repair.py",
    "core/services/timetable_slot_config.py",
    "core/services/timetable_v2_runner.py",
    "core/services/timetable_workspace.py",
    "core/timetable_workspace_views.py",
}


def test_no_engine_reads_an_own_time() -> None:
    root = Path(__file__).resolve().parents[1]
    names = re.compile(r"\b(own_start|regular_start|timetable_own_times)\b")
    readers = {
        path.relative_to(root).as_posix()
        for folder in ("core", "scheduler")
        for path in (root / folder).rglob("*.py")
        if "migrations" not in path.parts and names.search(path.read_text(encoding="utf-8"))
    }
    assert readers == READERS
    # The optimiser's runner only puts them back before it starts.
    runner = (root / "core/services/timetable_v2_runner.py").read_text(encoding="utf-8")
    assert re.findall(r"timetable_own_times import (.+)", runner) == ["put_back_unlocked"]
    assert not re.search(r"\b(own_start|regular_start)\b", runner)
