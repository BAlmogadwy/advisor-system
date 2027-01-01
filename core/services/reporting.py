import time
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Unpack

from core.models import ProgrammeRequirement, Student, StudentCourse
from core.services.course_identity import planner_course_key
from core.services.elective_slots import (
    add_unpublished_slots,
    courses_open_to_student,
    leave_out_unfillable_slots,
    match_slots_to_courses,
)
from core.services.elective_validation import ElectiveMappingError, ElectiveSelection
from core.services.recommender_batch import (
    BatchOptions,
    batch_recommend,
    batch_recommend_multi_program,
)
from core.services.student_helpers import is_elective_slot, normalize_code
from core.services.student_sections import cohort_of_student_section
from core.services.term_electives import stamp

_aggregate_cache: dict[tuple, tuple[float, tuple[int, "Counter[str]"]]] = {}
_AGGREGATE_CACHE_TTL = 300  # 5 minutes


@dataclass(frozen=True)
class StudentDemand:
    """One student's next-term courses, with the programme they are planned in."""

    student_id: int
    program: str
    courses: tuple[str, ...]


@dataclass
class ElectiveTrace:
    """What elective resolution did with each placeholder slot it met.

    ``picks[(programme, slot, course)]`` counts the students whose slot became
    that real course; ``dropped[(programme, slot, reason)]`` counts the slot
    demands that became no course at all, and why (``not_published``,
    ``invalid_mapping``, ``no_eligible_course``, ``courses_exhausted`` when the
    student's other slots took every course it offers, ``no_term_scope``).
    ``slot_of[student][course]`` is the slot that course fills for the student.
    """

    picks: Counter[tuple[str, str, str]] = field(default_factory=Counter)
    dropped: Counter[tuple[str, str, str]] = field(default_factory=Counter)
    slot_of: dict[int, dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class PlanningDemand:
    """Everything Section Planning sizes ONE section from, per student (electives resolved).

    ``section`` is ``"M"`` or ``"F"``: every student in ``students`` is of it.
    ``no_section`` counts the students in scope with no recorded section: they
    are in neither section's plan, never assumed to be of one.
    ``left_students`` counts those of this section (or of none) who will not come
    (``counts_as_demand``).
    """

    section: str
    students: tuple[StudentDemand, ...]
    no_section: int = 0
    left_students: int = 0
    #: (programme, slot, course, students): a resolved elective and the slot it fills.
    elective_picks: tuple[tuple[str, str, str, int], ...] = ()
    #: (programme, slot, reason, students): slot demand that became no course.
    dropped_slots: tuple[tuple[str, str, str, int], ...] = ()
    #: student -> the courses that fill a slot of theirs, and which one (``ElectiveTrace``).
    slot_of: Mapping[int, Mapping[str, str]] = field(default_factory=dict, compare=False)


_planning_cache: dict[tuple, tuple[float, PlanningDemand]] = {}


def clear_aggregate_cache() -> None:
    """Clear cached aggregate recommendation counts."""
    _aggregate_cache.clear()
    _planning_cache.clear()


#: The two sections (campuses) a plan is made for, as ``Student.section`` records them.
PLANNING_SECTIONS = ("M", "F")

#: How the registrar's status of a student who will not come back begins: dismissed,
#: withdrawn for good, admission cancelled, graduated.
_LEFT_STATUSES = (
    "DISMISSED",
    "FINAL WITHDRAWN",
    "CANCEL ADMISSION",
    "GRADUATED",
    "BACHELOR OF",
)


def counts_as_demand(status: object) -> bool:
    """Will this student come, so that courses, sections and seats are planned for them?

    Everybody does but those who left (``_LEFT_STATUSES``): a student on leave, one
    with a warning, and one whose status is empty or not known here.
    """
    return not " ".join(str(status or "").upper().split()).startswith(_LEFT_STATUSES)


def build_planning_demand(
    year: int, semester: int, program: str | None = None, *, section: str
) -> PlanningDemand:
    """Per-student demand of ONE section, for one programme or for every programme.

    The department plans the male section (``"M"``) and the female section
    (``"F"``) apart, never together. Only the chosen section's students are
    recommended and have their elective placeholders resolved (as
    ``build_aggregate_counts`` does), so a student of the other section never
    changes this demand, not even which elective a slot's students are spread
    across; the timetable builder plans a section from its students alone too.
    Students with no recorded section, and those who left, are only counted.
    """
    if section not in PLANNING_SECTIONS:
        raise ValueError(f"section must be one of {PLANNING_SECTIONS}, not {section!r}")
    program = str(program).strip() if program else None
    cache_key = (int(year), int(semester), program or "", section, stamp(year, semester))
    cached = _planning_cache.get(cache_key)
    if cached and (time.time() - cached[0]) < _AGGREGATE_CACHE_TTL:
        return cached[1]

    rows = Student.objects.all()
    if program:
        rows = rows.filter(program=program)
    scope: list[tuple[int, str | None]] = []
    no_section = left_students = 0
    for sid, prog, recorded, status in rows.values_list(
        "student_id", "program", "section", "status"
    ).order_by("student_id"):
        cohort = cohort_of_student_section(recorded)
        if cohort and cohort != section:
            continue
        if not counts_as_demand(status):
            left_students += 1
        elif cohort:
            scope.append((sid, prog))
        else:
            no_section += 1
    student_ids = [int(sid) for sid, _prog in scope]

    recommend = _recommender(program, year, semester)
    trace = ElectiveTrace()
    all_recs = resolve_elective_recommendations(
        recommend(student_ids),
        year=year,
        semester=semester,
        program=program,
        trace=trace,
        recommend_again=recommend,
    )

    students = []
    for sid, prog in scope:
        courses = tuple(
            code for code in (normalize_code(c) for c in all_recs.get(int(sid), [])) if code
        )
        students.append(
            StudentDemand(student_id=int(sid), program=str(program or prog or ""), courses=courses)
        )
    demand = PlanningDemand(
        section=section,
        students=tuple(students),
        no_section=no_section,
        left_students=left_students,
        elective_picks=tuple(
            (prog, slot, course, n) for (prog, slot, course), n in sorted(trace.picks.items())
        ),
        dropped_slots=tuple(
            (prog, slot, reason, n) for (prog, slot, reason), n in sorted(trace.dropped.items())
        ),
        slot_of=trace.slot_of,
    )
    _planning_cache[cache_key] = (time.time(), demand)
    if len(_planning_cache) > 20:
        oldest = min(_planning_cache, key=lambda k: _planning_cache[k][0])
        del _planning_cache[oldest]
    return demand


def get_student_ids(
    program: str | list[str] | None = None,
    section: str | None = None,
    *,
    demand_only: bool = False,
) -> list[int]:
    """The students of a programme (or several), of one section when one is given.

    A student's section is read as ``cohort_of_student_section`` reads it,
    trimmed and in either case (" f " is F), so the timetable builder plans a
    section from exactly the students Section Planning counts in it.

    A list or report names everybody; ``demand_only`` leaves out the students who
    left, for whoever counts seats (``counts_as_demand``).
    """
    qs = Student.objects.all()
    if program:
        if isinstance(program, list):
            qs = qs.filter(program__in=program)
        else:
            qs = qs.filter(program=program)
    if section or demand_only:
        # Read in Python: SQL TRIM strips spaces only, str.strip() every blank.
        wanted = str(section or "").strip().upper()
        return [
            sid
            for sid, recorded, status in qs.values_list("student_id", "section", "status")
            if (not section or str(recorded or "").strip().upper() == wanted)
            and (not demand_only or counts_as_demand(status))
        ]
    return list(qs.values_list("student_id", flat=True))


def build_aggregate_counts(
    year: int,
    semester: int,
    program: str | list[str] | None = None,
    section: str | None = None,
    *,
    resolve_electives: bool = False,
    strict_passed_only: bool = False,
    unpublished_by_name: bool = False,
) -> tuple[int, Counter[str]]:
    """How many students are recommended each course.

    ``resolve_electives`` counts an elective as the course it becomes, and with
    ``unpublished_by_name`` the ones nothing is published for are counted by their own code.
    """
    # Normalize comma-separated program string into a list
    if isinstance(program, str) and "," in program:
        program = [p.strip() for p in program.split(",") if p.strip()]
    # Single-item list → unwrap to string for efficiency
    if isinstance(program, list) and len(program) == 1:
        program = program[0]

    # Normalize program for cache key (lists are not hashable)
    prog_key = tuple(program) if isinstance(program, list) else (str(program),)
    cache_key = (
        year,
        semester,
        prog_key,
        str(section),
        bool(resolve_electives),
        bool(strict_passed_only),
        bool(unpublished_by_name),
        stamp(year, semester),
    )
    cached = _aggregate_cache.get(cache_key)
    if cached and (time.time() - cached[0]) < _AGGREGATE_CACHE_TTL:
        return cached[1]

    student_ids = get_student_ids(program=program, section=section, demand_only=True)
    aggregate: Counter[str] = Counter()

    # Batch recommender — single program or multi-program
    recommend = _recommender(program, year, semester, strict_passed_only=strict_passed_only)
    all_recs = recommend(student_ids)

    if resolve_electives:
        all_recs = resolve_elective_recommendations(
            all_recs,
            year=year,
            semester=semester,
            program=program,
            strict_passed_only=strict_passed_only,
            recommend_again=recommend,
            unpublished_by_name=unpublished_by_name,
        )

    for recs in all_recs.values():
        aggregate.update(recs)

    result = (len(student_ids), aggregate)
    _aggregate_cache[cache_key] = (time.time(), result)
    # Cap cache size to prevent unbounded memory growth
    if len(_aggregate_cache) > 20:
        oldest = min(_aggregate_cache, key=lambda k: _aggregate_cache[k][0])
        del _aggregate_cache[oldest]
    return result


def build_course_identity_aggregate_counts(
    year: int,
    semester: int,
    program: str | list[str] | None = None,
    section: str | None = None,
    *,
    resolve_electives: bool = False,
) -> tuple[int, Counter[str], dict[str, dict[str, object]]]:
    """Build recommendation counts keyed by planner course identity.

    The public course code is not always unique across plans. Section/timetable
    planning needs to keep same-code courses with different plan names separate,
    while still displaying the registrar-facing code.
    """
    if isinstance(program, str) and "," in program:
        program = [p.strip() for p in program.split(",") if p.strip()]
    if isinstance(program, list) and len(program) == 1:
        program = program[0]

    student_ids = get_student_ids(program=program, section=section, demand_only=True)
    if not student_ids:
        return 0, Counter(), {}

    student_programs = {
        int(sid): str(prog)
        for sid, prog in Student.objects.filter(student_id__in=student_ids).values_list(
            "student_id", "program"
        )
        if prog
    }

    recommend = _recommender(program, year, semester)
    all_recs = recommend(student_ids)
    if program and isinstance(program, str):
        programmes = [program]
    elif isinstance(program, list):
        programmes = list(program)
    else:
        programmes = sorted(set(student_programs.values()))

    if resolve_electives:
        all_recs = resolve_elective_recommendations(
            all_recs,
            year=year,
            semester=semester,
            program=program,
            recommend_again=recommend,
        )

    requirement_meta: dict[str, dict[str, dict[str, object]]] = {}
    if programmes:
        for row in ProgrammeRequirement.objects.filter(program__in=programmes).values(
            "program",
            "course_code",
            "course_name",
            "credit_hours",
        ):
            prog = str(row.get("program") or "")
            code = normalize_code(row.get("course_code"))
            if not prog or not code:
                continue
            requirement_meta.setdefault(prog, {})[code] = {
                "course_code": code,
                "course_name": str(row.get("course_name") or "").strip(),
                "credit_hours": row.get("credit_hours") or 3,
                "department": "".join(ch for ch in code if ch.isalpha()),
            }

    aggregate: Counter[str] = Counter()
    course_metadata: dict[str, dict[str, object]] = {}

    for sid, recs in all_recs.items():
        student_program = program if isinstance(program, str) else student_programs.get(int(sid))
        program_meta = requirement_meta.get(str(student_program), {})
        for code in recs:
            ncode = normalize_code(code)
            if not ncode:
                continue
            meta = dict(program_meta.get(ncode, {}))
            if not meta:
                meta = {
                    "course_code": ncode,
                    "course_name": "",
                    "credit_hours": 3,
                    "department": "".join(ch for ch in ncode if ch.isalpha()),
                }
            key = planner_course_key(ncode, meta.get("course_name"))
            meta["course_key"] = key
            course_metadata.setdefault(key, meta)
            aggregate[key] += 1

    return len(student_ids), aggregate, course_metadata


def _recommender(
    program: str | list[str] | None, year: int, semester: int, **mode: Unpack[BatchOptions]
) -> Callable[..., dict[int, list[str]]]:
    """The batch recommender of one programme, or of each student's own one."""

    def recommend(student_ids: list[int], **more: Unpack[BatchOptions]) -> dict[int, list[str]]:
        options: BatchOptions = {**mode, **more}
        if program and isinstance(program, str):
            return batch_recommend(student_ids, program, year, semester, **options)
        return batch_recommend_multi_program(student_ids, year, semester, **options)

    return recommend


def recommend_named_courses(
    student_ids: list[int],
    program: str | None,
    year: int,
    semester: int,
    *,
    strict_passed_only: bool = False,
) -> dict[int, list[str]]:
    """What many students are recommended, for a screen or a file that lists it.

    Each elective is the course it becomes (``resolve_elective_recommendations``); one nothing is
    published for this term keeps its own code. ``program`` may name several, with commas.
    """
    programmes = [one.strip() for one in str(program or "").split(",") if one.strip()]
    scope = programmes[0] if len(programmes) == 1 else programmes or None
    recommend = _recommender(scope, year, semester, strict_passed_only=strict_passed_only)
    return resolve_elective_recommendations(
        recommend(student_ids),
        year=year,
        semester=semester,
        program=scope,
        strict_passed_only=strict_passed_only,
        recommend_again=recommend,
        unpublished_by_name=True,
    )


def resolve_elective_recommendations(
    all_recs: dict[int, list[str]],
    *,
    year: int,
    semester: int,
    program: str | list[str] | None,
    strict_passed_only: bool = False,
    trace: ElectiveTrace | None = None,
    recommend_again: Callable[..., Mapping[int, list[str]]] | None = None,
    unpublished_by_name: bool = False,
) -> dict[int, list[str]]:
    """Replace mapped elective placeholders with eligible real electives.

    The batch recommender intentionally emits plan placeholders such as DS2.
    Section planning needs the deliverable course demand instead, so it uses
    the term's mapping to expand DS2 into courses such as DS485. Each side has a
    mapping of its own, and a student gets the courses of theirs.

    Every slot gets a course of its own, never one the student has passed, is
    taking now or is already recommended. A slot no course can fill is dropped.

    ``recommend_again`` is the recommender ``all_recs`` came from. Whoever
    recommends and resolves passes it, so that a dropped slot leaves its hours
    to the next course the student can take (``leave_out_unfillable_slots``).

    ``unpublished_by_name`` is for a timetable draft and a count of a student's
    hours, where a slot may stand under its own name: the slots nothing valid is
    published for come back after the courses, while they fit the term's hours
    (``add_unpublished_slots``). The courses are the same with and without it.

    Pass ``trace`` to learn which slot each resolved elective fills and which
    slot demands were dropped (see ``ElectiveTrace``); the result is the same.
    """
    if not all_recs:
        return all_recs

    student_ids = list(all_recs.keys())
    student_programs: dict[int, str] = {}
    student_cohorts: dict[int, str | None] = {}
    student_credits: dict[int, tuple[int, int]] = {}
    for sid, prog, section, earned, registered in Student.objects.filter(
        student_id__in=student_ids
    ).values_list(
        "student_id",
        "program",
        "section",
        "total_earned_credits",
        "current_registered_credits",
    ):
        sid_int = int(sid)
        if prog:
            student_programs[sid_int] = str(prog)
        student_cohorts[sid_int] = cohort_of_student_section(section)
        student_credits[sid_int] = (int(earned or 0), int(registered or 0))

    if isinstance(program, str):
        programmes = [program]
    elif isinstance(program, list):
        programmes = list(program)
    else:
        programmes = sorted(set(student_programs.values()))

    if not programmes:
        return all_recs

    sides = sorted({student_cohorts.get(int(sid)) or "" for sid in student_ids})
    selections: dict[tuple[str, str], ElectiveSelection] = {}
    unscoped_ordinary = {}
    for programme in programmes:
        try:
            first = ElectiveSelection(programme, str(year), semester, side=sides[0])
            selections[first.program, first.side] = first
            for side in sides[1:]:
                selections[first.program, side] = first.for_side(side)
        except ElectiveMappingError:
            # Ordinary plan recommendations also run before a planning term has
            # been chosen (the recommender uses semester=0 for that case). Their
            # validity does not depend on an elective publication. Keep only
            # unambiguous, declared ordinary courses; a placeholder or standalone
            # catalogue option still needs a valid year/term to be actionable.
            requirements = defaultdict(list)
            for row in ProgrammeRequirement.objects.values("program", "course_code", "type"):
                if normalize_code(row["program"]) == normalize_code(programme):
                    requirements[normalize_code(row["course_code"])].append(row)
            unscoped_ordinary[normalize_code(programme)] = {
                code
                for code, rows in requirements.items()
                if code and len(rows) == 1 and not is_elective_slot(rows[0]["type"])
            }

    passed: dict[int, set[str]] = defaultdict(set)
    studying: dict[int, set[str]] = defaultdict(set)
    # Values, not objects: these are all the courses of all the students asked for.
    for sid, code, status in StudentCourse.objects.filter(student_id__in=student_ids).values_list(
        "student_id", "course__course_code", "status"
    ):
        if status == "passed":
            passed[int(sid)].add(normalize_code(code))
        elif status == "studying":
            studying[int(sid)].add(normalize_code(code))

    def programme_of(sid: int) -> str:
        return str((program if isinstance(program, str) else student_programs.get(int(sid))) or "")

    def is_ordinary(selection: ElectiveSelection, code: str) -> bool:
        requirement, _ = selection.requirement(code)
        return (
            requirement is None
            and code not in selection.mappings
            and len(selection.requirements.get(code, [])) <= 1
        )

    def read_slots(sid: int, recs: list[str]) -> tuple[dict[str, list[str]], dict[str, str]]:
        """The courses each slot of one list could become, and why a slot can become none."""
        programme = normalize_code(programme_of(sid))
        selection = selections.get((programme, student_cohorts.get(int(sid)) or ""))
        codes = {normalize_code(code) for code in recs}
        if selection is None:
            unscoped = codes - unscoped_ordinary.get(programme, set())
            return {}, dict.fromkeys(unscoped, "no_term_scope")

        slots = {code for code in codes if not is_ordinary(selection, code)}
        earned, registered = student_credits.get(int(sid), (0, 0))
        eligible: dict[str, list[str]] = {}
        dropped: dict[str, str] = {}
        for slot in slots:
            # A placeholder with no valid current publication cannot become a
            # concrete recommendation, even if an old mapping still exists.
            status, electives, _ = selection.resolve(slot)
            if status != "READY":
                dropped[slot] = status.lower()
                continue
            eligible[slot] = courses_open_to_student(
                electives,
                passed.get(int(sid), set()),
                studying.get(int(sid), set()),
                on_the_list=codes - slots,
                strict_passed_only=strict_passed_only,
                earned_credits=earned,
                registered_credits=registered,
            )
        for slot in eligible.keys() - match_slots_to_courses(eligible).keys():
            dropped[slot] = "courses_exhausted" if eligible[slot] else "no_eligible_course"
        return eligible, dropped

    # Settle first which slots each student's list keeps, then give the courses
    # out in one pass: the spread over a slot's courses counts only the demand
    # that stays.
    eligible_courses: dict[int, dict[str, list[str]]] = {}

    def unfilled(recs_by_student: dict[int, list[str]]) -> dict[int, dict[str, str]]:
        reasons: dict[int, dict[str, str]] = {}
        for sid, recs in recs_by_student.items():
            eligible_courses[sid], reasons[sid] = read_slots(sid, recs)
        return reasons

    settled = dict(all_recs)
    recommend = recommend_again or (lambda _student_ids, **_options: all_recs)
    dropped_slots = leave_out_unfillable_slots(settled, unfilled, recommend)
    if unpublished_by_name:
        add_unpublished_slots(settled, dropped_slots, recommend)

    # In the order of the student numbers, and counted for each programme and
    # section on its own: a student's courses depend neither on the order the
    # students come in nor on who else is planned in the same run.
    picks_of: dict[int, dict[str, str]] = {}
    assignment_count: Counter[tuple[str, str | None, str]] = Counter()
    for sid in sorted(settled):
        label, cohort = programme_of(sid), student_cohorts.get(sid)
        # Least-used course first, so a slot's students spread over its courses.
        picks = match_slots_to_courses(
            {
                slot: sorted(courses, key=lambda c: (assignment_count[label, cohort, c], c))
                for slot, courses in eligible_courses[sid].items()
            }
        )
        assignment_count.update((label, cohort, course) for course in picks.values())
        picks_of[sid] = picks
        if trace is not None:
            trace.slot_of[sid] = {course: slot for slot, course in picks.items()}
            trace.picks.update((label, slot, course) for slot, course in picks.items())
            trace.dropped.update(
                (label, slot, reason) for slot, reason in dropped_slots.get(sid, {}).items()
            )

    return {
        sid: [picks_of[sid].get(normalize_code(code), code) for code in recs]
        for sid, recs in settled.items()
    }
