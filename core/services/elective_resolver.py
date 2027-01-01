"""
core/services/elective_resolver.py
Post-scrape elective placeholder resolver.

The university plan system only marks elective placeholders (IS1, FE2,
GSE1, etc.) as "passed" after the grade is posted. During the semester,
the placeholder stays "not_taken" even though the student IS studying a
real course that fulfills it.

This resolver cross-references each student's current timetable against
their unfulfilled placeholders and updates the StudentCourse status to
"studying" when a match is found.

Run this AFTER scraping student plans and timetables:
    scrape plans → scrape timetables → resolve_elective_placeholders()

To revert, simply re-scrape the student plans (they'll overwrite status).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from core.models import (
    ProgrammeRequirement,
    Student,
    StudentCourse,
)
from core.services import real_sections
from core.services.reporting import get_student_ids
from core.services.student_helpers import normalize_code
from core.services.student_sections import cohort_of_student_section
from core.services.term_electives import SIDES, has_a_list, offered

logger = logging.getLogger(__name__)

# Placeholder prefixes — any course code matching these patterns is
# an elective placeholder, not a real course.
PROGRAM_ELECTIVE_PREFIXES = (
    "AI1",
    "AI2",
    "AI3",
    "CS1",
    "CS2",
    "CS3",
    "IS1",
    "IS2",
    "IS3",
    "DS1",
    "DS2",
    "DS3",
    "COE1",
    "COE2",
    "COE3",
    "COE4",
    "CYB1",
    "CYB2",
    "CYB3",
    "CYB4",
)
FREE_ELECTIVE_CODES = ("FE1", "FE2")
UNIVERSITY_ELECTIVE_CODES = ("GSE1", "GSE2", "GSE3")

ALL_PLACEHOLDER_CODES = (
    set(PROGRAM_ELECTIVE_PREFIXES) | set(FREE_ELECTIVE_CODES) | set(UNIVERSITY_ELECTIVE_CODES)
)


def _classify_placeholder(code: str) -> str | None:
    """Return the placeholder type or None if not a placeholder."""
    if code in FREE_ELECTIVE_CODES:
        return "free_elective"
    if code in UNIVERSITY_ELECTIVE_CODES:
        return "university_elective"
    if code in PROGRAM_ELECTIVE_PREFIXES:
        return "program_elective"
    return None


def _get_plan_course_codes(program: str) -> set[str]:
    """All course codes in a programme plan (both real and placeholders)."""
    return set(
        ProgrammeRequirement.objects.filter(program=program).values_list("course_code", flat=True)
    )


def _get_unfulfilled_placeholders(
    student_id: int,
    program: str,
) -> list[tuple[str, str, int | None]]:
    """Return unfulfilled placeholders sorted by term (ascending).

    Returns list of (code, placeholder_type, programme_term).
    Only returns placeholders that remain unfulfilled in StudentCourse.
    """
    # Get all placeholders in this plan
    placeholders = []
    for pr in ProgrammeRequirement.objects.filter(program=program).order_by("programme_term"):
        ptype = _classify_placeholder(pr.course_code)
        if ptype is None:
            continue
        placeholders.append((pr.course_code, ptype, pr.programme_term))

    if not placeholders:
        return []

    # Check which are not taken/failed (or missing from StudentCourse entirely).
    taken_statuses = {}
    for sc in StudentCourse.objects.filter(
        student_id=student_id,
        course__course_code__in=[p[0] for p in placeholders],
    ).select_related("course"):
        taken_statuses[sc.course.course_code] = sc.status

    unfulfilled = []
    for code, ptype, term in placeholders:
        status = taken_statuses.get(code)
        if status in (None, "not_taken", "failed"):
            unfulfilled.append((code, ptype, term))

    return unfulfilled


def _get_timetable_courses(
    student_id: int,
    *,
    academic_year: str | None = None,
    term: str | None = None,
) -> set[str]:
    """Return course codes from a verified global scraper snapshot only: that of the running
    term, unless another is named."""
    if academic_year is None or term is None:
        academic_year, term = real_sections.running()
    return set(
        real_sections.links_of_term(academic_year, term)
        .filter(student_id=student_id, source="scraper_timetable")
        .exclude(
            # Another branch's sections are not evidence of this student's study
            # here. Without this, elective resolution and academic_state disagreed
            # about whether the same student occupies an elective slot.
            term_section__section__istartswith="YM"
        )
        .exclude(term_section__section__istartswith="YF")
        .values_list("term_section__course_key", flat=True)
    )


def _mapping_programmes(program: str) -> set[str]:
    """The programme codes whose mappings a plan reads: its own, and its base's."""
    normalized_program = str(program or "").strip().upper()
    mapping_programs = {normalized_program}
    if normalized_program.endswith("2"):
        # Curriculum-version programme codes (CS2/DS2/AI2) share the
        # department catalogue when mappings use the base programme code.
        mapping_programs.add(normalized_program[:-1])
    return mapping_programs


