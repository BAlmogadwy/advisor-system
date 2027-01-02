"""
core/services/section_planning.py
Section demand calculator for next-semester planning.

Takes aggregate recommendation counts (course_code → student_count) and applies
section capacity rules to compute how many sections are needed per course.

``course_facts`` says what each course is and ``size_courses`` how many sections it
gets. The timetable builder (``timetable_generate``) and Section Planning
(``section_plan_pipeline``) both ask these two, so their numbers are the same.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from core.models import Course, ElectiveCourse, ProgrammeRequirement
from core.services.course_identity import normalize_course_name, planner_course_key
from core.services.section_limits import LIMIT_MAX, saved_limits, teaches
from core.services.student_helpers import normalize_code

# ── Default capacity rules (matching legacy generate_course_sections.py) ──
# "Our" departments: their courses take the local 25 (4+ credits) / 40 rules,
# every other department's the external rule. COE is one of ours (owner,
# 2026-09-28). The Section Planning page reads this set from the server; it
# must never keep a copy of its own.
LOCAL_DEPARTMENTS = frozenset({"AI", "DS", "CS", "IS", "CYB", "COE"})
DEFAULT_MAX_LOCAL_4CR = 25
DEFAULT_MAX_LOCAL_OTHER = 40
DEFAULT_MAX_EXTERNAL = 50


def what_if_limits(typed: object) -> dict[str, int]:
    """The what-if numbers of a request, ``{"CS101": 30}``, by course code.

    One that is no number, or less than 1, is left out: the course keeps the limit it has.
    """
    found = {}
    for code, number in typed.items() if isinstance(typed, Mapping) else ():
        try:
            limit = int(number)
        except (TypeError, ValueError, OverflowError):
            continue
        if limit >= 1:
            found[normalize_code(code)] = min(limit, LIMIT_MAX)
    return found


@dataclass(frozen=True)
class Sizes:
    """How large a section may be where no programme says it, and what-if numbers for a course
    (``what_if_limits``)."""

    max_local_4cr: int = DEFAULT_MAX_LOCAL_4CR
    max_local_other: int = DEFAULT_MAX_LOCAL_OTHER
    max_external: int = DEFAULT_MAX_EXTERNAL
    course_overrides: Mapping[str, int] = field(default_factory=dict)


def percent_half_up(part: int, whole: int) -> int:
    """``part / whole`` as a whole percent, a half rounded UP, as Excel's ROUND does.

    Python's ``round`` sends a half to the even number (62.5 -> 62), Excel's
    ``ROUND`` away from zero (63): the exported Fill % formula must show the
    page's number, so the page rounds as Excel does. Integers only, no float
    edge. Non-negative ``part``, positive ``whole``.
    """
    return (200 * part + whole) // (2 * whole)


def _extract_department(course_code: str) -> str:
    """Extract the alphabetic department prefix from a course code (e.g. 'CS101' → 'CS')."""
    m = re.match(r"([A-Z]+)", normalize_code(course_code))
    return m.group(1) if m else "UNKNOWN"


def _build_course_info(
    course_codes: list[str],
) -> dict[str, dict[str, Any]]:
    """Batch-lookup credit hours, is_external, and department for a list of course codes.

    Falls back to the elective catalogue, then ProgrammeRequirement, if the
    Course row is missing.
    """
    info: dict[str, dict[str, Any]] = {}
    lookup_codes = sorted({normalize_code(code) for code in course_codes if normalize_code(code)})

    # 1) Bulk-query the Course table
    courses_qs = Course.objects.filter(course_code__in=lookup_codes).values_list(
        "course_code",
        "description",
        "credit_hours",
        "is_external",
        "department",
    )
    for code, description, credits, is_ext, dept in courses_qs:
        ncode = normalize_code(code)
        info[ncode] = {
            "course_name": description or "",
            "credit_hours": credits or 3,
            "is_external": bool(is_ext),
            "department": dept or _extract_department(ncode),
        }

    # 2) Real mapped programme electives live in ElectiveCourse, not Course.
    missing = [c for c in lookup_codes if normalize_code(c) not in info]
    if missing:
        elective_qs = (
            ElectiveCourse.objects.filter(course_code__in=missing)
            .values_list("course_code", "course_name", "credit_hours")
            .order_by("course_code", "programme")
        )
        seen: set[str] = set()
        for code, course_name, credits in elective_qs:
            ncode = normalize_code(code)
            if ncode in seen or ncode in info:
                continue
            seen.add(ncode)
            dept = _extract_department(ncode)
            info[ncode] = {
                "course_name": course_name or "",
                "credit_hours": credits or 3,
                "is_external": dept not in LOCAL_DEPARTMENTS,
                "department": dept,
            }

    # 3) For any codes still missing, try ProgrammeRequirement
    missing = [c for c in lookup_codes if normalize_code(c) not in info]
    if missing:
        pr_qs = ProgrammeRequirement.objects.filter(course_code__in=missing).values_list(
            "course_code",
            "credit_hours",
        )
        seen: set[str] = set()
        for code, credits in pr_qs:
            ncode = normalize_code(code)
            if ncode in seen:
                continue
            seen.add(ncode)
            dept = _extract_department(ncode)
            info[ncode] = {
                "course_name": "",
                "credit_hours": credits or 3,
                "is_external": dept not in LOCAL_DEPARTMENTS,
                "department": dept,
            }

    # 4) Anything still missing - derive from the code itself
    for code in lookup_codes:
        ncode = normalize_code(code)
        if ncode not in info:
            dept = _extract_department(ncode)
            info[ncode] = {
                "course_name": "",
                "credit_hours": 3,
                "is_external": dept not in LOCAL_DEPARTMENTS,
                "department": dept,
            }

    return info


def course_facts(asked: Iterable[tuple[str, object]]) -> dict[tuple[str, str], dict[str, Any]]:
    """What each course is for the students who take it: (programme, course code) -> its facts.

    The students' own study plan says it, because one code can name two courses: CYB386 is
    an internship in CYP and machine learning in CYP2. A course that fills an elective slot
    stands in no plan, so the catalogue says it, and also the name that a plan leaves out.
    ``course_key`` is the identity a timetable keeps the course by.
    """
    wanted = {(str(program or ""), code) for program, raw in asked if (code := normalize_code(raw))}
    facts: dict[tuple[str, str], dict[str, Any]] = {}
    for program, raw, name, credits in ProgrammeRequirement.objects.filter(
        program__in={program for program, _code in wanted}
    ).values_list("program", "course_code", "course_name", "credit_hours"):
        if (course := (str(program), normalize_code(raw))) in wanted:
            facts[course] = {"course_name": str(name or "").strip(), "credit_hours": credits or 3}
    catalogue = _build_course_info([code for _program, code in wanted - facts.keys()])
    described = {
        normalize_code(code): description or ""
        for code, description in Course.objects.values_list("course_code", "description")
    }
    for course in wanted:
        code = course[1]
        own = facts.get(course) or {"credit_hours": catalogue[code]["credit_hours"]}
        name = own.get("course_name") or described.get(code, "")
        facts[course] = {
            "course_code": code,
            "course_key": planner_course_key(code, name),
            "course_name": name,
            "credit_hours": own["credit_hours"],
            "department": "".join(ch for ch in code if ch.isalpha()),
        }
    return facts


def _course_code_of(key: str, meta: Mapping[str, object]) -> str:
    return normalize_code(meta.get("course_code")) or normalize_code(str(key).split("::", 1)[0])


def lowest_declared_capacities(
    programs: Iterable[str],
    course_metadata: Mapping[str, Mapping[str, object]],
    *,
    sides: Collection[str],
) -> dict[str, int]:
    """The lowest seat limit any of ``programs`` declares for each planned course.

    ``course_metadata`` maps a planner course key to its metadata; the limit is
    looked up by that key's course code in every programme. A course several
    programmes share is sized for the most restrictive declaration among them.
    ``sides`` is the side that is planned: men and women have limits of their own
    (``section_limits.saved_limits``).

    THE rule for a plan that pools programmes: the timetable builder applies it
    to a scenario, and Section Planning's all-programmes and multi-programme
    views apply it to the same demand, through this one function, so the two
    cannot drift apart.
    """
    codes_by_key = {key: _course_code_of(key, meta) for key, meta in course_metadata.items()}
    declared = saved_limits(programs, codes_by_key.values(), sides=sides)
    lowest: dict[str, int] = {}
    for (_program, code), limit in declared.items():
        lowest[code] = min(limit, lowest.get(code, limit))
    return {key: lowest[code] for key, code in codes_by_key.items() if code in lowest}


def slot_declared_limits(
    picks: Iterable[tuple[str, str, str, int]],
    overrides: Mapping[str, int],
    *,
    sides: Collection[str],
    own_limits: bool = True,
) -> dict[str, dict[str, Any]]:
    """Resolved elective code -> the slots it fills and the lowest limit among them.

    ``picks`` are (programme, slot, real course, students). A resolved elective
    is taught for its SLOT: AI463 filling AI's AI1 slot, which declares 30, is
    planned at 30, not by the rule for AI463 itself (an external-flagged course
    would get 50). The slot's limit is the programme's own (AI2's AI1 row for an
    AI2 student) and the side's; a what-if draft on the slot stands for it. A
    programme that has a limit for AI463 itself goes by that one, and its slot
    says nothing more (``own_limits`` False: as if no programme had one). A slot
    that declares nothing leaves the course to its own limit or rule.

    THE slot rule: Section Planning and the timetable builder both apply it,
    through ``fold_slot_limits``, so the two cannot drift apart.
    """
    named = [
        (str(prog), normalize_code(slot), normalize_code(course))
        for prog, slot, course, _n in picks
    ]
    declared = saved_limits(
        {prog for prog, _slot, _course in named},
        {code for _prog, *slot_and_course in named for code in slot_and_course},
        sides=sides,
    )
    info: dict[str, dict[str, Any]] = {}
    for prog, slot, course in named:
        entry = info.setdefault(course, {"slots": set(), "limit": None, "source": None})
        entry["slots"].add(slot)
        if own_limits and (prog, course) in declared:
            continue
        if slot in overrides:
            limit, source = int(overrides[slot]), "draft"
        elif (prog, slot) in declared:
            limit, source = declared[prog, slot], "slot"
        else:
            continue
        if entry["limit"] is None or limit < entry["limit"]:
            entry["limit"], entry["source"] = limit, source
    return info


def fold_slot_limits(
    capacities: dict[str, int],
    course_metadata: Mapping[str, Mapping[str, object]],
    slots: Mapping[str, Mapping[str, Any]],
    overrides: Mapping[str, int],
) -> dict[str, str]:
    """Lower each resolved elective's limit to its slot's, in place; returns each key's source.

    ``capacities`` is ``lowest_declared_capacities`` for the same metadata. A
    slot's limit replaces the course's own when it is lower (the lowest
    declaration wins, as across programmes). The source is ``draft`` (a what-if
    on the course), ``slot``/``draft`` (from the slot), ``programme`` or ``rule``.
    """
    sources: dict[str, str] = {}
    for key, meta in course_metadata.items():
        code = _course_code_of(key, meta)
        slot = slots.get(code)
        declared = capacities.get(key)
        if code in overrides:
            sources[key] = "draft"
        elif slot and slot["limit"] is not None and (declared is None or slot["limit"] < declared):
            capacities[key] = int(slot["limit"])
            sources[key] = str(slot["source"])
        elif declared is not None:
            sources[key] = "programme"
        else:
            sources[key] = "rule"
    return sources


def _get_max_section_size(
    credit_hours: int,
    is_external: bool,
    department: str,
    max_local_4cr: int,
    max_local_other: int,
    max_external: int,
) -> int:
    """Determine the max students per section for a course."""
    if is_external or department not in LOCAL_DEPARTMENTS:
        return max_external
    return max_local_4cr if credit_hours >= 4 else max_local_other


def size_by_rule(row: Mapping[str, Any]) -> int:
    """The most students in a section of this row of a plan where no programme says it."""
    return _get_max_section_size(
        row["credit_hours"],
        row["is_external"],
        row["department"],
        DEFAULT_MAX_LOCAL_4CR,
        DEFAULT_MAX_LOCAL_OTHER,
        DEFAULT_MAX_EXTERNAL,
    )


def slot_electives(
    programs: Iterable[str], codes: Iterable[str], year: int, semester: int, *, side: str
) -> dict[str, list[dict[str, Any]]]:
    """Slot code -> per programme, the real electives it resolves to this term for one side.

    Uses the resolver's own reading of the publication (``ElectiveSelection``),
    so the panel names exactly the courses Generate will plan under the slot.
    """
    from core.services.elective_validation import ElectiveMappingError, ElectiveSelection

    codes = sorted({normalize_code(c) for c in codes if normalize_code(c)})
    found: dict[str, list[dict[str, Any]]] = {}
    for program in programs:
        try:
            selection = ElectiveSelection(program, str(year), semester, side=side)
        except ElectiveMappingError:
            continue
        for code in codes:
            requirement, _ = selection.requirement(code)
            if requirement is None:
                continue  # not an elective slot in this programme
            status, options, _ = selection.resolve(code)
            found.setdefault(code, []).append(
                {
                    "program": program,
                    "status": status.lower(),
                    "courses": [str(o["course_code"]) for o in options],
                }
            )
    return found


def get_all_courses_with_defaults(
    max_local_4cr: int = DEFAULT_MAX_LOCAL_4CR,
    max_local_other: int = DEFAULT_MAX_LOCAL_OTHER,
    max_external: int = DEFAULT_MAX_EXTERNAL,
    program: str | list[str] | None = None,
    *,
    side: str,
    year: int | None = None,
    semester: int | None = None,
) -> list[dict[str, Any]]:
    """The courses of the study plans with the seat limits of ONE side: the limits panel.

    With *program*, one or several: their courses, who of them teaches each and what each has
    saved. After an elective slot come the courses it stands for in that year and semester on
    that side. Such a course is one like any other, with a limit of its own; without one its
    slot's limit holds (``slot_declared_limits``), so that is its default.

    Without *program*: every course, with the lowest limit any programme in scope declares.

    ``course_name`` is for reading only: limits are saved by code, so the two courses that
    share a code are one entry here, under both their names.
    """
    programs = [program] if isinstance(program, str) else program
    # Collect unique courses from ProgrammeRequirement (the curriculum catalog)
    plans = ProgrammeRequirement.objects.order_by("course_code", "program")
    if programs is not None:
        plans = plans.filter(program__in=programs)
    seen: dict[str, dict[str, Any]] = {}
    taught_by: dict[str, list[str]] = {}
    names: dict[str, dict[str, str]] = {}
    for code, name, credits, prog in plans.values_list(
        "course_code", "course_name", "credit_hours", "program"
    ):
        ncode = normalize_code(code)
        if prog not in taught_by.setdefault(ncode, []):
            taught_by[ncode].append(prog)
        if name:
            names.setdefault(ncode, {}).setdefault(normalize_course_name(name), name.strip())
        if ncode in seen:
            continue
        dept = _extract_department(ncode)
        seen[ncode] = {
            "credit_hours": credits or 3,
            "is_external": dept not in LOCAL_DEPARTMENTS,
            "department": dept,
        }

    # Overlay with Course table data (more authoritative for is_external/department)
    for code, credits, is_ext, dept in Course.objects.filter(
        course_code__in=list(seen)
    ).values_list("course_code", "credit_hours", "is_external", "department"):
        if (ncode := normalize_code(code)) in seen:
            seen[ncode]["credit_hours"] = credits or seen[ncode]["credit_hours"]
            seen[ncode]["is_external"] = bool(is_ext)
            if dept:
                seen[ncode]["department"] = dept
    order = sorted(seen, key=lambda code: (seen[code]["department"], code))

    slots: dict[str, list[dict[str, Any]]] = {}
    fills: dict[str, list[dict[str, str]]] = {}
    if programs and year and semester:
        slots = slot_electives(programs, order, year, semester, side=side)
        for slot in (code for code in order if code in slots):
            for its in slots[slot]:
                for course in its["courses"]:
                    fills.setdefault(course, []).append({"program": its["program"], "slot": slot})
        seen |= _build_course_info([course for course in fills if course not in seen])
        for course, its_programs in teaches(fills).items():
            taught_by[course] = [prog for prog in programs if prog in its_programs]
        # Each after the first slot it fills. One that a plan names itself stands there.
        for course in sorted(fills.keys() - set(order), reverse=True):
            order.insert(order.index(fills[course][0]["slot"]) + 1, course)

    result: list[dict[str, Any]] = [
        {
            "course_code": code,
            "course_name": " / ".join(names.get(code, {}).values())
            or seen[code].get("course_name", ""),
            "department": seen[code]["department"],
            "credit_hours": seen[code]["credit_hours"],
            "is_external": seen[code]["is_external"],
            "default_max": _get_max_section_size(
                seen[code]["credit_hours"],
                seen[code]["is_external"],
                seen[code]["department"],
                max_local_4cr,
                max_local_other,
                max_external,
            ),
            "programmes": [],
            "programme_limits": {},
            "slot_electives": slots.get(code, []),
            "fills": fills.get(code, []),
        }
        for code in order
    ]
    if programs is not None:
        limits = saved_limits(programs, order, sides=(side,))
        for entry in result:
            code = entry["course_code"]
            entry["programmes"] = taught_by[code]
            entry["programme_limits"] = {
                prog: limits[prog, code] for prog in taught_by[code] if (prog, code) in limits
            }
            of_slots = [
                limits[its["program"], its["slot"]]
                for its in entry["fills"]
                if (its["program"], its["slot"]) in limits
            ]
            entry["default_max"] = min(of_slots, default=entry["default_max"])
        return result

    # No programme on screen: Generate sizes every student by the lowest limit any programme
    # in scope declares (``lowest_declared_capacities`` over the programmes students belong
    # to). Show that same limit, so the panel's starting value is what the plan applies;
    # nothing is saved here. Where each department counts its own students with its own limit,
    # no one number is.
    from core.services.section_home_report import limits_apart

    programmes = programmes_with_students()
    lowest = lowest_declared_capacities(
        programmes, {code: {"course_code": code} for code in order}, sides=(side,)
    )
    rule = {entry["course_code"]: entry["default_max"] for entry in result}
    apart = limits_apart(programmes, rule, side=side)
    for entry in result:
        entry["programme_max"] = lowest.get(entry["course_code"])
        entry["limit_scope"] = "lowest_declared"
        if of_each := apart.get(entry["course_code"]):
            entry["limit_scope"] = "by_department"
            entry["department_limits"] = of_each
    return result


def programmes_with_students() -> list[str]:
    """The programmes with students: those the all-programmes plan and its panel size by."""
    from core.models import Student

    return sorted(
        {
            str(p)
            for p in Student.objects.values_list("program", flat=True).distinct()
            if str(p or "").strip()
        }
    )


def compute_section_plan(
    aggregate: Counter[str],
    max_local_4cr: int = DEFAULT_MAX_LOCAL_4CR,
    max_local_other: int = DEFAULT_MAX_LOCAL_OTHER,
    max_external: int = DEFAULT_MAX_EXTERNAL,
    course_overrides: dict[str, int] | None = None,
    programme_capacities: dict[str, int] | None = None,
    course_metadata: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Compute section demand from aggregate recommendation counts.

    Parameters
    ----------
    aggregate : Counter[str]
        Mapping of normalised course_code → number of students who need it.
    max_local_4cr : int
        Max section capacity for local-department courses with 4+ credits.
    max_local_other : int
        Max section capacity for local-department courses with <4 credits.
    max_external : int
        Max section capacity for external/service courses.
    course_overrides : dict[str, int] | None
        Optional per-course capacity overrides. Keys are normalised course codes,
        values are the custom max-per-section for that course.
    programme_capacities : dict[str, int] | None
        Optional per-course limits that programmes saved (``lowest_declared_capacities``).
        Keys are normalised course codes or planner course keys.
        Priority: course_overrides > programme_capacities > global rules.

    Returns
    -------
    list[dict]
        One entry per course with section breakdown, sorted by department + code.
    """
    if not aggregate:
        return []

    overrides = course_overrides or {}
    pr_caps = programme_capacities or {}
    course_metadata = course_metadata or {}
    course_codes = [
        str(course_metadata.get(code, {}).get("course_code") or code) for code in aggregate.keys()
    ]
    course_info = _build_course_info(course_codes)

    plan: list[dict[str, Any]] = []

    for course_key, total_students in aggregate.items():
        meta = course_metadata.get(course_key, {})
        code = str(meta.get("course_code") or course_key)
        ncode = normalize_code(code)
        # A copy: one code can name two courses, and each has its own name and hours.
        ci = dict(course_info[ncode])
        if meta.get("course_name"):
            ci["course_name"] = str(meta["course_name"])
        if meta.get("credit_hours"):
            ci["credit_hours"] = int(meta["credit_hours"])
        if meta.get("department"):
            ci["department"] = str(meta["department"])

        # 3-tier capacity resolution: override > programme > global rule
        if ncode in overrides:
            max_per_section = max(1, overrides[ncode])
        elif str(course_key) in pr_caps:
            max_per_section = max(1, pr_caps[str(course_key)])
        elif ncode in pr_caps:
            max_per_section = max(1, pr_caps[ncode])
        else:
            max_per_section = _get_max_section_size(
                ci["credit_hours"],
                ci["is_external"],
                ci["department"],
                max_local_4cr,
                max_local_other,
                max_external,
            )

        num_sections = max(1, math.ceil(total_students / max_per_section))
        avg_per_section = math.ceil(total_students / num_sections)
        fill_pct = percent_half_up(avg_per_section, max_per_section)

        if avg_per_section >= max_per_section:
            status = "full"
        elif avg_per_section < 10:
            status = "underfilled"
        else:
            status = ""

        plan.append(
            {
                "department": ci["department"],
                "course_key": str(course_key),
                "course_code": ncode,
                "course_name": ci.get("course_name", ""),
                "credit_hours": ci["credit_hours"],
                "is_external": ci["is_external"],
                "total_students": total_students,
                "num_sections": num_sections,
                "max_per_section": max_per_section,
                "avg_per_section": avg_per_section,
                "fill_percent": fill_pct,
                "status": status,
            }
        )

    plan.sort(key=lambda r: (r["department"], r["course_code"]))
    return plan


