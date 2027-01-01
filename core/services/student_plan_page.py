"""What the student planner page shows, worked out on the server.

The page compares, it does not calculate. Which courses may be added, why one may not, what a
timetable changes, what it leaves out and when the student would graduate are all decided here,
from the student's own record and the stored result of the build, so the browser never holds a
second copy of a rule.

What the page must never receive is not produced here either: no room, no teacher, no number of
students registered and no other student. That a class is ONLINE is the one fact about its place
that crosses, because it decides whether the student has to be on campus that day.

FREE SEATS are those of the college's page, while it is new enough (`open_sections`). They are read
each time a page is shown and never kept with a timetable, so what a build did without and what is
full now are two things, and `why_in_none` tells them apart.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from core.services.class_week import (
    DAYS,
    clash_days,
    facts_of_meetings,
    in_week_order,
    minutes_of,
    read_rows,
)
from core.services.elective_rows_taken import elective_rows_taken_now
from core.services.open_sections import OpenSections, fewest_free
from core.services.student_helpers import (
    get_student_passed_and_studying,
    is_elective_slot,
    normalize_code,
)
from core.services.student_plan import (
    HeldCourse,
    StudentPlan,
    codes_of,
    current_courses_will_be_done,
    joined_labels,
    online_meetings,
    prerequisite_facts,
)

logger = logging.getLogger(__name__)

#: How many courses are asked "what does waiting cost?". Each answer is a forecast of its own, and
#: past the recommended courses it is a fact nobody is choosing by.
MAX_WAITING_ASKED = 12

#: Why a course is not in a timetable. Closed, so every one has a sentence on the page.
LEFT_OUT_LIMIT = "limit"
LEFT_OUT_CLASH = "clash"
LEFT_OUT_NO_SECTION = "no_section"
#: It would fit in this timetable, which is a lighter one offered beside the full one.
LEFT_OUT_CHOICE = "choice"
#: Nothing rules it out by itself; it does not fit beside everything else that was asked for.
LEFT_OUT_TOGETHER = "together"
#: Every section it could be in is full. The student can still choose one, and ask for it.
LEFT_OUT_FULL = "full"
#: One that fits was full when the timetables were made, and is not any more.
LEFT_OUT_SEAT_AGAIN = "seat_again"


class LeftOut(NamedTuple):
    """Why a course is not in a timetable."""

    reason: str
    #: The full sections that would fit there. The student can choose one all the same and ask
    #: for it.
    full_sections: tuple[int, ...] = ()


def readable(classes: Iterable[Mapping[str, Any]]) -> bool:
    """Whether every one of a course's classes has a day and two times that can be read.

    A held course with one that cannot is in a build as hours only. Nothing is placed around it,
    so the page says nothing of its times either.
    """
    from core.services.planner_builder import meetings_complete

    return meetings_complete([(row["day"], row["start"], row["end"]) for row in classes])


def recommended_codes(student_id: int, academic_year: str, term: str) -> list[str]:
    """What this student's plan says comes next, under the planner's own prerequisite rule."""
    from core.services.recommender import recommend_next_courses

    return [
        normalize_code(code)
        for code in recommend_next_courses(
            int(student_id),
            int(academic_year),
            int(term),
            strict_passed_only=not current_courses_will_be_done(academic_year, term),
        )
        or []
    ]


def _unnamed_electives(
    plan: StudentPlan, academic_year: str, term: str, choices: Mapping[str, set[str]]
) -> set[str]:
    """The elective rows due now whose courses the department has not named for this term.

    There is no course in one to recommend, so the recommendation leaves it out and says
    nothing. The student's own plan has it, and they look for it here.
    """
    from core.models import ProgrammeRequirement
    from core.services.recommender import recommend_next_courses

    named = set().union(*choices.values()) if choices else set()
    unnamed = {
        normalize_code(code)
        for code, kind in ProgrammeRequirement.objects.filter(
            program__iexact=plan.program
        ).values_list("course_code", "type")
        if is_elective_slot(kind)
    } - named
    if not unnamed:
        return set()
    due = recommend_next_courses(
        plan.student_id,
        int(academic_year),
        int(term),
        resolve_electives=False,
        strict_passed_only=not current_courses_will_be_done(academic_year, term),
    )
    return unnamed & {normalize_code(code) for code in due or []}


def _elective_choices(
    program: str, side: str, academic_year: str, term: str
) -> dict[str, set[str]]:
    """Elective approved for that side -> the slots of the plan it may be taken for this term."""
    from core.services.elective_validation import ElectiveMappingError, ElectiveSelection

    try:
        selection = ElectiveSelection(program, academic_year, term, side=side)
    except ElectiveMappingError:
        return {}
    choices: dict[str, set[str]] = {}
    for slot, rows in selection.requirements.items():
        if len(rows) == 1 and is_elective_slot(rows[0]["type"]):
            for option in selection.resolve(slot)[1]:
                choices.setdefault(option["course_code"], set()).add(slot)
    return choices


def _counted_for(plan: StudentPlan, academic_year: str, term: str) -> dict[str, str]:
    """Elective row -> the course registered in the plan's own term that the forecast counts for it.

    A course taken outside the plan is posted under an open elective row once its grade lands.
    The row is not recommended then, and stays in the list for a student who wants it all the
    same. An assumption, never a record, so it is only ever a hint; a failure costs the hint and
    nothing else.
    """
    from core.services.student_graduation import registered_elective_rows_filled

    try:
        filling = registered_elective_rows_filled(
            plan.student_id,
            int(academic_year),
            int(term),
            baseline_rows=[dict(row) for row in plan.rows],
        )
    except Exception:  # noqa: BLE001 — a hint, never the page
        logger.warning("elective row filling failed for %s", plan.student_id, exc_info=True)
        return {}
    return {
        normalize_code(row.row_code): row.course_code.partition("::")[0] for row in filling.filled
    }


def catalogue(plan: StudentPlan, draft: Any, open_to: OpenSections) -> list[dict[str, Any]]:
    """Every course the page may name: the ones to offer, the held ones and the ones asked for.
    ``open_to`` are the sections of the draft's term that are open to its student.

    Recommended first, then what can be added, then by code.
    """
    from core.services.student_planner import _permitted_course_credits, kept_course_credits

    year, term = str(draft.academic_year), str(draft.term)
    permitted = (
        _permitted_course_credits(plan.program, side=plan.side, academic_year=year, term=term)
        if plan.program
        else {}
    )
    choices = _elective_choices(plan.program, plan.side, year, term) if plan.program else {}
    passed, studying = (
        {normalize_code(code) for code in codes}
        for codes in get_student_passed_and_studying(plan.student_id)
    )
    recommended: set[str] = set()
    unnamed: set[str] = set()
    taken: dict[str, str] = {}
    try:
        recommended = set(recommended_codes(plan.student_id, year, term))
        unnamed = _unnamed_electives(plan, year, term, choices)
        record = {plan.student_id: (passed, studying)}
        taken = elective_rows_taken_now(plan.program, record).get(plan.student_id, {})
    except Exception:  # noqa: BLE001 — the list still stands without its order
        logger.exception("recommendation failed for %s", plan.student_id)

    asked = set(codes_of(draft.course_codes))
    # An elective is offered while a slot it can fill is still open. Offering one more for a slot
    # that is passed or being taken would be an extra course the plan does not need.
    closed = {
        code
        for code, slots in choices.items()
        if code not in recommended and not (slots - passed - studying - taken.keys())
    }
    listed = (
        ((set(permitted) | recommended | unnamed) - passed - closed) | asked | set(plan.held)
    ) - {""}
    sections = open_to.of(listed)
    # A forecast is not a registration, so an expected course is asked for like an added one.
    unregistered = listed - {code for code, course in plan.held.items() if course.registered}
    needs = prerequisite_facts(plan.student_id, plan.program, unregistered)
    unpassed = needs.missing(unregistered, passed_only=True)
    gaps = (
        needs.missing(unregistered, passed_only=False)
        if current_courses_will_be_done(year, term)
        else unpassed
    )
    # By a course of the running term, or by one of the plan's own term.
    counted = taken | _counted_for(plan, year, term)
    hours = {code: course.credits for code, course in plan.held.items()}
    hours |= {code: figure for code, figure in permitted.items() if figure and code not in hours}
    hours |= kept_course_credits(plan.program, listed - set(hours))

    rows = [
        {
            "course_code": code,
            "credits": hours[code],
            "recommended": code in recommended or code in unnamed,
            "studying": code in studying,
            "held": code in plan.held,
            "passed": code in passed,
            "elective": code in choices,
            # There is nothing to add yet, and "no section this term" would be a statement
            # about a course that does not exist.
            "unnamed_elective": code in unnamed,
            "status": (
                "blocked"
                if gaps.get(code)
                else ("ready" if sections.get(code) else "offering_unknown")
            ),
            "missing_prerequisites": gaps.get(code, []),
            # Planning a later term, one being taken now is not missing, and not passed either.
            "prerequisites_passed": unpassed.get(code) == [],
            "counted_by": counted.get(code, ""),
            "sections": sections.get(code, []),
        }
        for code in listed
    ]
    rows.sort(
        key=lambda row: (not row["recommended"], row["status"] != "ready", row["course_code"])
    )
    return rows


def held_meetings(plan: StudentPlan) -> dict[str, list[dict[str, Any]]]:
    """When each held course of the plan meets."""
    return class_times(plan.held, plan.rows)


def class_times(
    held: Mapping[str, HeldCourse], rows: Iterable[Mapping[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    """When each of those courses meets, by course code. A course no section is on file for has
    no entry, nor has one with a time that cannot be read."""
    online = online_meetings({sid for course in held.values() for sid in course.section_ids})
    meetings: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        day = str(row.get("day") or "").strip().upper()[:3]
        start, end = str(row.get("start_time") or ""), str(row.get("end_time") or "")
        code = normalize_code(row.get("course_key") or row.get("course_code") or "")
        meetings.setdefault(code, []).append(
            {
                "day": day,
                "start": start,
                "end": end,
                "online": (row.get("term_section_id"), day, start) in online,
            }
        )
    return {code: in_week_order(rows) for code, rows in meetings.items() if readable(rows)}


def plan_progress(student_id: int, program: str) -> dict[str, Any] | None:
    """The plan's hours passed, out of the plan's hours, with the GPA on record.

    Counted in the plan's own hours, as the forecast counts what is left of it. The
    registrar's earned total also holds courses from outside the plan, so it is no share of it.
    """
    from core.models import ProgrammeRequirement, Student

    hours = {
        normalize_code(code): int(figure or 0)
        for code, figure in ProgrammeRequirement.objects.filter(
            program__iexact=program
        ).values_list("course_code", "credit_hours")
    }
    total = sum(hours.values())
    if not program or not total:
        return None
    passed = {normalize_code(code) for code in get_student_passed_and_studying(student_id)[0]}
    gpa = Student.objects.filter(student_id=student_id).values_list("gpa", flat=True).first()
    return {
        "done": sum(figure for code, figure in hours.items() if code in passed),
        "total": total,
        # A first-term student has no GPA yet; the record says 0 for it.
        "gpa": round(float(gpa), 2) if gpa else None,
    }


def _outlook(summary: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """One forecast as the page draws it, or nothing when there is no complete one."""
    if not summary or summary.get("status") != "complete":
        return None
    return {
        "academic_year": summary["completion_academic_year"],
        "term": summary["completion_term"],
        "terms": summary["terms_including_planning_term"],
        "by_term": summary["credits_by_term"],
    }


def graduation(
    plan: StudentPlan,
    draft: Any,
    alternatives: Iterable[Mapping[str, Any]],
    ready: Iterable[str],
) -> dict[str, Any]:
    """When the student graduates: as things stand, with each timetable, and what waiting costs.

    ``ready`` are the courses that can be added today, the most useful first. A course whose
    absence this term moves graduation later is worth more than its hours suggest, and nothing
    else on the page would say so.

    A forecast is an extra. Whatever goes wrong with it, the student still gets their timetables.
    """
    from core.services.planner_graduation import compare_planner_graduation

    nothing: dict[str, Any] = {"held": None, "options": {}, "waiting": {}}
    year, term = int(draft.academic_year), int(draft.term)
    try:
        held = compare_planner_graduation(
            student_id=plan.student_id,
            year=year,
            term=term,
            options=[{"name": "held", "mappings": []}],
            retained_baseline=[dict(row) for row in plan.rows],
            add=list(ready)[:MAX_WAITING_ASKED],
        )["options"]["held"]
        waiting = {
            code: -int(effect["delta_terms"])
            for code, effect in held["course_effects"]["added"].items()
            if (effect.get("delta_terms") or 0) < 0
        }
        options = [
            {
                "name": str(option.get("key") or ""),
                "mappings": [
                    {"term_section_id": course.get("term_section_id")}
                    for course in option.get("courses") or []
                    if course.get("source") != "current"
                ],
            }
            for option in alternatives
        ]
        compared = (
            compare_planner_graduation(
                student_id=plan.student_id,
                year=year,
                term=term,
                options=options,
                retained_baseline=plan.kept_rows,
            )["options"]
            if options
            else {}
        )
    except Exception:  # noqa: BLE001 — see the docstring
        logger.exception("graduation forecast failed for %s", plan.student_id)
        return nothing
    return {
        "held": _outlook(held) if plan.held else None,
        "options": {key: _outlook(summary) for key, summary in compared.items()},
        "waiting": waiting,
    }


def _clash(one: Iterable[Mapping[str, Any]], other: Iterable[Mapping[str, Any]]) -> bool:
    return bool(clash_days(one, other))


def campus_facts(meetings: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Days, first and last class and idle time, over the classes the student must travel to."""
    facts = facts_of_meetings(read_rows(meetings))
    return {"days": [DAYS[day] for day in facts.days], **facts.row}


