"""A small timetable with its students' demand, for the student-group tests.

Not collected (no ``test_`` prefix). ``GroupScenario`` builds boards, sections,
plans and regular students; ``export`` and the readers below it open the
per-plan Excel the way a person reads it: week by week, box by box.
"""

from __future__ import annotations

import io
import re
import zipfile
from itertools import takewhile
from pathlib import Path
from typing import NamedTuple

from openpyxl import load_workbook

from core.models import (
    Course,
    DeliveryBoard,
    ElectiveCourse,
    ProgrammeRequirement,
    ScenarioSectionBudget,
    ScenarioStudentCourseRequest,
    SectionPlacement,
    Student,
    StudentCourse,
    TermSection,
    TimetableScenario,
)
from core.services.timetable_per_plan_export import export_scenario_per_plan
from tests.electives_support import map_elective

DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday")
_TIME = re.compile(r"\d\d:\d\d-\d\d:\d\d")


class GroupScenario:
    """One scenario with a board per plan term, each for every programme."""

    def __init__(self, *terms: int, programs: tuple[str, ...] = ("AI2",), **fields) -> None:
        self.scenario = TimetableScenario.objects.create(
            academic_year="1448", term="2", name="Student groups", gender="M", **fields
        )
        self.boards = {
            term: DeliveryBoard.objects.create(
                scenario=self.scenario,
                label=f"Term {term}",
                nominal_term=term,
                program=",".join(programs),
                display_order=term,
            )
            for term in terms
        }
        self._next_student = 900001

    def course(
        self,
        board_term: int,
        code: str,
        sections: dict[str, str],
        *,
        limit: int = 40,
        marks: dict[str, str] | None = None,
    ) -> dict[str, TermSection]:
        """A course with ``sections`` as ``{"S1": "SUN 09:00-10:15, TUE ..."}``;
        an empty time leaves the section unplaced."""
        ScenarioSectionBudget.objects.create(
            scenario=self.scenario,
            course_code=code,
            course_key=code,
            course_name=code,
            department=code[:2],
            programme_term=board_term,
            credit_hours=3,
            planned_sections=len(sections),
            max_per_section=limit,
        )
        made = {}
        for label, times in sections.items():
            made[label] = TermSection.objects.create(
                scenario=self.scenario,
                course_code=code,
                course_number=code,
                course_key=code,
                course_name=code,
                section=label,
                source_tag="tw_auto",
                preferred_programme=(marks or {}).get(label, ""),
            )
            self.place(board_term, made[label], times)
        return made

    def place(self, board_term: int, section: TermSection, times: str, *, room: str = "") -> None:
        for time in filter(None, (part.strip() for part in times.split(","))):
            day, hours = time.split()
            start, end = hours.split("-")
            SectionPlacement.objects.create(
                board=self.boards[board_term],
                term_section=section,
                day=day,
                start_time=start,
                end_time=end,
                room=room,
            )

    def plan(self, program: str, term: int, *codes: str, online: bool = False) -> None:
        for code in codes:
            ProgrammeRequirement.objects.create(
                program=program,
                course_code=code,
                course_name=code,
                programme_term=term,
                is_online=online,
            )

    def elective(self, program: str, slot: str, code: str) -> None:
        """This term's mapping of a plan's elective slot to a course."""
        elective = ElectiveCourse.objects.create(
            programme=program, course_code=code, course_name=code
        )
        map_elective(
            academic_year="1448",
            term=2,
            programme=program,
            placeholder_code=slot,
            elective=elective,
        )

    def students(self, program: str, term: int, count: int, *codes: str) -> list[int]:
        """``count`` students of one plan term who ask for ``codes``."""
        ids = list(range(self._next_student, self._next_student + count))
        self._next_student += count
        Student.objects.bulk_create(
            Student(
                student_id=sid,
                registration_no=str(sid),
                name=f"Student {sid}",
                program=program,
                section="M",
                status="active",
            )
            for sid in ids
        )
        ScenarioStudentCourseRequest.objects.bulk_create(
            ScenarioStudentCourseRequest(
                scenario=self.scenario,
                student_id=sid,
                course_key=code,
                course_code=code,
                primary_term=term,
                status=ScenarioStudentCourseRequest.STATUS_REQUESTED,
                priority=ScenarioStudentCourseRequest.PRIORITY_NORMAL,
                source="test",
            )
            for sid in ids
            for code in codes
        )
        return ids

    def ask(self, program: str, code: str) -> None:
        """Every student of ``program`` already here asks for ``code`` too."""
        asked = ScenarioStudentCourseRequest.objects.filter(scenario=self.scenario)
        terms = dict(
            asked.filter(
                student_id__in=Student.objects.filter(program=program).values("student_id")
            ).values_list("student_id", "primary_term")
        )
        ScenarioStudentCourseRequest.objects.bulk_create(
            ScenarioStudentCourseRequest(
                scenario=self.scenario,
                student_id=sid,
                course_key=code,
                course_code=code,
                primary_term=term,
                status=ScenarioStudentCourseRequest.STATUS_REQUESTED,
                priority=ScenarioStudentCourseRequest.PRIORITY_NORMAL,
                source="test",
            )
            for sid, term in terms.items()
        )

    def passed(self, student_id: int, code: str) -> None:
        """The student passed ``code`` before, so no longer asks for it."""
        ScenarioStudentCourseRequest.objects.filter(
            scenario=self.scenario, student_id=student_id, course_code=code
        ).delete()
        course, _ = Course.objects.get_or_create(course_code=code)
        StudentCourse.objects.create(
            student_id=student_id, course=course, status=StudentCourse.Status.PASSED
        )