def elective_courses_by_placeholder(
    program: str,
    *,
    academic_year: str,
    term: str | int,
    side: str,
) -> dict[str, set[str]]:
    """``{placeholder code: {elective course codes}}`` for one programme, term and side.

    The department's list, read the way the resolver reads it: a second-cohort programme
    (AI2, CS2, DS2) also uses the rows filed under its base programme code.
    """
    result: dict[str, set[str]] = defaultdict(set)
    for slot, code in (
        offered(academic_year, term, side)
        .filter(programme__in=_mapping_programmes(program))
        .values_list("placeholder_code", "elective__course_code")
    ):
        result[slot].add(code)
    return dict(result)


@dataclass(frozen=True)
class PlanElectiveSlot:
    """One elective slot of a plan and the courses mapped onto it for a term."""

    program: str
    #: The slot's own plan code and name, e.g. ``AI1`` "PROGRAM ELECTIVE I".
    code: str
    name: str
    #: The plan term the slot sits at, and so the term of every course filling it.
    programme_term: int
    #: ``{course code: catalogue name}`` of the courses mapped onto the slot for
    #: the term and the sides asked about, leaving out any the plan lists as a row of its own.
    courses: Mapping[str, str]


def plan_elective_slots(
    programs: Iterable[str],
    *,
    academic_year: str,
    term: str | int,
    sides: Collection[str],
) -> list[PlanElectiveSlot]:
    """Every elective slot of these plans with the courses mapped onto it for a term.

    ``sides`` are those of the timetable it is for (``term_electives.sides_of``): a
    timetable of men and women together has the courses of both lists.

    This is where a real elective's study term comes from. A plan lists its
    elective *slots* (AI1, AI2, ...), never the courses; each term the department
    maps real courses onto those slots (``term_electives``, read as
    :func:`elective_courses_by_placeholder` reads it, so AI2 also uses the AI
    mappings). A mapped course belongs to its slot's plan term, and to each of
    them when it fills slots at two terms (DS482 for DS1 at term 8 and DS3 at
    term 10). A course the plan lists as a row of its own keeps that row and is
    left out. A course with no mapping for the term fills no slot and so has no
    term here: nothing is guessed for it.

    A slot is a row of the plan whose code is a mapped placeholder of that plan,
    whatever its type (the per-plan export has always read slots so). A term of
    0 is not a term, as Generate decides it.
    """
    plans = sorted({str(program or "").strip() for program in programs} - {""})
    if not plans:
        return []
    reads = {plan: _mapping_programmes(plan) for plan in plans}

    mapped: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for side in sides:
        rows = offered(academic_year, term, side).filter(programme__in=set().union(*reads.values()))
        for owner, placeholder, course, name in rows.values_list(
            "programme", "placeholder_code", "elective__course_code", "elective__course_name"
        ):
            if code := normalize_code(course):
                courses_of = mapped[(str(owner), normalize_code(placeholder))]
                courses_of.setdefault(code, str(name or "").strip())
    if not mapped:
        return []

    own_codes: dict[str, set[str]] = defaultdict(set)
    slot_rows: dict[tuple[str, str], tuple[str, int]] = {}
    for program, code, name, programme_term in (
        ProgrammeRequirement.objects.filter(program__in=plans, programme_term__isnull=False)
        .order_by("program", "course_code")
        .values_list("program", "course_code", "course_name", "programme_term")
    ):
        slot = normalize_code(code)
        own_codes[program].add(slot)
        if programme_term >= 1 and any((source, slot) in mapped for source in reads[program]):
            slot_rows[(program, slot)] = (str(name or "").strip(), int(programme_term))

    slots: list[PlanElectiveSlot] = []
    for (program, slot), (name, programme_term) in slot_rows.items():
        courses: dict[str, str] = {}
        # The plan's own mapping names a course before its base programme's does.
        for source in sorted(reads[program], key=lambda p: (p != program.upper(), p)):
            for code, course_name in sorted(mapped.get((source, slot), {}).items()):
                if code not in own_codes[program]:
                    courses.setdefault(code, course_name)
        if courses:
            slots.append(PlanElectiveSlot(program, slot, name, programme_term, courses))
    slots.sort(key=lambda s: (s.program, s.programme_term, s.code))
    return slots


