"""Read an exported timetable the way a person reads the printed sheet.

Not collected (no ``test_`` prefix). ``read_grids`` finds every week grid of a
finished workbook and returns the classes it shows, from what is on the paper
alone: the day at the start of the row, the times at the head of the column, the
time a class prints with its own text, and the note under the grid. Nothing of the
export's code is asked.

``check_combined`` and ``check_per_plan`` compare those classes with the
database, grid by grid: a board, a room, a teacher, a programme's term.

How a cell is read:

* The classes of a board or term cell are apart by ``---``. A Rooms or
  Instructors cell names one class a line.
* A time line belongs to the class it is printed with. A class without one runs
  as its column's heading says; in a cell merged across columns there is no such
  heading, so it cannot be read. Nor can a class that prints two different times.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

DAY_CODES = {
    "Sunday": "SUN",
    "Monday": "MON",
    "Tuesday": "TUE",
    "Wednesday": "WED",
    "Thursday": "THU",
}
NO_ROOM = "No room required"
#: A time that cannot be read: none printed in a merged cell, or two that differ.
UNREADABLE = ("?", "?")

_TIMES = re.compile(r"^(\d{1,2}:\d{2})\s*[-–]\s*(\d{1,2}:\d{2})(?: · .*)?$")
_ON_BOARD = re.compile(r" \(on T\d+\)$")
_NOTE = re.compile(r"^[^:]*\bnot in the table above: (.*)$", re.DOTALL | re.IGNORECASE)
_NOTED = re.compile(
    r"^(?P<section>.+?) (?P<day>\S+) (?P<start>\d{1,2}:\d{2})-(?P<end>\d{1,2}:\d{2})"
    r"(?:, (?P<room>.+))?$",
    re.DOTALL,
)
_BOARD = re.compile(r"^(.+) — \d+ primary \+ \d+ visitors$")
_ROOM = re.compile(r"^(.+) \([^()]*\)$")


class Shown(NamedTuple):
    """One class as the sheet tells it. ``room`` is "" when the sheet gives it
    none, ``None`` on a sheet that never names rooms (Instructors)."""

    section: str
    day: str
    start: str
    end: str
    room: str | None


class Grid(NamedTuple):
    """One week: its sheet, the lines above it since the last week, its classes."""

    sheet: str
    headings: tuple[str, ...]
    shown: list[Shown]
    of_teachers: bool = False  # the sheet of all teachers or that of a department


# ── reading ──────────────────────────────────────────────────────────────────


def _text(cell: Any) -> str:
    # Without lxml a newline may be read back as CRLF.
    return "" if cell.value is None else str(cell.value).replace("\r\n", "\n")


def _in_cell(text: str, *, listed: bool) -> list[list[str]]:
    """The lines of each class of one cell."""
    if not listed:
        return [block.split("\n") for block in text.split("\n---\n")]
    classes: list[list[str]] = []
    for line in text.split("\n"):
        if line == "---":
            continue
        if _TIMES.match(line) and classes:
            classes[-1].append(line)
        else:
            classes.append([line])
    return classes


def _times(lines: Iterable[str], heading: tuple[str, str] | None) -> tuple[str, str]:
    printed = {match.groups() for line in lines if (match := _TIMES.match(line))}
    if not printed:
        return heading or UNREADABLE
    [first, *others] = printed
    return UNREADABLE if others else (first[0], first[1])


def _noted(text: str, room: str | None) -> list[Shown]:
    """The classes a note under a grid lists; [] for another sentence."""
    note = _NOTE.match(text)
    if not note:
        return []
    out = []
    for entry in note.group(1).split("; "):
        found = _NOTED.match(entry)
        assert found, f"a class of the note cannot be read: {entry!r}"
        section = found["section"].split("\n")[0]  # a course's name may follow
        day = DAY_CODES.get(found["day"], found["day"].upper()[:3])
        where = room if room is not None else (found["room"] or "").replace(NO_ROOM, "")
        out.append(Shown(section, day, found["start"], found["end"], where))
    return out


def read_grids(workbook: Any, rooms: Collection[str]) -> list[Grid]:
    """Every week grid of ``workbook``, in order. ``rooms`` are the room names a
    reader knows, to tell a class's room from its teacher."""
    grids: list[Grid] = []
    for ws in workbook.worksheets:
        merged = {
            (area.min_row, area.min_col): area.max_col
            for area in ws.merged_cells.ranges
            if area.min_row == area.max_row
        }
        columns: dict[int, tuple[str, str]] = {}  # the current grid's headings
        headings: list[str] = []
        shown: list[Shown] | None = None
        of_teachers = _text(ws["A1"]).startswith("Instructor Timetables")
        listed = of_teachers or ws.title == "Rooms"
        room: str | None = None
        for row in ws.iter_rows():
            first = _text(row[0])
            if not first:
                found = {}
                for cell in row[1:]:
                    match = _TIMES.match(_text(cell))
                    if not match:
                        break
                    found[cell.column] = (match[1], match[2])
                if found:
                    columns, shown = found, []
                    if ws.title == "Rooms":
                        title = _ROOM.match(headings[-1])
                        room = title[1] if title else headings[-1]
                    grids.append(Grid(ws.title, tuple(headings), shown, of_teachers))
                    headings = []
                continue
            if shown is not None and first in DAY_CODES:
                for cell in row[1:]:
                    if cell.column not in columns or not _text(cell):
                        continue
                    last = merged.get((cell.row, cell.column), cell.column)
                    heading = columns[cell.column] if last == cell.column else None
                    for lines in _in_cell(_text(cell), listed=listed):
                        named = [line for line in lines[1:] if line in rooms]
                        where: str | None = named[-1] if named else ""
                        if of_teachers:
                            where = None
                        elif ws.title == "Rooms":
                            where = room
                        shown.append(
                            Shown(
                                _ON_BOARD.sub("", lines[0]),
                                DAY_CODES[first],
                                *_times(lines[1:], heading),
                                where,
                            )
                        )
                continue
            noted = _noted(first, room if ws.title == "Rooms" else None)
            if noted and shown is not None:
                if of_teachers:
                    noted = [one._replace(room=None) for one in noted]
                shown.extend(noted)
            else:
                headings.append(first)
    return grids


