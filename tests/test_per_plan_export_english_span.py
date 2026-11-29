"""The per-plan export draws a continuous English lecture across its columns.

Scenario 63's AI2 file drew ENG102 S2 (SUN/MON/WED/THU 13:00-16:00) in the
13:00-14:15 column alone, as if it were a lab, so STAT103 S2 at MON/WED
14:45-16:00 sat in its own column and the clash between them never showed
(owner, 2026-11-29). The board export already spans the lecture
(``_merge_english_spans``); the per-plan export now draws it the same way: one
merged cell over every column the three hours cover, red when anything else
meets inside it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import load_workbook

from core.models import (
    DeliveryBoard,
    ProgrammeRequirement,
    ScenarioSectionBudget,
    SectionPlacement,
    TermSection,
    TimetableScenario,
)
from core.services.timetable_autoplace import DEFAULT_SLOTS
from core.services.timetable_per_plan_export import export_scenario_per_plan

ENGLISH_DAYS = ("SUN", "MON", "WED", "THU")
DAY_ROW_NAMES = {
    "SUN": "Sunday",
    "MON": "Monday",
    "TUE": "Tuesday",
    "WED": "Wednesday",
    "THU": "Thursday",
}


def _column(start: str) -> int:
    """The sheet column of the slot starting at ``start`` (column A is the day)."""
    return 2 + next(i for i, slot in enumerate(DEFAULT_SLOTS) if slot["start"] == start)


def _section(board, code: str, meetings: list[tuple[str, str, str]]) -> TermSection:
    ProgrammeRequirement.objects.create(
        program="AI2", course_code=code, course_name=code, programme_term=board.nominal_term
    )
    ScenarioSectionBudget.objects.create(
        scenario=board.scenario,
        course_code=code,
        course_key=code,
        course_name=code,
        department=code[:3],
        programme_term=board.nominal_term,
        credit_hours=3,
        planned_sections=1,
        max_per_section=50,
    )
    section = TermSection.objects.create(
        scenario=board.scenario,
        course_code=code,
        course_number=code,
        course_key=code,
        course_name=code,
        section="S1",
        source_tag="tw_auto",
    )
    for day, start, end in meetings:
        SectionPlacement.objects.create(
            board=board, term_section=section, day=day, start_time=start, end_time=end
        )
    return section


def _term_sheet(english_end: str = "16:00"):
    scenario = TimetableScenario.objects.create(
        academic_year="1448", term="2", name="English span", programs=["AI2"]
    )
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="Term 2", nominal_term=2, program="AI2", display_order=2
    )
    _section(board, "ENG102", [(day, "13:00", english_end) for day in ENGLISH_DAYS])
    _section(board, "STAT103", [("MON", "14:45", "16:00"), ("WED", "14:45", "16:00")])
    _section(board, "CS163", [("TUE", "09:00", "10:15")])
    path, _name, is_zip = export_scenario_per_plan(scenario.id)
    try:
        assert not is_zip
        return load_workbook(path)["Term 2"]
    finally:
        Path(path).unlink(missing_ok=True)


def _day_rows(ws) -> dict[str, int]:
    """The first grid's row of each day (the day name sits in column A)."""
    rows: dict[str, int] = {}
    for (cell,) in ws.iter_rows(min_col=1, max_col=1):
        for code, name in DAY_ROW_NAMES.items():
            if cell.value == name and code not in rows:
                rows[code] = cell.row
    return rows


def _span(ws, row: int) -> tuple[int, int] | None:
    for merged in ws.merged_cells.ranges:
        if merged.min_row == row == merged.max_row and merged.min_col > 1:
            return merged.min_col, merged.max_col
    return None


@pytest.mark.django_db
def test_english_lecture_spans_every_column_its_three_hours_cover() -> None:
    ws = _term_sheet()
    rows = _day_rows(ws)
    # 13:00-16:00 covers 13:00-14:15, 14:30-15:45 and 14:45-16:00, and stops
    # before 16:00-17:15.
    assert _span(ws, rows["SUN"]) == (_column("13:00"), _column("14:45"))
    sunday = ws.cell(rows["SUN"], _column("13:00"))
    assert "ENG102 S1" in sunday.value
    assert "13:00–16:00 · continuous lecture" in sunday.value
    assert not sunday.fill.fgColor.rgb.endswith("F4CCCC")
    # Never drawn as a lab: no lone red time line.
    assert not str(sunday.value).rstrip().endswith("13:00-16:00")


@pytest.mark.django_db
def test_a_course_meeting_inside_the_english_hours_shows_as_a_clash() -> None:
    ws = _term_sheet()
    rows = _day_rows(ws)
    for day in ("MON", "WED"):
        assert _span(ws, rows[day]) == (_column("13:00"), _column("14:45")), day
        cell = ws.cell(rows[day], _column("13:00"))
        assert "ENG102 S1" in cell.value and "STAT103 S1" in cell.value, day
        assert cell.fill.fgColor.rgb.endswith("F4CCCC"), day


@pytest.mark.django_db
def test_an_english_meeting_of_another_length_keeps_the_lab_style_cell() -> None:
    # The span is for the policy's 180-minute lecture only (as in the board
    # export); any other length is drawn as before, its time on its own line.
    ws = _term_sheet(english_end="17:00")
    rows = _day_rows(ws)
    assert _span(ws, rows["THU"]) is None
    thursday = str(ws.cell(rows["THU"], _column("13:00")).value)
    assert "ENG102 S1" in thursday and "13:00-17:00" in thursday
    assert "continuous lecture" not in thursday


@pytest.mark.django_db
def test_a_day_without_english_keeps_its_plain_columns() -> None:
    ws = _term_sheet()
    rows = _day_rows(ws)
    assert _span(ws, rows["TUE"]) is None
    assert "CS163 S1" in ws.cell(rows["TUE"], _column("09:00")).value