@dataclass(frozen=True)
class SizedCourses:
    """The sections of a plan's courses, and where each limit comes from."""

    rows: list[dict[str, Any]]
    #: course key -> ``rule``, ``programme``, ``slot`` or ``draft`` (``fold_slot_limits``).
    sources: dict[str, str]
    #: course code -> the slots it fills and their limit (``slot_declared_limits``).
    slots: dict[str, dict[str, Any]]


def size_courses(
    demand: Counter[str],
    metadata: Mapping[str, Mapping[str, Any]],
    picks: Iterable[tuple[str, str, str, int]],
    sizes: Sizes,
    *,
    programs: Iterable[str],
    sides: Collection[str],
) -> SizedCourses:
    """How many sections each course gets for these students: THE sizing of a plan.

    ``demand`` counts the students by course key, ``metadata`` has each one's ``course_facts``,
    ``picks`` the electives that fill a slot: (programme, slot, course, students). A limit is
    the lowest that one of ``programs`` saved for one of ``sides``, for the course or for the
    slot it fills, and else the rule for its department and hours.
    """
    overrides = dict(sizes.course_overrides)
    capacities = lowest_declared_capacities(programs, metadata, sides=sides)
    slots = slot_declared_limits(picks, overrides, sides=sides)
    sources = fold_slot_limits(capacities, metadata, slots, overrides)
    rows = compute_section_plan(
        demand,
        max_local_4cr=sizes.max_local_4cr,
        max_local_other=sizes.max_local_other,
        max_external=sizes.max_external,
        course_overrides=overrides,
        programme_capacities=capacities,
        course_metadata={key: dict(facts) for key, facts in metadata.items()},
    )
    return SizedCourses(rows, sources, slots)


