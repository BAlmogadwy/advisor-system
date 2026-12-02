"""The most students seating puts in one section: the one writer and reader.

``ScenarioSectionCapacity`` overrides the course's
``ScenarioSectionBudget.max_per_section`` for ONE section (owner 2026-12-02).
Course planning (how many sections) stays course-level. Rows are keyed by the
section's course and number so they outlive the scheduler's write-back, which
deletes and recreates a scenario's sections.

A cap belongs to the course's section number in the scenario, not to one
``TermSection`` row: it survives Generate's delete-and-recreate and a snapshot
restore. No workspace action deletes a single section ("Remove from timetable"
deletes placements only; the section stays). A cap whose section is gone does
nothing, and applies again if that section number comes back.
"""

from __future__ import annotations

from core.models import (
    ScenarioSectionBudget,
    ScenarioSectionCapacity,
    TermSection,
    TimetableScenario,
)

MIN_STUDENTS = 1
MAX_STUDENTS = 500
#: What seating uses for a course with no budget row.
DEFAULT_COURSE_MAX = 40


def section_capacity_key(section: TermSection) -> tuple[str, str]:
    """The key a section is capped by (the seating's own course key and number)."""
    return (str(section.course_key or section.course_code or ""), str(section.section or ""))


def capacity_overrides(scenario_id: int) -> dict[tuple[str, str], int]:
    """Every per-section cap of a scenario, by ``(course_key, section_label)``."""
    return {
        (course_key, label): value
        for course_key, label, value in ScenarioSectionCapacity.objects.filter(
            scenario_id=scenario_id
        ).values_list("course_key", "section_label", "max_students")
    }


def course_max_students(scenario_id: int) -> dict[str, int]:
    """The course-level number of every budgeted course, by course key."""
    return {
        (b.course_key or b.course_code): b.max_per_section
        for b in ScenarioSectionBudget.objects.filter(scenario_id=scenario_id)
    }


def reserve_for(max_cap: int) -> int:
    """The seats kept for high-priority students in a section capped at ``max_cap``:
    10 percent (2 to 8), never more than the cap leaves besides one seat."""
    return min(max(2, min(8, int(max_cap * 0.10))), max(0, max_cap - 1))


def check_value(value: object) -> int:
    """A whole number from 1 to 500, else ``ValueError`` (bools and text refused)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("max_students must be a whole number")
    if not MIN_STUDENTS <= value <= MAX_STUDENTS:
        raise ValueError(f"max_students must be {MIN_STUDENTS} to {MAX_STUDENTS}")
    return value


def set_section_capacity(
    scenario: TimetableScenario, course_key: str, label: str, value: int | None
) -> tuple[int | None, int | None]:
    """Cap one section at ``value`` students, or ``None`` for the course's own
    number (the row is deleted). Returns ``(before, after)``; equal means
    nothing was written. Raises ``ValueError`` for a value outside 1 to 500."""
    new = None if value is None else check_value(value)
    rows = ScenarioSectionCapacity.objects.filter(
        scenario=scenario, course_key=course_key, section_label=label
    )
    before = rows.values_list("max_students", flat=True).first()
    if new is None:
        if before is not None:
            rows.delete()
    elif new != before:
        ScenarioSectionCapacity.objects.update_or_create(
            scenario=scenario,
            course_key=course_key,
            section_label=label,
            defaults={"max_students": new},
        )
    return before, new