# ── comparing ────────────────────────────────────────────────────────────────


@dataclass
class Report:
    """What a reader would get wrong, and how many classes were compared."""

    compared: int = 0
    missing: list[tuple[str, Shown]] = field(default_factory=list)
    extra: list[tuple[str, Shown]] = field(default_factory=list)
    wrong_time: list[tuple[str, Shown, Shown]] = field(default_factory=list)
    wrong_room: list[tuple[str, Shown, Shown]] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {
            "compared": self.compared,
            "missing": len(self.missing),
            "extra": len(self.extra),
            "wrong_time": len(self.wrong_time),
            "wrong_room": len(self.wrong_room),
        }

    def faults(self) -> list[str]:
        """A line for each class a reader gets wrong; [] when the sheets are right."""

        def said(one: Shown) -> str:
            return f"{one.section} {one.day} {one.start}-{one.end} {one.room or ''}".rstrip()

        return [
            *(f"{where}: {said(one)} is missing" for where, one in self.missing),
            *(f"{where}: {said(one)} is not in the database" for where, one in self.extra),
            *(
                f"{where}: {said(one)} reads as {said(other)}"
                for where, one, other in self.wrong_time + self.wrong_room
            ),
        ]

    def add(self, where: str, expected: Iterable[Shown], shown: Iterable[Shown]) -> None:
        """Compare one grid's classes (or one board's grids together)."""
        want = list(expected)
        self.compared += len(want)
        have = list(shown)

        def room_reads(one: Shown, other: Shown) -> bool:
            return other.room is None or one.room == other.room

        # A class read exactly right, then the same meeting in another room,
        # then the same section on that day at another time.
        for step in ("right", "room", "time"):
            left = []
            for one in want:
                match = next(
                    (
                        other
                        for other in have
                        if (one.section, one.day) == (other.section, other.day)
                        and (step == "time" or (one.start, one.end) == (other.start, other.end))
                        and (step != "right" or room_reads(one, other))
                    ),
                    None,
                )
                if match is None:
                    left.append(one)
                    continue
                have.remove(match)
                if step == "time":
                    self.wrong_time.append((where, one, match))
                if step != "right" and not room_reads(one, match):
                    self.wrong_room.append((where, one, match))
            want = left
        self.missing += [(where, one) for one in want]
        self.extra += [(where, one) for one in have]


# ── the database's side ──────────────────────────────────────────────────────


def _is_english(section: Any) -> bool:
    from core.services.timetable_course_policy import get_course_meeting_policy

    return (
        get_course_meeting_policy(section.course_code, section.course_key, section.course_number)
        is not None
    )


def database_classes(placements: Iterable[Any], *, english_rooms: bool = True) -> list[Shown]:
    """Placements as a reader should find them; a section on two boards at one
    time is one class. ``english_rooms`` off: the combined export prints "No room
    required" for ENG101 and ENG102, whatever room was stored (their policy)."""
    classes: dict[tuple, Shown] = {}
    for placement in placements:
        section = placement.term_section
        room = placement.room if english_rooms or not _is_english(section) else ""
        one = Shown(
            f"{section.course_code} {section.section}",
            str(placement.day).upper()[:3],
            placement.start_time,
            placement.end_time,
            room,
        )
        classes[(section.id, *one)] = one
    return list(classes.values())


def _placements(scenario: Any) -> list[Any]:
    from core.models import SectionPlacement

    return list(
        SectionPlacement.objects.filter(board__scenario=scenario)
        .select_related("term_section", "board")
        .order_by("id")
    )


def _room_names(placements: Iterable[Any]) -> set[str]:
    return {placement.room for placement in placements if placement.room}


