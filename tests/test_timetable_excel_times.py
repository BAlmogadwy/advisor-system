"""Every class in an exported timetable shows its own day, time and room.

Each small timetable here is exported whole and per programme, read back by
``timetable_workbook_reader`` from what is on the paper alone, and compared with
the database. A programme's term sheet is checked both ways it can be drawn:
packed by time (no student demand is stored) and as the level's student groups.

* XT1 a class prints its own time whenever its column's heading does not say it:
  it ends at another time, or its cell is merged across columns;
* XT2 no class is left out: one that fits no period has a column of its own, and one
  on a day its week has no row for is listed, with its room, in the note under it;
* XT3 the side lists start after the sheet's own last column;
* XT4 a class its column does describe looks as it always did;
* XT5 a class that holds no room itself prints the room of its own meeting, not
  of another one its section has that day;
* XT6 the name of a room can be read on its table: a lab's is dark on its light
  fill, a lecture room's white on its green;
* XT7 a class that starts a few minutes off its slot is in its slot's column and
  prints its own time, on every sheet; one further off is drawn where it is;
* XT8 pink says one thing in the weeks of every sheet: two classes at the same time.
"""

from __future__ import annotations

import re
from collections import defaultdict
from colorsys import rgb_to_hsv
from pathlib import Path
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook

from core.models import (
    Instructor,
    Programme,
    Room,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
)
from core.services.timetable_export import export_scenario_xlsx, export_section_teachers
from core.services.timetable_per_plan_export import export_scenario_per_plan
from core.services.timetable_pr4_instructor import normalise_instructor
from tests.student_groups_support import GroupScenario, lines
from tests.timetable_workbook_reader import (
    DAY_CODES,
    Report,
    check_combined,
    check_per_plan,
    read_grids,
)

pytestmark = pytest.mark.django_db

WHOLE, BY_TIME, BY_GROUP = "whole timetable", "programme by time", "programme by group"
every_export = pytest.mark.parametrize("kind", (WHOLE, BY_TIME, BY_GROUP))
SHEET = "Term 2"
RED = "00C03030"
NOT_ABOVE = "in the table above: "  # in the note of a week, of a room and of a teacher


def _columns(*times: str) -> list[dict[str, str]]:
    return [dict(zip(("start", "end"), time.split("-"), strict=True)) for time in times]


def _english(meeting: str) -> str:
    """One complete week of ENG101 or ENG102: four days at one time."""
    return ", ".join(f"{day} {meeting}" for day in ("SUN", "MON", "WED", "THU"))


def _timetable(classes: dict[str, str], *, grouped: bool = False, **fields) -> GroupScenario:
    """One board of AI2's Term 2 with ``{"CS112 S1": "SUN 09:00-10:15 R1, ..."}``, all
    taught by one teacher. A room named LAB... is a lab. ``grouped``: 25 students ask
    for every course, so the programme's sheets show student groups."""
    made = GroupScenario(2, **fields)
    for name, meetings in classes.items():
        code, label = name.split()
        section = made.course(2, code, {label: ""})[label]
        for meeting in meetings.split(", "):
            day, time, room = meeting.split()
            made.place(2, section, f"{day} {time}", room=room)
            start, end = time.split("-")
            TermSectionMeeting.objects.create(
                term_section=section, day=day, start_time=start, end_time=end, instructor="Dr A"
            )
            Room.objects.get_or_create(
                room_code=room,
                defaults={"room_type": "lab" if room.startswith("LAB") else "lecture"},
            )
        made.plan("AI2", 2, code)
    if grouped:
        made.students("AI2", 2, 25, *(name.split()[0] for name in classes))
    return made


def _workbook(made: GroupScenario, kind: str):
    if kind == WHOLE:
        path = export_scenario_xlsx(made.scenario.id)
    else:
        path, _name, is_zip = export_scenario_per_plan(made.scenario.id)
        assert not is_zip  # one programme
    try:
        workbook = load_workbook(path, rich_text=True)
    finally:
        Path(path).unlink()
    # Drawn the way the test says: a week per student group, or not.
    assert any("AI2 Level 2-1" in line for line in lines(workbook[SHEET])) == (kind == BY_GROUP)
    return workbook


def _read(workbook, made: GroupScenario, kind: str) -> dict[str, Report]:
    """What a reader of the finished sheets gets wrong, kind of sheet by kind."""
    teachers = export_section_teachers(made.scenario.id)[0]
    if kind == WHOLE:
        return check_combined(workbook, made.scenario, teachers)
    placements = SectionPlacement.objects.filter(board__scenario=made.scenario)
    drawn = {SHEET: list(placements.select_related("term_section"))}
    return check_per_plan(workbook, made.scenario, drawn, teachers)


def _all_right(classes: dict[str, str], kind: str, **fields):
    """Every sheet of the export reads as the database: each class once in its
    term's grid, under its room and under its teacher. The workbook."""
    made = _timetable(classes, grouped=kind == BY_GROUP, **fields)
    workbook = _workbook(made, kind)
    reports = _read(workbook, made, kind)
    assert [fault for report in reports.values() for fault in report.faults()] == []

    meetings = [(name, one) for name, times in classes.items() for one in times.split(", ")]
    in_rooms = [name for name, _one in meetings if kind != WHOLE or not name.startswith("ENG10")]
    assert [report.compared for report in reports.values()] == [
        len(meetings),
        len(in_rooms),
        len(meetings),
    ]
    return workbook


