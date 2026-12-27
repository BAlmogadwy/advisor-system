"""The workspace places a group's classes as the programme Excel does.

``static/js/timetable-group-week.js`` draws a student group's week in the
browser; ``timetable_group_sheet`` draws it in the Excel, and
``timetable_student_groups`` finds the classes that meet at one time. Each runs
here on the same random cases, so the two pictures of a group never differ.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook
from openpyxl.styles import Font

from core.services.instructor_availability import to_hhmm, to_minutes
from core.services.timetable_export import _merge_english_spans
from core.services.timetable_group_sheet import GroupSheet
from core.services.timetable_student_groups import GroupSection, _clashes

ROOT = Path(__file__).resolve().parents[1]
DAYS = ("SUN", "MON", "TUE", "WED", "THU")
#: The columns of the owner's timetables; a random table has gaps and overlaps.
SEVEN = ("09:00", "10:30", "10:50", "13:00", "14:30", "14:45", "16:00")


def _node(script: str, cases: object) -> object:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is needed to run the page's module")
    result = subprocess.run(
        [
            node,
            "-e",
            "const W = require(process.argv[1]); let input = '';"
            "process.stdin.on('data', chunk => { input += chunk; });"
            "process.stdin.on('end', () => { process.stdout.write(JSON.stringify("
            f"JSON.parse(input).map({script}))); }});",
            str(ROOT / "static/js/timetable-group-week.js"),
        ],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=True,
    )
    return json.loads(result.stdout)


def _slot(start: int, length: int) -> dict[str, str]:
    return {"start": to_hhmm(start), "end": to_hhmm(start + length)}


def _tables(rng: random.Random, count: int) -> list[list[dict[str, str]]]:
    seven = [_slot(to_minutes(start), 75) for start in SEVEN]
    return [seven] * count + [
        [
            _slot(start, rng.choice((50, 75, 100)))
            for start in sorted(rng.sample(range(8 * 60, 18 * 60, 5), rng.randint(1, 10)))
        ]
        for _ in range(count)
    ]


def _excel_columns(
    slots: list[dict[str, str]],
    start: str,
    end: str,
    code: str,
    labs: list[dict[str, str]] = [],  # noqa: B006 (read only)
    regular: str = "",
) -> list[int]:
    """The first and last column (from 0) the Excel draws a class in. ``regular``:
    the start of the column it belongs to, for one with its own time."""
    sheet = GroupSheet.__new__(GroupSheet)
    sheet.program, sheet.term_num, sheet.slots = "AI2", 2, slots
    sheet.slot_times = [(to_minutes(slot["start"]), to_minutes(slot["end"])) for slot in slots]
    sheet.duplicate_course_codes, sheet.meetings, sheet.teachers = set(), {}, None
    sheet.seats, sheet.board_terms = {}, {}
    section = SimpleNamespace(
        id=1, course_code=code, course_number=code, course_key=code, course_name=code, section="S1"
    )
    placement = SimpleNamespace(
        term_section=section,
        term_section_id=1,
        board=SimpleNamespace(scenario=SimpleNamespace(slot_config=slots, lab_slot_config=labs)),
        board_id=1,
        day="SUN",
        start_time=start,
        end_time=end,
        own_start=start if regular else "",
        regular_start=regular,
        room="",
    )
    drawn = sheet._class(placement, counted=False)
    ws = Workbook().active
    _merge_english_spans(ws, 1, slots, [drawn], Font(size=9))
    merged = list(ws.merged_cells.ranges)
    if not merged:
        return [drawn.column, drawn.column]
    [cells] = merged
    assert cells.min_col == 2 + drawn.column  # drawn where its merged cell starts
    return [cells.min_col - 2, cells.max_col - 2]


def test_a_class_is_in_the_same_columns_on_screen_and_in_the_excel() -> None:
    rng = random.Random(20261222)
    cases = [
        [slots, to_hhmm(start), to_hhmm(start + length), code]
        for slots in _tables(rng, 300)
        for start, length, code in (
            (rng.randrange(7 * 60, 20 * 60, 5), rng.choice((50, 75, 100, 150, 180)), "CS112"),
            (rng.randrange(7 * 60, 20 * 60, 5), rng.choice((75, 90, 180, 180)), "ENG102"),
        )
    ]
    screen = _node(
        "([slots, start, end, code]) => (code === 'ENG102' && W.englishColumns(slots, start, end))"
        " || [W.column(slots, start, end), W.column(slots, start, end)]",
        cases,
    )
    assert screen == [_excel_columns(*case) for case in cases]
    # Not trivial: classes outside every column, and English over several.
    assert sum(last > first for first, last in screen) > 100
    outside = [
        case
        for case in cases
        if not any(slot["start"] < case[2] and case[1] < slot["end"] for slot in case[0])
    ]
    assert len(outside) > 100


def test_a_class_with_its_own_time_stays_in_its_regular_slots_column() -> None:
    """A lecture or a lab up to 40 minutes off its slot, on screen and in the Excel:
    the column its regular slot is drawn in. Mutation: ask by its real time."""
    rng = random.Random(20261227)
    labs = [_slot(to_minutes(start), 100) for start in ("09:00", "10:45", "13:00", "14:45")]
    cases, page = [], []
    for slots in _tables(rng, 300):
        for kind, length in ((slots, 75), (labs, 100)):
            regular = rng.choice(kind)["start"]
            start = to_hhmm(to_minutes(regular) + rng.choice((-40, -15, -10, -5, 5, 10, 15, 40)))
            if start in {slot["start"] for slot in kind}:
                continue  # a column's own time: a regular class
            end = to_hhmm(to_minutes(start) + length)
            cases.append([slots, start, end, "CS112", labs, regular])
            regular_end = to_hhmm(to_minutes(regular) + length)
            page.append(
                [
                    slots,
                    {
                        "start_time": start,
                        "end_time": end,
                        "regular_slot": {"start": regular, "end": regular_end},
                    },
                    [regular, regular_end],
                ]
            )
    drawn = _node("([slots, p]) => W.columnOf(slots, p)", page)
    assert [[column, column] for column in drawn] == [_excel_columns(*case) for case in cases]
    assert drawn == _node("([slots, _p, regular]) => W.column(slots, ...regular)", page)
    # Not trivial: by its real time alone many would be drawn in a neighbour.
    by_time = _node("([slots, p]) => W.column(slots, p.start_time, p.end_time)", page)
    assert sum(a != b for a, b in zip(drawn, by_time, strict=True)) > 100


def test_the_same_classes_clash_on_screen_and_in_the_excel() -> None:
    rng = random.Random(20261222)
    weeks = []
    for _ in range(300):
        week = []
        for number in range(rng.randint(2, 7)):
            meetings = []
            for day in rng.sample(range(len(DAYS)), rng.randint(1, 3)):
                start = rng.randrange(8 * 60, 17 * 60, 15)
                meetings.append((day, start, start + rng.choice((75, 100, 180)), True))
            meetings.sort()
            week.append(GroupSection(100 - number, f"C{number}", "S1", 40, "", tuple(meetings)))
        weeks.append(week)
    screen = _node(
        "week => W.clashes(week).map(c => [c.a.section, c.b.section, c.day, c.start, c.end])",
        [
            [
                {"section": s.id, "day": DAYS[day], "start": to_hhmm(start), "end": to_hhmm(end)}
                for s in week
                for day, start, end, _campus in s.meetings
            ]
            for week in weeks
        ],
    )
    excel = [
        [
            [clash.first, clash.second, DAYS[clash.day], to_hhmm(clash.start), to_hhmm(clash.end)]
            for clash in _clashes(week)
        ]
        for week in weeks
    ]
    assert screen == excel
    assert sum(len(week) > 1 for week in excel) > 100
