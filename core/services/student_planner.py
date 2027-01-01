"""Timetable alternatives for a student to choose between.

The scheduling is not here. `planner_builder.build_plans` does that, and this module
calls it with the same arguments `build_my_timetable` already uses — identity clamped
to the caller, cohort resolved strictly, credits read from the programme rather than
accepted from a client. What changes is the ending.

`build_my_timetable` closes with `max(options, key=scheduled)`: it considers nine
alternatives and reports one. That is right for a chat answer, where a list of nine
timetables is unreadable. It is wrong for a screen whose entire purpose is the student
comparing alternatives and picking the one that suits them — the nine already exist and
are thrown away one line before the return.

So this module keeps them, removes the duplicates the builder cannot avoid producing,
and attaches the few facts a person needs to tell one from another. It computes nothing
academic: days, earliest and latest come from the meetings the builder already returned,
which is arithmetic over its output, not a second opinion about scheduling.

A class held online says so, and is no day on campus (`student_plan.is_online`).

Deliberately absent, because the data cannot honestly support them: gaps between
classes, rooms and buildings, lecture-versus-laboratory labels, and any statement about
seats. A screen that ranks timetables by a number the student did not ask for is also
absent — the ordering here is stable, not a recommendation.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Any

from core.models import ProgrammeRequirement, Student
from core.services import real_sections
from core.services.recommender import recommend_next_courses
from core.services.student_helpers import normalize_code
from core.services.student_plan import current_courses_will_be_done, online_meetings
from core.services.student_sections import (
    UnknownStudentGender,
    get_student_term_baseline,
    programme_course_credits,
    section_is_available_to_student,
    student_gender_strict,
)
from core.services.timetable_snapshots import Snapshot
from core.services.virtual_advisor_capabilities import _translate_unplaced

#: A course with no credit hours recorded still has to be given a weight, or the
#: builder's credit cap becomes meaningless. Matches the value the chat capability
#: already uses, so the two paths cannot disagree about the same student. It stands
#: in only for a course no source knows the hours of: a held course outside the
#: plan is priced from the catalogue first (`kept_course_credits`). For a held course
#: the guess errs towards a fuller week, so a proposal never promises room the
#: student may not have; the staff planner counts such a course as 0.
DEFAULT_CREDITS = 3

#: The domain name for the retain-or-rebuild choice. Four names existed for it —
#: `keep_registered` in the solver, `mode: keep|ignore` at the staff HTTP boundary,
#: `keep_current_sections` in the tool schema, `keep_current` here — and a toggle
#: whose name changes at every layer is one refactor away from the UI and the
#: executor disagreeing about which way it points.
KEEP_CURRENT_SECTIONS = "keep_current_sections"

#: Sunday-first, which is how the week reads here.
DAY_ORDER = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")


#: Why no plan can be opened at all, in Arabic and in English.
NO_SIDE_ON_FILE = (
    "تعذّر تحديد شطر الدراسة (طلاب أو طالبات) من بيانات ملفك، ولا يمكن "
    "افتراضه. راجع القسم الأكاديمي لتحديث بياناتك.",
    "Your file does not say whether you study with the men or with the women, and it cannot be"
    " assumed. Please ask the academic department to update your data.",
)


class SaidOnAPage(Exception):
    """A refusal that a page prints as it is, in the language of the reader (`words`: English
    first). `str()` is the Arabic sentence: the planner's own script has its words for both.
    """

    def __init__(self, arabic: str, english: str = "") -> None:
        super().__init__(arabic)
        self.words = (english or arabic, arabic)


class PlannerUnavailable(SaidOnAPage):
    """The request cannot be answered, and guessing would be worse than refusing."""


@dataclass(frozen=True)
class PlannerRequest:
    """Everything the builder needs, all of it derived server-side.

    Frozen, and holding no client-supplied academic input on purpose: a caller may
    say WHICH courses to try, and nothing else. Credits, cohort, baseline and the
    recommendation come from the student's own record.
    """

    student_id: int
    year: int
    term: int
    # Soft candidates: the builder may omit these when they do not fit.  This
    # historical field used to be the only course list despite its hard-sounding
    # name, so changing its meaning would silently make every recommendation a
    # hard constraint for existing callers.
    must_include: tuple[str, ...] = ()
    # True hard requirements.  Every returned alternative must contain each of
    # these courses (or retain it from the baseline in keep-current mode).
    required_courses: tuple[str, ...] = ()
    keep_current_sections: bool = True
    max_credits: int = 0
    #: Exact total credits for the complete returned timetable. ``None`` means
    #: no exact target; unlike ``max_credits`` this is not a ceiling. In
    #: keep-current mode the retained baseline counts toward this total.
    target_credits: int | None = None
    # Draft-backed screens already materialise the recommendation into
    # ``course_codes`` when the workspace is created.  They set this to False so
    # removing a recommended course on screen really removes it; callers that ask
    # the service to fill an otherwise partial request may keep the historical
    # behaviour by leaving it True.
    include_recommendations: bool = True
    #: {"AI221": 4213} — courses whose section the student pinned. A course absent
    #: from here is one the planner chooses freely, which is the default and the
    #: common case.
    fixed_sections: tuple[tuple[str, int], ...] = ()
    #: Server-only evaluation seam. ``None`` loads the student's stored term
    #: snapshot as usual; a tuple (including an empty tuple) is the exact
    #: read-only baseline the caller wants the canonical Planner adapter to
    #: evaluate.  This is used by course-replacement certification after removing
    #: one current course in memory.  No HTTP/client field maps to it.
    baseline_override: tuple[dict[str, Any], ...] | None = None
    #: Server-only credit evidence for a concrete course that is not itself a
    #: programme-requirement row (for example an approved elective choice). The
    #: ordinary planner continues to derive every credit value from the programme.
    course_credits_override: tuple[tuple[str, int], ...] = ()
    #: Server-only proof mode. When true, a section with missing, partial, or
    #: malformed meeting data is unavailable rather than appearing clash-free.
    require_complete_meetings: bool = False
    #: Courses the student holds and lets the planner place again (keep-current mode).
    #: Each is in every alternative: moving a course is not permission to lose it. It
    #: needs no place in the programme plan, because the registration itself says the
    #: student takes it, and it is priced as every held course is. Its own rows must NOT
    #: be in ``baseline_override``: a row there is busy time, and the course would clash
    #: with the hours it holds today.
    held_to_place: tuple[str, ...] = ()
    #: The sections the student holds of those courses. They stay among the course's
    #: options whatever programme the department put the section down for, so "any
    #: section" can always answer "the one you have".
    held_section_ids: tuple[int, ...] = ()
    #: Whether to say which change of section would let in a course that is left out
    #: (`planner_swaps`). It is only said: a course that stays put stays put here too.
    suggest_swaps: bool = False
    #: The sections no timetable takes the student into: full ones, as far as the college's page
    #: says. The caller keeps any section the student chose or is registered in out of it.
    without_section_ids: tuple[int, ...] = ()
    #: A course to have in every alternative this once, because the student tries a change for
    #: it. They can still do without it: where ``suggest_swaps`` says which course another one
    #: fits instead of, this is one of them like any other new course.
    tried_course: str = ""


def run_solver(
    *,
    year: str,
    term: str,
    shortlist: list[dict[str, Any]],
    baseline: list[dict[str, Any]],
    keep_current_sections: bool,
    max_credits: int,
    target_credits: int | None = None,
    gender: str,
    program: str | None = None,
    require_complete_meetings: bool = False,
    held_section_ids: tuple[int, ...] = (),
    suggest_swaps: bool = False,
    without_section_ids: tuple[int, ...] = (),
) -> dict[str, Any]:
    """THE one place student-facing code reaches the solver.

    Public, and called by the chat capability as well as by this module. It was
    private, which meant the capability could not use it and duplicated the whole
    call instead — two functions each commented as the sole translation point.

    Two vocabularies meet here and nowhere else. `keep_current_sections` is the
    domain name — what the student is choosing, and what the toggle, the tool
    schema and the draft all call it. `keep_registered` is the solver's own
    parameter, and it is deliberately not renamed there: read aloud it sounds like
    "keep it registered", which in a product that never registers anything is
    exactly the wrong thing to imply.

    The dead levers are pinned shut here too, so no caller has to remember them.
    """
    # Imported HERE, not at module scope. A module-level `from … import build_plans`
    # binds the name once, so patching `planner_builder.build_plans` — which is what
    # the existing tests do, at the real boundary — would silently miss this call.
    from core.services.planner_builder import build_plans

    return build_plans(
        year=year,
        term=term,
        shortlist=shortlist,
        baseline=baseline,
        keep_registered=keep_current_sections,
        suggest_swaps=suggest_swaps,
        strict_per_course=False,  # unusable on real data: returns scheduled=0
        # Shut, although the numbers are here now. It would also throw out a full section the
        # student chose, believe a number of any age, and weigh free seats against the days and
        # hours of the week. The planner names the full sections to do without itself.
        consider_capacity=False,
        without_section_ids=without_section_ids,
        max_credits=int(max_credits or 0),
        target_credits=target_credits,
        gender=gender,
        program=program,
        require_complete_meetings=require_complete_meetings,
        held_section_ids=set(held_section_ids),
    )


def _permitted_course_credits(
    program: str, *, side: str, academic_year: str = "", term: int | str = ""
) -> dict[str, int]:
    """Real plan courses and the validated elective choices of one side for one planning term."""
    from core.services.elective_validation import ElectiveMappingError, ElectiveSelection
    from core.services.planner_drafts import planning_term
    from core.services.student_helpers import is_elective_slot

    if not academic_year or not term:
        default_year, default_term = planning_term()
        academic_year = academic_year or default_year
        term = term or default_term
    try:
        selection = ElectiveSelection(program, academic_year, term, side=side)
    except ElectiveMappingError:
        return {}
    permitted = {
        code: int(rows[0]["credit_hours"] or 0)
        for code, rows in selection.requirements.items()
        if len(rows) == 1 and code and not is_elective_slot(rows[0]["type"])
    }
    for code, rows in selection.requirements.items():
        if len(rows) != 1 or not is_elective_slot(rows[0]["type"]):
            continue
        _status, options, _problems = selection.resolve(code)
        permitted.update({option["course_code"]: int(option["credit_hours"]) for option in options})
    return permitted


def permitted_course_codes(
    program: str, *, side: str, academic_year: str = "", term: int | str = ""
) -> set[str]:
    return set(
        _permitted_course_credits(program, side=side, academic_year=academic_year, term=term)
    )


def _course_credits(program: str) -> dict[str, int]:
    """The programme plan's hours. A held course outside the plan is not here:
    `kept_course_credits` prices it."""
    return {
        normalize_code(r["course_code"]): int(r["credit_hours"] or 0)
        for r in ProgrammeRequirement.objects.filter(program__iexact=program).values(
            "course_code", "credit_hours"
        )
        if normalize_code(r["course_code"])
    }


def kept_course_credits(program: str, course_codes: Iterable[object]) -> dict[str, int]:
    """What the planner counts for each course the student already holds.

    The lookup for a held course. The adapter below and the chat's timetable proposal
    (``build_timetable_proposal``) both read it, so they cannot price one registration
    two ways, and both agree with the staff planner, whose registered total is the sum
    of the baseline rows' ``credits``: `student_sections.programme_course_credits` is
    what gives those rows their hours (the plan, then the programme's elective
    catalogue, then the course table).

    The plan alone is not enough. A course taken against an elective row, or a
    general-studies elective, is in no plan, and the plan-only table this replaces
    counted each of those as DEFAULT_CREDITS, usually 3 for a 2-hour course.

    Every course asked for is in the result and none is 0: a course no source knows
    the hours of counts DEFAULT_CREDITS, which is also what a plan row recording 0
    hours gets, as everywhere else in the adapter.
    """
    return {
        code: hours if hours > 0 else DEFAULT_CREDITS
        for code, hours in programme_course_credits(program, course_codes).items()
    }


def _credit_for(code: str, credits: dict[str, int]) -> int:
    """Return the same non-zero course weight everywhere in the adapter."""
    recorded = int(credits.get(normalize_code(code), 0) or 0)
    return recorded if recorded > 0 else DEFAULT_CREDITS


def _baseline_mappings(baseline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse the baseline's one-row-per-meeting shape into exact sections.

    ``planner_builder`` deliberately treats the baseline only as occupied time.  A
    student-facing alternative, however, must show the sections that make those
    times occupied.  Group by the real section id (with a defensive course/label
    fallback for old imported rows) and retain only timetable facts; room,
    instructor and registration metadata do not belong in an alternative.
    """
    grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
    meeting_keys: dict[tuple[Any, ...], set[tuple[str, str, str]]] = {}

    for row in baseline:
        code = normalize_code(row.get("course_code") or row.get("course_key") or "")
        if not code:
            continue
        section = str(row.get("section") or "").strip()
        section_id = row.get("term_section_id")
        identity = (
            ("id", int(section_id))
            if section_id not in (None, "")
            else ("label", code, section.casefold())
        )
        if identity not in grouped:
            grouped[identity] = {
                "course_code": code,
                "course_key": code,
                "course_number": str(row.get("course_number") or ""),
                "section": section,
                "term_section_id": int(section_id) if section_id not in (None, "") else None,
                "meetings": [],
                "source": "current",
            }
            meeting_keys[identity] = set()

        day = str(row.get("day") or "").strip()
        start = str(row.get("start_time") or "").strip()
        end = str(row.get("end_time") or "").strip()
        # A baseline row with blank time fields represents a section for which no
        # meeting is recorded; it is not itself a blank meeting.
        if not (day and start and end):
            continue
        meeting_key = (day, start, end)
        if meeting_key in meeting_keys[identity]:
            continue
        meeting_keys[identity].add(meeting_key)
        grouped[identity]["meetings"].append({"day": day, "start_time": start, "end_time": end})

    return list(grouped.values())