def _check_rooms(report: Report, grids: Iterable[Grid], placements: Iterable[Any]) -> None:
    """Every class held in a room is under that room's name."""
    shown: dict[str, list[Shown]] = defaultdict(list)
    for grid in grids:
        if grid.sheet == "Rooms":
            title = _ROOM.match(grid.headings[-1])
            shown[title[1] if title else grid.headings[-1]] += grid.shown
    held: dict[str, list[Any]] = defaultdict(list)
    for placement in placements:
        if placement.room and placement.room.upper() != "UNASSIGNED":
            held[placement.room].append(placement)
    for room in sorted(set(held) | set(shown)):
        report.add(f"Rooms / {room}", database_classes(held[room]), shown[room])


def _check_teachers(
    report: Report,
    grids: Iterable[Grid],
    placements: Iterable[Any],
    teachers: Mapping[int, str] | None,
) -> None:
    """Every class of a section with a teacher is under that teacher's name, on the sheet of
    all teachers and again on that of a department, where a teacher has the whole week too.
    ``teachers`` (one teacher per section) go before the meetings' names; "" and
    a dash name nobody. The report numbers the teachers, never names them."""
    from core.models import TermSectionMeeting

    placements = list(placements)
    names: dict[int, str] = {}
    for section_id, name in (
        TermSectionMeeting.objects.filter(
            term_section_id__in={placement.term_section_id for placement in placements}
        )
        .order_by("id")
        .values_list("term_section_id", "instructor")
    ):
        if name.strip():
            names.setdefault(section_id, name.strip())
    names |= teachers or {}
    taught: dict[str, list[Any]] = defaultdict(list)
    for placement in placements:
        name = names.get(placement.term_section_id, "")
        if name not in ("", "—"):
            taught[name].append(placement)
    weeks: dict[str, dict[str, list[Shown]]] = {"Instructors": {}}
    for grid in grids:
        if grid.of_teachers:
            weeks.setdefault(grid.sheet, {}).setdefault(grid.headings[-1], []).extend(grid.shown)
    for sheet, shown in weeks.items():
        there = set(taught) | set(shown) if sheet == "Instructors" else set(shown)
        for number, name in enumerate(sorted(there), start=1):
            report.add(f"{sheet} / {number}", database_classes(taught[name]), shown.get(name, []))


def check_combined(
    workbook: Any, scenario: Any, teachers: Mapping[int, str] | None = None
) -> dict[str, Report]:
    """The combined export against the database: ``{"boards", "rooms",
    "instructors"}``. A board's groups together hold each of its classes once."""
    placements = _placements(scenario)
    grids = read_grids(workbook, _room_names(placements))
    boards, rooms, instructors = Report(), Report(), Report()

    shown: dict[str, list[Shown]] = defaultdict(list)
    board = ""
    for grid in grids:
        if grid.sheet.startswith("Term "):
            named = [match[1] for line in grid.headings if (match := _BOARD.match(line))]
            board = named[-1] if named else board
            shown[board] += grid.shown
    on_board: dict[str, list[Any]] = defaultdict(list)
    for placement in placements:
        on_board[placement.board.label].append(placement)
    for label in sorted(set(on_board) | set(shown)):
        boards.add(label, database_classes(on_board[label], english_rooms=False), shown[label])

    _check_rooms(rooms, grids, [p for p in placements if not _is_english(p.term_section)])
    _check_teachers(instructors, grids, placements, teachers)
    return {"boards": boards, "rooms": rooms, "instructors": instructors}


def check_per_plan(
    workbook: Any,
    scenario: Any,
    drawn: Mapping[str, Iterable[Any]],
    teachers: Mapping[int, str] | None = None,
) -> dict[str, Report]:
    """One programme's workbook against the database. ``drawn`` are the
    placements each term sheet is to show. A section may be in several weeks (its
    groups share it): each week that has it must show every one of its meetings,
    and every section must be in a week."""
    placements = _placements(scenario)
    grids = read_grids(workbook, _room_names(placements))
    terms, rooms, instructors = Report(), Report(), Report()

    for sheet, rows in drawn.items():
        by_label: dict[str, list[Any]] = defaultdict(list)
        for placement in rows:
            section = placement.term_section
            by_label[f"{section.course_code} {section.section}"].append(placement)
        seen: set[str] = set()
        for number, grid in enumerate((g for g in grids if g.sheet == sheet), start=1):
            labels = {one.section for one in grid.shown}
            seen |= labels
            terms.add(
                f"{sheet} / week {number}",
                database_classes(p for label in sorted(labels) for p in by_label[label]),
                grid.shown,
            )
        unseen = [p for label in sorted(set(by_label) - seen) for p in by_label[label]]
        terms.add(f"{sheet} / in no week", database_classes(unseen), [])

    _check_rooms(rooms, grids, placements)
    _check_teachers(instructors, grids, placements, teachers)
    return {"terms": terms, "rooms": rooms, "instructors": instructors}


def total(reports: Iterable[Report]) -> dict[str, int]:
    """The counts of several reports together."""
    counts: Counter[str] = Counter()
    for report in reports:
        counts.update(report.counts())
    return {key: counts[key] for key in Report().counts()}