def compute_plan_summary(plan: list[dict[str, Any]]) -> dict[str, Any]:
    """The totals of a section plan, whole and by department.

    The sections are the ones a timetable gets. Courses that never stand on one (projects,
    training, the 101 courses: ``off_timetable`` in their row) are added up apart.
    """
    return {
        **_totals([row for row in plan if not row.get("off_timetable")]),
        "off_timetable": _totals([row for row in plan if row.get("off_timetable")]),
    }


def _totals(plan: list[dict[str, Any]]) -> dict[str, Any]:
    total_courses = len(plan)
    total_sections = sum(r["num_sections"] for r in plan)
    total_students = sum(r["total_students"] for r in plan)
    # The mean fill, a half rounded up as every percent on the page is.
    fill_sum = sum(r["fill_percent"] for r in plan)
    avg_fill = (2 * fill_sum + total_courses) // (2 * total_courses) if total_courses else 0

    # Per-department breakdown
    dept_map: dict[str, dict[str, int]] = {}
    for row in plan:
        d = row["department"]
        if d not in dept_map:
            dept_map[d] = {"courses": 0, "sections": 0, "students": 0, "total_credits": 0}
        dept_map[d]["courses"] += 1
        dept_map[d]["sections"] += row["num_sections"]
        dept_map[d]["students"] += row["total_students"]
        dept_map[d]["total_credits"] += row["credit_hours"] * row["num_sections"]

    departments = [{"department": d, **v} for d, v in sorted(dept_map.items())]

    return {
        "total_courses": total_courses,
        "total_sections": total_sections,
        "total_students": total_students,
        "avg_fill_percent": avg_fill,
        "departments": departments,
    }