def _reconcile_unmapped_studying_placeholders(
    student_id: int,
    program: str,
    *,
    timetable_codes: set[str],
    mapped_courses: dict[str, set[str]],
    dry_run: bool,
) -> list[dict]:
    """Undo placeholder statuses unsupported by the verified term snapshot."""
    from core.services.course_classifier import parse_course_result

    placeholder_codes = {
        code
        for code in ProgrammeRequirement.objects.filter(program=program).values_list(
            "course_code", flat=True
        )
        if _classify_placeholder(code) is not None
    }
    rows = StudentCourse.objects.filter(
        student_id=student_id,
        course__course_code__in=placeholder_codes,
        status="studying",
    ).select_related("course")

    reconciliations: list[dict] = []
    for row in rows:
        placeholder = row.course.course_code
        backed_by_timetable = placeholder in timetable_codes or bool(
            timetable_codes & mapped_courses.get(placeholder, set())
        )
        if backed_by_timetable:
            continue

        result = parse_course_result({"letter": row.grade, "marks": row.mark})
        restored_status = result["outcome"] or "not_taken"
        reconciliations.append(
            {
                "student_id": student_id,
                "placeholder": placeholder,
                "restored_status": restored_status,
            }
        )
        if not dry_run:
            row.status = restored_status
            row.save(update_fields=["status"])

    return reconciliations