def _usable_sections(
    code: str, course: Mapping[str, Any], plan: StudentPlan
) -> list[Mapping[str, Any]]:
    """The sections the course may be placed in: the one it is fixed to, or all of them."""
    return [
        section
        for section in course.get("sections") or []
        if code not in plan.pins or section["id"] == plan.pins[code]
    ]


def _ruled_out(
    code: str,
    course: Mapping[str, Any],
    plan: StudentPlan,
    *,
    no_hours_left: bool,
    beside: Sequence[Mapping[str, Any]],
    made_without: Collection[int],
) -> LeftOut | None:
    """What keeps the course out beside those classes, and None where one of its sections fits.

    ``made_without`` are the sections the timetables were made without, because they were full."""
    sections = _usable_sections(code, course, plan)
    if not sections:
        return LeftOut(LEFT_OUT_NO_SECTION)
    settled = plan.settled_sections(code)
    seated = {s["id"] for s in sections if not s["full"] or s["id"] in settled}
    if no_hours_left:
        return LeftOut(LEFT_OUT_LIMIT if seated else LEFT_OUT_FULL)
    fitting = [s["id"] for s in sections if not _clash(s["meetings"], beside)]
    if seated and not fitting:
        return LeftOut(LEFT_OUT_CLASH)
    if seated.isdisjoint(fitting):
        return LeftOut(LEFT_OUT_FULL, tuple(fitting))
    if seated.intersection(fitting) <= set(made_without):
        return LeftOut(LEFT_OUT_SEAT_AGAIN)
    return None


