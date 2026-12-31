"""
core/services/timetable_export.py
XLSX export for the Timetable Workspace.

Exports all boards in a scenario to a styled, print-ready workbook using
openpyxl.  The workbook structure is:

Sheets
------
* **Term N** (one per term level) -- contains:
    - A day-vs-slot timetable grid for each delivery board, with pastel
      colour-coding per course and red highlighting for time conflicts.
      A class prints its own time wherever its column's heading does not
      say it; one no column or day can hold is listed under the grid.
    - A course info sidebar (right of the grid) showing course name,
      credits, planned sections, and student demand.
    - A per-term conflict matrix showing how many students need each pair
      of courses simultaneously.
* **Conflicts (All)** -- a global NxN student-overlap heatmap across every
  course in the scenario.
* **Summary** -- scenario metadata, per-board stats (primary / visitor
  counts, conflict tallies), and the full section budget table.

Styling
-------
* Teal header fills (``#0A8E6E``), navy board headers (``#111144``),
  royal-blue info headers (``#4056E3``).
* 20 distinct pastel fills for course cells, conflict cells highlighted
  in salmon (``#F4CCCC``).
* Thick outer borders around every table block.

Called from ``timetable_workspace_views.tw_scenario_export_view``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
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
from core.services.instructor_availability import to_minutes
from core.services.natural_order import natural_key
from core.services.temp_files import save_to_temp
from core.services.timetable_autoplace import DEFAULT_SLOTS, get_meeting_pattern
from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_demand import load_scenario_course_demands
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


class DrawnClass(NamedTuple):
    """One class of a week grid: the column it is drawn in and what it says."""

    placement: Any
    column: int  # from 0
    text: str  # its section, teacher and room


def own_time(placement, column: dict | None) -> str:
    """The time a class prints under its own text: "" when it runs exactly from its
    column's start to its column's end, as the heading says. ``None`` is a cell
    merged across columns: no heading speaks for the classes in it."""
    start, end = placement.start_time, placement.end_time
    if column and (to_minutes(start), to_minutes(end)) == (
        to_minutes(column["start"]),
        to_minutes(column["end"]),
    ):
        return ""
    return f"{start}-{end}"


def start_column(slots: list[dict], placement) -> int | None:
    """The column (from 0) a class starts with: the one that ends with it too, else
    the first. ``None`` when no column starts then. A class with its own time is in
    the column it belongs to (:func:`own_time` prints the time)."""
    start, end = map(to_minutes, grid_times(placement))
    columns = [i for i, slot in enumerate(slots) if to_minutes(slot["start"]) == start]
    exact = [i for i in columns if to_minutes(slots[i]["end"]) == end]
    return next(iter(exact or columns), None)


def english_columns(slots: list[dict], placement) -> tuple[int, int] | None:
    """The first and last column (from 0) a three-hour English lecture covers, and
    is drawn across; ``None`` for any other class, or when it covers none."""
    start, end = to_minutes(placement.start_time), to_minutes(placement.end_time)
    if start is None or end is None or end - start != 180 or not _english_lecture(placement):
        return None
    covered = [
        i
        for i, slot in enumerate(slots)
        if to_minutes(slot["start"]) < end and start < to_minutes(slot["end"])
    ]
    return (covered[0], covered[-1]) if covered else None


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


def _merge_english_spans(ws, row: int, slots: list[dict], drawn: Iterable[Any], font) -> None:
    """Show continuous three-hour lectures across normal slot/break columns.

    ``drawn`` are the day's classes (``DrawnClass``, or alike). A merged cell keeps
    every class of the columns it covers, conflicting courses included, and each
    of them prints its own time: the lecture on a line of its own, the others as
    :func:`write_classes` does.
    """
    classes = sorted(drawn, key=lambda one: one.column)
    merged: list[list[int]] = []  # the first and last column of each merged cell
    for first, last in sorted(filter(None, (english_columns(slots, c.placement) for c in classes))):
        if merged and first <= merged[-1][1]:  # two lectures share a column: one cell
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    for first, last in merged:
        inside = [one for one in classes if first <= one.column <= last]
        texts = []
        for one in inside:
            text, time = one.text, own_time(one.placement, None if first < last else slots[first])
            if english_columns(slots, one.placement):
                start, end = one.placement.start_time, one.placement.end_time
                text += f"\n{start}–{end} · continuous lecture · No room required"
                time = ""
            texts.append((text, time))
        cell = ws.cell(row, 2 + first)
        ws.merge_cells(start_row=row, start_column=2 + first, end_row=row, end_column=2 + last)
        write_classes(cell, texts, font)
        if len({one.column for one in inside}) > 1:
            from openpyxl.styles import PatternFill

            cell.fill = PatternFill(start_color="F4CCCC", end_color="F4CCCC", fill_type="solid")
        ws.row_dimensions[row].height = max(
            ws.row_dimensions[row].height or 0, 13 * (str(cell.value).count("\n") + 1), 58
        )
    if merged:
        # Once a row has a height it no longer grows by itself: fit its other cells.
        beside = (i for i in range(len(slots)) if not any(a <= i <= b for a, b in merged))
        lines = [_line_count(str(ws.cell(row, 2 + i).value or ""), LINE_WIDTH) for i in beside]
        ws.row_dimensions[row].height = max(
            ws.row_dimensions[row].height, 12 * max(lines, default=0)
        )


def fit_timed_row(ws, row: int, columns: int) -> None:
    """The height of a day row that prints a time: enough for three lines. A fuller
    row keeps none, and Excel makes it as high as its cells need; one with a
    merged cell has its height already."""
    from openpyxl.cell.rich_text import CellRichText

    values = [ws.cell(row, 2 + i).value for i in range(columns)]
    if (
        ws.row_dimensions[row].height is None
        and any(isinstance(value, CellRichText) for value in values)
        and max(_line_count(str(value or ""), LINE_WIDTH) for value in values) <= 3
    ):
        ws.row_dimensions[row].height = 42


#: What opens the note under a week, a room's table and an instructor's.
OFF_GRID = "Outside this timetable's time slots: "
OFF_ROOM = "Also in this room, outside these time slots: "
OFF_INSTRUCTOR = "Also teaches, outside these time slots: "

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
    """A class no column or day row of its grid can hold, as the note under the
    grid lists it: section, day, time and, where the grid's cells say it, room."""
    day = str(placement.day).strip().upper()[:3]
    text = f"{label} {_DAY_NAMES.get(day, day)} {placement.start_time}-{placement.end_time}"
    return f"{text}, {room}" if room else text