def resolve_elective_placeholders(
    program: str,
    section: str | None = None,
    student_ids: list[int] | None = None,
    student_snapshots: dict[int, tuple[str, str]] | None = None,
    dry_run: bool = False,
) -> dict:
    """Resolve elective placeholders by cross-referencing timetables.

    For each student:
      1. Find unfulfilled placeholders (IS1, FE2, GSE1, etc.)
      2. Find courses in their timetable NOT in their plan
      3. Match timetable courses to placeholders by type
      4. Update StudentCourse status to "studying"

    Matching rules:
      - Every placeholder requires an exact mapping for the verified academic
        year and term, in the list of the student's own side
      - Fill in ascending term order (lowest unfulfilled first)
      - Where only the other side has a list, this one's is still to be typed:
        nothing can be said about its students, and their marks stay

    Parameters
    ----------
    program : str
        Programme code (e.g. "IS").
    section : str | None
        Optional section filter ("M" or "F").
    student_ids : list[int] | None
        Specific students to process. If None, processes all in program/section.
    student_snapshots : dict[int, tuple[str, str]] | None
        Optional exact verified scraper term per student. Students absent from
        this mapping are skipped. Batch scraping supplies this so planner or
        scenario rows can never become current-registration evidence.
    dry_run : bool
        If True, don't update DB — just report what would change.

    Returns
    -------
    dict with keys: total_students, resolved_count, updates (list of dicts)
    """
    if student_ids is None:
        student_ids = get_student_ids(program=program, section=section)

    # Timetable codes outside the regular plan remain candidates until an
    # authoritative term mapping proves which placeholder they fulfil.
    plan_codes = _get_plan_course_codes(program)
    regular_plan_codes = plan_codes - ALL_PLACEHOLDER_CODES

    updates: list[dict] = []
    reconciliations: list[dict] = []
    resolved_count = 0
    side_of = {
        student_id: cohort_of_student_section(section_on_file)
        for student_id, section_on_file in Student.objects.filter(
            student_id__in=student_ids
        ).values_list("student_id", "section")
    }
    #: What is mapped in each term for each side; None while only the other side has a list.
    lists: dict[tuple[str, str, str], dict[str, set[str]] | None] = {}

    def list_for(sid: int, year: str, term: str) -> dict[str, set[str]] | None:
        side = side_of.get(int(sid), "")
        if (year, term, side) not in lists:
            own = elective_courses_by_placeholder(program, academic_year=year, term=term, side=side)
            missing = not own and any(
                has_a_list(year, term, one, _mapping_programmes(program)) for one in SIDES
            )
            lists[year, term, side] = None if missing else own
        return lists[year, term, side]

    for sid in student_ids:
        if student_snapshots is not None:
            snapshot = student_snapshots.get(sid)
            if snapshot is None:
                continue
        else:
            # What is being studied belongs to the running term, not to the newest on file.
            snapshot = real_sections.running()

        timetable_codes = _get_timetable_courses(
            sid,
            academic_year=snapshot[0],
            term=snapshot[1],
        )
        if not timetable_codes:
            continue
        mapped_courses = list_for(sid, *snapshot)
        if mapped_courses is None:
            continue
        reconciliations.extend(
            _reconcile_unmapped_studying_placeholders(
                sid,
                program,
                timetable_codes=timetable_codes,
                mapped_courses=mapped_courses,
                dry_run=dry_run,
            )
        )

        unfulfilled = _get_unfulfilled_placeholders(sid, program)
        if not unfulfilled:
            continue

        # Registration proves only that a course is being studied; it does not
        # prove which degree-plan requirement the course fulfils.
        extra_courses = timetable_codes - regular_plan_codes

        if not extra_courses:
            continue

        # Studying courses are exactly what we want to match to placeholders. One that is over
        # stands for no row, though the portal may keep it in the week: its result is posted
        # under the row, and its own record then only says that it is not being studied.
        over = set(
            StudentCourse.objects.filter(student_id=sid)
            .exclude(status="studying")
            .values_list("course__course_code", flat=True)
        )

        # Track which extra courses have been assigned this round
        assigned_courses: set[str] = set()
        student_updates: list[dict] = []

        # Fill placeholders in ascending term order. Registration proves that
        # the student is taking a course, but only the term mapping proves
        # which degree-plan placeholder that course fulfils.

        for placeholder_code, ptype, term in unfulfilled:
            available = extra_courses - assigned_courses - over

            if not available:
                break

            candidates = available & mapped_courses.get(placeholder_code, set())

            if not candidates:
                continue

            # Pick the first available candidate (alphabetical for consistency)
            pick = sorted(candidates)[0]
            assigned_courses.add(pick)

            student_updates.append(
                {
                    "student_id": sid,
                    "placeholder": placeholder_code,
                    "placeholder_type": ptype,
                    "term": term,
                    "resolved_with": pick,
                }
            )

        # Apply updates
        if student_updates and not dry_run:
            for upd in student_updates:
                # Update the placeholder's StudentCourse status to "studying"
                StudentCourse.objects.filter(
                    student_id=sid,
                    course__course_code=upd["placeholder"],
                    status__in=("not_taken", "failed"),
                ).update(status="studying")

        if student_updates:
            resolved_count += 1
            updates.extend(student_updates)

    action = "DRY RUN" if dry_run else "APPLIED"
    logger.info(
        "Elective resolver [%s] %s: %d students resolved, %d updates",
        program,
        action,
        resolved_count,
        len(updates),
    )

    return {
        "program": program,
        "total_students": len(student_ids),
        "resolved_count": resolved_count,
        "total_updates": len(updates),
        "reconciled_count": len(reconciliations),
        "dry_run": dry_run,
        "updates": updates,
        "reconciliations": reconciliations,
    }