def _merged(cell) -> str:
    """The cells ``cell`` is merged across, "" for none."""
    areas = cell.parent.merged_cells.ranges
    return next((str(area) for area in areas if cell.coordinate in area), "")


# ── XT1: its own time ────────────────────────────────────────────────────────


@every_export
def test_classes_that_share_a_cell_each_print_their_own_time(kind) -> None:
    _all_right(
        {
            "CS111 S1": "WED 13:00-14:15 R1",  # exactly the column
            "CS211 S1": "WED 13:00-14:40 R1",
            "CS311 S1": "WED 13:00-14:30 R1",
        },
        kind,
    )


@every_export
def test_a_class_that_only_starts_with_its_column_says_when_it_ends(kind) -> None:
    _all_right({"CS111 S1": "SUN 09:00-10:05 R1, TUE 09:00-09:50 R2"}, kind)


@every_export
def test_classes_inside_a_three_hour_english_lecture_keep_their_times(kind) -> None:
    _all_right(
        {
            "ENG101 S1": _english("09:00-12:00 R1"),
            "CS111 S1": "SUN 09:00-10:15 R2",  # exactly a column the lecture covers
            "CS211 S1": "SUN 10:30-11:45 R3",  # and another
            "CS311 S1": "SUN 10:45-12:25 R4",
        },
        kind,
    )


@every_export
def test_english_lectures_that_share_columns_are_drawn_in_one_cell(kind) -> None:
    workbook = _all_right(
        {
            "ENG101 S1": "SUN 09:00-12:00 R1",
            "ENG102 S1": "SUN 11:00-14:00 R2",
            "CS111 S1": "SUN 13:00-14:15 R3",
        },
        kind,
    )
    [cell] = _day_cells(workbook[SHEET], "Sunday").values()
    assert _merged(cell) == f"B{cell.row}:D{cell.row}"  # the three periods until 14:15


@every_export
def test_an_english_lecture_no_column_starts_with_is_shown_once(kind) -> None:
    _all_right({"ENG102 S1": "SUN 13:05-16:05 R1, TUE 12:30-15:30 R1"}, kind)


@every_export
def test_two_columns_with_one_start_each_hold_their_own_classes(kind) -> None:
    _all_right(
        {"CS111 S1": "SUN 09:00-10:15 R1", "CS211 S1": "MON 09:00-10:40 R1"},
        kind,
        slot_config=_columns("09:00-10:15", "09:00-10:40", "11:00-12:15"),
        lab_slot_config=_columns("09:00-10:40"),
    )


def test_the_time_a_class_prints() -> None:
    from core.services.timetable_export import own_time

    period = (9 * 60, 10 * 60 + 15)
    lab = SectionPlacement(day="SUN", start_time="09:00", end_time="10:40")
    odd = SectionPlacement(day="SUN", start_time="9:00", end_time="10:15")

    assert own_time(odd, period) == ""  # 9:00 is 09:00
    assert own_time(lab, period) == "09:00-10:40"
    assert own_time(lab, None) == "09:00-10:40"  # a merged cell has no heading


# ── XT7: a few minutes off its slot ───────────────────────────────────────────


def _start_off_its_slot(code: str, slot: str, time: str) -> None:
    start, end = time.split("-")
    SectionPlacement.objects.filter(term_section__course_code=code).update(
        start_time=start, end_time=end, own_start=start, regular_start=slot.split("-")[0]
    )


@every_export
def test_a_class_a_few_minutes_off_its_slot_is_in_its_column_with_its_time(kind) -> None:
    """Before and after they start off their slots, the classes are in the same columns
    on every sheet, then with their real times. Each new time could be another column's
    too: it shares as many minutes with that one, or starts as a column of the other
    kind does. The file asks the database no more often for them. Mutations: find a
    class by its start; by the sheet's own columns."""
    classes = {
        "CS111 S1": ("SUN", "10:50-12:05", "10:40-11:55", "R1"),
        "CS211 S1": ("MON", "10:50-12:05", "10:45-12:00", "R1"),
        "CS311 S1": ("TUE", "13:00-14:40", "13:15-14:55", "LAB1"),
        "CS411 S1": ("WED", "10:45-12:25", "10:30-12:10", "LAB1"),
    }
    made = _timetable(
        {name: f"{day} {slot} {room}" for name, (day, slot, _time, room) in classes.items()},
        grouped=kind == BY_GROUP,
    )
    with CaptureQueriesContext(connection) as asked:
        regular = _drawn_in(_workbook(made, kind))
    assert {name for _sheet, name in regular} == set(classes) and len(regular) == 3 * len(classes)
    for name, (_day, slot, time, _room) in classes.items():
        _start_off_its_slot(name.split()[0], slot, time)
    with CaptureQueriesContext(connection) as asked_again:
        workbook = _workbook(made, kind)

    assert _drawn_in(workbook) == regular
    assert len(asked_again) == len(asked)
    reports = _read(workbook, made, kind)
    assert [fault for report in reports.values() for fault in report.faults()] == []
    assert [report.compared for report in reports.values()] == [4, 4, 4]
    for sheet in (SHEET, "Rooms", "Instructors"):
        cells = [cell for row in workbook[sheet].iter_rows() for cell in row]
        written = " ".join(str(cell.value) for cell in cells if cell.value)
        assert [time for _d, _s, time, _r in classes.values() if time not in written] == [], sheet
        assert NOT_ABOVE not in written, sheet


