"""Filling a student's elective slots: the rules every caller shares.

A plan row such as ``DS2`` is a *slot*: one course the student picks from the list the
department published for it. ``reporting.resolve_elective_recommendations`` turns slots
into courses for everybody who asks. The rules it follows are here:

* The courses a student can really take come first.
* A slot that is published but has no course for this student leaves its hours to the
  next course in line.
* A slot nothing is published for is unknown, not impossible. Where a slot may stand under
  its own name, it takes the hours that are left after the courses.

Pure: no query, so a caller loads its data once however often it asks.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any

from core.services.eligibility import evaluate_prerequisites
from core.services.student_helpers import normalize_code

#: Why a published slot has no course for one student. Any other reason means that the
#: slot's courses are not known.
NO_COURSE_FOR_STUDENT = frozenset({"no_eligible_course", "courses_exhausted"})


def courses_open_to_student(
    options: Iterable[Mapping[str, Any]],
    passed: set[str],
    studying: set[str],
    *,
    on_the_list: Collection[str] = (),
    strict_passed_only: bool = False,
    earned_credits: int = 0,
    registered_credits: int = 0,
) -> list[str]:
    """Which of a slot's published courses (``ElectiveSelection.resolve``) a student can take.

    Their prerequisites are met, and they are not passed, being studied or already
    ``on_the_list`` of courses the student is recommended.
    """
    return [
        option["course_code"]
        for option in options
        if not any(option["course_code"] in codes for codes in (passed, studying, on_the_list))
        and evaluate_prerequisites(
            [
                normalize_code(part)
                for part in str(option["prerequisites_csv"] or "").split(",")
                if part.strip()
            ],
            passed,
            studying,
            strict_passed_only=strict_passed_only,
            earned_credits=earned_credits,
            registered_credits=registered_credits,
        ).met
    ]


def match_slots_to_courses(candidates: Mapping[str, list[str]]) -> dict[str, str]:
    """Give as many of one student's slots as possible a course of their own.

    Taking each slot's best course in turn can strand a later slot whose only
    course an earlier one took, when the earlier slot had another course it
    could just as well have had: ``DS1`` offering A and B and ``DS3`` offering
    only A is served in full by DS1->B, DS3->A, but handing A to DS1 first
    leaves DS3 with nothing. That mattered little while an unfillable slot was
    dropped in silence; now that it is reported, a greedy pass would send the
    department looking for a course to map that it does not actually need.

    So this is a maximum bipartite matching (Kuhn's algorithm) over a handful of
    slots, which is exact. Each slot's list is already in preference order, and
    augmenting paths are followed in that order, so the result stays stable and
    still favours the least-used courses. Which slots stay empty does not depend
    on that order, only on what each slot could be filled with.
    """
    course_of_slot: dict[str, str] = {}
    slot_of_course: dict[str, str] = {}

    def augment(slot: str, seen: set[str]) -> bool:
        for course in candidates.get(slot, ()):
            if course in seen:
                continue
            seen.add(course)
            holder = slot_of_course.get(course)
            if holder is None or augment(holder, seen):
                slot_of_course[course] = slot
                course_of_slot[slot] = course
                return True
        return False

    for slot in sorted(candidates):
        augment(slot, set())
    return course_of_slot


def leave_out_unfillable_slots(
    all_recs: dict[int, list[str]],
    unfilled: Callable[[dict[int, list[str]]], Mapping[int, Mapping[str, str]]],
    recommend: Callable[..., Mapping[int, list[str]]],
) -> dict[int, dict[str, str]]:
    """Recommend again, without it, for every student with a slot no course can fill.

    The recommender fills a student's credit hours before anyone knows whether a slot
    becomes a course. A slot that does not would keep its hours, and a real course that
    fits them would be missing. What comes in its place can be another slot nothing can
    fill, so this goes on until every slot left can have a course. It ends: a student is
    asked about again only when one more of their handful of slots is left out.

    ``unfilled(recs)`` says which slots stay without a course, and why:
    ``{student: {slot: reason}}``. ``recommend(student_ids, leave_out={student: slots})``
    is the recommender ``all_recs`` came from. The lists are replaced inside
    ``all_recs``, so the students keep their order.

    Returns everything left out, in the shape ``unfilled`` answers in, for the caller to
    report: a slot must never vanish in silence.
    """
    left_out: dict[int, dict[str, str]] = {}
    pending = all_recs
    while pending:
        again: dict[int, set[str]] = {}
        for sid, slots in unfilled(pending).items():
            if slots.keys() - left_out.get(sid, {}).keys():
                left_out.setdefault(sid, {}).update(slots)
                again[sid] = set(left_out[sid])
        if not again:
            break
        fresh = recommend(list(again), leave_out=again)
        pending = {
            sid: [code for code in fresh.get(sid, ()) if normalize_code(code) not in slots]
            for sid, slots in again.items()
        }
        all_recs.update(pending)
    return left_out


def add_unpublished_slots(
    all_recs: dict[int, list[str]],
    left_out: Mapping[int, Mapping[str, str]],
    recommend: Callable[..., Mapping[int, list[str]]],
) -> None:
    """Put the slots whose courses are not known back, by name, after a student's courses.

    They keep their rank among themselves and fill the hours the courses leave. One that
    does not fit waits for a later term, like any course that does not fit. The courses
    in ``all_recs`` stay exactly as ``leave_out_unfillable_slots`` settled them;
    ``left_out`` is its answer and ``recommend`` the same recommender.
    """
    unknown: dict[int, set[str]] = {}
    for sid, slots in left_out.items():
        if names := {slot for slot, why in slots.items() if why not in NO_COURSE_FOR_STUDENT}:
            unknown[sid] = names
    if not unknown:
        return
    impossible = {sid: left_out[sid].keys() - names for sid, names in unknown.items()}
    fresh = recommend(list(unknown), leave_out=impossible, put_last=unknown)
    for sid, names in unknown.items():
        by_name = [code for code in fresh.get(sid, ()) if normalize_code(code) in names]
        all_recs[sid] = [*all_recs[sid], *by_name]