# ── reading the Excel ────────────────────────────────────────────────────────


def export(scenario: TimetableScenario, search: str | None = None) -> dict:
    """The per-plan export as ``{programme: workbook}``."""
    path, name, is_zip = export_scenario_per_plan(scenario.id, search=search)
    try:
        if not is_zip:
            return {name.removesuffix(".xlsx"): load_workbook(path)}
        with zipfile.ZipFile(path) as bundle:
            return {
                member.removesuffix(".xlsx"): load_workbook(io.BytesIO(bundle.read(member)))
                for member in bundle.namelist()
            }
    finally:
        Path(path).unlink(missing_ok=True)


class Week(NamedTuple):
    """One drawn week: its heading (that of the block for the later weeks of the
    other sections), the times of its columns, and its filled cells by
    ``(day, column number)``."""

    heading: str
    columns: list[str]
    cells: dict[tuple[str, int], object]

    def text(self) -> dict[tuple[str, int], str]:
        # Without lxml a newline may be read back as CRLF.
        return {where: cell.value.replace("\r\n", "\n") for where, cell in self.cells.items()}

    def sections(self) -> set[str]:
        """The first line of every class: ``{"CS112 S1", ...}``."""
        return {
            part.split("\n")[0] for text in self.text().values() for part in text.split("\n---\n")
        }


def weeks(ws) -> list[Week]:
    """The sheet's weeks, top to bottom."""
    out: list[Week] = []
    heading = ""
    for row in ws.iter_rows():
        first = row[0].value
        if isinstance(first, str) and (" Level " in first or first.startswith("Other sections")):
            heading = first
        if first is None and _TIME.fullmatch(str(row[1].value)):
            times = takewhile(_TIME.fullmatch, (str(cell.value) for cell in row[1:]))
            out.append(Week(heading, list(times), {}))
        if first in DAY_NAMES:
            week = out[-1]
            for number, cell in enumerate(row[1 : 1 + len(week.columns)], start=1):
                if isinstance(cell.value, str) and cell.value:
                    week.cells[first, number] = cell
    return out


def box(ws, name: str) -> list[tuple]:
    """The rows of the box titled ``name``: course, section, students, shared with."""
    [title] = [cell for row in ws.iter_rows() for cell in row if cell.value == name]
    rows = []
    for values in ws.iter_rows(
        min_row=title.row + 2, min_col=title.column, max_col=title.column + 3, values_only=True
    ):
        if not values[0]:
            break
        rows.append(values)
    return rows


def lines(ws) -> list[str]:
    """Every sentence written across the sheet's first column."""
    return [
        row[0].value
        for row in ws.iter_rows(max_col=1)
        if isinstance(row[0].value, str) and row[0].value not in DAY_NAMES
    ]