@every_export
def test_a_class_further_off_its_slot_is_drawn_where_it_is(kind) -> None:
    """Three labs of one slot, each later than the one before, go from the first column
    over both to the second, by the minutes they take of each. A lecture that has left
    them all has a column of its own."""
    classes = {
        "CS311 S1": ("SUN", "14:45-16:25", "14:55-16:35", "B"),  # 50 and 35 minutes
        "CS312 S1": ("MON", "14:45-16:25", "15:05-16:45", "B:C"),  # 40 and 45
        "CS313 S1": ("TUE", "14:45-16:25", "15:10-16:50", "C"),  # 35 and 50
        "CS314 S1": ("WED", "16:00-17:15", "17:20-18:35", "D"),  # none
    }
    made = _timetable(
        {
            name: f"{day} {slot} {'LAB1' if slot == '14:45-16:25' else 'R1'}"
            for name, (day, slot, _time, _at) in classes.items()
        },
        grouped=kind == BY_GROUP,
        slot_config=_columns("14:30-15:45", "16:00-17:15"),
    )
    for name, (_day, slot, time, _at) in classes.items():
        _start_off_its_slot(name.split()[0], slot, time)
    workbook = _workbook(made, kind)

    days = {code: day for day, code in DAY_CODES.items()}
    for sheet in (SHEET, "Instructors"):
        assert _heads(workbook[sheet])[0] == ["14:30-15:45", "16:00-17:15", "17:20-18:35"]
        for name, (day, _slot, time, at) in classes.items():
            [cell] = _day_cells(workbook[sheet], days[day]).values()
            assert re.sub(r"\d", "", _merged(cell) or cell.coordinate) == at, (sheet, name)
            assert (_runs(cell)[-1] == (f"\n{time}", RED)) == (at != "D"), (sheet, name)
    reports = _read(workbook, made, kind)
    assert [fault for report in reports.values() for fault in report.faults()] == []


@every_export
def test_the_columns_are_the_slots_the_classes_belong_to(kind) -> None:
    """Of two slots that overlap, the column is the one its class belongs to, though the
    class starts a few minutes off it, nearer to the other. An evening slot no class
    uses is no column."""
    slots = _columns("10:30-11:45", "10:50-12:05", "19:30-20:45")
    slots[-1]["online_only"] = True
    made = _timetable(
        {"CS111 S1": "SUN 10:50-12:05 R1"}, grouped=kind == BY_GROUP, slot_config=slots
    )
    _start_off_its_slot("CS111", "10:50-12:05", "10:35-11:50")
    workbook = _workbook(made, kind)
    for name in (SHEET, "Rooms", "Instructors"):
        assert _heads(workbook[name]) == [["10:50-12:05"]], name


@every_export
def test_the_labs_have_columns_of_their_own_under_rooms(kind) -> None:
    workbook = _all_right(
        {"CS111 S1": "SUN 09:00-10:15 R1", "CS311 S1": "MON 09:00-10:40 LAB1"}, kind
    )
    assert _heads(workbook["Rooms"]) == [
        ["09:00-10:15", "10:30-11:45", "13:00-14:15", "14:30-15:45", "16:00-17:15"],
        ["09:00-10:40", "10:45-12:25", "13:00-14:40", "14:45-16:25", "16:30-18:10"],
    ]


# ── XT2: no class is left out ────────────────────────────────────────────────


@every_export
def test_a_class_on_a_day_without_a_row_is_listed_under_its_grid(kind) -> None:
    workbook = _all_right(
        {
            "CS111 S1": "SUN 09:00-10:15 R1, FRI 09:00-10:15 R1",
            "CS311 S1": "TUE 11:15-12:55 LAB1, SAT 11:15-12:55 LAB1",
        },
        kind,
    )
    notes = [line for line in lines(workbook["Rooms"]) if NOT_ABOVE in line]
    assert [note.split(NOT_ABOVE)[1] for note in notes] == [
        "CS111 S1 Friday 09:00-10:15",
        "CS311 S1 Saturday 11:15-12:55",
    ]


@every_export
def test_a_class_that_fits_no_period_has_its_own_column_where_it_is_shown(kind) -> None:
    """An evening class adds a column to its term, its room and its teacher, and to no
    other table. The heading says its time, so the class and the notes do not."""
    workbook = _all_right(
        {"CS111 S1": "SUN 09:00-10:15 R1", "GS104 S1": "MON 19:30-21:10 R2"}, kind
    )
    periods = ["09:00-10:15", "10:30-11:45", "13:00-14:15", "14:30-15:45", "16:00-17:15"]
    evening = "19:30-21:10"
    assert {name: _heads(workbook[name]) for name in (SHEET, "Rooms", "Instructors")} == {
        SHEET: [[*periods, evening]],
        "Rooms": [periods, [*periods, evening]],
        "Instructors": [[*periods, evening]],
    }
    for name in (SHEET, "Rooms", "Instructors"):
        assert _drawn_in(workbook)[name, "GS104 S1"] == {evening}
        cells = [str(cell.value) for row in workbook[name].iter_rows() for cell in row]
        assert [text for text in cells if evening in text and text != evening] == []