def _why_left_out(
    code: str,
    option: Mapping[str, Any],
    meetings: list[dict[str, Any]],
    course: Mapping[str, Any],
    plan: StudentPlan,
    made_without: Collection[int],
) -> LeftOut:
    """The reason ONE timetable does not have a course the student asked for."""
    hours = int(option.get("credit_hours") or 0) + int(course["credits"])
    return _ruled_out(
        code,
        course,
        plan,
        no_hours_left=hours > plan.cap,
        beside=meetings,
        made_without=made_without,
    ) or LeftOut(LEFT_OUT_CHOICE)


def why_in_none(
    code: str,
    course: Mapping[str, Any],
    plan: StudentPlan,
    made_without: Collection[int] = (),
) -> LeftOut:
    """Why NO timetable has the course: the first thing that rules it out on its own.

    The builder reports that a course did not fit and no more. What the student can do about it
    differs: drop something when the hours are used up, let a registered course change its
    section when it is that course's hours that are in the way, or choose a full section and ask
    for it when the others are.
    """
    staying = sum(plan.held[held].credits for held in (*plan.kept, *plan.movable))
    meetings = held_meetings(plan)
    return _ruled_out(
        code,
        course,
        plan,
        no_hours_left=code not in plan.held and staying + int(course["credits"]) > plan.cap,
        beside=[meeting for held in plan.kept for meeting in meetings.get(held, [])],
        made_without=made_without,
    ) or LeftOut(LEFT_OUT_TOGETHER)


