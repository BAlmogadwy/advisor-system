"""
core/services/timetable_export.py
XLSX export for the Timetable Workspace.

Exports all boards in a scenario to a styled, print-ready workbook using
openpyxl.  The workbook structure is:

Sheets
------
* **Term N** (one per term level) -- contains:
    - A day-vs-period timetable grid for each delivery board, with pastel
      colour-coding per course and red highlighting for time conflicts. Its
      columns are the periods of the day (``timetable_export_periods``): a
      class whose time is not its column's prints its own, and one on a day
      the week has no row for is listed under the grid.
    - A course info sidebar (right of the grid) showing course name,
      credits, planned sections, and student demand.
    - A per-term conflict matrix showing how many students need each pair
      of courses simultaneously.
* **Conflicts (All)** -- a global NxN student-overlap heatmap across every
  course in the scenario.
* **Summary** -- scenario metadata, per-board stats (primary / visitor
  counts, conflict tallies), and the full section budget table.
* **Rooms**, **Instructors** and a sheet per department -- the week of each
  room and of each teacher, in columns of the same kind.

Styling
-------
* Teal header fills (``#0A8E6E``), navy board headers (``#111144``),
  royal-blue info headers (``#4056E3``).
* 20 distinct pastel fills for course cells, none of them pink: conflict
  cells are (``#F4CCCC``).
* Thick outer borders around every table block.

Called from ``timetable_workspace_views.tw_scenario_export_view``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from itertools import product
from pathlib import Path
from typing import Any, NamedTuple

from core.models import (
    BoardStudentLink,
    DeliveryBoard,
    ScenarioSectionBudget,
    SectionPlacement,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services.instructor_availability import to_hhmm, to_minutes
from core.services.natural_order import natural_key
from core.services.temp_files import save_to_temp
from core.services.timetable_autoplace import (
    DEFAULT_SLOTS,
    get_meeting_pattern,
    placeable_slots,
)
from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_demand import load_scenario_course_demands
from core.services.timetable_export_periods import Meeting, Periods, Span, Table
from core.services.timetable_meeting_shape import shape_label
from core.services.timetable_own_times import grid_times
from core.services.timetable_slot_config import effective_lab_slots
from core.services.timetable_workspace import compute_scenario_budget, detect_board_conflicts


def _english_lecture(placement) -> bool:
    section = placement.term_section
    return (
        get_course_meeting_policy(section.course_code, section.course_key, section.course_number)
        is not None
    )


#: The characters a line of a grid's cell surely holds (its columns are 15 to 18 wide).
LINE_WIDTH = 16
#: The least height of a row with a continuous English lecture.
LECTURE_HEIGHT = 58
#: Where an empty column that starts in the midday break is grey: 11:35 to 13:00.
MIDDAY = (11 * 60 + 35, 13 * 60)
#: The days a week has a row for.
WEEK_DAYS = ("SUN", "MON", "TUE", "WED", "THU")


def time_span(start: object, end: object) -> Span | None:
    """A start and an end in minutes of the day; ``None`` when they are no time."""
    opens, closes = to_minutes(start), to_minutes(end)
    if opens is None or closes is None or closes <= opens:
        return None
    return opens, closes


def span_text(span: Span) -> str:
    """A column's time as its heading says it."""
    return "-".join(map(to_hhmm, span))


def week_periods(slots: list[dict], placements: Iterable[Any]) -> Periods:
    """The columns of a timetable's weeks: its ``slots``, chosen by the times of
    ``placements``, all its classes. A slot kept for some classes only (an evening
    window) is a column just where one of them meets then."""
    times = [
        time_span(slot.get("start"), slot.get("end")) for slot in placeable_slots(slots) or slots
    ]
    # A class that a user started off its slot still counts for that slot.
    used = [time_span(*grid_times(placement)) for placement in placements]
    return Periods(filter(None, times), filter(None, used))


class DrawnClass(NamedTuple):
    """What the cell of one class says."""

    placement: Any
    text: str  # its section, teacher and room
    says_time: bool = False  # and its time


class Week:
    """The classes of one week: ``days`` for its rows, and ``outside`` for the note
    under it: those on a day it has no row for, or at a time nobody can read."""

    def __init__(self) -> None:
        self.days: dict[str, list[Meeting]] = {day: [] for day in WEEK_DAYS}
        self._held: set[tuple] = set()
        self._outside: dict[str, tuple] = {}

    def add(self, placement: Any, drawn: Any, label: str, room: str = "") -> None:
        """Take in a class, once however many boards it is on, but once for each
        ``room`` they give it. ``drawn`` is what its cell is made of; the note calls it
        ``label``."""
        day = str(placement.day).strip().upper()[:3]
        time = time_span(placement.start_time, placement.end_time)
        if day not in self.days or time is None:
            order = list(_DAY_NAMES)
            place = order.index(day) if day in order else len(order)
            text = off_grid_text(label, placement, room)
            self._outside[text] = (place, str(placement.start_time), natural_key(label))
            return
        section = placement.term_section_id
        if (day, section, time, room) not in self._held:
            self._held.add((day, section, time, room))
            self.days[day].append(Meeting(time, section, drawn))

    @property
    def outside(self) -> list[str]:
        return sorted(self._outside, key=self._outside.__getitem__)


def own_time(placement, column: Span | None) -> str:
    """The time a class prints under its own text: "" when it runs exactly from its
    column's start to its column's end, as the heading says. ``None`` is a cell
    merged across columns: no heading speaks for the classes in it."""
    if column and time_span(placement.start_time, placement.end_time) == column:
        return ""
    return f"{placement.start_time}-{placement.end_time}"


def lecture_line(placement) -> str:
    """The line with which a continuous three-hour English lecture says its time; ""
    for any other class."""
    time = time_span(placement.start_time, placement.end_time)
    if not time or time[1] - time[0] != 180 or not _english_lecture(placement):
        return ""
    return f"\n{placement.start_time}–{placement.end_time} · continuous lecture · No room required"


def write_classes(cell, classes: list[tuple[str, str]], font, *, listed: bool = False) -> None:
    """Write a cell's classes, each ``(text, time)``: its time in red under its own
    text, never one time for them all. With no time to print the cell is plain
    text in ``font``, and a ``listed`` one (Rooms, Instructors) has a class a line."""
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont

    timed = any(time for _text, time in classes)
    between = "\n" if listed and not timed else "\n---\n"
    if not timed:
        cell.value = between.join(text for text, _time in classes)
        cell.font = font
        return
    # NOTE: do NOT set cell.font after CellRichText — it overrides rich text
    plain = InlineFont(sz=8.5, rFont="Consolas", b=font.b or None)
    red = InlineFont(sz=8, rFont="Consolas", b=True, color="C03030")
    runs = []
    for index, (text, time) in enumerate(classes):
        runs.append(TextBlock(plain, (between if index else "") + text))
        if time:
            runs.append(TextBlock(red, f"\n{time}"))
    cell.value = CellRichText(*runs)