@every_export
def test_a_class_in_a_note_has_its_room_from_its_meeting_as_in_a_cell(kind) -> None:
    made = _timetable(
        {"CS111 S1": "SUN 09:00-10:15 R1, FRI 09:00-10:15 R5, SAT 09:00-10:15 R6"},
        grouped=kind == BY_GROUP,
    )
    for placement in SectionPlacement.objects.all():
        TermSectionMeeting.objects.filter(day=placement.day).update(room=placement.room)
    SectionPlacement.objects.update(room="")
    sheet = _workbook(made, kind)[SHEET]

    [cell] = _day_cells(sheet, "Sunday").values()
    assert "R1" in str(cell.value)
    [note] = [line for line in lines(sheet) if NOT_ABOVE in line]
    assert "CS111 S1 Friday 09:00-10:15, R5; CS111 S1 Saturday 09:00-10:15, R6" in note


def test_a_week_holds_a_class_once_a_room_and_its_note_is_in_the_order_of_the_week() -> None:
    from core.services.timetable_export import DrawnClass, Week

    week = Week()
    for label, day, start, room in (
        ("CS111 S10", "SAT", "09:00", ""),
        ("CS111 S2", "SAT", "09:00", ""),
        ("CS111 S1", "FRI", "13:00", "R1"),
        ("CS111 S1", "fri", "09:00", ""),
        ("CS111 S1", "FRI", "13:00", "R1"),  # on a second board
        ("CS211 S1", "MON", "09:00", "R1"),
        ("CS211 S1", "MON", "09:00", "R1"),  # this one too
        ("CS211 S1", "MON", "09:00", "R2"),  # and there in another room
        ("CS211 S1", "MON", "13:00", "R1"),
        ("CS211 S1", "SUN", "soon", ""),  # a time nobody can read
    ):
        placement = SectionPlacement(
            term_section_id=int(label[2:5] + label[7:]), day=day, start_time=start, end_time="14:15"
        )
        week.add(placement, DrawnClass(placement, label), label, room)

    assert {day: [one.time[0] // 60 for one in classes] for day, classes in week.days.items()} == {
        **dict.fromkeys(("SUN", "TUE", "WED", "THU"), []),
        "MON": [9, 9, 13],
    }
    assert week.outside == [
        "CS211 S1 Sunday soon-14:15",
        "CS111 S1 Friday 09:00-14:15",
        "CS111 S1 Friday 13:00-14:15, R1",
        "CS111 S2 Saturday 09:00-14:15",
        "CS111 S10 Saturday 09:00-14:15",
    ]


@pytest.mark.parametrize("kind", (WHOLE, BY_TIME))
def test_a_note_under_a_narrow_grid_has_the_lines_it_needs(kind) -> None:
    outside = ", ".join(
        f"{day} {hour}:00-{hour}:50 R1" for day in ("FRI", "SAT") for hour in (10, 11, 12)
    )
    made = _timetable({"CS111 S1": outside}, slot_config=MANY[:3], lab_slot_config=MANY[:3])
    workbook = _workbook(made, kind)

    for sheet in (workbook[name] for name in (SHEET, "Rooms", "Instructors")):
        [note] = [row[0] for row in sheet.iter_rows(max_col=1) if NOT_ABOVE in str(row[0].value)]
        # Four columns, about 60 wide: no line holds more than 80 characters of its small print.
        assert sheet.row_dimensions[note.row].height >= 13 * len(note.value) / 80


@pytest.mark.parametrize("known", (("R1",), ()))
@every_export
def test_a_room_the_inventory_does_not_know_has_its_table_too(kind, known) -> None:
    made = _timetable(
        {"CS111 S1": "SUN 09:00-10:15 R1, TUE 09:00-10:15 R9"}, grouped=kind == BY_GROUP
    )
    Room.objects.exclude(room_code__in=known).delete()

    report = _read(_workbook(made, kind), made, kind)["rooms"]
    assert (report.faults(), report.compared) == ([], 2)


def test_two_courses_with_one_code_are_both_on_the_board() -> None:
    made = _timetable({"CS112 S1": "SUN 09:00-10:15 R1"})
    twin = TermSection.objects.create(
        scenario=made.scenario,
        course_code="CS112",
        course_number="CS112",
        course_key="CS112::PROGRAMMING II",
        course_name="PROGRAMMING II",
        section="S1",
    )
    made.place(2, twin, "MON 10:30-11:45", room="R1")

    report = _read(_workbook(made, WHOLE), made, WHOLE)["boards"]
    assert (report.faults(), report.compared) == ([], 2)


# ── XT3: the side lists ──────────────────────────────────────────────────────

MANY = _columns(*(f"{hour:02}:00-{hour:02}:50" for hour in range(8, 18)))


@pytest.mark.parametrize("kind", (WHOLE, BY_TIME))
@pytest.mark.parametrize("slots", (MANY, MANY[:4]), ids=("ten columns", "four columns"))
def test_the_side_list_starts_after_the_timetables_own_last_column(slots, kind) -> None:
    last = f"{slots[-1]['start']}-{slots[-1]['end']}"
    made = _timetable({"CS111 S1": f"SUN 08:00-08:50 R1, THU {last} R1"}, slot_config=slots)

    workbook = _workbook(made, kind)
    [title] = [cell for cell in workbook[SHEET][1] if cell.value == "Course"]
    assert title.column == 1 + len(slots) + 2  # the day, the columns, a gap
    for report in _read(workbook, made, kind).values():
        assert (report.faults(), report.compared) == ([], 2)


# ── XT4: the look ────────────────────────────────────────────────────────────


def _day_cells(sheet, day: str) -> dict[int, Any]:
    """The filled cells of the first grid's ``day``, by the number of their time column."""
    rows = {row[0].value: row for row in reversed(list(sheet.iter_rows()))}
    heads = sheet[rows["Sunday"][0].row - 1]
    return {
        number: cell
        for number, (head, cell) in enumerate(zip(heads, rows[day], strict=True))
        if cell.value and re.match(r"\d\d:\d\d-", str(head.value))
    }


def _heads(sheet) -> list[list[str]]:
    """The headings of each week of a sheet, from top to bottom."""
    rows = ([str(cell.value) for cell in row[1:]] for row in sheet.iter_rows() if not row[0].value)
    return [
        [head for head in row if re.match(r"\d\d:\d\d-", head)]
        for row in rows
        if re.match(r"\d\d:\d\d-", row[0])
    ]


def _drawn_in(workbook) -> dict[tuple[str, str], set[str]]:
    """The headings of the columns each class is drawn in, sheet by sheet:
    ``{("Rooms", "CS111 S1"): {"10:50-12:05"}}``."""
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for sheet in (SHEET, "Rooms", "Instructors"):
        heads: dict[int, str] = {}
        for first, *cells in workbook[sheet].iter_rows():
            if not first.value:
                times = {cell.column: str(cell.value) for cell in cells}
                heads = {at: time for at, time in times.items() if re.match(r"\d\d:\d\d-", time)}
            elif first.value in DAY_CODES:
                for cell in cells:
                    for name in re.findall(r"[A-Z]+\d+ S\d", str(cell.value)):
                        if cell.column in heads:
                            found[sheet, name].add(heads[cell.column])
    return dict(found)


def _fill(cell) -> str:
    return cell.fill.start_color.rgb


def _runs(cell) -> list[tuple[str, str]]:
    """A cell's text as ``(text, colour)`` runs; "" for its ordinary colour."""
    if isinstance(cell.value, str):
        return [(cell.value.replace("\r\n", "\n"), "")]
    return [
        (str(run).replace("\r\n", "\n"), run.font.color.rgb if run.font.color else "")
        for run in cell.value
    ]


@pytest.mark.parametrize("kind", (WHOLE, BY_TIME))
def test_a_class_as_its_column_says_prints_no_time(kind) -> None:
    made = _timetable({"CS111 S1": "SUN 09:00-10:15 R1", "CS211 S1": "MON 10:45-12:25 R1"})
    workbook = _workbook(made, kind)

    [(column, cell)] = _day_cells(workbook[SHEET], "Sunday").items()
    assert (column, _runs(cell)) == (1, [("CS111 S1\nDr A\nR1", "")])
    assert (cell.font.name, cell.font.sz) == ("Consolas", 9)
    # A lab alone in its cell: its time in red under it.
    [(column, cell)] = _day_cells(workbook[SHEET], "Monday").items()
    assert (column, _runs(cell)) == (2, [("CS211 S1\nDr A\nR1", ""), ("\n10:45-12:25", RED)])
    for name in ("Rooms", "Instructors"):
        [cell] = _day_cells(workbook[name], "Sunday").values()
        assert (_runs(cell), cell.font.b) == ([("CS111 S1", "")], True)


@pytest.mark.parametrize(("teacher", "height"), (("", 42), ("Dr A", None)))
@pytest.mark.parametrize("kind", (WHOLE, BY_TIME))
def test_a_row_that_prints_a_time_is_high_enough_for_its_lines(kind, teacher, height) -> None:
    """42 points hold three lines. A row with a fourth has no height of its own,
    and Excel fits it to its cells."""
    made = _timetable({"CS211 S1": "MON 10:45-12:25 R1"})
    TermSectionMeeting.objects.update(instructor=teacher)
    sheet = _workbook(made, kind)[SHEET]

    [cell] = _day_cells(sheet, "Monday").values()
    assert str(cell.value).replace("\r\n", "\n").count("\n") == (3 if teacher else 2)
    assert sheet.row_dimensions[cell.row].height == height


def test_a_shorter_english_lecture_says_its_time_once_on_the_board() -> None:
    made = _timetable({"ENG102 S1": "SUN 09:00-10:40 R1"})
    [cell] = _day_cells(_workbook(made, WHOLE)[SHEET], "Sunday").values()
    assert _runs(cell) == [("ENG102 S1\n09:00–10:40 · lecture\nDr A\nNo room required", "")]


@pytest.mark.parametrize("kind", (WHOLE, BY_TIME))
def test_a_shared_cell_reads_class_by_class_in_a_row_high_enough(kind) -> None:
    made = _timetable({"CS111 S1": "SUN 13:00-14:15 R1", "CS211 S1": "SUN 13:00-14:40 R1"})
    workbook = _workbook(made, kind)

    [cell] = _day_cells(workbook[SHEET], "Sunday").values()
    assert _runs(cell) == [
        ("CS111 S1\nDr A\nR1", ""),
        ("\n---\nCS211 S1\nDr A\nR1", ""),
        ("\n13:00-14:40", RED),
    ]
    # Eight lines: the row has no height of its own, and Excel fits it to them.
    assert workbook[SHEET].row_dimensions[cell.row].height is None
    for name in ("Rooms", "Instructors"):
        [cell] = _day_cells(workbook[name], "Sunday").values()
        assert _runs(cell) == [
            ("CS111 S1", ""),
            ("\n---\nCS211 S1", ""),
            ("\n13:00-14:40", RED),
        ]


@pytest.mark.parametrize("kind", (WHOLE, BY_TIME))
def test_classes_of_one_time_are_listed_line_by_line_under_a_room(kind) -> None:
    made = _timetable({"CS111 S1": "SUN 09:00-10:15 R1", "CS211 S1": "SUN 09:00-10:15 R1"})
    workbook = _workbook(made, kind)

    for name in ("Rooms", "Instructors"):
        [cell] = _day_cells(workbook[name], "Sunday").values()
        assert _runs(cell) == [("CS111 S1\nCS211 S1", "")]


@every_export
def test_an_english_lecture_says_its_time_on_a_line_of_its_own(kind) -> None:
    made = _timetable(
        {"ENG101 S1": _english("09:00-12:00 R1"), "CS111 S1": "SUN 10:30-11:45 R2"},
        grouped=kind == BY_GROUP,
    )
    sheet = _workbook(made, kind)[SHEET]
    lecture = "09:00–12:00 · continuous lecture · No room required"

    [alone] = _day_cells(sheet, "Monday").values()
    assert _runs(alone)[0][0].startswith("ENG101 S1\n")
    assert _runs(alone)[0][0].endswith(f"\n{lecture}")
    [shared] = _day_cells(sheet, "Sunday").values()
    [english, other, time] = _runs(shared)
    assert english[0].endswith(f"\n{lecture}")
    assert other == ("\n---\nCS111 S1\nDr A\nR2", "")
    assert time == ("\n10:30-11:45", RED)
    assert sheet.row_dimensions[shared.row].height >= 11.25 * str(shared.value).count("\n")
    for cell in (alone, shared):
        assert _merged(cell) == f"B{cell.row}:C{cell.row}"


@pytest.mark.parametrize("name", (SHEET, "Instructors"))
def test_an_english_lecture_no_column_starts_with_is_drawn_over_those_it_covers(name) -> None:
    made = _timetable({"ENG102 S1": _english("13:05-16:05 R1")})
    sheet = _workbook(made, WHOLE)[name]

    [cell] = _day_cells(sheet, "Sunday").values()
    [(text, _colour)] = _runs(cell)
    assert text.startswith("ENG102 S1\n")
    assert text.endswith("\n13:05–16:05 · continuous lecture · No room required")
    assert _merged(cell).startswith(f"{cell.coordinate}:")


@pytest.mark.parametrize("kind", (WHOLE, BY_TIME))
def test_an_english_lecture_leaves_its_row_high_enough_for_the_other_cells(kind) -> None:
    shared = {f"CS{n}11 S1": f"SUN 13:00-14:{n}5 R2" for n in (1, 2, 3)}
    made = _timetable({"ENG101 S1": _english("09:00-12:00 R1"), **shared})
    sheet = _workbook(made, kind)[SHEET]

    [_lecture, cell] = _day_cells(sheet, "Sunday").values()
    lines = str(cell.value).replace("\r\n", "\n").split("\n")
    assert lines.count("---") == 2
    assert sheet.row_dimensions[cell.row].height >= 11.25 * len(lines)


def test_an_english_lecture_as_long_as_one_column_leaves_the_heading_to_speak() -> None:
    made = _timetable(
        {"ENG101 S1": _english("09:00-12:00 R1"), "CS111 S1": "SUN 09:00-12:00 R2"},
        slot_config=_columns("09:00-12:00", "13:00-14:15"),
    )
    [cell] = _day_cells(_workbook(made, WHOLE)[SHEET], "Sunday").values()
    [(text, _colour)] = _runs(cell)
    assert text.endswith("\n---\nCS111 S1\nDr A\nR2")


# ── XT5: its own room ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "classes",  # as they stand now, in the order they were made, each with its own room
    (
        "SUN 09:00 R1, SUN 10:30 R2, TUE 09:00 R3",
        "SUN 14:45 R1, SUN 10:30 R2, TUE 09:00 R3",
        "SUN 13:00 R1, SUN 14:45 R2, TUE 09:00 R3",
        "SUN 09:00 R1, SUN 10:30 R2, SUN 14:45 R3",
        "SUN 10:30 R2, TUE 14:45 R3, SUN 14:45 R1",
        "TUE 14:45 R3",
    ),
    ids=(
        "as made",
        "one moved within its day",
        "two moved within one day",
        "one moved to another day",
        "two moved, one of them put back after the other was made",
        "one moved, the others removed",
    ),
)
@every_export
def test_a_class_without_a_room_shows_the_room_of_its_own_meeting(kind, classes) -> None:
    made = _timetable(
        {"CS111 S1": "SUN 09:00-10:15 R1, SUN 10:30-11:45 R2, TUE 09:00-10:15 R3"},
        grouped=kind == BY_GROUP,
    )
    for placement in SectionPlacement.objects.all():
        at = {"day": placement.day, "start_time": placement.start_time}
        TermSectionMeeting.objects.filter(**at).update(room=placement.room)
    # A hand edit changes the classes, never the section's meeting rows.
    SectionPlacement.objects.all().delete()
    ends = {"09:00": "10:15", "10:30": "11:45", "13:00": "14:15", "14:45": "16:00"}
    for one in classes.split(", "):
        day, start, _room = one.split()
        made.place(2, TermSection.objects.get(), f"{day} {start}-{ends[start]}")

    grids = read_grids(_workbook(made, kind), {"R1", "R2", "R3"})
    [week] = [grid.shown for grid in grids if grid.sheet == SHEET]
    assert sorted(f"{one.day} {one.start} {one.room}" for one in week) == sorted(
        classes.split(", ")
    )