def ways_in(suggestions: Iterable[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """By course, what the student could change so that a timetable has it, the best way first.

    No way at all says that nothing helps. Of a course that is not here nobody knows, or a change
    decides nothing, and the page says nothing of it. None leads into a section that was known to
    be full; whether a seat is left in it the portal decides.
    """
    return {
        code: [
            {
                "changes": [_other_section(change) for change in way["changes"]],
                # Courses that are only planned, or may take any section, and step aside.
                "moved": [_other_section(change) for change in way["moved"]],
                "now": way["now"],
                "after": way["after"],
                "also": list(way["also"]),
                "instead_of": [list(gone) for gone in way["instead_of"]],
            }
            for way in suggestion["ways"]
        ]
        for suggestion in suggestions
        if suggestion["ways"] or suggestion["complete"]
        for code in suggestion["course_codes"]
    }


def left_to_say(
    ways: list[dict[str, Any]] | None, above: list[dict[str, Any]] | None
) -> list[dict[str, Any]] | None:
    """What is said of a course beside one timetable, where ``above`` is said of it for them all.

    A change is not said twice, unless other courses go for it here than there.
    """
    if above is None:
        return ways
    said = set(map(_what_it_takes, above))
    left = [
        way
        for way in ways or ()
        if said.isdisjoint({_what_it_takes(way), _what_it_takes({**way, "instead_of": []})})
    ]
    return left or None


def _what_it_takes(way: Mapping[str, Any]) -> tuple[frozenset[int], frozenset[frozenset[str]]]:
    """The sections to change to, and what goes for it."""
    return (
        frozenset(change["section_id"] for change in way["changes"]),
        frozenset(map(frozenset, way["instead_of"])),
    )


def _other_section(change: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "course_code": change["course_code"],
        "from_section": change["from_section"],
        "section": change["section"],
        # What the page fixes the course to when the student tries it.
        "section_id": change["term_section_id"],
        "same_times": [other["section"] for other in change["same_times"]],
        "meetings": [
            {
                "day": m["day"],
                "start": m["start_time"],
                "end": m["end_time"],
                "online": m["online"],
            }
            for m in change["meetings"]
        ],
    }


def _placed_courses(option: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The courses of one timetable, each once. The builder lists one held in two sections, a
    lecture and its lab, once for each of them."""
    placed: dict[str, dict[str, Any]] = {}
    for course in option.get("courses") or []:
        code = str(course.get("course_code") or "")
        own = placed.setdefault(
            code,
            {
                "code": code,
                "labels": [],
                "ids": set(),
                "credits": int(course.get("credits") or 0),
                "source": "current",
            },
        )
        own["labels"].append(course.get("section"))
        if course.get("term_section_id") is not None:
            own["ids"].add(int(course["term_section_id"]))
        if course.get("source") != "current":
            own["source"] = "proposed"
    return list(placed.values())


def _change_of(held: HeldCourse | None, ids: Collection[int], section: str) -> str:
    """What a timetable does to one course: "added", "moved", or "same" in the sections held.

    Two sections with no label are not one section because neither has a name.
    """
    if held is None:
        return "added"
    same = set(ids) == set(held.section_ids) or bool(section and section == held.section)
    return "same" if same else "moved"


def compare_options(
    plan: StudentPlan,
    alternatives: Iterable[Mapping[str, Any]],
    courses: Mapping[str, Mapping[str, Any]],
    outlook: Mapping[str, Any],
    *,
    tried_for: str = "",
    made_without: Collection[int] = (),
) -> list[dict[str, Any]]:
    """The timetables to choose between, the suggested one first.

    What each one changes is said against what the student holds. One that changes nothing is
    left out when what they hold is registered: the page shows that timetable beside them already,
    and there is nothing in it to ask for. An expected one can still be asked for as it is.

    The order is the staff planner's: fewest courses left out, then the earliest graduation (only
    when every timetable has a forecast, or a missing one would decide the order), then fewest
    days on campus, the earliest last class and the least idle time. Before all of that come the
    ones with ``tried_for``, the course a student has just tried a change of section for.
    """
    alternatives = list(alternatives)
    online = online_meetings(
        {
            int(course["term_section_id"])
            for option in alternatives
            for course in option.get("courses") or []
            if course.get("term_section_id") is not None
        }
    )
    compared: list[dict[str, Any]] = []
    for option in alternatives:
        # By course AND section: a lecture held online can have its lab on campus.
        section_of = {
            (str(course.get("course_code") or ""), str(course.get("section") or "")): course.get(
                "term_section_id"
            )
            for course in option.get("courses") or []
        }
        rows = []
        for course in _placed_courses(option):
            held = plan.held.get(course["code"])
            section = joined_labels(course["labels"])
            change = _change_of(held, course["ids"], section)
            wanted = course["ids"] - set(held.section_ids if held and held.registered else ())
            needed = [
                own
                for own in (courses.get(course["code"]) or {}).get("sections") or ()
                if own["id"] in wanted
            ]
            rows.append(
                {
                    "course_code": course["code"],
                    "section": section,
                    "credits": course["credits"],
                    "source": course["source"],
                    "change": change,
                    "from_section": held.section if held and change == "moved" else "",
                    # Of the seats the student would need: in a section they are registered in
                    # they have theirs. Of one that is not open to them nothing is known.
                    "free": fewest_free(needed) if len(needed) == len(wanted) else None,
                    "full": any(own["full"] for own in needed),
                }
            )
        meetings = [
            {
                "course_code": str(m.get("course_code") or ""),
                "section": str(m.get("section") or ""),
                "day": str(m.get("day") or ""),
                "start": str(m.get("start") or ""),
                "end": str(m.get("end") or ""),
                "source": "current" if m.get("source") == "current" else "proposed",
                "online": (
                    section_of.get((str(m.get("course_code") or ""), str(m.get("section") or ""))),
                    str(m.get("day") or ""),
                    str(m.get("start") or ""),
                )
                in online,
            }
            for m in option.get("meetings") or []
            if m.get("day") and m.get("start") and m.get("end")
        ]
        classes: dict[str, list[dict[str, Any]]] = {}
        for meeting in meetings:
            classes.setdefault(meeting["course_code"], []).append(meeting)
        unknown = {code for code, own in classes.items() if not readable(own)}
        meetings = [meeting for meeting in meetings if meeting["course_code"] not in unknown]
        placed = {row["course_code"] for row in rows}
        ways = ways_in(option.get("swap_suggestions") or [])
        dropped = [code for code in plan.held if code not in placed]
        unchanged = not dropped and all(row["change"] == "same" for row in rows)
        if unchanged and plan.held_kind == "REGISTERED":
            continue
        compared.append(
            {
                "option": option,
                "courses": rows,
                "meetings": meetings,
                "dropped": dropped,
                "left_out": [
                    {
                        "course_code": code,
                        **_why_left_out(
                            code,
                            option,
                            meetings,
                            courses.get(code) or {"credits": 0},
                            plan,
                            made_without,
                        )._asdict(),
                        "ways": ways.get(code),
                    }
                    for code in plan.added
                    if code not in placed
                ],
                "graduation": outlook["options"].get(str(option.get("key") or "")),
                **campus_facts(meetings),
            }
        )

    all_forecast = all(row["graduation"] for row in compared)
    compared.sort(
        key=lambda row: (
            any(item["course_code"] == tried_for for item in row["left_out"]),
            len(row["left_out"]),
            row["graduation"]["terms"] if all_forecast else 0,
            row["days_on_campus"],
            minutes_of(row["latest_end"]) or 0,
            row["idle_minutes"],
        )
    )
    return compared


__all__ = [
    "LEFT_OUT_CHOICE",
    "LEFT_OUT_CLASH",
    "LEFT_OUT_FULL",
    "LEFT_OUT_LIMIT",
    "LEFT_OUT_NO_SECTION",
    "LEFT_OUT_SEAT_AGAIN",
    "LEFT_OUT_TOGETHER",
    "LeftOut",
    "MAX_WAITING_ASKED",
    "campus_facts",
    "catalogue",
    "class_times",
    "compare_options",
    "graduation",
    "held_meetings",
    "left_to_say",
    "plan_progress",
    "readable",
    "recommended_codes",
    "ways_in",
    "why_in_none",
]