def week_by_start(
    slots: list[dict], placements: Iterable[Any]
) -> tuple[dict[str, list[DrawnClass]], list[str]]:
    """The week of one room or instructor: each day's classes, in the column they
    start with, and the classes for the note under the table: those no column
    starts with (without it the room would read as free then), and those on a day
    the table has no row for."""
    order = list(_DAY_NAMES)
    week: dict[str, list[DrawnClass]] = {day: [] for day in order[:5]}
    outside = []
    for p in placements:
        day, column = str(p.day).strip().upper()[:3], start_column(slots, p)
        label = f"{p.term_section.course_code} {p.term_section.section}"
        if column is None and (span := english_columns(slots, p)):
            column = span[0]
        if day in week and column is not None:
            week[day].append(DrawnClass(p, column, label))
        else:
            place = order.index(day) if day in order else len(order)
            key = (place, str(p.start_time), natural_key(label))
            outside.append((key, off_grid_text(label, p)))
    return week, list(dict.fromkeys(text for _key, text in sorted(outside)))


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

    DAY_LABELS = ["SUN", "MON", "TUE", "WED", "THU"]
    # Course info sidebar: after the timetable's own slots (col B+) + 1 gap column
    # With 5 slots: B-F = slots, G = gap, H = info start (col 8)
    INFO_START_COL = 2 + len(scenario.slot_config or DEFAULT_SLOTS) + 1

    # ── Distinct pastel colors for courses ───────────────────────
    # 20 visually distinct pastels with good contrast for dark text
    COURSE_COLORS = [
        "D4E6F1",  # light blue
        "D5F5E3",  # light green
        "FADBD8",  # light pink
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
        "F5B7B1",  # salmon
        "D6DBDF",  # light gray
        "ABEBC6",  # pale green
        "FAD7A0",  # light orange
        "D2B4DE",  # orchid
        "AEB6BF",  # cool gray
    ]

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

    # ── One sheet per term level ─────────────────────────────────
    for term_num in sorted(boards_by_term.keys()):
        term_boards = boards_by_term[term_num]
        ws = wb.create_sheet(title=f"Term {term_num}")

        row = 1

        # The board-header banner must span the day column + every lecture-slot
        # column so the navy bar covers the full grid width for any slot count.
        # (Was hardcoded to 6 = the original 5-slot-era width, so it fell short
        # once the 10:50 and 14:45 slots were added.)
        banner_end_col = 1 + len(scenario.slot_config or DEFAULT_SLOTS)

        for board_idx, board in enumerate(term_boards):
            if board_idx > 0:
                row += 2

            # Board header
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=banner_end_col)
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
            for c in range(1, banner_end_col + 1):
                ws.cell(row=row, column=c).fill = board_hdr_fill
            row += 1

            # Slot config
            slot_config = scenario.slot_config or []
            if not slot_config:
                slot_config = DEFAULT_SLOTS
            from core.services.timetable_autoplace import DEFAULT_LAB_SLOTS

            lab_slot_config = scenario.lab_slot_config or DEFAULT_LAB_SLOTS  # noqa: F841

            DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"]

            # Load placements
            placements = list(
                SectionPlacement.objects.filter(board=board)
                .select_related("term_section", "board__scenario")
                .order_by("day", "start_time")
            )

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

            # Assign distinct pastel color per course (shared across all groups)
            course_color_map: dict[str, str] = {}

            num_slots = len(slot_config)

            for group_idx, group_placements in enumerate(group_assignments):
                if not group_placements:
                    continue
                if group_idx > 0:
                    row += 1

                # Group header
                if max_groups > 1:
                    ws.merge_cells(
                        start_row=row, start_column=1, end_row=row, end_column=1 + num_slots
                    )
                    gcell = ws.cell(row=row, column=1)
                    gcell.value = f"Group {group_idx + 1} — {len(group_placements)} courses"
                    gcell.font = Font(bold=True, size=9, color="4056E3")
                    gcell.alignment = center_align
                    row += 1

                # ── Transposed layout: columns=slots, rows=days ──
                grid_start_row = row
                ws.cell(row=row, column=1).border = thin_border
                for s_idx, _slot in enumerate(slot_config):
                    cell = ws.cell(row=row, column=2 + s_idx)
                    cell.value = s_idx + 1
                    cell.fill = hdr_fill
                    cell.font = hdr_font
                    cell.alignment = hdr_align
                    cell.border = thin_border
                row += 1

                ws.cell(row=row, column=1).border = thin_border
                for s_idx, slot in enumerate(slot_config):
                    cell = ws.cell(row=row, column=2 + s_idx)
                    cell.value = f"{slot['start']}-{slot['end']}"
                    cell.fill = hdr_fill
                    cell.font = Font(name="Consolas", size=8, bold=True, color="FFFFFF")
                    cell.alignment = hdr_align
                    cell.border = thin_border
                row += 1

                # Helper: convert "HH:MM" to minutes
                def _tm(t):
                    return int(t.split(":")[0]) * 60 + int(t.split(":")[1])

                # Helper: classify placement as lab (>80 min duration)
                def _is_lab_p(pp):
                    if _english_lecture(pp):
                        return False
                    return (_tm(pp.end_time) - _tm(pp.start_time)) > 80

                # Helper: find the best-overlapping lecture slot for a lab placement
                def _best_lecture_slot(pp):
                    """Return the slot_config index whose time range overlaps
                    most with the lab placement, or the closest by start time."""
                    lab_s, lab_e = map(_tm, grid_times(pp))
                    best_idx, best_overlap = 0, -1
                    for i, slot in enumerate(slot_config):  # noqa: B023
                        s_s, s_e = _tm(slot["start"]), _tm(slot["end"])
                        overlap = max(0, min(lab_e, s_e) - max(lab_s, s_s))
                        if overlap > best_overlap:
                            best_overlap = overlap
                            best_idx = i
                    return best_idx

                # Build unified grid: day → its classes, each in one column
                # Labs go into the same grid as lectures, matched to best-overlapping slot
                grid: dict[str, list[DrawnClass]] = {day: [] for day in DAY_LABELS}
                # Classes no column or day row can hold (the columns were edited after
                # they were placed): listed under the grid, never dropped.
                off_grid: dict[str, None] = {}

                for p in group_placements:
                    ts_placements = section_all_placements.get(p.term_section_id, [])
                    for pp in ts_placements:
                        day = pp.day.upper()[:3]
                        english_span = english_columns(slot_config, pp)
                        if english_span:
                            s_idx = english_span[0]
                        elif _is_lab_p(pp):
                            # Find best-overlapping lecture slot column
                            s_idx = _best_lecture_slot(pp)
                        else:
                            s_idx = start_column(slot_config, pp)

                        ts = pp.term_section
                        ts_meetings = list(
                            TermSectionMeeting.objects.filter(term_section=ts).order_by("id")
                        )
                        meeting = next((one for one in ts_meetings if one.day == day), None)
                        instructor = meeting.instructor if meeting else ""
                        if teachers is not None and ts.id in teachers:
                            instructor = teachers[ts.id] or TEACHER_TBD
                        room = (
                            "No room required"
                            if _english_lecture(pp)
                            else pp.room or meeting_room(ts_meetings, pp, ts_placements)
                        )
                        text = f"{ts.course_code} {ts.section}"
                        if day not in grid or s_idx is None:
                            off_grid[off_grid_text(text, pp, room)] = None
                            continue
                        if _english_lecture(pp):
                            text += f"\n{pp.start_time}–{pp.end_time} · lecture"
                        if instructor:
                            text += f"\n{instructor}"
                        if room:
                            text += f"\n{room}"
                        grid[day].append(DrawnClass(pp, s_idx, text))

                # ── Write day rows (unified: lectures + labs in same grid) ──
                for _day_idx, (day_code, day_name) in enumerate(
                    zip(DAY_LABELS, DAY_NAMES, strict=False)
                ):
                    cell = ws.cell(row=row, column=1)
                    cell.value = day_name
                    cell.font = bold_font
                    cell.fill = slot_fill
                    cell.border = thin_border
                    cell.alignment = Alignment(horizontal="center", vertical="center")

                    for s_idx, slot in enumerate(slot_config):
                        cell = ws.cell(row=row, column=2 + s_idx)
                        here = [one for one in grid[day_code] if one.column == s_idx]
                        write_classes(
                            cell,
                            [
                                # An English lecture's text says its own time already.
                                (text, "" if _english_lecture(pp) else own_time(pp, slot))
                                for pp, _column, text in here
                            ],
                            normal_font,
                        )
                        cell.border = thin_border
                        cell.alignment = Alignment(
                            horizontal="center", vertical="center", wrap_text=True
                        )

                        if len(here) > 1:
                            cell.fill = conflict_fill
                        elif here:
                            cell.fill = _course_fill(
                                here[0].placement.term_section.course_code, course_color_map
                            )

                    _merge_english_spans(ws, row, slot_config, grid[day_code], normal_font)
                    fit_timed_row(ws, row, num_slots)
                    row += 1

                # Outer border for this group's grid
                _apply_outer_border(ws, grid_start_row, 1, row - 1, 1 + num_slots)
                if off_grid:
                    row = write_off_grid_note(ws, row, 1 + num_slots, OFF_GRID, off_grid)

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
            # Course info ends at column L (INFO_START_COL + 4 = col 12)
            # Gap column M (13), matrix starts at column N (14)
            MATRIX_START_COL = INFO_START_COL + 6  # col 14 = N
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

        # Column widths: A = day name, B..F+ = time slots
        ws.column_dimensions["A"].width = 13
        for s_idx in range(num_slots):
            cl = chr(ord("B") + s_idx) if s_idx < 25 else None
            if cl:
                ws.column_dimensions[cl].width = 18
        # Gap + course info sidebar columns
        gap_col_idx = 1 + num_slots + 1  # after slots + 1 gap
        for ci, w in enumerate([3, 12, 30, 6, 6, 10]):  # gap, Course, Name, Cr, Sec, Students
            cl = chr(ord("A") + gap_col_idx - 1 + ci) if (gap_col_idx + ci - 1) < 26 else None
            if cl:
                ws.column_dimensions[cl].width = w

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

    # ── Room Schedule Sheets ───────────────────────────────────────
    from core.models import Room

    # Get all rooms actually used in this scenario's placements
    physical_room_placements = [
        placement
        for placement in SectionPlacement.objects.filter(board__scenario=scenario)
        .exclude(room="")
        .exclude(room="UNASSIGNED")
        .select_related("term_section", "board__scenario")
        if not _english_lecture(placement)
    ]
    used_room_codes = {placement.room for placement in physical_room_placements}
    all_rooms = list(
        Room.objects.filter(room_code__in=used_room_codes).order_by("room_type", "room_code")
    )

    if physical_room_placements:
        lecture_slots = scenario.slot_config or DEFAULT_SLOTS
        lab_slots = effective_lab_slots(scenario)

        room_hdr_fill = PatternFill(start_color="2E4053", end_color="2E4053", fill_type="solid")
        room_hdr_font = Font(name="Calibri", bold=True, color="FFFFFF", size=9)
        room_cell_font = Font(name="Consolas", size=8.5, bold=True)
        room_border = Border(
            top=Side(style="thin", color="D5D8DC"),
            bottom=Side(style="thin", color="D5D8DC"),
            left=Side(style="thin", color="D5D8DC"),
            right=Side(style="thin", color="D5D8DC"),
        )

        # Collect all placements across all boards for the room view
        all_board_placements = physical_room_placements

        if all_board_placements:
            room_info = {r.room_code: r for r in all_rooms}
            used_rooms = sorted({p.room for p in all_board_placements})

            room_placements: dict[str, list] = defaultdict(list)
            for p in all_board_placements:
                room_placements[p.room].append(p)

            # Build separate slot lists for lecture and lab rooms
            lecture_slots = scenario.slot_config or DEFAULT_SLOTS
            lab_slots = effective_lab_slots(scenario)
            lec_slot_list = [{"start": s["start"], "end": s["end"]} for s in lecture_slots]
            lab_slot_list = [{"start": s["start"], "end": s["end"]} for s in lab_slots]

            # Combined for column count calculation
            all_slot_list: list[dict] = []
            for s in lecture_slots:
                all_slot_list.append({"start": s["start"], "end": s["end"], "type": "L"})
            for s in lab_slots:
                all_slot_list.append({"start": s["start"], "end": s["end"], "type": "Lab"})
            seen_starts: set[str] = set()
            unique_slots: list[dict] = []
            for s in sorted(all_slot_list, key=lambda x: x["start"]):
                if s["start"] not in seen_starts:
                    seen_starts.add(s["start"])
                    unique_slots.append(s)

            num_slot_cols = len(unique_slots)

            # Separate lecture rooms and lab rooms (a room the inventory does
            # not know is drawn with the lecture rooms)
            lab_room_codes = [
                rc for rc in used_rooms if room_info.get(rc) and room_info[rc].room_type == "lab"
            ]
            lecture_rooms = [rc for rc in used_rooms if rc not in lab_room_codes]

            # Create ONE room sheet with one table per room
            ws_room = wb.create_sheet(title="Rooms")
            ws_room.sheet_properties.tabColor = "2E86C1"

            midday_fill = PatternFill(start_color="D5D8DC", end_color="D5D8DC", fill_type="solid")
            lab_room_fill = PatternFill(start_color="E8F8F5", end_color="E8F8F5", fill_type="solid")
            room_name_fill = PatternFill(
                start_color="0A8E6E", end_color="0A8E6E", fill_type="solid"
            )
            room_name_font = Font(name="Calibri", bold=True, color="FFFFFF", size=10)
            # A lab's light fill needs a dark name: white cannot be read on it.
            lab_name_font = Font(name="Calibri", bold=True, color="066450", size=10)

            current_row = 1

            # Title
            ws_room.merge_cells(
                start_row=1, start_column=1, end_row=1, end_column=1 + num_slot_cols
            )
            tc = ws_room.cell(row=1, column=1, value="Lectures")
            tc.font = Font(bold=True, size=14)
            tc.fill = PatternFill(start_color="D5F5E3", end_color="D5F5E3", fill_type="solid")
            tc.alignment = Alignment(horizontal="center", vertical="center")
            for c in range(2, 2 + num_slot_cols):
                ws_room.cell(row=1, column=c).fill = PatternFill(
                    start_color="D5F5E3", end_color="D5F5E3", fill_type="solid"
                )
            current_row = 3

            def _write_room_table(ws, row_start, room_code, placements, slots, info):
                """Write one room table block. Returns next row after the block."""
                r_obj = info.get(room_code)
                cap = r_obj.capacity if r_obj else "?"
                rtype = r_obj.room_type if r_obj else "lecture"
                is_lab = rtype == "lab"

                row = row_start
                # Room header row
                ws.merge_cells(
                    start_row=row, start_column=1, end_row=row, end_column=1 + len(slots)
                )
                rc = ws.cell(row=row, column=1, value=f"{room_code} ({cap})")
                rc.font = lab_name_font if is_lab else room_name_font
                rc.fill = lab_room_fill if is_lab else room_name_fill
                rc.alignment = Alignment(horizontal="left", vertical="center")
                for c in range(2, 2 + len(slots)):
                    ws.cell(row=row, column=c).fill = lab_room_fill if is_lab else room_name_fill
                row += 1

                # Slot header row
                ws.cell(row=row, column=1).border = room_border
                for si, slot in enumerate(slots):
                    c = ws.cell(row=row, column=2 + si, value=f"{slot['start']}-{slot['end']}")
                    c.font = room_hdr_font
                    c.fill = room_hdr_fill
                    c.alignment = Alignment(horizontal="center")
                    c.border = room_border
                row += 1

                # Day rows
                week, off_columns = week_by_start(slots, placements)
                _days = ["SUN", "MON", "TUE", "WED", "THU"]
                _day_names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"]
                for day_code, day_name in zip(_days, _day_names, strict=False):
                    dc = ws.cell(row=row, column=1, value=day_name)
                    dc.font = Font(bold=True, size=9)
                    dc.border = room_border

                    for si, slot in enumerate(slots):
                        cell = ws.cell(row=row, column=2 + si)
                        cell.border = room_border
                        cell.alignment = Alignment(
                            horizontal="center", vertical="center", wrap_text=True
                        )

                        # Midday break column (12:00-13:00 area)
                        if slot["start"] >= "11:35" and slot["start"] <= "12:59":
                            cell.fill = midday_fill

                        here = [one for one in week[day_code] if one.column == si]
                        if here:
                            write_classes(
                                cell,
                                [(text, own_time(p, slot)) for p, _column, text in here],
                                room_cell_font,
                                listed=True,
                            )
                            cell.fill = _course_fill(here[0].text.split()[0], course_color_map)
                            if len(here) > 1:
                                # Multiple courses = conflict, red tint
                                cell.fill = PatternFill(
                                    start_color="FADBD8", end_color="FADBD8", fill_type="solid"
                                )
                    row += 1

                if off_columns:
                    row = write_off_grid_note(ws, row, 1 + len(slots), OFF_ROOM, off_columns)
                return row + 1  # gap between room tables

            # Write lecture room tables (using lecture slots only)
            for room_code in lecture_rooms:
                current_row = _write_room_table(
                    ws_room,
                    current_row,
                    room_code,
                    room_placements[room_code],
                    lec_slot_list,
                    room_info,
                )

            # Lab rooms section
            if lab_room_codes:
                current_row += 1
                lab_cols = len(lab_slot_list)
                ws_room.merge_cells(
                    start_row=current_row,
                    start_column=1,
                    end_row=current_row,
                    end_column=1 + lab_cols,
                )
                tc = ws_room.cell(row=current_row, column=1, value="Labs")
                tc.font = Font(bold=True, size=14)
                tc.fill = PatternFill(start_color="D5F5E3", end_color="D5F5E3", fill_type="solid")
                tc.alignment = Alignment(horizontal="center")
                for c in range(2, 2 + lab_cols):
                    ws_room.cell(row=current_row, column=c).fill = PatternFill(
                        start_color="D5F5E3", end_color="D5F5E3", fill_type="solid"
                    )
                current_row += 2

                for room_code in lab_room_codes:
                    current_row = _write_room_table(
                        ws_room,
                        current_row,
                        room_code,
                        room_placements[room_code],
                        lab_slot_list,
                        room_info,
                    )

            # Column widths
            ws_room.column_dimensions["A"].width = 14
            from openpyxl.utils import get_column_letter as _gcl

            for si in range(num_slot_cols):
                ws_room.column_dimensions[_gcl(2 + si)].width = 15

    # ── Instructors sheet (one weekly grid per assigned instructor) ──
    _render_instructors_sheet(
        wb, scenario, lambda cc: _course_fill(cc, course_color_map), teachers=teachers
    )
    write_teacher_notice(wb, unknown_teachers)

    # ── Save ─────────────────────────────────────────────────────
    return save_to_temp(wb.save)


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
    """Add an "Instructors" sheet: one weekly grid (days × slots) per instructor,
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

    # instructor → their classes. Room-unassigned classes still belong on the
    # instructor's timetable, so (unlike the Rooms sheet) we do not exclude on room.
    grid: dict[str, list] = defaultdict(list)
    for p in (
        SectionPlacement.objects.filter(board__scenario=scenario)
        .exclude(day="")
        .select_related("term_section", "board__scenario")
    ):
        name = ts_instructor.get(p.term_section_id)
        if not name:
            continue
        grid[name].append(p)
    if not grid:
        return

    # Combined unique slot starts (lecture + lab) — an instructor may teach both.
    combined: list[dict] = [
        {"start": s["start"], "end": s["end"]} for s in (scenario.slot_config or DEFAULT_SLOTS)
    ]
    combined += [{"start": s["start"], "end": s["end"]} for s in effective_lab_slots(scenario)]
    seen: set[str] = set()
    slots: list[dict] = []
    for s in sorted(combined, key=lambda x: x["start"]):
        if s["start"] not in seen:
            seen.add(s["start"])
            slots.append(s)

    for title, heading, names in _instructor_sheets(grid, department):
        _draw_instructors(wb.create_sheet(title=title), heading, names, grid, slots, fill_for)


def _draw_instructors(
    ws: Any,
    heading: str,
    names: list[str],
    grid: Mapping[str, list[Any]],
    slots: list[dict],
    fill_for: Any,
) -> None:
    """Fill a sheet with the weekly table of each of these teachers."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    n = len(slots)
    ws.sheet_properties.tabColor = "8E44AD"

    hdr_fill = PatternFill(start_color="2E4053", end_color="2E4053", fill_type="solid")
    hdr_font = Font(name="Calibri", bold=True, color="FFFFFF", size=9)
    cell_font = Font(name="Consolas", size=8.5, bold=True)
    name_fill = PatternFill(start_color="6C3483", end_color="6C3483", fill_type="solid")
    name_font = Font(name="Calibri", bold=True, color="FFFFFF", size=10)
    midday_fill = PatternFill(start_color="D5D8DC", end_color="D5D8DC", fill_type="solid")
    conflict_fill = PatternFill(start_color="FADBD8", end_color="FADBD8", fill_type="solid")
    title_fill = PatternFill(start_color="E8DAEF", end_color="E8DAEF", fill_type="solid")
    _side = Side(style="thin", color="AEB6BF")
    border = Border(left=_side, right=_side, top=_side, bottom=_side)

    # Title banner
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=1 + n)
    tc = ws.cell(row=1, column=1, value=heading)
    tc.font = Font(bold=True, size=14)
    tc.fill = title_fill
    tc.alignment = Alignment(horizontal="center", vertical="center")
    for c in range(2, 2 + n):
        ws.cell(row=1, column=c).fill = title_fill

    days = ["SUN", "MON", "TUE", "WED", "THU"]
    day_names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"]

    row = 3
    for name in names:
        week, off_columns = week_by_start(slots, grid[name])
        # Instructor header
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=1 + n)
        hc = ws.cell(row=row, column=1, value=name)
        hc.font = name_font
        hc.fill = name_fill
        hc.alignment = Alignment(horizontal="left", vertical="center")
        for c in range(2, 2 + n):
            ws.cell(row=row, column=c).fill = name_fill
        row += 1

        # Slot header
        ws.cell(row=row, column=1).border = border
        for si, slot in enumerate(slots):
            c = ws.cell(row=row, column=2 + si, value=f"{slot['start']}-{slot['end']}")
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center")
            c.border = border
        row += 1

        # Day rows
        for day_code, day_name in zip(days, day_names, strict=False):
            dc = ws.cell(row=row, column=1, value=day_name)
            dc.font = Font(bold=True, size=9)
            dc.border = border
            for si, slot in enumerate(slots):
                cell = ws.cell(row=row, column=2 + si)
                cell.border = border
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                if "11:35" <= slot["start"] <= "12:59":
                    cell.fill = midday_fill
                here = [one for one in week[day_code] if one.column == si]
                if here:
                    write_classes(
                        cell,
                        [(text, own_time(p, slot)) for p, _column, text in here],
                        cell_font,
                        listed=True,
                    )
                    # >1 course in the same slot = a clash for this instructor.
                    cell.fill = (
                        conflict_fill if len(here) > 1 else fill_for(here[0].text.split()[0])
                    )
            _merge_english_spans(ws, row, slots, week[day_code], cell_font)
            row += 1
        if off_columns:
            row = write_off_grid_note(ws, row, 1 + n, OFF_INSTRUCTOR, off_columns)
        row += 1  # gap between instructor tables

    ws.column_dimensions["A"].width = 24  # room for full instructor names (Arabic)
    for si in range(n):
        ws.column_dimensions[get_column_letter(2 + si)].width = 15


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