@pytest.mark.parametrize(
    ("rows", "classes"),  # {a class: the row whose room it shows}; both in the order made
    (
        (["SUN 08:00", "MON 08:00"], {"MON 10:00": "MON 08:00", "SUN 10:00": "SUN 08:00"}),
        (["MON 08:00", "SUN 08:00"], {"SUN 10:00": "SUN 08:00"}),
        (["SUN 08:00", "SUN 10:00"], {"SUN 13:00": "SUN 08:00", "SUN 15:00": "SUN 10:00"}),
        (["SUN 08:00", "SUN 10:00"], {"SUN 15:00": "SUN 08:00", "SUN 13:00": "SUN 10:00"}),
        (
            ["MON 08:00", "SUN 08:00", "SUN 10:00"],
            {"SUN 13:00": "SUN 08:00", "SUN 15:00": "SUN 10:00"},
        ),
        (["SUN 08:00", "SUN 10:00", "SUN 13:00"], {"SUN 15:00": "SUN 08:00"}),
        (["SUN 08:00", "TUE 08:00"], {"SUN 08:00": "SUN 08:00", "SUN 10:00": "TUE 08:00"}),
        (["SUN 08:00", "TUE 08:00"], {"TUE 13:00": "SUN 08:00", "TUE 10:00": "TUE 08:00"}),
        (["SUN 08:00", "SUN 10:00"], {"TUE 08:00": "", "SUN 13:00": "SUN 10:00"}),
        (
            ["SUN 08:00", "SUN 10:00"],
            {"TUE 08:00": "", "SUN 13:00": "SUN 10:00", "SUN 15:00": "SUN 08:00"},
        ),
        (["SUN 08:00"], {"SUN 08:00": "SUN 08:00", "SUN 10:00": "SUN 08:00"}),
        (
            ["SUN 08:00", "SUN 10:00"],
            {"SUN 08:00": "SUN 08:00", "SUN 10:00": "SUN 10:00", "SUN 13:00": "SUN 08:00"},
        ),
        (["SUN 08:00"], {"SUN 08:00": "SUN 08:00", "TUE 08:00": ""}),
    ),
    ids=(
        "each moved within its day",
        "the row of a class not placed was made first",
        "two moved within one day",
        "two moved within one day, past each other",
        "two moved within one day, the class of an older row not placed",
        "one moved within its day, the others not placed: the first room of the day",
        "one moved to another day",
        "one moved to the day another moved within",
        "one left the day, the other moved within it",
        "one left the day, the other moved within it, a third added since",
        "no row left: the first room of its day",
        "no row left on a day of two rooms: the first of them",
        "a day without a row: no room",
    ),
)
def test_the_row_a_class_moved_by_hand_has_its_room_from(rows, classes) -> None:
    from core.services.timetable_export import meeting_room

    def made(model, slots):
        for number, slot in enumerate(slots, start=1):
            day, start = slot.split()
            yield model(id=number, day=day, start_time=start)

    meetings, placements = (
        list(made(TermSectionMeeting, rows)),
        list(made(SectionPlacement, classes)),
    )
    for meeting in meetings:
        meeting.room = f"{meeting.day} {meeting.start_time}"
    # The order they come in does not count, the order they were made does.
    shown = {
        f"{one.day} {one.start_time}": meeting_room(meetings, one, reversed(placements))
        for one in placements
    }
    assert shown == classes