def _distinct_course_count(mappings: list[dict[str, Any]]) -> int:
    return len(
        {
            normalize_code(mapping.get("course_code") or mapping.get("course_key") or "")
            for mapping in mappings
            if normalize_code(mapping.get("course_code") or mapping.get("course_key") or "")
        }
    )


def _distinct_credit_hours(mappings: list[dict[str, Any]], credits: dict[str, int]) -> int:
    codes = {
        normalize_code(mapping.get("course_code") or mapping.get("course_key") or "")
        for mapping in mappings
        if normalize_code(mapping.get("course_code") or mapping.get("course_key") or "")
    }
    return sum(_credit_for(code, credits) for code in codes)


def _option_signature(option: dict[str, Any]) -> tuple[int, ...]:
    """What makes two timetables the same timetable.

    The builder runs three methods and takes the top three from each, with the
    duplicate check scoped to a single method — so the same timetable can come back
    up to three times. The section ids it chose are the identity; everything else in
    the payload is derived from them.
    """
    ids = [
        int(m.get("term_section_id"))
        for m in (option.get("mappings") or [])
        if m.get("term_section_id") is not None
    ]
    return tuple(sorted(ids))


def _meeting_rows(
    option: dict[str, Any], credits: dict[str, int], online: Collection[tuple[int, str, str]]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for mapping in option.get("mappings") or []:
        code = str(mapping.get("course_code") or "")
        for meeting in mapping.get("meetings") or []:
            day = str(meeting.get("day") or "").strip().upper()[:3]
            start = str(meeting.get("start_time") or "")
            rows.append(
                {
                    "course_code": code,
                    "section": mapping.get("section"),
                    "credits": _credit_for(code, credits),
                    "day": day,
                    "start": start,
                    "end": str(meeting.get("end_time") or ""),
                    "online": (mapping.get("term_section_id"), day, start) in online,
                    "source": ("current" if mapping.get("source") == "current" else "proposed"),
                }
            )
    rows.sort(key=lambda r: (DAY_ORDER.index(r["day"]) if r["day"] in DAY_ORDER else 9, r["start"]))
    return rows


def _comparison(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The handful of facts that let a person tell two timetables apart.

    Arithmetic over meetings the builder already returned — not a judgement about
    which timetable is better. No gap analysis: the data supports counting days and
    reading the first and last class, and nothing more is offered as if it were.
    An online class takes its time, but brings nobody to the campus.
    """
    rows = [row for row in rows if not row["online"]]
    if not rows:
        return {"days_on_campus": 0, "days": [], "earliest_start": None, "latest_end": None}
    days = sorted(
        {r["day"] for r in rows}, key=lambda d: DAY_ORDER.index(d) if d in DAY_ORDER else 9
    )
    return {
        "days_on_campus": len(days),
        "days": days,
        "earliest_start": min(r["start"] for r in rows if r["start"]),
        "latest_end": max(r["end"] for r in rows if r["end"]),
    }


def build_student_options(request: PlannerRequest) -> dict[str, Any]:
    """Every distinct timetable the builder could find, for the student to choose from.

    Raises `PlannerUnavailable` rather than degrading: a cohort that cannot be
    resolved must not fall through to an all-pass section filter, because every real
    section is gendered and the result would be the other cohort's timetable rather
    than an empty one.
    """
    student_id = int(request.student_id)
    try:
        gender = student_gender_strict(student_id)
    except UnknownStudentGender as exc:
        # NOT `str(exc)`. That message explains to an operator WHY the code refuses
        # to guess — "an unresolved cohort would return the other cohort's sections"
        # — which is internal reasoning about a database query, and it was going
        # straight to the student. The cause is chained for the log; the student
        # gets the thing they can act on.
        raise PlannerUnavailable(*NO_SIDE_ON_FILE) from exc

    program = str(
        Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
        or ""
    ).strip()
    if not program:
        raise PlannerUnavailable(
            "لا يظهر برنامج دراسي في ملفك، لذلك لا يمكن تحديد الخطة التي سيُبنى "
            "عليها الجدول المقترح. راجع القسم الأكاديمي لتحديث بياناتك.",
            "Your file names no programme, so there is no study plan to build a timetable from."
            " Please ask the academic department to update your data.",
        )
    credits = _course_credits(program)
    for raw_code, raw_credits in request.course_credits_override:
        code = normalize_code(raw_code)
        value = int(raw_credits or 0)
        if code and value > 0:
            credits[code] = value

    # What the student asked for, then whatever their own plan recommends. Ordered so
    # a named course is never dropped in favour of a recommended one.
    wanted = [normalize_code(c) for c in request.must_include if str(c).strip()]
    held_to_place = [normalize_code(c) for c in request.held_to_place if str(c).strip()]
    required = [
        normalize_code(c)
        for c in (*request.required_courses, request.tried_course)
        if str(c).strip()
    ]
    required = list(dict.fromkeys(required + held_to_place))
    required_set = set(required)
    pinned = {
        normalize_code(code): int(section_id)
        for code, section_id in request.fixed_sections
        if normalize_code(code)
    }
    recommended = (
        [
            normalize_code(c)
            for c in (
                recommend_next_courses(
                    student_id,
                    request.year,
                    request.term,
                    strict_passed_only=not current_courses_will_be_done(
                        str(request.year), str(request.term)
                    ),
                )
                or []
            )
        ]
        if request.include_recommendations
        else []
    )
    # A pin is a constraint on a candidate.  Include its course defensively even
    # when a caller forgot to repeat it in the soft candidate list; whether it is
    # REQUIRED remains a separate, explicit decision.
    codes = list(dict.fromkeys(wanted + required + list(pinned) + recommended))
    baseline = (
        [dict(row) for row in request.baseline_override]
        if request.baseline_override is not None
        else get_student_term_baseline(
            student_id, str(request.year), str(request.term), snapshot=Snapshot.EFFECTIVE
        )
    )
    current_mappings = _baseline_mappings(baseline) if request.keep_current_sections else []
    current_codes = {
        normalize_code(mapping.get("course_code") or "")
        for mapping in current_mappings
        if normalize_code(mapping.get("course_code") or "")
    }

    # In around-current mode the retained section is immutable for this build.
    # A pin to that same section is already satisfied; a pin to a different
    # section cannot be honoured and must not degrade into a baseline-only result
    # that looks as though the pin succeeded.
    baseline_pin_failures: list[dict[str, Any]] = []
    if request.keep_current_sections:
        current_ids_by_code: dict[str, set[int]] = {}
        for mapping in current_mappings:
            code = normalize_code(mapping.get("course_code") or "")
            section_id = mapping.get("term_section_id")
            if not code or section_id in (None, ""):
                continue
            current_ids_by_code.setdefault(code, set()).add(int(section_id))
        for code, pinned_id in pinned.items():
            current_ids = current_ids_by_code.get(code)
            if current_ids and current_ids != {pinned_id}:
                baseline_pin_failures.append(
                    {
                        "course_code": code,
                        "reason_code": "PIN_CONFLICTS_WITH_RETAINED_SECTION",
                        "reason": (
                            "The requested pinned section differs from the section retained "
                            "in around-current mode. Use a from-scratch proposal to compare "
                            "another section; nothing was changed."
                        ),
                    }
                )
    if baseline_pin_failures:
        return {
            "student_id": student_id,
            "term": f"{request.year}/{request.term}",
            "requested": codes,
            "alternatives": [],
            "unplaced": baseline_pin_failures,
            "constraint_failures": baseline_pin_failures,
            "generated": 0,
            "reason": "HARD_CONSTRAINTS_UNSATISFIED",
        }

    # The builder uses the baseline as an occupancy mask; it does not emit those
    # sections as selected mappings.  Asking it to schedule a held course therefore
    # makes the course collide with itself.  In keep mode the exact current section
    # is already the answer for that course, so only genuine additions go to the
    # solver.
    addition_codes = (
        [code for code in codes if code not in current_codes]
        if request.keep_current_sections
        else list(codes)
    )
    required_addition_codes = (
        required_set - current_codes if request.keep_current_sections else set(required_set)
    )
    # Every caller, including replacement simulations, crosses this boundary.
    # Preserve retained registration evidence; fresh additions need a currently
    # valid plan/publication identity, and their credits come from that identity.
    permitted = _permitted_course_credits(
        program, side=gender, academic_year=str(request.year), term=request.term
    )
    invalid = [
        code for code in addition_codes if code not in permitted and code not in held_to_place
    ]
    if invalid:
        failures = [
            {
                "course_code": code,
                "reason_code": "COURSE_NOT_CURRENTLY_SELECTABLE",
                "reason": "This course is not an approved choice for this programme and term.",
            }
            for code in invalid
        ]
        return {
            "student_id": student_id,
            "term": f"{request.year}/{request.term}",
            "requested": codes,
            "alternatives": [],
            "unplaced": failures,
            "constraint_failures": failures,
            "generated": 0,
            "reason": "HARD_CONSTRAINTS_UNSATISFIED",
        }
    credits.update({code: permitted[code] for code in addition_codes if code in permitted})
    # A held course the plan does not price (a general-studies or free elective taken
    # against an elective row) counts at its real hours: the figure the baseline rows
    # carry and the staff planner totals. It counted DEFAULT_CREDITS here, so the room
    # left under the cap, an exact target and every per-course figure below were wrong
    # by the difference. A figure the plan or the caller already gave stands.
    for code, hours in kept_course_credits(program, {*current_codes, *held_to_place}).items():
        if credits.get(code, 0) <= 0:
            credits[code] = hours
    if not addition_codes and not current_mappings:
        if request.target_credits is not None:
            target = int(request.target_credits)
            return {
                "student_id": student_id,
                "term": f"{request.year}/{request.term}",
                "requested": codes,
                "alternatives": [],
                "unplaced": [],
                "constraint_failures": [
                    {
                        "kind": "target_credits",
                        "course_code": "",
                        "reason": (
                            "The bounded candidate set is empty, so it cannot form "
                            f"an exact {target}-credit timetable."
                        ),
                    }
                ],
                "generated": 0,
                "target_credits": target,
                "target_credits_satisfied": False,
                "reason": "HARD_CONSTRAINTS_UNSATISFIED",
            }
        return {
            "student_id": student_id,
            "term": f"{request.year}/{request.term}",
            "requested": codes,
            "alternatives": [],
            "unplaced": [],
            "generated": 0,
            "reason": "NOTHING_TO_SCHEDULE",
        }

    # A pin is a filter on one course's options; every other course keeps its full
    # list. The builder honours this before any solver runs, so mixing pinned and
    # free courses in one request needs nothing special here.
    shortlist: list[dict[str, Any]] = []
    for code in addition_codes:
        item: dict[str, Any] = {
            "course_code": code,
            "credits": _credit_for(code, credits),
            "must_take": code in required_set,
        }
        if code == normalize_code(request.tried_course):
            item["only_tried"] = True
        if code in pinned:
            item["pinned_sections"] = [{"term_section_id": int(pinned[code])}]
        shortlist.append(item)

    current_credit_hours = _distinct_credit_hours(current_mappings, credits)
    requested_cap = int(request.max_credits or 0)
    requested_target = int(request.target_credits) if request.target_credits is not None else None
    if requested_target is not None and requested_target < 0:
        return {
            "student_id": student_id,
            "term": f"{request.year}/{request.term}",
            "requested": codes,
            "alternatives": [],
            "unplaced": [],
            "constraint_failures": [
                {
                    "kind": "target_credits",
                    "course_code": "",
                    "reason": "Exact target credits cannot be negative.",
                }
            ],
            "generated": 0,
            "target_credits": requested_target,
            "target_credits_satisfied": False,
            "reason": "HARD_CONSTRAINTS_UNSATISFIED",
        }
    if requested_target is not None and requested_cap > 0 and requested_target > requested_cap:
        return {
            "student_id": student_id,
            "term": f"{request.year}/{request.term}",
            "requested": codes,
            "alternatives": [],
            "unplaced": [],
            "constraint_failures": [
                {
                    "kind": "target_credits",
                    "course_code": "",
                    "reason": (
                        f"The exact {requested_target}-credit target exceeds the "
                        f"{requested_cap}-credit maximum."
                    ),
                }
            ],
            "generated": 0,
            "target_credits": requested_target,
            "target_credits_satisfied": False,
            "reason": "HARD_CONSTRAINTS_UNSATISFIED",
        }
    if (
        requested_target is not None
        and request.keep_current_sections
        and current_credit_hours > requested_target
    ):
        return {
            "student_id": student_id,
            "term": f"{request.year}/{request.term}",
            "requested": codes,
            "alternatives": [],
            "unplaced": [],
            "constraint_failures": [
                {
                    "kind": "target_credits",
                    "course_code": "",
                    "reason": (
                        f"The retained baseline already has {current_credit_hours} credits, "
                        f"above the exact {requested_target}-credit target."
                    ),
                }
            ],
            "generated": 0,
            "target_credits": requested_target,
            "target_credits_satisfied": False,
            "reason": "HARD_CONSTRAINTS_UNSATISFIED",
        }
    solver_cap = requested_cap
    if request.keep_current_sections and requested_cap > 0:
        solver_cap = max(0, requested_cap - current_credit_hours)
    solver_target = requested_target
    if request.keep_current_sections and requested_target is not None:
        solver_target = requested_target - current_credit_hours

    generated = 0
    swap_suggestions: list[dict[str, Any]] = []
    solver_options: list[dict[str, Any]] = []
    solver_unscheduled: list[dict[str, Any]] = []
    solver_constraint_failures: list[dict[str, Any]] = []

    def _honours_hard_constraints(option: dict[str, Any]) -> bool:
        selected = {
            normalize_code(mapping.get("course_code") or ""): mapping
            for mapping in (option.get("mappings") or [])
            if normalize_code(mapping.get("course_code") or "")
        }
        if not required_addition_codes.issubset(selected):
            return False
        for code, pinned_id in pinned.items():
            mapping = selected.get(code)
            # A pin without must-take is only a filter: omission remains valid.
            if mapping is None:
                continue
            if int(mapping.get("term_section_id") or 0) != int(pinned_id):
                return False
        if solver_target is not None:
            selected_credits = sum(_credit_for(code, credits) for code in selected)
            if selected_credits != solver_target:
                return False
        return True

    if (
        shortlist
        and solver_target != 0
        and not (request.keep_current_sections and requested_cap > 0 and solver_cap <= 0)
    ):
        result = run_solver(
            year=str(request.year),
            term=str(request.term),
            shortlist=shortlist,
            baseline=baseline,
            keep_current_sections=request.keep_current_sections,
            max_credits=solver_cap,
            target_credits=solver_target,
            gender=gender,
            program=program,
            require_complete_meetings=request.require_complete_meetings,
            held_section_ids=request.held_section_ids,
            suggest_swaps=request.suggest_swaps,
            without_section_ids=request.without_section_ids,
        )
        swap_suggestions = list(result.get("swap_suggestions") or [])
        raw_solver_options = list(result.get("options") or [])
        solver_options = [
            option for option in raw_solver_options if _honours_hard_constraints(option)
        ]
        solver_unscheduled = list(result.get("unscheduled") or [])
        solver_constraint_failures = list(
            (result.get("summary") or {}).get("hard_constraint_failures") or []
        )
        generated = len(solver_options)

    if requested_target is not None and not solver_options:
        baseline_exact = bool(current_mappings) and current_credit_hours == requested_target
        if not baseline_exact and not any(
            str(row.get("kind") or "") == "target_credits"
            for row in solver_constraint_failures
            if isinstance(row, dict)
        ):
            solver_constraint_failures.append(
                {
                    "kind": "target_credits",
                    "course_code": "",
                    "reason": (
                        "The bounded Planner search did not find a timetable with "
                        f"exactly {requested_target} total credits under the current "
                        "recorded sections and constraints."
                    ),
                }
            )

    # A required addition that could not be placed invalidates the whole proposed
    # alternative.  Preserve an explanation, but never turn the retained baseline
    # into a successful option missing that course.
    if not solver_options and required_addition_codes:
        unscheduled_by_code = {
            normalize_code(row.get("course_code") or ""): row
            for row in solver_unscheduled
            if normalize_code(row.get("course_code") or "")
        }
        for code in sorted(required_addition_codes):
            source = unscheduled_by_code.get(code) or {}
            reason = str(source.get("reason") or "").strip()
            if not reason:
                reason = (
                    "Could not fit with chosen constraints/objective"
                    if requested_cap <= 0 or solver_cap > 0
                    else "Could not fit within the remaining credit limit"
                )
            if code not in unscheduled_by_code:
                solver_unscheduled.append({"course_code": code, "reason": reason})
            if not any(
                normalize_code(row.get("course_code") or "") == code
                for row in solver_constraint_failures
            ):
                solver_constraint_failures.append(
                    {
                        "course_code": code,
                        "reason": f"Required course could not be scheduled: {reason}",
                    }
                )

    # ``planner_builder`` no longer disguises an empty mapping as a valid option.
    # Retain its no-result diagnostics internally so this adapter can still
    # explain globally unplaced courses; ``raw_options`` below filters this row
    # out unless a real retained baseline makes it a meaningful alternative.
    if not solver_options and solver_unscheduled and not required_addition_codes:
        solver_options = [
            {
                "name": "",
                "scheduled": 0,
                "target": len(shortlist),
                "mappings": [],
                "unscheduled": solver_unscheduled,
                "diagnostic_only": True,
            }
        ]

    # Keeping a real baseline is itself a useful alternative.  This also covers a
    # solver that found no addition and a cap already consumed by current courses.
    # The synthetic row has no A/B/C label because no Planner method produced it.
    if (
        current_mappings
        and not solver_options
        and not required_addition_codes
        and (requested_target is None or current_credit_hours == requested_target)
    ):
        reason = (
            "Could not fit with chosen constraints/objective"
            if shortlist and requested_cap > 0 and solver_cap <= 0
            else "No plan could be built."
        )
        solver_options = [
            {
                "name": "",
                "scheduled": 0,
                "target": len(shortlist),
                "mappings": [],
                "unscheduled": [
                    {"course_code": item["course_code"], "reason": reason} for item in shortlist
                ],
            }
        ]

    # An empty solver mapping is not a timetable in rebuild mode.  Keep the raw
    # list separately because its unscheduled reasons still explain a global miss.
    raw_options = [
        option
        for option in solver_options
        if (option.get("mappings") or []) or bool(current_mappings)
    ]
    placed_in_any_option = {
        normalize_code(mapping.get("course_code") or "")
        for option in solver_options
        for mapping in (option.get("mappings") or [])
        if normalize_code(mapping.get("course_code") or "")
    } | current_codes

    # Looked up once, for every section of every option.
    online = online_meetings(
        {
            section_id
            for option in ({"mappings": current_mappings}, *raw_options)
            for section_id in _option_signature(option)
        }
    )
    alternatives: list[dict[str, Any]] = []
    seen: dict[tuple[int, ...], int] = {}
    for option in raw_options:
        proposed_mappings = [
            {**mapping, "source": "proposed"} for mapping in (option.get("mappings") or [])
        ]
        combined_mappings = [*current_mappings, *proposed_mappings]
        combined_option = {**option, "mappings": combined_mappings}
        signature = _option_signature(combined_option)
        planner_name = str(option.get("name") or "").strip().upper()
        if signature in seen:
            # A, B and C are genuinely different search methods, but they can
            # converge on the same section set. Keep that provenance instead of
            # showing an identical timetable as several fake alternatives.
            if planner_name:
                planner_options = alternatives[seen[signature]]["planner_options"]
                if planner_name not in planner_options:
                    planner_options.append(planner_name)
            continue
        seen[signature] = len(alternatives)
        rows = _meeting_rows(combined_option, credits, online)
        option_unplaced: list[dict[str, Any]] = []
        for entry in option.get("unscheduled") or []:
            course_code = normalize_code(entry.get("course_code") or "")
            if course_code in placed_in_any_option:
                # Top-k generation obtains A2/A3 (and B/C equivalents) by
                # temporarily excluding sections selected by a better variant.
                # The rerun can consequently say NO_SECTION even though A1 just
                # used that section. Translate that as a property of THIS variant,
                # not as a false claim about the catalogue.
                code = "OMITTED_IN_THIS_VARIANT"
                explanation = (
                    "This Planner variant did not place the course; another generated "
                    "variant did. Compare the other options."
                )
            else:
                code, explanation = _translate_unplaced(
                    entry.get("reason"), str(entry.get("reason_code") or "")
                )
            option_unplaced.append(
                {
                    "course_code": course_code,
                    "reason_code": code,
                    "reason": explanation,
                }
            )
        alternatives.append(
            {
                # Stable, opaque, and the only thing a client sends back to say
                # which timetable it chose. It used to be the section ids joined by
                # dashes, under a comment claiming it was "not a database id" —
                # which was simply false, and false comments are what stop the next
                # reader looking. Hashed, so removing the ids from the payload
                # actually removes them.
                "key": hashlib.sha256(
                    "-".join(str(i) for i in signature).encode("ascii")
                ).hexdigest()[:16],
                "courses": [
                    {
                        "course_code": m.get("course_code"),
                        "section": m.get("section"),
                        "credits": _credit_for(str(m.get("course_code") or ""), credits),
                        "source": "current" if m.get("source") == "current" else "proposed",
                        "meeting_issue_codes": list(m.get("meeting_issue_codes") or []),
                        # Kept for the SERVER's own use — the draft stores this whole
                        # structure, and a pin is expressed as a section id. The view
                        # strips it before anything reaches the browser.
                        "term_section_id": m.get("term_section_id"),
                    }
                    for m in combined_mappings
                ],
                "meetings": rows,
                # These are the exact identities emitted by planner_builder:
                # A1-A3, B1-B3 and C1-C3. More than one name means independent
                # planner methods found the same section set.
                "planner_options": [planner_name] if planner_name else [],
                "scheduled_courses": int(
                    option.get("scheduled")
                    if option.get("scheduled") is not None
                    else _distinct_course_count(proposed_mappings)
                )
                + len(current_codes),
                "target_courses": int(
                    option.get("target") if option.get("target") is not None else len(shortlist)
                )
                + len(current_codes),
                # Unplaced courses belong to THIS generated option. A1 may place
                # more courses than A2, so one global list cannot describe both.
                "unplaced": option_unplaced,
                # So does what would let them in.
                "swap_suggestions": list(option.get("swap_suggestions") or []),
                "course_count": _distinct_course_count(combined_mappings),
                # The baseline repeats once per meeting. Count a course's credits
                # once, not once per row (nor once per accidentally duplicated
                # section mapping).
                "credit_hours": _distinct_credit_hours(combined_mappings, credits),
                **_comparison(rows),
            }
        )

    # Global unplaced means no generated option could place the course. Courses
    # omitted only by A2/A3 belong to that alternative's `unplaced`, not here.
    unplaced: list[dict[str, Any]] = []
    first_unscheduled = (
        list(solver_options[0].get("unscheduled") or [])
        if solver_options
        else list(solver_unscheduled)
    )
    for entry in first_unscheduled:
        course_code = normalize_code(entry.get("course_code") or "")
        if course_code in placed_in_any_option:
            continue
        code, explanation = _translate_unplaced(
            entry.get("reason"), str(entry.get("reason_code") or "")
        )
        unplaced.append(
            {
                "course_code": course_code,
                "reason_code": code,
                "reason": explanation,
            }
        )

    target_fulfilled = (
        requested_target is not None
        and bool(alternatives)
        and all(int(row.get("credit_hours") or 0) == requested_target for row in alternatives)
    )
    return {
        "student_id": student_id,
        "term": f"{request.year}/{request.term}",
        "requested": codes,
        "alternatives": alternatives,
        "unplaced": unplaced,
        # Beside the best option, or beside what is held when there is none.
        "swap_suggestions": swap_suggestions,
        "constraint_failures": solver_constraint_failures if not alternatives else [],
        "target_credits": requested_target,
        "target_credits_satisfied": target_fulfilled,
        # How many the builder produced before duplicates were removed, so a caller
        # can see that "3 alternatives" came from nine attempts rather than three.
        "generated": generated,
        "reason": (
            ""
            if alternatives
            else (
                "HARD_CONSTRAINTS_UNSATISFIED"
                if requested_target is not None
                else "NO_VALID_TIMETABLE"
            )
        ),
    }


# ── drafts: carrying a selection across a navigation ─────────────


class DraftRejected(SaidOnAPage, ValueError):
    """The draft names something this student may not take."""


def validate_draft_selection(
    student_id: int,
    course_codes: Any,
    fixed_sections: Any,
    *,
    academic_year: str,
    term: int | str,
    held_courses: Collection[str] = (),
) -> tuple[list[str], dict[str, int]]:
    """Re-derive what the draft is allowed to contain, from the student's own data.

    A draft is a convenience for carrying a selection across a navigation, never a
    grant of authority over its contents — so nothing in it is trusted. Course codes
    must be in this student's programme plan; a pinned section must exist in the term,
    belong to that course, and be one this student's cohort may take.

    The cohort check is the one that matters most. Sections are gender-segregated by
    their leading letter, so a pinned id from the other cohort would otherwise put a
    student in a section they cannot attend — and the planner would schedule around
    it happily, because the id is real.

    ``held_courses`` are the courses the student is already in. They may be fixed to a
    section without being on the list of courses to add; the section itself is checked
    exactly as any other.
    """
    # Refuses rather than guesses, before anything else is checked: an unresolvable
    # cohort must not reach a section comparison at all.
    try:
        side = student_gender_strict(student_id)
    except UnknownStudentGender as exc:
        raise DraftRejected(*NO_SIDE_ON_FILE) from exc

    program = str(
        Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
        or ""
    ).strip()
    permitted = permitted_course_codes(program, side=side, academic_year=academic_year, term=term)

    codes: list[str] = []
    for raw in course_codes if isinstance(course_codes, list) else []:
        code = normalize_code(str(raw))
        if not code:
            continue
        if code not in permitted:
            raise DraftRejected(
                f"المقرر {code} غير مدرج في بيانات خطتك الدراسية.",
                f"{code} is not in the data of your study plan.",
            )
        if code not in codes:
            codes.append(code)

    pinned: dict[str, int] = {}
    for raw_code, raw_id in (
        (fixed_sections or {}).items() if isinstance(fixed_sections, dict) else []
    ):
        code = normalize_code(str(raw_code))
        if code not in codes and code not in held_courses:
            raise DraftRejected(f"حُدّدت شعبة للمقرر {code}، لكنه غير مدرج ضمن مقررات اختيارك.")
        try:
            section_id = int(raw_id)
        except (TypeError, ValueError) as exc:
            raise DraftRejected(f"معرّف الشعبة المحددة للمقرر {code} غير صالح.") from exc

        section = real_sections.of_term(academic_year, term).filter(id=section_id).first()
        if section is None:
            raise DraftRejected(f"الشعبة المحددة للمقرر {code} غير موجودة في بيانات الشعب.")
        actual = normalize_code(
            section.course_key or f"{section.course_code}{section.course_number}"
        )
        if actual != code:
            raise DraftRejected(
                f"الشعبة المحددة للمقرر {code} مدرجة في بيانات النظام تحت المقرر {actual}."
            )
        # THE canonical answer, shared with every other surface. Spelling the rule
        # out here — "the label starts with M" — would mean a change to section
        # coding splitting the planner and the chat apart without a failing test.
        if not section_is_available_to_student(section, student_id=student_id):
            if section.closed:
                raise DraftRejected(f"الشعبة {section.section} من {code} مغلقة في بوابة الجامعة.")
            raise DraftRejected(
                f"الشعبة {section.section} من {code} لا تتوافق مع شطر الدراسة المسجّل في ملفك."
            )
        pinned[code] = section_id

    return codes, pinned


@dataclass(frozen=True)
class SectionLabelPin:
    """A public pin request: stable course code + human-visible section label."""

    course_code: str
    section_label: str


@dataclass(frozen=True)
class ResolvedSectionPin:
    """A validated current-snapshot pin, with its database id kept server-side."""

    course_code: str
    section_label: str
    term_section_id: int


class SectionPinResolutionError(ValueError):
    """A label pin cannot be resolved without guessing or crossing student scope."""

    def __init__(self, *, course_code: str, section_label: str, reason: str) -> None:
        self.course_code = normalize_code(course_code)
        self.section_label = str(section_label or "").strip().upper()
        self.reason = str(reason)
        super().__init__(self.reason)

    def as_failure(self) -> dict[str, str]:
        return {
            "course_code": self.course_code,
            "section_label": self.section_label,
            "reason": self.reason,
        }


def resolve_section_label_pins(
    student_id: int,
    course_codes: list[str],
    requested_pins: tuple[SectionLabelPin, ...],
    *,
    academic_year: str,
    term: int | str,
) -> tuple[ResolvedSectionPin, ...]:
    """Resolve public section labels to private ids among the sections of that term.

    Chat must never accept a model-supplied ``TermSection`` id.  Labels are resolved
    afresh against the real sections of the term, then the existing draft validator
    re-checks course-plan membership plus the canonical programme/cohort rule.
    """
    normalized_codes = [normalize_code(code) for code in course_codes if normalize_code(code)]
    try:
        validated_codes, _ = validate_draft_selection(
            student_id, normalized_codes, {}, academic_year=academic_year, term=term
        )
    except DraftRejected as exc:
        raise SectionPinResolutionError(
            course_code="",
            section_label="",
            reason=str(exc),
        ) from exc

    resolved: list[ResolvedSectionPin] = []
    seen: dict[str, str] = {}
    for requested in requested_pins:
        code = normalize_code(requested.course_code)
        label = str(requested.section_label or "").strip().upper()
        if not code or not label:
            raise SectionPinResolutionError(
                course_code=code,
                section_label=label,
                reason="Each pinned section requires both a course code and a section label.",
            )
        previous = seen.get(code)
        if previous is not None:
            if previous == label:
                continue
            raise SectionPinResolutionError(
                course_code=code,
                section_label=label,
                reason=(f"More than one exact section was pinned for {code}; choose one section."),
            )
        seen[code] = label

        matches = list(
            real_sections.of_term(academic_year, term)
            .filter(course_key__iexact=code, section__iexact=label)
            .order_by("id")[:2]
        )
        if not matches:
            raise SectionPinResolutionError(
                course_code=code,
                section_label=label,
                reason=(
                    f"No current global section record matches {code} section {label}. "
                    "This does not mean the university does not offer it."
                ),
            )
        if len(matches) > 1:
            raise SectionPinResolutionError(
                course_code=code,
                section_label=label,
                reason=(
                    f"More than one current section record matches {code} section {label}; "
                    "the data must be reviewed before it can be pinned."
                ),
            )

        section = matches[0]
        try:
            # Reuse the existing authority boundary instead of duplicating the
            # plan, exact-course, programme and cohort rules here.
            validate_draft_selection(
                student_id,
                validated_codes,
                {code: int(section.id)},
                academic_year=academic_year,
                term=term,
            )
        except DraftRejected as exc:
            raise SectionPinResolutionError(
                course_code=code,
                section_label=label,
                reason=(
                    f"The university has closed {code} section {label}."
                    if section.closed
                    else f"{code} section {label} is not valid for this student's programme or cohort."
                ),
            ) from exc

        resolved.append(
            ResolvedSectionPin(
                course_code=code,
                section_label=str(section.section or label).strip().upper(),
                term_section_id=int(section.id),
            )
        )

    return tuple(resolved)
