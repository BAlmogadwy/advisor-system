"""A manual timetable edit stores only values a class can have.

Whatever a manual edit clashes with, it is saved and shown (the owner's rule,
``test_tw_manual_clash_ruling``). What is refused is a value that cannot exist
(``core/services/timetable_edit_values.py``): the answer is 400 with a sentence
that names the value and says what is allowed, and nothing is stored.

* EV1 the day and time of a class moved or placed, and the ids it is placed by;
* EV2 a new planned section: its seats, its label, its meetings;
* EV3 a room or label longer than any there is;
* EV4 a cell to block;
* EV5 what stays possible: every way of writing a real time, an old odd row that
  is put right, and a move that makes two boards disagree.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    DeliveryBoard,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.timetable_section_policy import create_policy_section_bundle

pytestmark = pytest.mark.django_db

NO_DAY = "The day {} is not on the timetable. Use one of SUN, MON, TUE, WED, THU."
NO_TIME = "The {} time {} is not a time of day. Use HH:MM, from 00:00 to 23:59."
NOT_LATER = "A class from {} to {} is not possible. The end must be later than the start."
NO_SEATS = "The capacity {} is not possible. Use a whole number from 1 to 1000."
NO_ID = "{} {} is not an id. Use a whole number above 0."
NO_MEETING = "{} is not a meeting. Each one needs day, start_time and end_time."
LONG = "R" * 101
TOO_LONG = 'The {} "' + "R" * 40 + '…" is too long. Use at most 100 characters.'

SUN_9 = {"day": "SUN", "start_time": "09:00", "end_time": "10:15"}
IMPOSSIBLE = [
    ({"day": "XYZ"}, NO_DAY.format('"XYZ"')),
    ({"day": "FRIDAY"}, NO_DAY.format('"FRIDAY"')),
    ({"day": "FRI"}, NO_DAY.format('"FRI"')),
    ({"start_time": "25:99"}, NO_TIME.format("start", '"25:99"')),
    ({"start_time": "abc"}, NO_TIME.format("start", '"abc"')),
    ({"end_time": "24:00"}, NO_TIME.format("end", '"24:00"')),
    ({"start_time": "10:00", "end_time": "09:00"}, NOT_LATER.format("10:00", "09:00")),
    ({"start_time": "10:00", "end_time": "10:00"}, NOT_LATER.format("10:00", "10:00")),
]


@pytest.fixture
def http() -> Client:
    user = User.objects.create_user(username="edit-values-admin")
    user.groups.add(Group.objects.get_or_create(name=ROLE_SUPER_ADMIN)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def board() -> DeliveryBoard:
    scenario = TimetableScenario.objects.create(
        name="Edit values", academic_year="1448", term="1", gender="M", programs=["AI"]
    )
    return _board(scenario, "Term 1")


def _board(scenario: TimetableScenario, label: str) -> DeliveryBoard:
    order = scenario.boards.count() + 1
    return DeliveryBoard.objects.create(
        scenario=scenario, label=label, program="AI", nominal_term=order, display_order=order
    )


def _section(board: DeliveryBoard, code: str = "AI101") -> TermSection:
    return TermSection.objects.create(
        scenario=board.scenario, course_key=code, course_code=code, course_number=code, section="S1"
    )


def _placed(board: DeliveryBoard, section: TermSection, room: str = "R1", **slot):
    return SectionPlacement.objects.create(
        board=board, term_section=section, room=room, **{**SUN_9, **slot}
    )


def _post(http: Client, path: str, body: dict[str, Any]):
    return http.post(f"/ops/tw/{path}", json.dumps(body), content_type="application/json")


def _stored() -> tuple[list, ...]:
    return (
        list(SectionPlacement.objects.order_by("id").values()),
        list(TermSection.objects.order_by("id").values()),
        list(TermSectionMeeting.objects.order_by("id").values()),
        list(TimetableScenario.objects.order_by("id").values_list("id", "blocked_slots")),
    )


def _refused(http: Client, path: str, body: dict[str, Any], code: str, sentence: str) -> None:
    """400 in the form of these views, the sentence as it is, and no row changed."""
    before = _stored()
    response = _post(http, path, body)
    assert response.status_code == 400, response.content
    assert response.json() == {"ok": False, "error": {"code": code, "message": sentence}}
    assert _stored() == before


# ── EV1: the day and time of a class, and the ids it is placed by ─────────────


@pytest.mark.parametrize(
    "changes, sentence",
    [
        *IMPOSSIBLE,
        ({"day": ""}, NO_DAY.format('""')),
        ({"start_time": ""}, NO_TIME.format("start", '""')),
        ({"end_time": ""}, NO_TIME.format("end", '""')),
    ],
)
def test_a_class_is_not_moved_to_a_day_or_time_that_does_not_exist(
    http, board, changes, sentence
) -> None:
    row = _placed(board, _section(board))
    move = {"day": "MON", "start_time": "13:00", "end_time": "14:15", **changes}
    for body in (move, changes):  # the whole place, or only what is new
        if body is changes and "end_time" in changes and "start_time" not in changes:
            continue  # 09:00 is still a start: "24:00" and "" are refused above
        _refused(http, f"placements/{row.id}/move/", body, "VALIDATION_PLACEMENT", sentence)


@pytest.mark.parametrize("changes, sentence", IMPOSSIBLE)
def test_a_class_is_not_placed_at_a_day_or_time_that_does_not_exist(
    http, board, changes, sentence
) -> None:
    body = {"board_id": board.id, "term_section_id": _section(board).id, **SUN_9, **changes}
    _refused(http, "placements/create/", body, "VALIDATION_PLACEMENT", sentence)


@pytest.mark.parametrize(
    "value, shown", [("abc", '"abc"'), (True, "true"), (1e30, "1e+30"), ([1], "[1]"), (-1, "-1")]
)
@pytest.mark.parametrize("name", ["board_id", "term_section_id"])
def test_a_class_is_not_placed_by_an_id_that_is_not_one(http, board, name, value, shown) -> None:
    body = {"board_id": board.id, "term_section_id": _section(board).id, **SUN_9, name: value}
    sentence = NO_ID.format(name, shown)
    _refused(http, "placements/create/", body, "VALIDATION_PLACEMENT", sentence)


def test_an_english_class_is_not_moved_to_a_day_that_does_not_exist(http, board) -> None:
    [row, *_rest] = create_policy_section_bundle(
        board, _section(board, "ENG101"), day="SUN", start_time="09:00", end_time="12:00"
    )
    path = f"placements/{row.id}/move/"
    _refused(http, path, {"day": "XYZ"}, "VALIDATION_PLACEMENT", NO_DAY.format('"XYZ"'))


# ── EV2: a new planned section ───────────────────────────────────────────────


def _planned(board: DeliveryBoard, **changes) -> dict[str, Any]:
    return {
        "board_id": board.id,
        "course_code": "AI102",
        "section_label": "S1",
        "capacity": 30,
        "meetings": [{**SUN_9, "room": "R1"}],
        **changes,
    }


@pytest.mark.parametrize(
    "value, shown",
    [
        ("x", '"x"'),
        ("", '""'),
        (None, "null"),
        (1e30, "1e+30"),
        (30.5, "30.5"),
        (True, "true"),
        ([1], "[1]"),
        (-5, "-5"),
        (0, "0"),
        (1001, "1001"),
    ],
)
def test_a_section_has_between_1_and_1000_seats(http, board, value, shown) -> None:
    body = _planned(board, capacity=value)
    sentence = NO_SEATS.format(shown)
    _refused(http, "placements/create-planned/", body, "VALIDATION_PLANNED_PATTERN", sentence)


@pytest.mark.parametrize("sent, seats", [(1, 1), (1000, 1000), ("30", 30), (None, 40)])
def test_every_possible_number_of_seats_is_kept(http, board, sent, seats) -> None:
    body = _planned(board, capacity=sent)
    if sent is None:
        del body["capacity"]
    assert _post(http, "placements/create-planned/", body).status_code == 201
    assert TermSection.objects.get(course_code="AI102").available_capacity == seats


@pytest.mark.parametrize(
    "changes, sentence",
    [
        ({"board_id": "abc"}, NO_ID.format("board_id", '"abc"')),
        ({"meetings": [1]}, NO_MEETING.format("1")),
        ({"meetings": [None]}, NO_MEETING.format("null")),
        ({"meetings": ["SUN"]}, NO_MEETING.format('"SUN"')),
        # The day holds the word another refusal is told by: the code stays this one's.
        ({"meetings": [{**SUN_9, "day": "published"}]}, NO_DAY.format('"PUBLISHED"')),
        *(({"meetings": [{**SUN_9, **changes}]}, sentence) for changes, sentence in IMPOSSIBLE),
    ],
)
def test_a_planned_section_has_only_meetings_that_can_be(http, board, changes, sentence) -> None:
    body = _planned(board, **changes)
    _refused(http, "placements/create-planned/", body, "VALIDATION_PLANNED_PATTERN", sentence)


# ── EV3: a room or label longer than any there is ────────────────────────────


def _edits_with(board: DeliveryBoard, text: str) -> dict[str, tuple[str, dict[str, Any]]]:
    """Every edit that stores a room or a label, here ``text``: its path and body."""
    section = _section(board)
    row = _placed(board, section)
    english, *_rest = create_policy_section_bundle(
        board, _section(board, "ENG101"), day="SUN", start_time="09:00", end_time="12:00"
    )
    again = {"board_id": board.id, "term_section_id": section.id, **SUN_9, "day": "MON"}
    # An Undo sends each class of an English section back to its room this way.
    rooms = [{"id": english.id, "room": text}]
    return {
        "move": (f"placements/{row.id}/move/", {"room": text}),
        "place": ("placements/create/", {**again, "room": text}),
        "switch": (
            f"placements/{english.id}/switch-pattern/",
            {"pattern_id": "ENG_INTENSIVE_V1_PM", "placements": rooms},
        ),
        "plan": (
            "placements/create-planned/",
            _planned(board, meetings=[{**SUN_9, "day": "TUE", "room": text}]),
        ),
        "plan a label": ("placements/create-planned/", _planned(board, section_label=text)),
    }


@pytest.mark.parametrize("edit", ("move", "place", "switch", "plan", "plan a label"))
def test_no_edit_stores_a_room_or_label_of_more_than_100_characters(http, board, edit) -> None:
    path, body = _edits_with(board, LONG)[edit]
    code = "VALIDATION_PLANNED_PATTERN" if edit.startswith("plan") else "VALIDATION_PLACEMENT"
    name = "section label" if edit == "plan a label" else "room"
    _refused(http, path, body, code, TOO_LONG.format(name))


@pytest.mark.parametrize("edit", ("move", "place", "switch", "plan", "plan a label"))
def test_every_edit_stores_a_room_or_label_of_100_characters(http, board, edit) -> None:
    path, body = _edits_with(board, "R" * 100)[edit]
    response = _post(http, path, body)
    assert response.status_code in (200, 201), response.content
    stored = SectionPlacement.objects.values_list("room", "term_section__section")
    assert "R" * 100 in {text for row in stored for text in row}


# ── EV4: a cell to block ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "day, start, sentence",
    [
        ("zzz", "qq", NO_DAY.format('"zzz"')),
        ("zzz", "09:00", NO_DAY.format('"zzz"')),
        ("sun", "09:00", NO_DAY.format('"sun"')),  # matched by its own text: never SUN
        ("SUN", "qq", NO_TIME.format("start", '"qq"')),
        ("SUN", "25:99", NO_TIME.format("start", '"25:99"')),
        ("SUN", "9:00", NO_TIME.format("start", '"9:00"')),
    ],
)
def test_only_a_cell_a_board_can_have_is_blocked(http, board, day, start, sentence) -> None:
    path = f"scenarios/{board.scenario_id}/blocked-slots/"
    _refused(http, path, {"day": day, "start": start}, "VALIDATION", sentence)


def test_a_blocked_cell_is_a_column_as_the_timetable_writes_it(http, board) -> None:
    scenario = board.scenario
    odd = {"day": "zzz", "start": "qq"}
    scenario.slot_config = [{"label": "A", "start": "8:30", "end": "9:45"}]
    scenario.lab_slot_config = [{"label": "Lab A", "start": "8:30", "end": "10:10"}]
    scenario.blocked_slots = [odd]
    scenario.save(update_fields=["slot_config", "lab_slot_config", "blocked_slots"])
    path = f"scenarios/{scenario.id}/blocked-slots/"

    # Its own column, and one of the English table, which is not among its own.
    own, english = {"day": "SUN", "start": "8:30"}, {"day": "MON", "start": "13:00"}
    for cell in (own, english):
        assert _post(http, path, cell).json()["blocked"] is True
    # A cell stored before can still be taken off.
    assert _post(http, path, odd).json()["blocked_slots"] == [own, english]


# ── EV5: what stays possible ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "sent, stored",
    [
        (("mon", "8:30", "9:45"), ("MON", "08:30", "09:45")),
        ((" TUE ", " 08:00:00", "09:15:00 "), ("TUE", "08:00", "09:15")),
        (("THU", "21:20", "22:30"), ("THU", "21:20", "22:30")),  # an evening class
        (("WED", "00:00", "23:59"), ("WED", "00:00", "23:59")),
    ],
)
def test_a_real_day_and_time_is_stored_in_the_timetables_own_form(
    http, board, sent, stored
) -> None:
    section = _section(board)
    row = _placed(board, section)
    slot = dict(zip(("day", "start_time", "end_time"), sent, strict=True))

    assert _post(http, f"placements/{row.id}/move/", slot).status_code == 200
    row.refresh_from_db()
    assert (row.day, row.start_time, row.end_time) == stored

    row.delete()
    body = {"board_id": str(board.id), "term_section_id": section.id, **slot}
    assert _post(http, "placements/create/", body).status_code == 201
    assert SectionPlacement.objects.values_list("day", "start_time", "end_time").get() == stored


def test_an_old_row_that_cannot_be_can_change_its_room_and_be_put_right(http, board) -> None:
    row = _placed(board, _section(board), day="XYZ", start_time="10:00", end_time="09:00")
    path = f"placements/{row.id}/move/"

    same = {"day": "XYZ", "start_time": "10:00", "end_time": "09:00", "room": "R2"}
    for room, body in (("R2", same), ("R3", {"room": "R3"})):
        assert _post(http, path, body).status_code == 200
        row.refresh_from_db()
        assert (row.day, row.room) == ("XYZ", room)

    _refused(http, path, {"day": "SUN"}, "VALIDATION_PLACEMENT", NOT_LATER.format("10:00", "09:00"))
    assert _post(http, path, {**SUN_9, "room": "R3"}).status_code == 200
    row.refresh_from_db()
    assert (row.day, row.start_time, row.end_time, row.room) == ("SUN", "09:00", "10:15", "R3")


def test_a_move_that_makes_two_boards_disagree_is_saved_and_then_shown(http, board) -> None:
    other = _board(board.scenario, "Term 2")
    shared = _section(board)
    row = _placed(board, shared)
    _placed(other, shared)
    _placed(other, _section(board, "AI102"), room="R2", day="MON")

    def warnings() -> list[str]:
        body = _http_get(http, f"scenarios/{board.scenario_id}/readiness/")["readiness"]
        assert body["ready"] is True
        return [item["code"] for item in body["warning_items"]]

    assert warnings() == []
    # To another time than its own copy, into the room of a class on that board.
    move = {**SUN_9, "day": "MON", "room": "R2"}
    assert _post(http, f"placements/{row.id}/move/", move).status_code == 200
    row.refresh_from_db()
    assert (row.day, row.room) == ("MON", "R2")
    assert warnings() == ["cross_board_section_times", "cross_board_room_conflicts"]


def _http_get(http: Client, path: str) -> dict[str, Any]:
    response = http.get(f"/ops/tw/{path}")
    assert response.status_code == 200, response.content
    return response.json()
