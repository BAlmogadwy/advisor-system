"""The workspace places a group's classes in the timetable's lecture slots.

``static/js/timetable-group-week.js`` draws a student group's week in the browser.
Its columns are the slots, for a drop takes its time from its column; the Excel's are
the periods of the day (ADR-026, ``test_timetable_export_periods.py``). Its rules run
here on random cases beside the same rules in Python, and its clashes beside those of
``timetable_student_groups``, which the Excel names: there the two never differ.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from core.services.instructor_availability import to_hhmm, to_minutes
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


def _columns(slots: list[dict[str, str]], start: str, end: str, code: str = "CS112") -> list[int]:
    """The first and last column (from 0) of a class: the one it shares most minutes
    with, the earlier on a tie, else the nearest. Three hours of English cover every
    column they meet in."""
    opens, closes = to_minutes(start), to_minutes(end)
    minutes = [
        min(closes, to_minutes(slot["end"])) - max(opens, to_minutes(slot["start"]))
        for slot in slots
    ]
    met = [index for index, count in enumerate(minutes) if count > 0]
    if code == "ENG102" and closes - opens == 180 and met:
        return [met[0], met[-1]]
    return 2 * [minutes.index(max(minutes))]


def test_a_class_is_in_the_column_it_shares_most_minutes_with() -> None:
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
    assert screen == [_columns(*case) for case in cases]
    # Not trivial: classes outside every column, and English over several.
    assert sum(last > first for first, last in screen) > 100
    outside = [
        case
        for case in cases
        if not any(slot["start"] < case[2] and case[1] < slot["end"] for slot in case[0])
    ]
    assert len(outside) > 100


def test_a_class_with_its_own_time_stays_in_its_regular_slots_column() -> None:
    """A lecture or a lab up to 40 minutes off its slot: the column its regular slot is
    drawn in. Mutation: ask by its real time."""
    rng = random.Random(20261227)
    labs = [_slot(to_minutes(start), 100) for start in ("09:00", "10:45", "13:00", "14:45")]
    page, regular_columns = [], []
    for slots in _tables(rng, 300):
        for kind, length in ((slots, 75), (labs, 100)):
            regular = rng.choice(kind)["start"]
            start = to_hhmm(to_minutes(regular) + rng.choice((-40, -15, -10, -5, 5, 10, 15, 40)))
            if start in {slot["start"] for slot in kind}:
                continue  # a column's own time: a regular class
            regular_end = to_hhmm(to_minutes(regular) + length)
            page.append(
                [
                    slots,
                    {
                        "start_time": start,
                        "end_time": to_hhmm(to_minutes(start) + length),
                        "regular_slot": {"start": regular, "end": regular_end},
                    },
                ]
            )
            regular_columns.append(_columns(slots, regular, regular_end)[0])
    assert _node("([slots, p]) => W.columnOf(slots, p)", page) == regular_columns
    # Not trivial: by its real time alone many would be drawn in a neighbour.
    by_time = _node("([slots, p]) => W.column(slots, p.start_time, p.end_time)", page)
    assert sum(a != b for a, b in zip(regular_columns, by_time, strict=True)) > 100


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