def _line_count(text: str, width: int) -> int:
    """How many lines ``text`` takes in a wrapped cell of ``width`` characters."""
    return sum(max(1, -(-len(line) // width)) for line in text.split("\n"))


def draw_day(
    ws: Any,
    row: int,
    table: Table,
    day: list[Meeting],
    font: Any,
    *,
    fill_of: Callable[[DrawnClass], Any],
    clash_fill: Any,
    listed: bool = False,
) -> None:
    """Write one day's classes (each drawn as a :class:`DrawnClass`) into its row: a
    cell over every column its classes take, in ``clash_fill`` where one of them meets
    at the time of another class. ``listed``: a row of a Rooms or Instructors table."""
    from openpyxl.cell.rich_text import CellRichText

    lines, timed, merged = 0, False, False
    for first, last, meetings, clash in table.cells(day):
        cell = ws.cell(row, 2 + first)
        heading = table.columns[first] if first == last else None
        if first < last:
            merged = True
            ws.merge_cells(start_row=row, start_column=2 + first, end_row=row, end_column=2 + last)
        classes = [
            (text, "" if says_time else own_time(placement, heading))
            for placement, text, says_time in (one.drawn for one in meetings)
        ]
        write_classes(cell, classes, font, listed=listed)
        cell.fill = clash_fill if clash else fill_of(meetings[0].drawn)
        timed = timed or isinstance(cell.value, CellRichText)
        lines = max(lines, _line_count(str(cell.value), LINE_WIDTH * (1 + last - first)))
    if merged:  # Excel fits no row to a merged cell
        lecture = any(one.drawn.says_time for one in day)
        ws.row_dimensions[row].height = max(13 * lines, LECTURE_HEIGHT if lecture else 0)
    elif timed and not listed and lines <= 3:
        # Enough for three lines. Excel makes a fuller row as high as its cells need.
        ws.row_dimensions[row].height = 42


def draw_week(
    ws: Any,
    row: int,
    table: Table,
    week: Week,
    styles: Mapping[str, Any],
    *,
    fill_of: Callable[[DrawnClass], Any],
    apply_outer_border: Callable[..., None],
) -> int:
    """One week of a term sheet: the number and the time of each column, a row for
    each day and, under them, the classes no day can hold. The next row."""
    from openpyxl.styles import Alignment, Font

    top, last = row, 1 + len(table.columns)
    small = Font(name="Consolas", size=8, bold=True, color="FFFFFF")
    for corner in (row, row + 1):
        ws.cell(row=corner, column=1).border = styles["thin_border"]
    for index, period in enumerate(table.columns):
        for cell, font in (
            (ws.cell(row=row, column=2 + index, value=index + 1), styles["hdr_font"]),
            (ws.cell(row=row + 1, column=2 + index, value=span_text(period)), small),
        ):
            cell.font = font
            cell.fill = styles["hdr_fill"]
            cell.alignment = styles["hdr_align"]
            cell.border = styles["thin_border"]
    row += 2
    for day, classes in week.days.items():
        name = ws.cell(row=row, column=1, value=_DAY_NAMES[day])
        name.font = styles["bold_font"]
        name.fill = styles["slot_fill"]
        name.border = styles["thin_border"]
        name.alignment = styles["center_align"]
        for column in range(2, last + 1):
            cell = ws.cell(row=row, column=column)
            cell.border = styles["thin_border"]
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        draw_day(
            ws,
            row,
            table,
            classes,
            styles["normal_font"],
            fill_of=fill_of,
            clash_fill=styles["conflict_fill"],
        )
        row += 1
    apply_outer_border(ws, top, 1, row - 1, last)
    if week.outside:
        row = write_off_grid_note(ws, row, last, OFF_GRID, week.outside)
    return row


#: The fills of the courses, in the order the courses are first drawn: pastels, for dark
#: text. None is pink: that says two classes meet at the same time.
COURSE_COLORS = [
    "D4E6F1",  # light blue
    "D5F5E3",  # light green
    "DDE5B6",  # pale olive
    "FCF3CF",  # light yellow
    "D7BDE2",  # light purple
    "A9DFBF",  # mint
    "F9E79F",  # gold
    "AED6F1",  # sky blue
    "F5CBA7",  # peach
    "A3E4D7",  # teal light
    "E8DAEF",  # lavender
    "FDEBD0",  # cream
    "ABB2B9",  # silver
    "A2D9CE",  # sea green
    "D9C7B0",  # sand
    "D6DBDF",  # light gray
    "ABEBC6",  # pale green
    "FAD7A0",  # light orange
    "D2B4DE",  # orchid
    "AEB6BF",  # cool gray
]

#: What opens the note under a week, a room's table and an instructor's.
OFF_GRID = "Not in the table above: "
OFF_ROOM = "Also in this room, not in the table above: "
OFF_INSTRUCTOR = "Also teaches, not in the table above: "

_DAY_NAMES = {
    "SUN": "Sunday",
    "MON": "Monday",
    "TUE": "Tuesday",
    "WED": "Wednesday",
    "THU": "Thursday",
    "FRI": "Friday",
    "SAT": "Saturday",
}


Slot = tuple[str, int | None]  # a day and a start in minutes


def meeting_room(
    meetings: Iterable[TermSectionMeeting],
    placement: SectionPlacement,
    placements: Iterable[SectionPlacement],
) -> str:
    """The room of a class whose placement holds none, from its section's own rows
    of ``meetings``: the row at the class's day and time, for a section may meet
    twice in one day, in two rooms.

    A class moved by hand since has no row there. It shows the room of a row none of
    its section's classes (``placements``) stands at any more: a row of its own day
    before one of another day, and of several the nearest in the order the classes
    and the rows were made. With no such row it shows the first room of its day, and
    on a day its section has no row for, none."""

    def slot(one: SectionPlacement | TermSectionMeeting) -> Slot:
        return one.day.strip().upper()[:3], to_minutes(one.start_time)

    rooms: dict[Slot, str] = {}
    for meeting in meetings:
        rooms.setdefault(slot(meeting), meeting.room)
    here = slot(placement)
    of_day = [row for row in rooms if row[0] == here[0]]
    if here in rooms or not of_day:
        return rooms.get(here, "")

    classes = [slot(one) for one in sorted(placements, key=lambda one: one.id)]
    moved = [at for at in dict.fromkeys(classes) if at not in rooms]
    left = [row for row in rooms if row not in classes]
    # Not every class need be placed: with ``spare`` rows too many, the rows i to
    # i + spare suit the class made i-th equally well.
    spare = max(len(left) - len(moved), 0)

    def apart(pair: tuple[Slot, Slot]) -> tuple[bool, int]:
        at, row = pair
        ahead = left.index(row) - moved.index(at)
        return at[0] != row[0], max(-ahead, ahead - spare, 0)

    row_of: dict[Slot, Slot] = {}
    for at, row in sorted(product(moved, left), key=apart):
        if at not in row_of and row not in row_of.values():
            row_of[at] = row
    return rooms[row_of.get(here, of_day[0])]


def off_grid_text(label: str, placement, room: str = "") -> str:
    """A class its week has no row for, as the note under the week lists it:
    section, day, time and, where the week's cells say it, room."""
    day = str(placement.day).strip().upper()[:3]
    text = f"{label} {_DAY_NAMES.get(day, day)} {placement.start_time}-{placement.end_time}"
    return f"{text}, {room}" if room else text


def write_off_grid_note(ws, row: int, last_col: int, lead: str, classes: Iterable[str]) -> int:
    """List ``classes`` (:func:`off_grid_text`) in one merged row under their grid,
    never dropped; the next row."""
    from openpyxl.styles import Alignment, Font

    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
    note = ws.cell(row=row, column=1)
    note.value = lead + "; ".join(classes)
    note.data_type = "s"  # a section label is data, never a formula
    note.font = Font(italic=True, size=8, color="C03030")
    note.alignment = Alignment(wrap_text=True, vertical="top")
    # One line per ~120 characters across the merged width (fewer under a narrow
    # grid), so the list is read, not clipped.
    ws.row_dimensions[row].height = 13 * _line_count(note.value, min(120, 15 * last_col))
    return row + 1


# One teacher per section: what a grid cell prints for a section whose teacher
# is still to be decided, and for one whose teacher is not shown (an English
# section without one complete weekly pattern: its meetings are not known, so
# the export names no teacher for it and its first sheet says why).
TEACHER_TBD = "TBD"
TEACHER_UNKNOWN = "\u2014"
#: Teacher texts that name nobody: the Instructors sheet leaves such a section out.
_NO_TEACHER = frozenset({"", TEACHER_UNKNOWN})


def export_section_teachers(scenario_id: int) -> tuple[dict[int, str] | None, list[dict]]:
    """One teacher per section: ``{term_section_id: teacher name}``, read once
    per export from the map the engine charges, so the export agrees with the
    drawer and the engine before any reconcile; and the sections it could not
    name (``unknown_teacher_sections``), from the same read.

    ``engine``, ``pinned`` and ``frozen`` sections give their teacher's name; a
    section to be decided gives ``""`` (the grid prints ``TEACHER_TBD``, the
    Instructors sheet leaves it out); an unknown one (an English section
    without one complete weekly pattern) gives ``TEACHER_UNKNOWN``, left out
    of the Instructors sheet too. No-links and unknown frozen sections are
    absent and keep their meeting name. ``(None, [])`` with the rule off.
    """
    from core.services.timetable_flags import is_one_teacher_active

    if not is_one_teacher_active():
        return None, []
    from core.services.section_teacher_assignment import (
        CHARGED,
        STATUS_TBD,
        STATUS_UNKNOWN,
        section_teacher_view,
    )

    rows, incomplete = section_teacher_view(scenario_id)
    out: dict[int, str] = {}
    for ts_id, row in rows.items():
        if row["status"] in CHARGED and row["name"]:
            out[ts_id] = row["name"]
        elif row["status"] == STATUS_TBD:
            out[ts_id] = ""
        elif row["status"] == STATUS_UNKNOWN:
            out[ts_id] = TEACHER_UNKNOWN
    return out, unknown_teacher_sections(incomplete)


def unknown_teacher_sections(incomplete) -> list[dict]:
    """``[{"course_code", "section", "boards"}]``: each English section whose
    teacher an export does not show (``IncompletePolicyPattern`` errors), with
    the labels of the boards it sits on in board order; sorted by course, then
    section number."""
    if not incomplete:
        return []
    board_ids = {board_id for exc in incomplete for board_id in exc.board_ids}
    boards = {
        pk: (order, label)
        for pk, order, label in DeliveryBoard.objects.filter(pk__in=board_ids).values_list(
            "pk", "display_order", "label"
        )
    }

    def section_order(label: str) -> tuple[int, str]:
        digits = "".join(ch for ch in label if ch.isdigit())
        return (int(digits) if digits else 10**6, label)

    out = [
        {
            "course_code": exc.course_code,
            "section": exc.section,
            "boards": [
                boards[pk][1]
                for pk in sorted(
                    (pk for pk in exc.board_ids if pk in boards),
                    key=lambda pk: (boards[pk][0], boards[pk][1], pk),
                )
            ],
        }
        for exc in incomplete
    ]
    return sorted(out, key=lambda row: (row["course_code"], section_order(row["section"])))


#: The notice's sheet; it is put first.
TEACHER_NOTICE_SHEET = "Notice"


def teacher_notice_lines(sections: list[dict]) -> tuple[str, str]:
    """The notice in English and in Arabic: which sections have no teacher shown,
    on which boards, why, and what to do. Codes, sections and board labels are
    left-to-right runs inside the Arabic sentence (``xlsx_bidi.ltr_run``)."""
    from core.services.xlsx_bidi import ltr_run

    def named(row: dict, *, arabic: bool) -> str:
        labels = [ltr_run(label) if arabic else label for label in row["boards"]]
        boards = ("\u060c " if arabic else ", ").join(labels)
        who = f"{row['course_code']} {row['section']}"
        who = ltr_run(who) if arabic else who
        return f"{who} ({boards})" if boards else who

    n = len(sections)
    en_list = ", ".join(named(row, arabic=False) for row in sections)
    ar_list = "\u060c ".join(named(row, arabic=True) for row in sections)
    if n == 1:
        en = (
            f"Teacher not shown for: {en_list}. This English section does not have one "
            "complete weekly pattern on every board. Remove it and place it again, then "
            "export again."
        )
        ar = f"{AR_ONE_LEAD} {ar_list}. {AR_ONE_REST}"
    else:
        en = (
            f"Teachers not shown for: {en_list}. These English sections do not have one "
            "complete weekly pattern on every board. Remove each one and place it again, "
            "then export again."
        )
        lead, rest = (AR_TWO_LEAD, AR_TWO_REST) if n == 2 else (AR_MANY_LEAD, AR_MANY_REST)
        ar = f"{lead} {ar_list}. {rest}"
    return en, ar


# The Arabic notice, by how many sections it names (one, two, more).
AR_ONE_LEAD = "لم يُعرض المدرّس لـ:"
AR_ONE_REST = (
    "ليس لهذه الشعبة الإنجليزية نمط أسبوعي كامل واحد على كل اللوحات. "
    "احذفها وضعها من جديد، ثم صدّر من جديد."
)
AR_TWO_LEAD = "لم يُعرض المدرّسان لـ:"
AR_TWO_REST = (
    "ليس لهاتين الشعبتين الإنجليزيتين نمط أسبوعي كامل واحد على كل اللوحات. "
    "احذف كلًّا منهما وضعها من جديد، ثم صدّر من جديد."
)
AR_MANY_LEAD = "لم يُعرض المدرّسون لـ:"
AR_MANY_REST = (
    "ليس لهذه الشعب الإنجليزية نمط أسبوعي كامل واحد على كل اللوحات. "
    "احذف كل شعبة منها وضعها من جديد، ثم صدّر من جديد."
)


def write_teacher_notice(wb, sections: list[dict]) -> None:
    """Put the notice first in ``wb`` and open the workbook on it: a workbook
    whose grid prints a dash (``TEACHER_UNKNOWN``) for a teacher must say so
    before anyone reads it as final. No-op without unknown sections (the
    workbook is as before)."""
    if not sections:
        return
    from openpyxl.styles import Alignment, Font, PatternFill

    en, ar = teacher_notice_lines(sections)
    ws = wb.create_sheet(title=TEACHER_NOTICE_SHEET, index=0)
    ws.sheet_properties.tabColor = "E0A800"
    ws.column_dimensions["A"].width = 110
    fill = PatternFill(start_color="FFF3CD", end_color="FFF3CD", fill_type="solid")
    for row, text, arabic in ((1, en, False), (3, ar, True)):
        cell = ws.cell(row=row, column=1, value=text)
        cell.font = Font(bold=True, size=11)
        cell.fill = fill
        cell.alignment = Alignment(
            wrap_text=True,
            vertical="top",
            horizontal="right" if arabic else "left",
            readingOrder=2 if arabic else 1,
        )
        ws.row_dimensions[row].height = 16 * (len(text) // 95 + 1)
    # Open on it, as the only selected tab: inserting at 0 keeps the active
    # INDEX, so a workbook active on a later sheet would open there, and a
    # second selected tab opens the sheets grouped (an edit lands on both).
    wb.active = 0
    for sheet in wb.worksheets:
        sheet.sheet_view.tabSelected = sheet is ws


def export_scenario_xlsx(scenario_id: int) -> Path:
    """Export a scenario's timetable to a styled XLSX workbook.

    Parameters
    ----------
    scenario_id : int
        Primary key of the ``TimetableScenario`` to export.

    Returns
    -------
    Path
        Path to a temporary ``.xlsx`` file.  The caller is responsible for
        serving it (e.g. via ``FileResponse``) and cleaning up afterwards.

    Raises
    ------
    RuntimeError
        If ``openpyxl`` is not installed.
    TimetableScenario.DoesNotExist
        If the scenario ID is invalid.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise RuntimeError("openpyxl is required for XLSX export") from exc

    scenario = TimetableScenario.objects.get(id=scenario_id)
    boards = list(
        DeliveryBoard.objects.filter(scenario=scenario).order_by("display_order", "label")
    )
    teachers, unknown_teachers = export_section_teachers(scenario_id)

    # ── Styles ───────────────────────────────────────────────────
    hdr_fill = PatternFill(start_color="0A8E6E", end_color="0A8E6E", fill_type="solid")
    hdr_font = Font(name="Consolas", size=9, bold=True, color="FFFFFF")
    hdr_align = Alignment(horizontal="center", vertical="center")
    thin_side = Side(style="thin", color="CCCCCC")
    thick_side = Side(style="medium", color="333333")
    thin_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    def _apply_outer_border(ws, min_row, min_col, max_row, max_col):
        """Apply a thick (medium-weight) outer border around a rectangular cell range.

        Preserves existing inner borders; only overwrites the edge sides.
        """
        for r in range(min_row, max_row + 1):
            for c in range(min_col, max_col + 1):
                cell = ws.cell(row=r, column=c)
                existing = cell.border
                left = thick_side if c == min_col else existing.left
                right = thick_side if c == max_col else existing.right
                top = thick_side if r == min_row else existing.top
                bottom = thick_side if r == max_row else existing.bottom
                cell.border = Border(left=left, right=right, top=top, bottom=bottom)

    bold_font = Font(bold=True, size=9)
    normal_font = Font(name="Consolas", size=9)
    center_align = Alignment(horizontal="center", vertical="center")
    conflict_fill = PatternFill(start_color="F4CCCC", end_color="F4CCCC", fill_type="solid")
    board_hdr_fill = PatternFill(start_color="111144", end_color="111144", fill_type="solid")
    board_hdr_font = Font(name="Consolas", size=10, bold=True, color="FFFFFF")
    slot_fill = PatternFill(start_color="E8F5F0", end_color="E8F5F0", fill_type="solid")
    info_hdr_fill = PatternFill(start_color="4056E3", end_color="4056E3", fill_type="solid")
    info_hdr_font = Font(name="Consolas", size=9, bold=True, color="FFFFFF")

    week_styles = dict(
        hdr_fill=hdr_fill,
        hdr_font=hdr_font,
        hdr_align=hdr_align,
        thin_border=thin_border,
        bold_font=bold_font,
        normal_font=normal_font,
        center_align=center_align,
        conflict_fill=conflict_fill,
        slot_fill=slot_fill,
    )

    def _course_fill(course_code: str, color_map: dict[str, str]) -> PatternFill:
        """Get or assign a distinct pastel fill for a course.

        Colours are assigned in round-robin order from ``COURSE_COLORS``.
        The mapping is shared across all groups/boards so the same course
        always gets the same colour within a single term sheet.
        """
        if course_code not in color_map:
            idx = len(color_map) % len(COURSE_COLORS)
            color_map[course_code] = COURSE_COLORS[idx]
        hex_c = color_map[course_code]
        return PatternFill(start_color=hex_c, end_color=hex_c, fill_type="solid")

    wb = Workbook()
    wb.remove(wb.active)

    # Pre-load budget for all terms
    budget_all = list(ScenarioSectionBudget.objects.filter(scenario=scenario))
    budget_by_term: dict[int, list] = defaultdict(list)
    for b in budget_all:
        budget_by_term[b.programme_term or 0].append(b)

    # Pre-load course names from Course table
    from core.models import Course

    course_names: dict[str, str] = {}
    for c in Course.objects.all():
        course_names[c.course_code.upper()] = c.description or c.course_code

    # ── Group boards by nominal_term ─────────────────────────────
    boards_by_term: dict[int, list[DeliveryBoard]] = defaultdict(list)
    for b in boards:
        boards_by_term[b.nominal_term or 0].append(b)

    all_placements = list(
        SectionPlacement.objects.filter(board__scenario=scenario)
        .select_related("term_section", "board__scenario")
        .order_by("day", "start_time", "id")
    )
    periods = week_periods(scenario.slot_config or DEFAULT_SLOTS, all_placements)

    # ── One sheet per term level ─────────────────────────────────
    for term_num in sorted(boards_by_term.keys()):
        term_boards = boards_by_term[term_num]
        ws = wb.create_sheet(title=f"Term {term_num}")

        # The weeks of the sheet come first: they all have the same columns, because
        # the lists beside them start after the last one.
        board_weeks: list[tuple[DeliveryBoard, list[tuple[int, Week]]]] = []
        for board in term_boards:
            placements = [p for p in all_placements if p.board_id == board.id]

            # ── Split placements into student groups ─────────────
            # A single section may have multiple placement rows (one per
            # weekly meeting, e.g. a 4-credit course meets 3 times/week).
            # We group by unique (course_code, section) so each section
            # appears once in the timetable grid, not once per meeting.
            # The section's id goes with its label: two courses may share a
            # code, and their sections a label, and both are drawn.
            from collections import defaultdict as _dd

            seen_sections: dict[str, dict[tuple[str, int], list]] = _dd(
                dict
            )  # code -> {(sec_label, id) -> [placements]}
            for p in placements:
                code = p.term_section.course_code
                sec = (p.term_section.section, p.term_section_id)
                if sec not in seen_sections[code]:
                    seen_sections[code][sec] = []
                seen_sections[code][sec].append(p)

            # course_sections: code -> [representative placement per unique section], sorted by label
            course_sections: dict[str, list] = {}
            for code, sec_dict in seen_sections.items():
                course_sections[code] = [
                    sec_dict[sec][0]  # pick first placement as representative
                    for sec in sorted(sec_dict.keys())
                ]

            max_groups = max((len(secs) for secs in course_sections.values()), default=1)
            # Also keep all placements per section for grid building
            section_all_placements: dict[int, list] = _dd(
                list
            )  # term_section_id -> [all placements]
            for p in placements:
                section_all_placements[p.term_section_id].append(p)

            # ── Smart group assignment: minimise time conflicts per group ──
            # When a course has multiple sections (e.g. S1, S2, S3), we need
            # to assign one section per group.  Instead of a naive round-robin
            # (S1->G1, S2->G2), we use bitmask overlap counting to greedily
            # pick the section that clashes least with sections already in
            # that group.  This produces cleaner, more printable timetables.
            from core.services.timetable_workspace import _time_mask

            def _section_bitmask(ts_id: int) -> int:
                """Compute a combined time-slot bitmask for all meetings of a section.

                Each bit represents a unique (day, time-slot) combination.
                Two sections overlap iff their bitmasks have common set bits.
                """
                mask = 0
                for pp in section_all_placements.get(ts_id, []):  # noqa: B023
                    mask |= _time_mask(pp.day, pp.start_time, pp.end_time)
                return mask

            # Build: code -> [(representative_placement, bitmask)] sorted by section label
            course_options: dict[str, list[tuple]] = {}
            for code, secs in course_sections.items():
                course_options[code] = [(s, _section_bitmask(s.term_section_id)) for s in secs]

            # Greedy assignment: for each group, pick the section per course
            # that has the least overlap with already-assigned sections in this group
            group_assignments: list[list] = []  # group_idx -> [placement representatives]
            used_sections: dict[str, set[int]] = _dd(set)  # code -> set of used indices

            for _g in range(max_groups):
                group_mask = 0  # combined bitmask of all sections assigned to this group
                group = []
                # Sort courses by demand descending (most constrained first)
                sorted_codes = sorted(course_options.keys(), key=lambda c: -len(course_options[c]))
                for code in sorted_codes:
                    options = course_options[code]
                    best_idx = None
                    best_conflicts = float("inf")
                    for idx, (_sec_p, sec_mask) in enumerate(options):
                        if idx in used_sections[code]:
                            continue  # already assigned to a previous group
                        # Count overlap bits with current group
                        overlap = bin(group_mask & sec_mask).count("1")
                        if overlap < best_conflicts:
                            best_conflicts = overlap
                            best_idx = idx
                    if best_idx is not None:
                        sec_p, sec_mask = options[best_idx]
                        group.append(sec_p)
                        group_mask |= sec_mask
                        used_sections[code].add(best_idx)

                group_assignments.append(group)

            weeks: list[tuple[int, Week]] = []  # how many courses, and their week
            for group_placements in group_assignments:
                week = Week()
                for p in group_placements:
                    ts_placements = section_all_placements.get(p.term_section_id, [])
                    for pp in ts_placements:
                        day = pp.day.upper()[:3]
                        ts = pp.term_section
                        ts_meetings = list(
                            TermSectionMeeting.objects.filter(term_section=ts).order_by("id")
                        )
                        meeting = next((one for one in ts_meetings if one.day == day), None)
                        instructor = meeting.instructor if meeting else ""
                        if teachers is not None and ts.id in teachers:
                            instructor = teachers[ts.id] or TEACHER_TBD
                        english = _english_lecture(pp)
                        room = (
                            "No room required"
                            if english
                            else pp.room or meeting_room(ts_meetings, pp, ts_placements)
                        )
                        label = text = f"{ts.course_code} {ts.section}"
                        if english:
                            text += f"\n{pp.start_time}–{pp.end_time} · lecture"
                        if instructor:
                            text += f"\n{instructor}"
                        if room:
                            text += f"\n{room}"
                        week.add(pp, DrawnClass(pp, text + lecture_line(pp), english), label, room)
                weeks.append((len(group_placements), week))
            board_weeks.append((board, weeks))

        table = periods.table(
            day for _board, weeks in board_weeks for _n, week in weeks for day in week.days.values()
        )
        last_col = 1 + len(table.columns)

        row = 1
        for board_idx, (board, weeks) in enumerate(board_weeks):
            if board_idx > 0:
                row += 2

            # Board header
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
            cell = ws.cell(row=row, column=1)
            primary_count = BoardStudentLink.objects.filter(
                board=board, link_type="primary"
            ).count()
            visitor_count = BoardStudentLink.objects.filter(
                board=board, link_type="visitor"
            ).count()
            cell.value = f"{board.label} — {primary_count} primary + {visitor_count} visitors"
            cell.fill = board_hdr_fill
            cell.font = board_hdr_font
            cell.alignment = center_align
            for c in range(1, last_col + 1):
                ws.cell(row=row, column=c).fill = board_hdr_fill
            row += 1

            # Assign distinct pastel color per course (shared across all groups)
            course_color_map: dict[str, str] = {}

            for group_idx, (courses, week) in enumerate(weeks):
                if not courses:
                    continue
                if group_idx > 0:
                    row += 1

                # Group header
                if len(weeks) > 1:
                    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
                    gcell = ws.cell(row=row, column=1)
                    gcell.value = f"Group {group_idx + 1} — {courses} courses"
                    gcell.font = Font(bold=True, size=9, color="4056E3")
                    gcell.alignment = center_align
                    row += 1

                row = draw_week(
                    ws,
                    row,
                    table,
                    week,
                    week_styles,
                    fill_of=lambda one: _course_fill(
                        one.placement.term_section.course_code,
                        course_color_map,  # noqa: B023
                    ),
                    apply_outer_border=_apply_outer_border,
                )

            # Conflicts below grid
            conflicts = detect_board_conflicts(board.id)
            summary = conflicts["summary"]
            if summary["critical"] > 0 or summary["warning"] > 0:
                row += 1
                ws.cell(row=row, column=1, value="Conflicts:").font = Font(
                    bold=True, color="C03030" if summary["critical"] > 0 else "D97706", size=9
                )
                row += 1
                for o in conflicts.get("overlaps", []):
                    # H15: an overlap students can route round is a warning, so it
                    # must not read like the critical ones the summary sheet counts.
                    critical = o.get("severity") == "critical"
                    label = "OVERLAP" if critical else "OVERLAP (non-blocking)"
                    ws.cell(
                        row=row, column=1, value=f"{label}: {' vs '.join(o.get('sections', []))}"
                    ).font = Font(color="C03030" if critical else "D97706", size=8)
                    ws.cell(row=row, column=3, value=o.get("detail", ""))
                    row += 1
                for c in conflicts.get("instructor_clashes", []):
                    ws.cell(
                        row=row, column=1, value=f"INSTRUCTOR: {c.get('instructor', '')}"
                    ).font = Font(color="C03030", size=8)
                    ws.cell(row=row, column=3, value=" vs ".join(c.get("sections", [])))
                    row += 1
                for c in conflicts.get("room_clashes", []):
                    ws.cell(row=row, column=1, value=f"ROOM: {c.get('room', '')}").font = Font(
                        color="D97706", size=8
                    )
                    ws.cell(row=row, column=3, value=" vs ".join(c.get("sections", [])))
                    row += 1
                for v in conflicts.get("teacher_rule_violations") or ():
                    ws.cell(
                        row=row, column=1, value=f"TEACHING TIME: {v.get('instructor', '')}"
                    ).font = Font(color="D97706", size=8)
                    ws.cell(
                        row=row,
                        column=3,
                        value=f"{v.get('section', '')} {v.get('day', '')} "
                        f"{v.get('start', '')}-{v.get('end', '')}",
                    )
                    row += 1

        # ── Course Info Sidebar (right side of each sheet) ───────
        INFO_START_COL = last_col + 2  # after the timetable and a gap
        term_budget = budget_by_term.get(term_num, [])
        if term_budget:
            info_row = 1
            # Header
            info_headers = ["Course", "Name", "Cr", "Sec.", "Students"]
            for ci, hdr in enumerate(info_headers):
                cell = ws.cell(row=info_row, column=INFO_START_COL + ci)
                cell.value = hdr
                cell.fill = info_hdr_fill
                cell.font = info_hdr_font
                cell.alignment = hdr_align
                cell.border = thin_border
            info_row += 1

            total_sections = 0
            total_students = 0
            for b in sorted(term_budget, key=lambda x: x.course_code):
                cr = b.credit_hours or 0
                c_cell = ws.cell(row=info_row, column=INFO_START_COL, value=b.course_code)
                c_cell.font = Font(bold=True, size=9)
                c_cell.border = thin_border
                # Match the timetable grid color for this course
                c_cell.fill = _course_fill(b.course_code, course_color_map)
                name = course_names.get(b.course_code.upper(), b.course_code)
                ws.cell(row=info_row, column=INFO_START_COL + 1, value=name).font = normal_font
                ws.cell(row=info_row, column=INFO_START_COL + 1).border = thin_border
                ws.cell(row=info_row, column=INFO_START_COL + 2, value=cr).font = normal_font
                ws.cell(row=info_row, column=INFO_START_COL + 2).border = thin_border
                ws.cell(row=info_row, column=INFO_START_COL + 2).alignment = center_align
                ws.cell(
                    row=info_row, column=INFO_START_COL + 3, value=b.planned_sections
                ).font = normal_font
                ws.cell(row=info_row, column=INFO_START_COL + 3).border = thin_border
                ws.cell(row=info_row, column=INFO_START_COL + 3).alignment = center_align
                ws.cell(
                    row=info_row, column=INFO_START_COL + 4, value=b.total_demand
                ).font = normal_font
                ws.cell(row=info_row, column=INFO_START_COL + 4).border = thin_border
                ws.cell(row=info_row, column=INFO_START_COL + 4).alignment = center_align
                total_sections += b.planned_sections
                total_students += b.total_demand
                info_row += 1

            # Totals row
            ws.cell(row=info_row, column=INFO_START_COL, value="TOTAL").font = Font(
                bold=True, size=9
            )
            ws.cell(row=info_row, column=INFO_START_COL).border = thin_border
            ws.cell(row=info_row, column=INFO_START_COL + 1).border = thin_border
            ws.cell(row=info_row, column=INFO_START_COL + 2).border = thin_border
            ws.cell(row=info_row, column=INFO_START_COL + 3, value=total_sections).font = Font(
                bold=True, size=9
            )
            ws.cell(row=info_row, column=INFO_START_COL + 3).border = thin_border
            ws.cell(row=info_row, column=INFO_START_COL + 3).alignment = center_align
            ws.cell(row=info_row, column=INFO_START_COL + 4, value=total_students).font = Font(
                bold=True, size=9
            )
            ws.cell(row=info_row, column=INFO_START_COL + 4).border = thin_border
            ws.cell(row=info_row, column=INFO_START_COL + 4).alignment = center_align

            # Outer border for course info table
            _apply_outer_border(ws, 1, INFO_START_COL, info_row, INFO_START_COL + 4)

            # ── Per-Term Conflict Matrix (right of course info table) ─
            MATRIX_START_COL = INFO_START_COL + 6  # after the five columns above and a gap
            term_courses = {b.course_code for b in term_budget}
            _write_mini_conflict_matrix(
                ws,
                1,
                MATRIX_START_COL,
                scenario,
                term_num,
                term_courses,
                hdr_fill,
                hdr_font,
                hdr_align,
                thin_border,
                normal_font,
                center_align,
            )

        # Column widths: the day name, the periods, a gap and the course info sidebar
        # (Course, Name, Cr, Sec, Students)
        widths = [13, *[18] * len(table.columns), 3, 12, 30, 6, 6, 10]
        for index, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(index)].width = width

    # ── Conflict Matrix Sheet ────────────────────────────────────
    _build_conflict_matrix_sheet(
        wb,
        scenario,
        hdr_fill,
        hdr_font,
        hdr_align,
        thin_border,
        normal_font,
        bold_font,
        center_align,
    )

    # ── Summary Sheet ────────────────────────────────────────────
    ws_sum = wb.create_sheet(title="Summary")

    ws_sum.cell(row=1, column=1, value="Scenario").font = bold_font
    ws_sum.cell(row=1, column=2, value=scenario.name)
    ws_sum.cell(row=2, column=1, value="Year").font = bold_font
    ws_sum.cell(row=2, column=2, value=scenario.academic_year)
    ws_sum.cell(row=2, column=3, value="Term").font = bold_font
    ws_sum.cell(row=2, column=4, value=scenario.term)
    ws_sum.cell(row=3, column=1, value="Status").font = bold_font
    ws_sum.cell(row=3, column=2, value=scenario.status)

    # Board summary
    row = 5
    ws_sum.cell(row=row, column=1, value="Boards").font = Font(bold=True, size=11)
    row += 1
    for col_idx, hdr in enumerate(
        ["Board", "Term", "Primary", "Visitors", "Sections", "Critical", "Warnings"], start=1
    ):
        cell = ws_sum.cell(row=row, column=col_idx)
        cell.value = hdr
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = hdr_align
        cell.border = thin_border
    row += 1

    for board in boards:
        primary = BoardStudentLink.objects.filter(board=board, link_type="primary").count()
        visitor = BoardStudentLink.objects.filter(board=board, link_type="visitor").count()
        placed = SectionPlacement.objects.filter(board=board).count()
        conflicts = detect_board_conflicts(board.id)
        ws_sum.cell(row=row, column=1, value=board.label).border = thin_border
        ws_sum.cell(row=row, column=2, value=board.nominal_term).border = thin_border
        ws_sum.cell(row=row, column=3, value=primary).border = thin_border
        ws_sum.cell(row=row, column=4, value=visitor).border = thin_border
        ws_sum.cell(row=row, column=5, value=placed).border = thin_border
        c_cell = ws_sum.cell(row=row, column=6, value=conflicts["summary"]["critical"])
        c_cell.border = thin_border
        if conflicts["summary"]["critical"] > 0:
            c_cell.fill = conflict_fill
        w_cell = ws_sum.cell(row=row, column=7, value=conflicts["summary"]["warning"])
        w_cell.border = thin_border
        row += 1

    # Outer border for boards table (header row to last data row)
    _apply_outer_border(ws_sum, 6, 1, row - 1, 7)

    # Section budget
    row += 2
    ws_sum.cell(row=row, column=1, value="Section Budget").font = Font(bold=True, size=11)
    row += 1
    for col_idx, hdr in enumerate(
        ["Course", "Term", "Credits", "Meetings/wk", "Planned", "Used", "Remaining", "Demand"],
        start=1,
    ):
        cell = ws_sum.cell(row=row, column=col_idx)
        cell.value = hdr
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = hdr_align
        cell.border = thin_border
    row += 1

    budget = compute_scenario_budget(scenario_id)
    for b in budget:
        cr = b.get("credit_hours", 3)
        meetings = len(get_meeting_pattern(cr, meeting_pattern=b.get("meeting_pattern", "")))
        # A configured weekly shape is named with its lengths ("2 × 100 min"): its
        # count alone would read as the credit default's 2 x 75. Others keep "2x".
        shape = b.get("meeting_pattern_label") or shape_label(b.get("meeting_pattern", ""), cr)
        ws_sum.cell(row=row, column=1, value=b["course_code"]).border = thin_border
        ws_sum.cell(row=row, column=2, value=b.get("programme_term")).border = thin_border
        ws_sum.cell(row=row, column=3, value=cr).border = thin_border
        ws_sum.cell(row=row, column=4, value=shape or f"{meetings}x").border = thin_border
        ws_sum.cell(row=row, column=5, value=b["planned_sections"]).border = thin_border
        ws_sum.cell(row=row, column=6, value=b["used_sections"]).border = thin_border
        rem_cell = ws_sum.cell(row=row, column=7, value=b["remaining_sections"])
        rem_cell.border = thin_border
        if b["remaining_sections"] > 0:
            rem_cell.fill = PatternFill(start_color="FFF3CD", end_color="FFF3CD", fill_type="solid")
        ws_sum.cell(row=row, column=8, value=b["total_demand"]).border = thin_border
        row += 1

    # Outer border for budget table
    budget_hdr_row = row - len(budget) - 1  # header row of budget table
    _apply_outer_border(ws_sum, budget_hdr_row, 1, row - 1, 8)

    ws_sum.column_dimensions["A"].width = 16
    for col_letter in ["B", "C", "D", "E", "F", "G", "H"]:
        ws_sum.column_dimensions[col_letter].width = 14
    ws_sum.freeze_panes = "A2"

    # ── Rooms sheet (English needs no room, whatever is stored with it) ──
    render_rooms_sheet(
        wb,
        [p for p in all_placements if not _english_lecture(p)],
        periods,
        effective_lab_slots(scenario),
        lambda cc: _course_fill(cc, course_color_map),
    )

    # ── Instructors sheet (one weekly grid per assigned instructor) ──
    _render_instructors_sheet(
        wb, scenario, lambda cc: _course_fill(cc, course_color_map), teachers=teachers
    )
    write_teacher_notice(wb, unknown_teachers)

    # ── Save ─────────────────────────────────────────────────────
    return save_to_temp(wb.save)


class TableLook(NamedTuple):
    """The colours of a room's or an instructor's table, and what opens its note."""

    banner: str
    name_fill: str
    name_font: str
    border: str
    note: str


ROOM = TableLook("D5F5E3", "0A8E6E", "FFFFFF", "D5D8DC", OFF_ROOM)
#: A lab's light fill needs a dark name: white cannot be read on it.
LAB = ROOM._replace(name_fill="E8F8F5", name_font="066450")
INSTRUCTOR = TableLook("E8DAEF", "6C3483", "FFFFFF", "AEB6BF", OFF_INSTRUCTOR)

#: The second row of the Rooms and the Instructors sheets.
HOW_TO_READ = (
    "One column is one period of the day. A red time is the class's own time, where it is "
    "not the time of the column."
)


def _draw_tables(
    ws: Any,
    row: int,
    heading: str,
    weeks: Mapping[str, Week],
    periods: Periods,
    look: TableLook,
    fill_for: Callable[[str], Any],
) -> int:
    """A banner and, under it, the week of each of these rooms or instructors, with
    the columns its own classes need. The next row."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    def solid(color: str) -> PatternFill:
        return PatternFill(start_color=color, end_color=color, fill_type="solid")

    def across(row: int, last: int, text: str) -> Any:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last)
        return ws.cell(row=row, column=1, value=text)

    tables = {name: periods.table(week.days.values()) for name, week in weeks.items()}
    widest = 1 + max(
        (len(table.columns) for table in tables.values()), default=len(periods.columns)
    )
    side = Side(style="thin", color=look.border)
    border = Border(left=side, right=side, top=side, bottom=side)
    middle = Alignment(horizontal="center", vertical="center")

    banner = across(row, widest, heading)
    banner.font = Font(bold=True, size=14)
    banner.alignment = middle
    for column in range(1, widest + 1):
        ws.cell(row=row, column=column).fill = solid(look.banner)
    if row == 1:
        how = across(2, widest, HOW_TO_READ)
        how.font = Font(italic=True, size=9, color="666666")
        how.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[2].height = 13 * _line_count(HOW_TO_READ, 15 * widest)
    row += 2

    for name, week in weeks.items():
        table = tables[name]
        last = 1 + len(table.columns)
        title = across(row, last, name)
        title.font = Font(name="Calibri", bold=True, color=look.name_font, size=10)
        title.alignment = Alignment(horizontal="left", vertical="center")
        for column in range(1, last + 1):
            ws.cell(row=row, column=column).fill = solid(look.name_fill)
        row += 1

        ws.cell(row=row, column=1).border = border
        for index, period in enumerate(table.columns):
            head = ws.cell(row=row, column=2 + index, value=span_text(period))
            head.font = Font(name="Calibri", bold=True, color="FFFFFF", size=9)
            head.fill = solid("2E4053")
            head.alignment = Alignment(horizontal="center")
            head.border = border
        row += 1

        for day, classes in week.days.items():
            day_name = ws.cell(row=row, column=1, value=_DAY_NAMES[day])
            day_name.font = Font(bold=True, size=9)
            day_name.border = border
            for index, (start, _end) in enumerate(table.columns):
                cell = ws.cell(row=row, column=2 + index)
                cell.border = border
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                if MIDDAY[0] <= start < MIDDAY[1]:
                    cell.fill = solid("D5D8DC")
            draw_day(
                ws,
                row,
                table,
                classes,
                Font(name="Consolas", size=8.5, bold=True),
                fill_of=lambda one: fill_for(one.placement.term_section.course_code),
                clash_fill=solid("FADBD8"),
                listed=True,
            )
            row += 1
        if week.outside:
            row = write_off_grid_note(ws, row, last, look.note, week.outside)
        row += 1  # a gap between two tables

    for column in range(2, widest + 1):
        ws.column_dimensions[get_column_letter(column)].width = 15
    return row


def render_rooms_sheet(
    wb: Any,
    placements: Iterable[Any],
    periods: Periods,
    lab_slots: list[dict],
    fill_for: Callable[[str], Any],
) -> None:
    """Add a "Rooms" sheet: the week of every room these classes are in, the lecture
    rooms and then the labs. ``periods`` are the timetable's; the labs have their own,
    from the ``lab_slots`` and the classes held in a lab. No-op when no class has a
    room.
    """
    from core.models import Room

    held: dict[str, list[Any]] = defaultdict(list)
    for placement in placements:
        room = str(placement.room or "").strip()
        if room and room.upper() != "UNASSIGNED":
            held[room].append(placement)
    if not held:
        return
    known = {
        room.room_code.strip(): room
        for room in Room.objects.filter(room_code__in=held).order_by(
            "room_type", "room_code", "section"
        )
    }

    def weeks(rooms: list[str]) -> dict[str, Week]:
        """The weeks of these rooms, each under its name and capacity."""
        out: dict[str, Week] = {}
        for room in rooms:
            week = out[f"{room} ({known[room].capacity if room in known else '?'})"] = Week()
            for placement in held[room]:
                label = f"{placement.term_section.course_code} {placement.term_section.section}"
                week.add(placement, DrawnClass(placement, label), label)
        return out

    # A room the inventory does not know is drawn with the lecture rooms.
    labs = [
        room
        for room in sorted(held)
        if room in known and known[room].room_type.strip().lower() == "lab"
    ]
    lecture_rooms = [room for room in sorted(held) if room not in labs]

    ws = wb.create_sheet(title="Rooms")
    ws.sheet_properties.tabColor = "2E86C1"
    row = _draw_tables(ws, 1, "Lectures", weeks(lecture_rooms), periods, ROOM, fill_for)
    if labs:
        lab_periods = week_periods(lab_slots, (one for room in labs for one in held[room]))
        _draw_tables(ws, row + 1, "Labs", weeks(labs), lab_periods, LAB, fill_for)
    ws.column_dimensions["A"].width = 14


#: The tab of the teachers of a timetable who have no department.
NO_DEPARTMENT_SHEET = "No department"

#: What Excel refuses in the name of a tab.
_NOT_IN_A_TAB = str.maketrans(dict.fromkeys("\\/*?:[]", " "))


def _tab(name: str) -> str:
    """The name as Excel takes it for a tab: at most 31 letters."""
    return name.translate(_NOT_IN_A_TAB)[:31]


def _instructor_sheets(
    teachers: Iterable[str], only: str | None
) -> list[tuple[str, str, list[str]]]:
    """The sheets of a timetable's teachers: the tab, the heading and who is on it.

    "Instructors" holds everybody. After it comes a sheet for each department, with its name and its
    own teachers, and the last one holds whoever has no department, so that nobody is lost. A teacher belongs to the
    departments of the programmes written on them; somebody of two departments is on both sheets.
    ``only`` is the one department to add (a file of one plan), None is all of them. While no
    teacher here has a department there is nothing to divide, and "Instructors" stands alone.
    """
    from core.models import Department, Instructor
    from core.services.course_department import homes
    from core.services.people_names import programmes_in
    from core.services.timetable_pr4_instructor import normalise_instructor

    everybody = sorted(teachers)
    sheets = [("Instructors", "Instructor Timetables", everybody)]
    home = homes()
    written = dict(Instructor.objects.values_list("normalised_name", "department"))
    belongs = {
        name: {
            home[programme]
            for programme in programmes_in(written.get(normalise_instructor(name) or ""))
            if programme in home
        }
        for name in everybody
    }
    if not any(belongs.values()):
        return sheets
    for code, department in Department.objects.order_by("name").values_list("code", "name"):
        own = [name for name in everybody if code in belongs[name]]
        if own and only in (None, code):
            sheets.append((_tab(department), f"Instructor Timetables: {department}", own))
    without = [name for name in everybody if not belongs[name]]
    if without and only is None:
        sheets.append((NO_DEPARTMENT_SHEET, "Instructor Timetables: no department", without))
    return sheets


def _render_instructors_sheet(
    wb, scenario, fill_for, *, teachers=None, department: str | None = None
) -> None:
    """Add an "Instructors" sheet: one weekly grid (days × periods) per instructor,
    mirroring the Rooms sheet, showing the courses each instructor teaches.

    Only instructors actually assigned in the current timetable appear — the
    instructor name is read from ``TermSectionMeeting.instructor`` (the planner
    write-through fans the primary's name into every meeting of a section).
    With one teacher per section, ``teachers`` (``export_section_teachers``)
    overrides it: each section under its own teacher, a section to be decided
    left out, a no-links section kept under its meeting name.
    ``fill_for(course_code)`` supplies the per-course cell colour so the palette
    matches the Rooms/Courses sheets. No-op when nothing is assigned.

    After it come the same weeks once more, a sheet for each department
    (``_instructor_sheets``; ``department`` = that one alone).
    """
    from collections import defaultdict

    from core.models import SectionPlacement, TermSectionMeeting

    # Instructor name per section (first non-empty; same name across a section's
    # meetings after write-through).
    ts_instructor: dict[int, str] = {}
    for ts_id, instr in (
        TermSectionMeeting.objects.filter(term_section__scenario=scenario)
        .exclude(instructor="")
        .values_list("term_section_id", "instructor")
    ):
        name = (instr or "").strip()
        if name and ts_id not in ts_instructor:
            ts_instructor[ts_id] = name
    for ts_id, name in (teachers or {}).items():
        if name in _NO_TEACHER:
            ts_instructor.pop(ts_id, None)
        else:
            ts_instructor[ts_id] = name
    if not ts_instructor:
        return

    # instructor → their week. Room-unassigned classes still belong on the
    # instructor's timetable, so (unlike the Rooms sheet) we do not exclude on room.
    placements = list(
        SectionPlacement.objects.filter(board__scenario=scenario)
        .exclude(day="")
        .select_related("term_section", "board__scenario")
    )
    weeks: dict[str, Week] = defaultdict(Week)
    for p in placements:
        name = ts_instructor.get(p.term_section_id)
        if name:
            label, lecture = (
                f"{p.term_section.course_code} {p.term_section.section}",
                lecture_line(p),
            )
            weeks[name].add(p, DrawnClass(p, label + lecture, bool(lecture)), label)
    if not weeks:
        return

    periods = week_periods(scenario.slot_config or DEFAULT_SLOTS, placements)
    for title, heading, names in _instructor_sheets(weeks, department):
        ws = wb.create_sheet(title=title)
        ws.sheet_properties.tabColor = "8E44AD"
        own = {name: weeks[name] for name in names}
        _draw_tables(ws, 1, heading, own, periods, INSTRUCTOR, fill_for)
        ws.column_dimensions["A"].width = 24  # room for full instructor names (Arabic)


def _write_mini_conflict_matrix(
    ws,
    start_row,
    start_col,
    scenario,
    term_num,
    term_courses,
    hdr_fill,
    hdr_font,
    hdr_align,
    thin_border,
    normal_font,
    center_align,
):
    """Write a per-term conflict matrix on an existing worksheet.

    The matrix shows how many students need each pair of courses
    simultaneously.  It includes **all** courses that the board's students
    need -- not just courses from this term's curriculum -- because a
    Term 3 student repeating MATH105 (Term 1) must not have it overlap
    with their Term 3 courses.  Cross-term courses are prefixed with
    ``*`` in both row and column headers and given a distinct header colour.

    Parameters
    ----------
    ws : openpyxl.worksheet.Worksheet
        The worksheet to write into.
    start_row, start_col : int
        Top-left cell coordinates for the matrix block.
    scenario : TimetableScenario
        The parent scenario (used to look up student maps).
    term_num : int
        The nominal term level for this matrix.
    term_courses : set[str]
        Course codes that belong to this term's curriculum (used to
        distinguish native vs cross-term courses).
    hdr_fill, hdr_font, hdr_align, thin_border, normal_font, center_align
        Pre-built openpyxl style objects shared across the workbook.
    """
    from openpyxl.styles import Border, Font, PatternFill, Side

    # Get students relevant to this term (primary + visitors)
    from core.models import BoardStudentLink

    board_ids = list(
        DeliveryBoard.objects.filter(scenario=scenario, nominal_term=term_num).values_list(
            "id", flat=True
        )
    )
    student_ids = set(
        BoardStudentLink.objects.filter(board_id__in=board_ids).values_list("student_id", flat=True)
    )

    # Get all canonical course requests for these students (not filtered by term)
    demands = [
        row for row in load_scenario_course_demands(scenario.id) if row.student_id in student_ids
    ]
    course_students: dict[str, set[int]] = defaultdict(set)
    for demand in demands:
        if demand.course_key:
            course_students[demand.course_key].add(demand.student_id)

    courses = sorted(course_students.keys())
    n = len(courses)
    if n == 0:
        return

    # Identify which courses are cross-term (not in this term's curriculum)
    cross_term_courses = {c for c in courses if c not in term_courses}
    native_count = n - len(cross_term_courses)

    # Title
    r = start_row
    ws.cell(row=r, column=start_col, value=f"Conflict Matrix — Term {term_num}").font = Font(
        bold=True, size=10
    )
    subtitle = f"{len(student_ids)} students, {native_count} courses"
    if cross_term_courses:
        subtitle += f" + {len(cross_term_courses)} cross-term (*)"
    ws.cell(row=r + 1, column=start_col, value=subtitle).font = Font(size=8, color="666666")
    r += 3

    # Build matrix
    sets = [course_students[c] for c in courses]
    matrix = [[0] * n for _ in range(n)]
    max_val = 0
    for i in range(n):
        matrix[i][i] = len(sets[i])
        for j in range(i + 1, n):
            shared = len(sets[i] & sets[j])
            matrix[i][j] = shared
            matrix[j][i] = shared
            if shared > max_val:
                max_val = shared

    # Header row
    cross_hdr_fill = PatternFill(start_color="4056E3", end_color="4056E3", fill_type="solid")
    ws.cell(row=r, column=start_col).border = thin_border
    for j, code in enumerate(courses):
        cell = ws.cell(row=r, column=start_col + 1 + j)
        is_cross = code in cross_term_courses
        cell.value = f"*{code}" if is_cross else code
        cell.fill = cross_hdr_fill if is_cross else hdr_fill
        cell.font = Font(name="Consolas", size=8, bold=True, color="FFFFFF")
        cell.alignment = center_align
        cell.border = thin_border
    r += 1

    diag_fill = PatternFill(start_color="E8F5F0", end_color="E8F5F0", fill_type="solid")
    zero_font = Font(name="Consolas", size=8, color="CCCCCC")

    for i, code in enumerate(courses):
        is_cross = code in cross_term_courses
        cell = ws.cell(row=r, column=start_col)
        cell.value = f"*{code}" if is_cross else code
        cell.fill = cross_hdr_fill if is_cross else hdr_fill
        cell.font = Font(name="Consolas", size=8, bold=True, color="FFFFFF")
        cell.border = thin_border

        for j in range(n):
            cell = ws.cell(row=r, column=start_col + 1 + j)
            val = matrix[i][j]
            cell.value = val
            cell.border = thin_border
            cell.alignment = center_align

            if i == j:
                cell.fill = diag_fill
                cell.font = Font(name="Consolas", size=8, bold=True, color="0A8E6E")
            elif val == 0:
                cell.font = zero_font
            elif max_val > 0:
                t = min(val / max_val, 1.0)
                rc = int(200 - 150 * t)
                gc = int(230 - 140 * t)
                bc = int(220 - 10 * t)
                cell.fill = PatternFill(
                    start_color=f"{rc:02X}{gc:02X}{bc:02X}",
                    end_color=f"{rc:02X}{gc:02X}{bc:02X}",
                    fill_type="solid",
                )
                cell.font = Font(name="Consolas", size=8, bold=True)

        r += 1

    # Outer border for mini conflict matrix (header row to last data row)
    matrix_hdr_row = start_row + 3
    matrix_end_row = r - 1
    matrix_end_col = start_col + n
    if matrix_end_row >= matrix_hdr_row:
        thick = Side(style="medium", color="333333")
        for mr in range(matrix_hdr_row, matrix_end_row + 1):
            for mc in range(start_col, matrix_end_col + 1):
                cl = ws.cell(row=mr, column=mc)
                ex = cl.border
                cl.border = Border(
                    left=thick if mc == start_col else ex.left,
                    right=thick if mc == matrix_end_col else ex.right,
                    top=thick if mr == matrix_hdr_row else ex.top,
                    bottom=thick if mr == matrix_end_row else ex.bottom,
                )


def _build_conflict_matrix_sheet(
    wb, scenario, hdr_fill, hdr_font, hdr_align, thin_border, normal_font, bold_font, center_align
):
    """Build the global "Conflicts (All)" sheet -- an NxN student overlap heatmap.

    Unlike the per-term mini matrices, this sheet includes *every* course in
    the scenario regardless of term level.  The diagonal cells show total
    student count per course; off-diagonal cells show how many students need
    both courses.  Cells are colour-coded with a teal-to-royal gradient
    proportional to the overlap count.

    Parameters
    ----------
    wb : openpyxl.Workbook
        The workbook to add the sheet to.
    scenario : TimetableScenario
        The scenario whose canonical course requests provide the data.
    hdr_fill, hdr_font, hdr_align, thin_border, normal_font, bold_font, center_align
        Pre-built openpyxl style objects shared across the workbook.
    """
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    ws = wb.create_sheet(title="Conflicts (All)")

    # Load student-course data from canonical scenario requests.
    demands = load_scenario_course_demands(scenario.id)
    course_students: dict[str, set[int]] = defaultdict(set)
    for demand in demands:
        if demand.course_key:
            course_students[demand.course_key].add(demand.student_id)

    courses = sorted(course_students.keys())
    n = len(courses)

    if n == 0:
        ws.cell(row=1, column=1, value="No student data available")
        return

    # Build NxN matrix
    sets = [course_students[c] for c in courses]
    matrix = [[0] * n for _ in range(n)]
    max_val = 0
    for i in range(n):
        matrix[i][i] = len(sets[i])
        for j in range(i + 1, n):
            shared = len(sets[i] & sets[j])
            matrix[i][j] = shared
            matrix[j][i] = shared
            if shared > max_val:
                max_val = shared

    # Title
    ws.cell(row=1, column=1, value="Student Conflict Matrix").font = Font(bold=True, size=12)
    student_count = len({demand.student_id for demand in demands})
    ws.cell(row=2, column=1, value=f"{n} courses, {student_count} students").font = Font(
        size=9, color="666666"
    )

    start_row = 4

    # Header row (course codes rotated)
    ws.cell(row=start_row, column=1, value="").border = thin_border
    for j, code in enumerate(courses):
        cell = ws.cell(row=start_row, column=j + 2)
        cell.value = code
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", vertical="bottom", text_rotation=90)
        cell.border = thin_border

    # Data rows
    diag_fill = PatternFill(start_color="E8F5F0", end_color="E8F5F0", fill_type="solid")
    zero_font = Font(name="Consolas", size=9, color="CCCCCC")

    for i, code in enumerate(courses):
        r = start_row + 1 + i
        # Row header
        cell = ws.cell(row=r, column=1)
        cell.value = code
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.border = thin_border

        for j in range(n):
            cell = ws.cell(row=r, column=j + 2)
            val = matrix[i][j]
            cell.value = val
            cell.border = thin_border
            cell.alignment = center_align

            if i == j:
                # Diagonal: total students for this course
                cell.fill = diag_fill
                cell.font = Font(name="Consolas", size=9, bold=True, color="0A8E6E")
            elif val == 0:
                cell.font = zero_font
            else:
                # Heat-map: teal → royal gradient based on overlap count
                if max_val > 0:
                    t = min(val / max_val, 1.0)
                    r_c = int(200 - 150 * t)
                    g_c = int(230 - 140 * t)
                    b_c = int(220 - 10 * t)
                    hex_color = f"{r_c:02X}{g_c:02X}{b_c:02X}"
                    cell.fill = PatternFill(
                        start_color=hex_color, end_color=hex_color, fill_type="solid"
                    )
                    cell.font = Font(name="Consolas", size=9, bold=True)

    # Outer border for global conflict matrix
    if n > 0:
        thick = Side(style="medium", color="333333")
        end_row = start_row + n
        end_col = 1 + n
        for mr in range(start_row, end_row + 1):
            for mc in range(1, end_col + 1):
                cl = ws.cell(row=mr, column=mc)
                ex = cl.border
                cl.border = Border(
                    left=thick if mc == 1 else ex.left,
                    right=thick if mc == end_col else ex.right,
                    top=thick if mr == start_row else ex.top,
                    bottom=thick if mr == end_row else ex.bottom,
                )

    # Column widths
    ws.column_dimensions["A"].width = 12
    for j in range(n):
        col_letter = chr(ord("B") + j) if j < 25 else None
        if col_letter:
            ws.column_dimensions[col_letter].width = 7

    ws.freeze_panes = "B5"