# ── XT6: the name of a room ──────────────────────────────────────────────────


@pytest.mark.parametrize("kind", (WHOLE, BY_TIME))
def test_the_name_of_a_lab_and_of_a_lecture_room_can_be_read(kind) -> None:
    made = _timetable({"CS111 S1": "SUN 09:00-10:15 R1, TUE 10:45-12:25 LAB1"})
    Room.objects.update(capacity=30)
    sheet = _workbook(made, kind)["Rooms"]

    names = {row[0].value: row[0] for row in sheet.iter_rows(max_col=1) if row[0].value}
    looks = {
        room: (cell.font.color.rgb, cell.fill.start_color.rgb, cell.font.b, cell.font.sz)
        for room in ("R1", "LAB1")
        for cell in (names[f"{room} (30)"],)
    }
    assert looks == {
        "R1": ("00FFFFFF", "000A8E6E", True, 10),
        "LAB1": ("00066450", "00E8F8F5", True, 10),
    }


# ── XT8: pink ────────────────────────────────────────────────────────────────


@every_export
def test_pink_is_two_classes_at_the_same_time_and_nothing_else(kind) -> None:
    """CS111 and CS211 meet for ten minutes, in two columns. CS311 is alone, and so are
    the two halves of an hour on Tuesday, which one person can attend."""
    workbook = _all_right(
        {
            "CS111 S1": "SUN 09:00-10:40 R1",
            "CS211 S1": "SUN 10:30-11:45 R1, TUE 13:00-13:35 R1",
            "CS311 S1": "MON 09:00-10:15 R1, TUE 13:40-14:15 R1",
        },
        kind,
    )
    for name, pink in ((SHEET, "00F4CCCC"), ("Rooms", "00FADBD8"), ("Instructors", "00FADBD8")):
        found = {
            day: [_fill(cell) == pink for cell in _day_cells(workbook[name], day).values()]
            for day in ("Sunday", "Monday", "Tuesday")
        }
        assert found == {"Sunday": [True, True], "Monday": [False], "Tuesday": [False, False]}, name


