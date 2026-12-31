"""One plan-term sheet of the per-plan Excel, drawn as the level's student groups.

The layout is the department's own hand-made sheet (owner, 2026-12-22): one week
per group and, beside it, a box with the group's courses, the section it takes of
each and how many students. :mod:`timetable_student_groups` decides the groups;
this module only draws them.

How to read a week:

* A column is one period of the day (:mod:`timetable_export_periods`); every week
  of the sheet has the same ones. A class whose time is not its column's prints its
  own in red, and so does every class of a cell that covers several columns, as a
  three-hour English lecture's does.
* Classes that meet at the same time are pink wherever they are drawn, and named
  in red under the week.
* "(on T8)" says the section is on another term's board.
* A class on a day the week has no row for is listed in red under it.

Sections that seat some of the programme's students but are in none of its
groups follow, packed by time; each of their cells counts those students.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from core.models import SectionPlacement, TermSectionMeeting
from core.services.instructor_availability import to_hhmm
from core.services.natural_order import natural_key
from core.services.timetable_export import (
    LECTURE_HEIGHT,
    OFF_GRID,
    TEACHER_TBD,
    Week,
    _line_count,
    lecture_line,
    meeting_room,
    own_time,
    span_text,
)
from core.services.timetable_export_periods import Cell, Periods
from core.services.timetable_per_plan_export import (
    DAY_NAMES,
    _course_code_from_key,
    _matrix_course_label,
    _section_cell_label,
    _term_section_course_key,
    _time_fit_groups,
)
from core.services.timetable_programme_view import SectionSeat
from core.services.timetable_student_groups import (
    GroupCourse,
    GroupPlan,
    LevelGroups,
    StudentGroup,
)
from core.services.timetable_workspace import _time_mask

#: The box beside each week.
BOX_HEADERS = ("Course", "Section", "Students", "Shared with")
BOX_WIDTHS = (14, 11, 10, 28)
NOT_PLACED = "not placed"

DAY_WIDTH = 13
SLOT_WIDTH = 18
GAP_WIDTH = 3
LINE_HEIGHT = 12
MIN_DAY_HEIGHT = 30


@dataclass(frozen=True)
class _Class:
    """What the cell of one meeting says."""

    placement: SectionPlacement
    course_key: str
    text: str
    says_time: bool  # the text holds its time
    moved: bool  # on another term's board


def _day_code(row: SectionPlacement | TermSectionMeeting) -> str:
    """The day as SUN to SAT, also for the days a week has no row for."""
    return str(row.day).strip().upper()[:3]


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


@dataclass
class GroupSheet:
    """A term sheet's groups. ``placements`` are the rows to draw, each meeting
    once: those of the groups' sections the search shows (``shown``), then the
    programme's other ones. ``course_keys`` are the plan courses the search shows
    and ``seats`` who sits in each of the programme's sections on this sheet."""

    ws: Any
    program: str
    term_num: int
    periods: Periods
    plan: GroupPlan
    level: LevelGroups | None
    shown: frozenset[int]
    placements: list[SectionPlacement]
    course_keys: frozenset[str]
    seats: Mapping[int, SectionSeat]
    board_terms: Mapping[int, int]
    course_names: dict[str, str]
    duplicate_course_codes: set[str]
    teachers: Mapping[int, str] | None
    styles: Mapping[str, Any]
    course_fill: Callable[[str], Any]
    apply_outer_border: Callable[..., None]

    def __post_init__(self) -> None:
        self.by_section: dict[int, list[SectionPlacement]] = defaultdict(list)
        for placement in self.placements:
            self.by_section[placement.term_section_id].append(placement)
        # Each section's own meeting rows, for its teacher and rooms.
        self.meetings: dict[int, list[TermSectionMeeting]] = defaultdict(list)
        for meeting in TermSectionMeeting.objects.filter(
            term_section_id__in=list(self.by_section)
        ).order_by("id"):
            self.meetings[meeting.term_section_id].append(meeting)

        # The weeks to draw: the groups', then the other sections'.
        self.groups = [
            (group, self._week_of(c.section_id for c in group.courses if c.section_id is not None))
            for group in (self.level.groups if self.level else ())
            if any(map(self._shows, group.courses))
        ]
        self.others = [self._week_of(sections, counted=True) for sections in self._packed()]
        weeks = [week for _group, week in self.groups] + self.others
        # The boxes and the side list stand beside every week, after its last column.
        self.table = self.periods.table(day for week in weeks for day in week.days.values())
        self.last_col = 1 + len(self.table.columns)
        self.box_col = self.last_col + 2

    # ── the sheet ────────────────────────────────────────────────────────────

    def draw(self) -> int:
        """Draw the sheet; the column its sidebar starts at."""
        row = self._title(1)
        for index, (group, week) in enumerate(self.groups):
            if index:
                row += 1
            name = f"{self.program} Level {self.term_num}-{group.number}"
            row = self._heading(row, f"{name} — {_count(group.students, 'regular student')}")
            after_box = self._box(row, name, group)
            row = self._week(row, week)
            clashes = self._clash_note(group)
            if clashes:
                row = self._line(row, clashes, italic=True, color="C03030")
            row = max(row, after_box)
        self._others(row + 1 if self.groups else row)

        widths = {1: DAY_WIDTH, self.last_col + 1: GAP_WIDTH}
        widths |= dict.fromkeys(range(2, self.last_col + 1), SLOT_WIDTH)
        if self.groups:
            widths |= {self.box_col + index: width for index, width in enumerate(BOX_WIDTHS)}
        for column, width in widths.items():
            self.ws.column_dimensions[get_column_letter(column)].width = width
        return self.box_col + len(BOX_HEADERS) + 1 if self.groups else self.box_col

    def _title(self, row: int) -> int:
        level = self.level
        if level and level.groups:
            made = f"{_count(len(level.groups), 'group')} for " + _count(
                level.regular, "regular student"
            )
            note = "Counted on its electives together"
            if level.limit_course:
                note = (
                    f"Counted on {_course_code_from_key(level.limit_course)}, "
                    f"{level.limit} students a section"
                )
            if level.counted_with:
                note += ", together with " + ", ".join(
                    f"{program} Level {term}" for program, term in level.counted_with
                )
            note += (
                ". Each group is one full week. Its numbers are what the regular "
                "students need, not who is seated."
            )
        else:
            made = "no groups"
            note = "No regular students in this term, or no course that most of them take."
        row = self._bar(row, f"{self.program} — Term {self.term_num}: {made}")
        return self._line(row, note, italic=True, color="666666")

    def _packed(self) -> list[list[int]]:
        """The programme's sections none of its groups uses, each week as full
        as the times allow."""
        options: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for section_id, rows in sorted(
            self.by_section.items(),
            key=lambda item: (natural_key(item[1][0].term_section.section), item[0]),
        ):
            if section_id in self.shown:
                continue
            mask = 0
            for p in rows:
                mask |= _time_mask(p.day, p.start_time, p.end_time)
            options[_term_section_course_key(rows[0].term_section)].append((section_id, mask))
        return _time_fit_groups(options, repeat=False)

    def _others(self, row: int) -> None:
        if not self.others:
            return
        row = self._bar(row, f"Other sections for {self.program}")
        row = self._line(
            row,
            f"In no {self.program} group. Each cell counts the {self.program} students "
            "seated there, of all seated.",
            italic=True,
            color="666666",
        )
        for index, week in enumerate(self.others):
            if index:
                row += 1
            row = self._week(row, week, counted=True)

    # ── one group ────────────────────────────────────────────────────────────

    def _shows(self, course: GroupCourse) -> bool:
        """The search shows this course of a group."""
        if course.section_id is None:
            return course.course_key in self.course_keys
        return course.section_id in self.shown

    def _week_of(self, sections: Iterable[int], *, counted: bool = False) -> Week:
        """The classes of these sections."""
        week = Week()
        for section_id in sections:
            for placement in self.by_section.get(section_id, ()):
                label = _section_cell_label(placement.term_section, set())
                drawn = self._class(placement, counted=counted)
                week.add(placement, drawn, label, self._room(placement))
        return week

    def _week(self, row: int, week: Week, *, counted: bool = False) -> int:
        """One day×period week from ``row``; the row after it."""
        top = row
        for index, column in enumerate(self.table.columns):
            self._header(row, 2 + index, index + 1)
            self._header(row + 1, 2 + index, span_text(column))
        for corner in (row, row + 1):
            self.ws.cell(row=corner, column=1).border = self.styles["thin_border"]
        row += 2

        for classes, name in zip(week.days.values(), DAY_NAMES, strict=True):
            cell = self.ws.cell(row=row, column=1, value=name)
            cell.font = self.styles["bold_font"]
            cell.fill = self.styles["slot_fill"]
            cell.border = self.styles["thin_border"]
            cell.alignment = self.styles["center_align"]
            for column in range(2, self.last_col + 1):
                cell = self.ws.cell(row=row, column=column)
                cell.border = self.styles["thin_border"]
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.font = self.styles["normal_font"]
            filled = self.table.cells(classes)
            lines = max((self._cell(row, one, counted=counted) for one in filled), default=0)
            self._fit(row, max(MIN_DAY_HEIGHT, LINE_HEIGHT * lines + 6))
            if any(one.drawn.says_time for one in classes):
                self._fit(row, LECTURE_HEIGHT)
            row += 1
        self.apply_outer_border(self.ws, top, 1, row - 1, self.last_col)
        if week.outside:
            row = self._line(row, OFF_GRID + "; ".join(week.outside), italic=True, color="C03030")
        return row

    def _class(self, placement: SectionPlacement, *, counted: bool) -> _Class:
        """What the cell of a meeting says."""
        section = placement.term_section
        moved = self._moved(placement)
        label = _section_cell_label(section, self.duplicate_course_codes)
        meeting = self._meeting(placement)
        teacher = meeting.instructor if meeting else ""
        if self.teachers is not None and section.id in self.teachers:
            teacher = self.teachers[section.id] or TEACHER_TBD
        seat = self.seats.get(section.id) if counted else None
        lines = [
            f"{label} (on T{self.board_terms.get(placement.board_id) or 0})" if moved else label,
            teacher,
            self._room(placement),
            f"{self.program}: {seat.programme_count} of {seat.total}" if seat else "",
        ]
        lecture = lecture_line(placement)
        return _Class(
            placement=placement,
            course_key=_term_section_course_key(section),
            text="\n".join(line for line in lines if line) + lecture,
            says_time=bool(lecture),
            moved=moved,
        )

    def _meeting(self, placement: SectionPlacement) -> TermSectionMeeting | None:
        """The first meeting row its section has that day."""
        rows = self.meetings.get(placement.term_section_id, ())
        return next((row for row in rows if _day_code(row) == _day_code(placement)), None)

    def _room(self, placement: SectionPlacement) -> str:
        """Its own room, else the one its meeting row names."""
        if placement.room or not self._meeting(placement):
            return placement.room
        section = placement.term_section_id
        return meeting_room(self.meetings[section], placement, self.by_section[section])

    def _moved(self, placement: SectionPlacement) -> bool:
        """On another term's board: drawn amber, in the week and in the box."""
        return self.board_terms.get(placement.board_id) != self.term_num

    def _cell(self, row: int, filled: Cell, *, counted: bool) -> int:
        """Write the classes of one cell; how many lines they take."""
        cell = self.ws.cell(row=row, column=2 + filled.first)
        heading = self.table.columns[filled.first]
        if filled.first < filled.last:
            self.ws.merge_cells(
                start_row=row, start_column=cell.column, end_row=row, end_column=2 + filled.last
            )
            heading = None
        plain = InlineFont(sz=8.5, rFont="Consolas")
        red = InlineFont(sz=8, rFont="Consolas", b=True, color="C03030")
        classes = [one.drawn for one in filled.meetings]
        runs = []
        for index, drawn in enumerate(classes):
            runs.append(TextBlock(plain, ("\n---\n" if index else "") + drawn.text))
            time = "" if drawn.says_time else own_time(drawn.placement, heading)
            if time:
                runs.append(TextBlock(red, f"\n{time}"))
        cell.value = CellRichText(*runs)
        # The sections outside the groups are nobody's week: no clash to show.
        if filled.clash and not counted:
            cell.fill = self.styles["conflict_fill"]
        elif len(classes) == 1:
            [drawn] = classes
            cell.fill = (
                self.styles["misplaced_fill"] if drawn.moved else self.course_fill(drawn.course_key)
            )
        return _line_count(str(cell.value), SLOT_WIDTH * (1 + filled.last - filled.first))

    def _box(self, row: int, name: str, group: StudentGroup) -> int:
        """The group's courses beside its week, one row facing each day; the row
        after the last."""
        top, last = row, self.box_col + len(BOX_HEADERS) - 1
        self.ws.merge_cells(start_row=row, start_column=self.box_col, end_row=row, end_column=last)
        title = self.ws.cell(row=row, column=self.box_col, value=name)
        title.font = self.styles["board_hdr_font"]
        title.alignment = self.styles["center_align"]
        for column in range(self.box_col, last + 1):
            self.ws.cell(row=row, column=column).fill = self.styles["board_hdr_fill"]
        for index, text in enumerate(BOX_HEADERS):
            cell = self.ws.cell(row=row + 1, column=self.box_col + index, value=text)
            cell.fill = self.styles["info_hdr_fill"]
            cell.font = self.styles["info_hdr_font"]
            cell.alignment = self.styles["hdr_align"]
            cell.border = self.styles["thin_border"]
        row += 2

        own = (self.level.program, self.level.term, group.number) if self.level else None
        for course in filter(self._shows, group.courses):
            if course.section_id is None:
                label, sharing, fill = NOT_PLACED, [], self.styles["missing_fill"]
            else:
                rows = self.by_section[course.section_id]
                label = rows[0].term_section.section or "?"
                sharing = [
                    f"{program} {term}-{number}"
                    for program, term, number in self.plan.sharers(course.section_id)
                    if (program, term, number) != own
                ]
                fill = (
                    self.styles["misplaced_fill"]
                    if all(self._moved(placement) for placement in rows)
                    else self.course_fill(course.course_key)
                )
            self._box_row(row, course.course_key, label, course.students, ", ".join(sharing), fill)
            row += 1
        self.apply_outer_border(self.ws, top, self.box_col, row - 1, last)
        return row

    def _box_row(
        self,
        row: int,
        course_key: str,
        section: str,
        students: int,
        sharing: str,
        fill: Any,
    ) -> None:
        course = _matrix_course_label(course_key, self.course_names, self.duplicate_course_codes)
        for index, value in enumerate((course, section, students, sharing or None)):
            cell = self.ws.cell(row=row, column=self.box_col + index, value=value)
            if isinstance(cell.value, str):
                cell.data_type = "s"  # a section's label is data, never a formula
            cell.font = self.styles["normal_font" if index else "bold_font"]
            cell.border = self.styles["thin_border"]
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        self.ws.cell(row=row, column=self.box_col).fill = fill
        self._fit(row, LINE_HEIGHT * _line_count(sharing, BOX_WIDTHS[-1]) + 6)

    def _clash_note(self, group: StudentGroup) -> str:
        """The group's classes that meet at the same time, "" for none."""

        def label(section_id: int) -> str:
            return _section_cell_label(self.by_section[section_id][0].term_section, set())

        clashes = [
            f"{label(clash.first)} and {label(clash.second)}, {DAY_NAMES[clash.day]} "
            f"{to_hhmm(clash.start)}-{to_hhmm(clash.end)}"
            for clash in group.clashes
            if clash.first in self.shown and clash.second in self.shown
        ]
        return "Two classes at the same time: " + "; ".join(clashes) if clashes else ""

    # ── lines across the week ────────────────────────────────────────────────

    def _header(self, row: int, column: int, value: object) -> None:
        cell = self.ws.cell(row=row, column=column, value=value)
        cell.fill = self.styles["hdr_fill"]
        cell.font = Font(name="Consolas", size=8, bold=True, color="FFFFFF")
        cell.alignment = self.styles["hdr_align"]
        cell.border = self.styles["thin_border"]

    def _across(self, row: int, text: str) -> Any:
        self.ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=self.last_col)
        return self.ws.cell(row=row, column=1, value=text)

    def _bar(self, row: int, text: str) -> int:
        cell = self._across(row, text)
        cell.font = self.styles["board_hdr_font"]
        cell.alignment = self.styles["center_align"]
        for column in range(1, self.last_col + 1):
            self.ws.cell(row=row, column=column).fill = self.styles["board_hdr_fill"]
        return row + 1

    def _heading(self, row: int, text: str) -> int:
        cell = self._across(row, text)
        cell.font = Font(bold=True, size=10, color="4056E3")
        cell.alignment = self.styles["center_align"]
        return row + 1

    def _line(self, row: int, text: str, *, italic: bool, color: str) -> int:
        """A sentence across the week, its row as high as it needs (a merged
        cell does not grow by itself)."""
        cell = self._across(row, text)
        cell.font = Font(italic=italic, size=9, color=color)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        width = DAY_WIDTH + SLOT_WIDTH * len(self.table.columns)
        self._fit(row, 13 * _line_count(text, width))
        return row + 1

    def _fit(self, row: int, height: float) -> None:
        dimension = self.ws.row_dimensions[row]
        dimension.height = max(dimension.height or 0, height)
