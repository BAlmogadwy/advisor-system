"""The export's "Instructors" sheet — one weekly grid per assigned instructor,
showing only instructors actually on the current timetable — and, after it, the
sheet of each department with its own teachers.
"""

from __future__ import annotations

import pytest
from openpyxl import Workbook
from openpyxl.styles import PatternFill

from core.models import (
    DeliveryBoard,
    Department,
    Instructor,
    Programme,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services.timetable_export import NO_DEPARTMENT_SHEET, _render_instructors_sheet
from core.services.timetable_pr4_instructor import normalise_instructor

_NOFILL = PatternFill()


def _section(scenario, board, code, day, start, end, instructor):
    ts = TermSection.objects.create(
        scenario=scenario,
        course_code=code,
        course_number=code,
        course_key=code,
        course_name=code,
        section="S1",
        source_tag="test",
    )
    TermSectionMeeting.objects.create(
        term_section=ts, day=day, start_time=start, end_time=end, instructor=instructor
    )
    SectionPlacement.objects.create(
        board=board, term_section=ts, day=day, start_time=start, end_time=end, room="R1"
    )
    return ts


def _cells(ws) -> list[str]:
    return [str(c.value) for r in ws.iter_rows() for c in r if c.value is not None]


@pytest.mark.django_db
def test_instructors_sheet_lists_only_assigned() -> None:
    sc = TimetableScenario.objects.create(academic_year="1448", term="1", name="x")
    board = DeliveryBoard.objects.create(scenario=sc, label="T1", nominal_term=1, program="AI")

    # Dr Alpha teaches two courses; one on SUN, one on SUN later (a gap in their day).
    _section(sc, board, "AI301", "SUN", "09:00", "10:15", "Dr Alpha")
    _section(sc, board, "AI302", "MON", "09:00", "10:15", "Dr Alpha")
    # AI303 has NO instructor → must not produce a header.
    _section(sc, board, "AI303", "TUE", "09:00", "10:15", "")

    wb = Workbook()
    _render_instructors_sheet(wb, sc, lambda cc: _NOFILL)

    assert "Instructors" in wb.sheetnames
    ws = wb["Instructors"]
    values = _cells(ws)

    assert "Dr Alpha" in values  # assigned instructor has a table
    assert any("AI301 S1" in v for v in values)  # their course shows in the grid
    assert any("AI302 S1" in v for v in values)
    # The unassigned course's section must not appear (no instructor to bucket it).
    assert not any("AI303" in v for v in values)


@pytest.mark.django_db
def test_no_sheet_when_no_instructors_assigned() -> None:
    sc = TimetableScenario.objects.create(academic_year="1448", term="1", name="x")
    board = DeliveryBoard.objects.create(scenario=sc, label="T1", nominal_term=1, program="AI")
    _section(sc, board, "AI301", "SUN", "09:00", "10:15", "")  # no instructor

    wb = Workbook()
    _render_instructors_sheet(wb, sc, lambda cc: _NOFILL)

    assert "Instructors" not in wb.sheetnames  # nothing assigned → no sheet


@pytest.mark.django_db
def test_same_slot_clash_is_flagged() -> None:
    sc = TimetableScenario.objects.create(academic_year="1448", term="1", name="x")
    board = DeliveryBoard.objects.create(scenario=sc, label="T1", nominal_term=1, program="AI")
    # Same instructor, two courses, same day+slot → both land in one cell.
    _section(sc, board, "AI301", "SUN", "09:00", "10:15", "Dr Beta")
    _section(sc, board, "AI302", "SUN", "09:00", "10:15", "Dr Beta")

    wb = Workbook()
    _render_instructors_sheet(wb, sc, lambda cc: _NOFILL)
    ws = wb["Instructors"]
    # The clashed cell holds both course texts joined by a newline.
    assert any(
        c.value and "AI301 S1" in str(c.value) and "AI302 S1" in str(c.value)
        for r in ws.iter_rows()
        for c in r
    )


#: What is written as the department of each teacher; Dr Echo is on no list of teachers.
WRITTEN = {"Dr Alpha": "CS,CS2", "Dr Beta": "IS, is2", "Dr Gamma": "", "Dr Delta": "CS2 / IS"}


@pytest.fixture
def scenario(db) -> TimetableScenario:
    """Five teachers with a class each, Dr Alpha with two; nobody has a department yet."""
    for code, name in (("CS", "Computer Science"), ("IS", "Information Systems")):
        home, _ = Department.objects.get_or_create(
            code=code, defaults={"name": name, "name_ar": name}
        )
        for programme in (code, f"{code}2"):
            Programme.objects.get_or_create(
                code=programme,
                defaults={"name": programme, "name_ar": programme, "department": home},
            )
    made = TimetableScenario.objects.create(academic_year="1448", term="1", name="x")
    board = DeliveryBoard.objects.create(scenario=made, label="T1", nominal_term=1, program="CS")
    for number, teacher in enumerate([*WRITTEN, "Dr Echo"]):
        _section(made, board, f"CS30{number}", "SUN", "09:00", "10:15", teacher)
    _section(made, board, "CS309", "MON", "11:00", "12:15", "Dr Alpha")
    return made


def _departments(**written: str) -> None:
    for name, department in (written or WRITTEN).items():
        Instructor.objects.create(
            full_name=name, normalised_name=normalise_instructor(name), department=department
        )


def _sheets(scenario: TimetableScenario, **only: str) -> Workbook:
    wb = Workbook()
    wb.remove(wb.active)
    _render_instructors_sheet(wb, scenario, lambda code: _NOFILL, **only)
    return wb


def _drawn(ws) -> dict:
    """All that is on a sheet: texts, colours, merged cells and widths."""
    return {
        "cells": {
            c.coordinate: (c.value, c.fill.start_color.rgb) for r in ws.iter_rows() for c in r
        },
        "merged": sorted(str(area) for area in ws.merged_cells.ranges),
        "widths": {letter: size.width for letter, size in ws.column_dimensions.items()},
    }


def _weeks(ws) -> dict[str, list[tuple]]:
    """Each teacher on a sheet, with the rows of their week."""
    weeks: dict[str, list[tuple]] = {}
    for row in ws.iter_rows(min_row=3, values_only=True):
        if str(row[0]).startswith("Dr "):
            week = weeks.setdefault(row[0], [])
        elif any(row):
            week.append(row)
    return weeks


def test_each_department_has_a_sheet_of_its_own_teachers(scenario) -> None:
    _departments()
    wb = _sheets(scenario)

    assert wb.sheetnames == [
        "Instructors",
        "Computer Science",
        "Information Systems",
        NO_DEPARTMENT_SHEET,
    ]
    everybody = _weeks(wb["Instructors"])
    assert list(everybody) == ["Dr Alpha", "Dr Beta", "Dr Delta", "Dr Echo", "Dr Gamma"]
    for sheet, teachers in {
        "Computer Science": ["Dr Alpha", "Dr Delta"],  # Dr Delta is of two departments
        "Information Systems": ["Dr Beta", "Dr Delta"],
        NO_DEPARTMENT_SHEET: ["Dr Echo", "Dr Gamma"],
    }.items():
        # The same whole week as on the sheet of everybody.
        assert _weeks(wb[sheet]) == {name: everybody[name] for name in teachers}, sheet
    assert wb["Computer Science"]["A1"].value == "Instructor Timetables: Computer Science"
    assert wb[NO_DEPARTMENT_SHEET]["A1"].value == "Instructor Timetables: no department"


def test_the_sheet_of_everybody_does_not_change(scenario) -> None:
    before = _sheets(scenario)
    assert before.sheetnames == ["Instructors"]  # nobody has a department: nothing to divide
    _departments()
    assert _drawn(_sheets(scenario)["Instructors"]) == _drawn(before["Instructors"])
    assert before["Instructors"]["A1"].value == "Instructor Timetables"


def test_everybody_with_a_department_needs_no_last_sheet(scenario) -> None:
    _departments(**dict.fromkeys([*WRITTEN, "Dr Echo"], "CS"))
    assert _sheets(scenario).sheetnames == ["Instructors", "Computer Science"]


def test_the_file_of_a_plan_adds_only_its_own_department(scenario) -> None:
    _departments()
    assert _sheets(scenario, department="IS").sheetnames == ["Instructors", "Information Systems"]
    # A plan of a department nobody here belongs to, and one of no known department.
    assert _sheets(scenario, department="COE").sheetnames == ["Instructors"]
    assert _sheets(scenario, department="").sheetnames == ["Instructors"]


def test_a_tab_has_a_name_that_excel_takes(scenario) -> None:
    """At most 31 letters and none that Excel refuses; the heading says the whole name."""
    name = "Computing: Software/Hardware and Networks"
    Department.objects.filter(code="CS").update(name=name)
    _departments()
    wb = _sheets(scenario)
    assert wb.sheetnames[1] == "Computing  Software Hardware an"
    assert wb[wb.sheetnames[1]]["A1"].value == f"Instructor Timetables: {name}"