def test_no_course_is_pink() -> None:
    from core.services.timetable_export import COURSE_COLORS

    def pink(color: str) -> bool:
        hue, _saturation, _value = rgb_to_hsv(*(part / 255 for part in bytes.fromhex(color)))
        return not 20 < 360 * hue < 320

    assert pink("F4CCCC") and pink("FADBD8")  # the fills of a clash
    assert [color for color in COURSE_COLORS if pink(color)] == []
    assert len(set(COURSE_COLORS)) == 20


# ── the reader itself ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fault", "written"),
    (
        ("missing", None),
        ("extra", "CS111 S1\nDr A\nR1\n---\nCS411 S1\nDr A\nR1"),
        ("wrong_time", "CS111 S1\nDr A\nR1\n09:00-10:05"),
        ("wrong_room", "CS111 S1\nDr A\nR2"),
    ),
    ids=("missing", "extra", "wrong time", "wrong room"),
)
def test_the_reader_sees_one_wrong_cell(fault, written) -> None:
    made = _timetable({"CS111 S1": "SUN 09:00-10:15 R1", "CS211 S1": "MON 09:00-10:15 R2"})
    workbook = _workbook(made, WHOLE)
    [cell] = _day_cells(workbook[SHEET], "Sunday").values()
    assert _runs(cell) == [("CS111 S1\nDr A\nR1", "")]
    cell.value = written

    counts = check_combined(workbook, made.scenario)["boards"].counts()
    assert counts == {
        "compared": 2,
        **dict.fromkeys(("missing", "extra", "wrong_time", "wrong_room"), 0),
        fault: 1,
    }


def test_the_reader_takes_no_time_from_the_heading_of_a_merged_cell() -> None:
    made = _timetable({"ENG101 S1": _english("09:00-12:00 R1"), "CS111 S1": "SUN 09:00-10:15 R2"})
    workbook = _workbook(made, WHOLE)
    [cell] = _day_cells(workbook[SHEET], "Sunday").values()
    written = "".join(text for text, _colour in _runs(cell))
    assert written.count("\n09:00-10:15") == 1
    cell.value = written.replace("\n09:00-10:15", "")

    [fault] = check_combined(workbook, made.scenario)["boards"].faults()
    assert fault == "Term 2: CS111 S1 SUN 09:00-10:15 R2 reads as CS111 S1 SUN ?-? R2"


@every_export
def test_the_teachers_of_a_department_have_their_own_sheet(kind) -> None:
    """After the sheet of all teachers: every department's own in the file of the whole
    timetable, and in the file of a plan that of its own department alone."""
    made = _timetable(
        {"CS112 S1": "SUN 09:00-10:15 R1", "AI201 S1": "MON 09:00-10:15 R1"},
        grouped=kind == BY_GROUP,
    )
    TermSectionMeeting.objects.filter(term_section__course_code="AI201").update(instructor="Dr B")
    for name, department in (("Dr A", "CS,CS2"), ("Dr B", "AI,DS,AI2,DS2")):
        Instructor.objects.create(
            full_name=name, normalised_name=normalise_instructor(name), department=department
        )
    workbook = _workbook(made, kind)
    own = ["AI and Data Science", "Computer Science"] if kind == WHOLE else ["AI and Data Science"]
    at = workbook.sheetnames.index("Instructors")
    assert workbook.sheetnames[at:] == ["Instructors", *own]
    reports = _read(workbook, made, kind)
    assert [fault for report in reports.values() for fault in report.faults()] == []
    assert reports["instructors"].compared == 2 + len(own)  # each sheet of a department too
    said = [
        str(c.value) for row in workbook["AI and Data Science"].iter_rows() for c in row if c.value
    ]
    assert any("Dr B" in line for line in said) and any("AI201 S1" in line for line in said)
    assert not any("Dr A" in line or "CS112" in line for line in said)


def test_the_file_of_a_plan_without_a_department_adds_no_sheet() -> None:
    made = _timetable({"CS112 S1": "SUN 09:00-10:15 R1"})
    Instructor.objects.create(full_name="Dr A", normalised_name="dr a", department="CS")
    Programme.objects.filter(code="AI2").delete()
    names = _workbook(made, BY_TIME).sheetnames
    assert names[names.index("Instructors") :] == ["Instructors"]
