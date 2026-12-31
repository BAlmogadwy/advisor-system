"""Classic Generate/Optimise selection policy, separate from public score layouts.

The 6/7/9-element student score remains a reporting contract. Hard student
coverage is protected component by component; instructor campus working days
and actual idle minutes then lead the quality decision.

With ``TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY`` the strict per-instructor day and
idle veto gives way to the owner's day-off rulings R1-R5 (2026-10-19): see
``DayOffPolicy`` at the end of this module.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from math import inf, isfinite
from typing import Any, ClassVar

from django.conf import settings

from core.services.timetable_assignment_models import SectionState, TimetableEvaluationResult
from core.services.timetable_flags import is_english_access_rule_enabled
from core.services.timetable_group_week import LATE_CLASS
from core.services.timetable_student_assignment import is_tiered_score


def is_instructor_priority_enabled() -> bool:
    return bool(getattr(settings, "TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED", True))


def instructor_schedule_metrics(
    sections: Iterable[SectionState],
    section_instructor_ids: Mapping[str, frozenset[int]] | None,
) -> dict:
    """Count campus days and gaps in the UNION of each instructor's meetings.

    Overlapping/nested sessions must not create phantom idle time. Online
    sections neither create nor bridge a campus gap, matching the evaluator.
    String instructor keys survive JSON persistence without changing identity.
    """
    intervals: dict[tuple[str, int], list[tuple[int, int]]] = defaultdict(list)
    instructors = {str(i) for ids in (section_instructor_ids or {}).values() for i in ids}
    for section in sections:
        if section.delivery_is_online or section.is_online:
            continue
        for instructor in (section_instructor_ids or {}).get(section.section_id, ()):
            for meeting in section.meetings:
                intervals[(str(instructor), meeting.day)].append(
                    (meeting.start_min, meeting.end_min)
                )
    days = dict.fromkeys(sorted(instructors), 0)
    idle_by_instructor = dict.fromkeys(sorted(instructors), 0)
    for (instructor_key, _day), meetings in intervals.items():
        days[instructor_key] += 1
        end = None
        for start, finish in sorted(meetings):
            if end is not None:
                idle_by_instructor[instructor_key] += max(0, start - end)
            end = max(end or 0, finish)
    return {
        "working_days": sum(days.values()),
        "idle_minutes": sum(idle_by_instructor.values()),
        "idle_minutes_by_instructor": idle_by_instructor,
        "working_days_by_instructor": days,
        "affected_instructors": len(instructors),
    }


def schedule_metrics_of(evaluation: TimetableEvaluationResult) -> dict:
    return (evaluation.quality_score or {}).get("instructor_schedule") or {}


def instructor_focus_courses(
    sections: Iterable[SectionState],
    section_instructor_ids: Mapping[str, frozenset[int]] | None,
    limit: int = 10,
) -> list[str]:
    """Target busy instructor weeks even when student seating has no hotspots."""
    if not is_instructor_priority_enabled() or not section_instructor_ids:
        return []
    by_instructor = defaultdict(list)
    for section in sections:
        if not (section.delivery_is_online or section.is_online):
            for instructor in section_instructor_ids.get(section.section_id, ()):
                by_instructor[instructor].append(section)
    course_priorities: dict[str, tuple[int, int]] = {}
    for instructor, taught in by_instructor.items():
        metrics = instructor_schedule_metrics(
            taught, {s.section_id: frozenset({instructor}) for s in taught}
        )
        priority = (metrics["working_days"], metrics["idle_minutes"])
        for section in taught:
            course_priorities[section.course_code] = max(
                priority, course_priorities.get(section.course_code, (0, 0))
            )
    return sorted(
        course_priorities,
        key=lambda course: (-course_priorities[course][0], -course_priorities[course][1], course),
    )[: max(0, limit)]


#: The same-time rule: what a ranking charges for one class that stands apart from its
#: teacher's other section of the course, in minutes of waiting a week. Two sections
#: have about 50 students, so each of them may wait 8 minutes more to keep such a class
#: beside its partner. Measured on whole weeks of 186 sections (2026-12-30): with it 68
#: to 80 % of these classes are back to back, without it 60 to 72 %, with as many seats
#: and the same waiting.
CLASS_APART_MINUTES = 400
_WAITING = 4  # where both score layouts hold the students' waiting
_GENERAL = 5  # and the tiered one the seats missing in general courses

#: A class may lose its room to a step that seats one student for every so many minutes
#: without one: 15 students for a class of 75 minutes, as the planning of the week has it
#: (``timetable_group_week``: ``FORBIDDEN`` and ``NO_SEAT``).
MINUTES_FOR_A_SEAT = 5


def ranked_score(evaluation: TimetableEvaluationResult) -> tuple[int, ...]:
    """The student score as the rankings read it: with ``CLASS_APART_MINUTES`` on the
    waiting for each class apart (the ``section_pairs`` band), and, while weeks are planned
    group by group, with what the distances cost (its ``price``) and with the minutes in
    which classes have no room (``minutes_without_room``). The last is a low price, 75 for a
    class: the planning looks for rooms, the steps after it keep them
    (``lost_room_refuses``). A timetable that avoids late classes (the ``late_classes`` band)
    has ``LATE_CLASS`` for each of them on the waiting, and the seats missing in general
    courses BEFORE the waiting: so no number of late classes buys a seat, whatever the course.
    Without the bands (the same-time rule off, nothing avoided) it is the score. The gates,
    the saved result and the pages keep the score itself."""
    score = tuple(evaluation.lexicographic_score)
    quality = evaluation.quality_score or {}
    pairs, late = quality.get("section_pairs"), quality.get("late_classes")
    if not pairs and late is None:
        return score
    waiting = score[_WAITING]
    if pairs:
        waiting += CLASS_APART_MINUTES * pairs["apart"] + pairs.get("price", 0)
        waiting += quality.get("minutes_without_room", 0)
    if late is not None:
        waiting += LATE_CLASS * late
        if is_tiered_score(score):
            return (*score[:_WAITING], score[_GENERAL], waiting, *score[_GENERAL + 1 :])
    return (*score[:_WAITING], waiting, *score[_WAITING + 1 :])


def late_class_count(evaluation: TimetableEvaluationResult) -> int:
    """The late classes a week of a timetable that avoids them, 0 for every other one."""
    return int((evaluation.quality_score or {}).get("late_classes", 0))


def evaluation_order_key(evaluation: TimetableEvaluationResult) -> tuple:
    """Rank comparable evaluations without changing their serialized scores."""
    score = ranked_score(evaluation)
    metrics = schedule_metrics_of(evaluation)
    if not is_instructor_priority_enabled() or not metrics.get("affected_instructors"):
        return score
    return (
        score[:4]
        + (
            int(metrics["working_days"]),
            int(metrics["idle_minutes"]),
        )
        + score[4:]
    )


def instructor_day_regressions(before: Mapping, after: Mapping) -> list[dict]:
    """No instructor may pay for another instructor's shorter working week."""
    before_days = before.get("working_days_by_instructor") or {}
    after_days = after.get("working_days_by_instructor") or {}
    return [
        {
            "metric": "instructor_working_days",
            "label": f"Instructor {instructor} working days",
            "instructor_id": str(instructor),
            "before": int(days),
            "after": int(after_days.get(str(instructor), after_days.get(instructor, 0))),
            "delta": int(after_days.get(str(instructor), after_days.get(instructor, 0)))
            - int(days),
        }
        for instructor, days in before_days.items()
        if int(after_days.get(str(instructor), after_days.get(instructor, 0))) > int(days)
    ]


def _measured_nonnegative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not isfinite(value) or value < 0 or int(value) != value:
        return None
    return int(value)


def _instructor_metric_regressions(
    before: Mapping,
    after: Mapping,
    *,
    total_key: str,
    individual_key: str,
    metric: str,
    label: str,
) -> list[dict]:
    before_values = {str(i): value for i, value in (before.get(individual_key) or {}).items()}
    after_values = {str(i): value for i, value in (after.get(individual_key) or {}).items()}
    required = {
        str(i)
        for metrics in (before, after)
        for key in ("working_days_by_instructor", "idle_minutes_by_instructor")
        for i in (metrics.get(key) or {})
    }
    regressions = []
    for instructor in sorted(required):
        old = _measured_nonnegative_int(before_values.get(instructor))
        new = _measured_nonnegative_int(after_values.get(instructor))
        if old is None or new is None:
            regressions.append(
                {
                    "metric": f"{metric}_evidence",
                    "label": f"Instructor {instructor} {label} evidence missing",
                    "instructor_id": instructor,
                    "before": old,
                    "after": new,
                    "delta": None,
                }
            )
        elif new > old:
            regressions.append(
                {
                    "metric": metric,
                    "label": f"Instructor {instructor} {label}",
                    "instructor_id": instructor,
                    "before": old,
                    "after": new,
                    "delta": new - old,
                }
            )
    old_total = _measured_nonnegative_int(before.get(total_key))
    new_total = _measured_nonnegative_int(after.get(total_key))
    total_metric = metric.replace("instructor_", "instructor_total_", 1)
    known_teachers = (
        required or before.get("affected_instructors") or after.get("affected_instructors")
    )
    complete_totals = all(
        _measured_nonnegative_int(metrics.get("affected_instructors")) == len(required)
        and all(_measured_nonnegative_int(values.get(i)) is not None for i in required)
        and total == sum(values[i] for i in required)
        for metrics, values, total in (
            (before, before_values, old_total),
            (after, after_values, new_total),
        )
    )
    if known_teachers and (
        not required or old_total is None or new_total is None or not complete_totals
    ):
        regressions.append(
            {
                "metric": f"{total_metric}_evidence",
                "label": f"Total instructor {label} evidence missing",
                "before": old_total,
                "after": new_total,
                "delta": None,
            }
        )
    elif old_total is not None and new_total is not None and new_total > old_total:
        regressions.append(
            {
                "metric": total_metric,
                "label": f"Total instructor {label}",
                "before": old_total,
                "after": new_total,
                "delta": new_total - old_total,
            }
        )
    return regressions


def instructor_idle_regressions(before: Mapping, after: Mapping) -> list[dict]:
    """Protect every teacher's union idle and its total; unknown is not zero.

    Independent of the priority flag so secondary quality passes can enforce
    an explicitly requested no-regression contract even in legacy mode.
    """
    return _instructor_metric_regressions(
        before,
        after,
        total_key="idle_minutes",
        individual_key="idle_minutes_by_instructor",
        metric="instructor_idle_minutes",
        label="idle minutes",
    )


def instructor_schedule_regressions(before: Mapping, after: Mapping) -> list[dict]:
    """Strict day and idle ceilings for optional changes, including evidence."""
    return _instructor_metric_regressions(
        before,
        after,
        total_key="working_days",
        individual_key="working_days_by_instructor",
        metric="instructor_working_days",
        label="working days",
    ) + instructor_idle_regressions(before, after)


def availability_violation_count(evaluation: TimetableEvaluationResult) -> int:
    """The evaluator's teaching-time side-band (``quality_score``), 0 when absent:
    meetings a charged teacher may not teach. Every relation that vetoes a rise
    in instructor overloads vetoes a rise in this too."""
    side_band = (evaluation.quality_score or {}).get("instructor_availability") or {}
    return int(side_band.get("violations", 0))


def english_access_band_of(evaluation: TimetableEvaluationResult) -> dict | None:
    """The evaluator's English access side-band (``quality_score['english_access']``),
    or ``None`` when absent (rule off, or no English section on the board)."""
    band = (evaluation.quality_score or {}).get("english_access")
    return band if isinstance(band, dict) else None


def english_access_violation_count(evaluation: TimetableEvaluationResult) -> int:
    """The English access measure V of an evaluation (docs/ENGLISH-ACCESS-DOR.md),
    0 when the side-band is absent, whatever the rule's flag. The relations read
    V through ``english_access_verdict``, the repairs through
    ``english_access_rule_count``."""
    band = english_access_band_of(evaluation)
    return int(band.get("violations", 0)) if band else 0


def english_access_rule_count(evaluation: object) -> int:
    """V as the mandatory repairs' least-harm keys and reports read it
    (docs/ENGLISH-ACCESS-DOR.md D.17-D.20): the evaluation's
    ``english_access_violation_count`` while ``TIMETABLE_ENGLISH_ACCESS_RULE`` is
    on, and 0 with it off (even on an evaluation that carries a band), so the
    rule off leaves every key exactly as before. An object with no
    ``quality_score`` reads 0. The acceptance relations and the candidate rank
    do not read it alone: they read ``english_access_verdict``, which also
    weighs the placed sections and the hard student positions."""
    if not is_english_access_rule_enabled():
        return 0
    if not isinstance(getattr(evaluation, "quality_score", None), Mapping):
        return 0
    return english_access_violation_count(evaluation)  # type: ignore[arg-type]


def english_access_facts(evaluation: object) -> tuple[int, int] | None:
    """``(V, placed sections)`` of an evaluation as the relations read them, or
    ``None`` when the rule is off or the evaluation has no English access band
    (no English section on its board): then no relation compares V, exactly as
    with the rule off. ``placed sections`` is the band's ``placed_sections`` (the
    sections with at least one meeting, docs/ENGLISH-ACCESS-DOR.md A.3)."""
    if not is_english_access_rule_enabled():
        return None
    quality = getattr(evaluation, "quality_score", None)
    if not isinstance(quality, Mapping):
        return None
    band = quality.get("english_access")
    if not isinstance(band, Mapping):
        return None
    return int(band.get("violations", 0)), int(band.get("placed_sections", 0))


def english_access_refuses(candidate: tuple[int, int] | None, base: tuple[int, int] | None) -> bool:
    """The V veto on ``english_access_facts``: the candidate's V exceeds the
    board in hand's while it places no more sections. V counts only placed
    sections, so a board that places MORE sections is never refused for V
    (placing a missing section ranks above V); either side without a band
    vetoes nothing."""
    return (
        candidate is not None
        and base is not None
        and candidate[1] <= base[1]
        and candidate[0] > base[0]
    )


def english_access_verdict(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    base: TimetableEvaluationResult | None = None,
) -> str | None:
    """The English access rule's say in one comparison, the one rule every
    acceptance relation reads (docs/ENGLISH-ACCESS-DOR.md C.13-C.15).

    ``base`` is the board in hand (default: the incumbent, which is then also the
    ranking reference). Returns:

    - ``'refuse'``: V(candidate) > V(base) while the candidate places no more
      sections than the base (``english_access_refuses``). A candidate placing
      more sections is never refused for V, and a dropped or unplaced blocking
      section can only lower V, so V never rewards a board that places fewer.
    - ``'worse'``: the candidate places as many sections as the incumbent and has
      a higher V: it never beats the incumbent.
    - ``'better'``: the candidate places as many sections as the incumbent, no
      fewer than the base, its four hard student positions are each no worse than
      the base's, and its V is lower: V ranks above every student-score position.
      A V gain never buys a hard student position, in every mode.
    - ``None``: V does not decide (equal V, unequal placement, a hard position
      worse than the base's, a missing band, or the rule off); the relation's
      original comparison decides, exactly as with the rule off.
    """
    if base is None:
        base = incumbent
    mine = english_access_facts(candidate)
    if mine is None:
        return None
    here = english_access_facts(base)
    if english_access_refuses(mine, here):
        return "refuse"
    theirs = english_access_facts(incumbent)
    if theirs is None or mine[1] != theirs[1] or mine[0] == theirs[0]:
        return None
    if mine[0] > theirs[0]:
        return "worse"
    if here is None or mine[1] < here[1]:
        return None
    new, old = tuple(candidate.lexicographic_score), tuple(base.lexicographic_score)
    if len(new) != len(old) or any(n > o for n, o in zip(new[:_HARD], old[:_HARD], strict=True)):
        return None
    return "better"


def section_pairs_refuse(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    base: TimetableEvaluationResult,
) -> bool:
    """The same-time rule's say in one optional step (owner, 2026-12-30: "we try our
    best to keep each 2 sections back to back"): a step that takes the classes of one
    teacher's two sections apart is refused, unless it buys something that comes
    first: a seat, a teacher's first free day, or an English gain. (Their price in the
    ranking, ``ranked_score``, says whether that is worth it.) The steps of the
    searches ask it (``evaluation_is_better``); the stage boundaries, the stages that
    look for seats and the repairs of a hard rule never do. No say with the rule off
    (no ``section_pairs`` band)."""
    mine = (candidate.quality_score or {}).get("section_pairs")
    here = (base.quality_score or {}).get("section_pairs")
    if not mine or not here or mine["apart"] <= here["apart"]:
        return False
    return not (
        _seats_somebody(tuple(candidate.lexicographic_score), tuple(base.lexicographic_score))
        or _without_a_free_day(candidate) < _without_a_free_day(base)
        or english_access_verdict(candidate, incumbent, base) == "better"
    )


def late_class_refuses(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    base: TimetableEvaluationResult,
) -> bool:
    """In a timetable that avoids late classes (the ``late_classes`` band) an optional step
    that adds one is refused, unless it buys something that comes first: a seat, a teacher's
    first free day, or an English gain. A teacher's idle ranks before the waiting, where the
    price of a late class stands, so without this any minute of it would buy one. And a step
    that saves some sells no seat for them (``_sells_a_seat``). The same steps ask it as
    ``section_pairs_refuse``. No say without the band."""
    more = late_class_count(candidate) - late_class_count(base)
    if more <= 0:
        return more < 0 and _sells_a_seat(candidate, incumbent, base)
    return not (
        _seats_somebody(tuple(candidate.lexicographic_score), tuple(base.lexicographic_score))
        or _without_a_free_day(candidate) < _without_a_free_day(base)
        or english_access_verdict(candidate, incumbent, base) == "better"
    )


def lost_seat_refuses(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    base: TimetableEvaluationResult,
) -> bool:
    """While weeks are planned group by group, an optional step that leaves more courses
    without a seat is refused, unless it wins a seat that counts more or is an English gain:
    the planning gives the seats before everything else, and no later step sells them, not
    for a teacher's first free day either. (The tiered score does: a seat in a general course
    for 120 minutes of waiting, and for any minute of a teacher's idle, which ranks before
    both.) No say without the ``price`` of the ``section_pairs`` band, which such a week has
    with the tiered score. The older score has one count of the seats, a hard position."""
    if "price" not in ((base.quality_score or {}).get("section_pairs") or {}):
        return False
    return _sells_a_seat(candidate, incumbent, base)


def _sells_a_seat(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    base: TimetableEvaluationResult,
) -> bool:
    """More courses are left without a seat, for neither a seat that counts more nor an
    English gain."""
    new, old = tuple(candidate.lexicographic_score), tuple(base.lexicographic_score)
    return (
        without_a_seat(new) > without_a_seat(old)
        and new[:_WAITING] >= old[:_WAITING]
        and english_access_verdict(candidate, incumbent, base) != "better"
    )


def lost_room_refuses(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    base: TimetableEvaluationResult,
) -> bool:
    """An optional step that leaves classes without a room for more minutes (the
    ``minutes_without_room`` band) is refused, unless it seats as many students for them as
    the planning of the week asks for a room (``MINUTES_FOR_A_SEAT``), or is an English
    gain. A teacher's first free day is worth one seat there, so it buys no room. The steps
    of the searches and of the exact seat stage are asked; the recovery of the seats in
    general courses (``timetable_secondary_recovery``) counts the rooms its own way. No say
    without the band."""
    lost = _without_room(candidate) - _without_room(base)
    if lost <= 0:
        return False
    new, old = tuple(candidate.lexicographic_score), tuple(base.lexicographic_score)
    return (
        lost > MINUTES_FOR_A_SEAT * (without_a_seat(old) - without_a_seat(new))
        and english_access_verdict(candidate, incumbent, base) != "better"
    )


def _without_room(evaluation: TimetableEvaluationResult) -> int:
    return int((evaluation.quality_score or {}).get("minutes_without_room", 0))


def without_a_seat(score: tuple[int, ...]) -> int:
    """The courses without a seat in all. Tiered: T1, T2 over the tolerance, and the soft
    rest. Legacy: one count."""
    return sum(score[i] for i in ((2, 3, 5) if is_tiered_score(score) else (2,)))


def _seats_somebody(new: tuple[int, ...], old: tuple[int, ...]) -> bool:
    """A seat that counts more (the hard positions, in their order: a student at high
    risk, a main course), or fewer courses without a seat in all."""
    if len(new) != len(old):
        return False
    return new[:_WAITING] < old[:_WAITING] or without_a_seat(new) < without_a_seat(old)


def _without_a_free_day(evaluation: TimetableEvaluationResult) -> int:
    """How many teachers work more than ``MAX_WORKING_DAYS`` days on this board."""
    days = schedule_metrics_of(evaluation).get("working_days_by_instructor") or {}
    return sum(1 for value in days.values() if int(value) > MAX_WORKING_DAYS)


def evaluation_is_better(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    *,
    day_ceilings: Mapping | None = None,
    idle_ceilings: Mapping | None = None,
    feasibility_ceilings: TimetableEvaluationResult | None = None,
) -> bool:
    """Accept quality gains only inside hard coverage, individual day and idle gates.

    The default ceilings ratchet against the incumbent. A caller comparing
    alternative moves in one iteration must pin feasibility to that iteration's
    board with ``feasibility_ceilings=current`` and its day metrics with
    ``day_ceilings=schedule_metrics_of(current)``. Otherwise a tentative winner
    could tighten a hard ceiling and reject a stronger valid alternative solely
    because of enumeration order. Ranking always compares against incumbent.

    Inside a run's ``day_off_scope`` the day-off policy's per-move relation
    decides instead, with ``feasibility_ceilings`` (else the incumbent) as the
    board in hand; the ``day_ceilings``/``idle_ceilings`` vetoes do not apply.

    The English access rule (``english_access_verdict``; no say with the rule
    off) comes first: a candidate whose V exceeds the board in hand's is refused
    whatever its score, unless it places more sections. Like every hard ceiling
    here the veto is read on ``feasibility_ceilings`` (else the incumbent), never
    on a tentative winner, so the gate never depends on enumeration order. Then,
    at equal placement, V ranks first against the incumbent, ahead of every
    student-score position, in both priority modes, but a lower V counts only
    when the four hard student positions are each no worse than the board in
    hand's (with priority off too, where they are otherwise not gated).

    With the same-time rule on, a candidate that takes a teacher's two sections apart
    and buys nothing that comes first is not better (``section_pairs_refuse``, on the
    same ceilings); nor, while weeks are planned group by group, is one that takes a seat
    from a student (``lost_seat_refuses``) or a room from a class (``lost_room_refuses``);
    nor, in a timetable that avoids late classes, one that adds such a class, or sells a seat
    to be rid of one (``late_class_refuses``).

    The relation is its vetoes, then its ranking, in one body
    (``_evaluation_relation``); ``evaluation_vetoes`` asks the vetoes alone.
    """
    in_hand = feasibility_ceilings if feasibility_ceilings is not None else incumbent
    return (
        _evaluation_relation(
            candidate,
            incumbent,
            day_ceilings=day_ceilings,
            idle_ceilings=idle_ceilings,
            feasibility_ceilings=feasibility_ceilings,
            rank=True,
        )
        and not section_pairs_refuse(candidate, incumbent, in_hand)
        and not lost_seat_refuses(candidate, incumbent, in_hand)
        and not lost_room_refuses(candidate, incumbent, in_hand)
        and not late_class_refuses(candidate, incumbent, in_hand)
    )


def evaluation_vetoes(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    *,
    day_ceilings: Mapping | None = None,
    idle_ceilings: Mapping | None = None,
    feasibility_ceilings: TimetableEvaluationResult | None = None,
) -> bool:
    """``evaluation_is_better``'s vetoes alone: True when none of them refuses
    ``candidate``; the ranking against ``incumbent`` is not asked. Inside a
    day-off scope these are ``DayOffPolicy.step_vetoes``. Optimise Current's
    exact seat stage reads them in place of a greedy ranking. A lost room
    (``lost_room_refuses``) is one of them; a pair taken apart is not, nor a seat in a
    general course, which that stage may give for one that counts more."""
    in_hand = feasibility_ceilings if feasibility_ceilings is not None else incumbent
    return _evaluation_relation(
        candidate,
        incumbent,
        day_ceilings=day_ceilings,
        idle_ceilings=idle_ceilings,
        feasibility_ceilings=feasibility_ceilings,
        rank=False,
    ) and not lost_room_refuses(candidate, incumbent, in_hand)


def _evaluation_relation(
    candidate: TimetableEvaluationResult,
    incumbent: TimetableEvaluationResult,
    *,
    day_ceilings: Mapping | None,
    idle_ceilings: Mapping | None,
    feasibility_ceilings: TimetableEvaluationResult | None,
    rank: bool,
) -> bool:
    """``evaluation_is_better`` (``rank``) or its vetoes alone (not ``rank``):
    every veto first, then, with ``rank``, the ranking."""
    base = feasibility_ceilings if feasibility_ceilings is not None else incumbent
    english = english_access_verdict(candidate, incumbent, base)
    if english == "refuse":
        return False
    policy = current_day_off_policy()
    if policy is not None:
        return policy._step(candidate, incumbent, base=base, rank=rank)
    if not is_instructor_priority_enabled():
        if not rank:
            return True
        if english is not None:  # 'better' or 'worse': (V,) + the score
            return english == "better"
        return ranked_score(candidate) < ranked_score(incumbent)
    feasibility = base
    old_score, new_score = feasibility.lexicographic_score, candidate.lexicographic_score
    if len(old_score) != len(new_score) or len(incumbent.lexicographic_score) != len(new_score):
        return False
    if any(new > old for old, new in zip(old_score[:4], new_score[:4], strict=True)):
        return False
    if candidate.instructor_overload_count > feasibility.instructor_overload_count:
        return False
    if availability_violation_count(candidate) > availability_violation_count(feasibility):
        return False
    candidate_metrics = schedule_metrics_of(candidate)
    incumbent_metrics = schedule_metrics_of(incumbent)
    ceiling_metrics = day_ceilings if day_ceilings is not None else incumbent_metrics
    idle_metrics = idle_ceilings if idle_ceilings is not None else ceiling_metrics
    # Missing instructor evidence is not evidence of a zero-day/zero-idle board.
    # All evaluations within a search must retain the same resolved teachers.
    required_metrics = (
        incumbent_metrics,
        ceiling_metrics,
        idle_metrics,
        schedule_metrics_of(feasibility),
    )
    required_instructors = {
        str(instructor)
        for metrics in required_metrics
        for instructor in (metrics.get("working_days_by_instructor") or {})
    }
    candidate_instructors = {
        str(instructor)
        for instructor in (candidate_metrics.get("working_days_by_instructor") or {})
    }
    if any(metrics.get("affected_instructors") for metrics in required_metrics) and (
        not candidate_metrics.get("affected_instructors")
        or not {"working_days", "idle_minutes"}.issubset(candidate_metrics)
        or not required_instructors.issubset(candidate_instructors)
    ):
        return False
    if instructor_day_regressions(ceiling_metrics, candidate_metrics):
        return False
    if instructor_idle_regressions(idle_metrics, candidate_metrics):
        return False
    if not rank:
        return True
    if english is not None:  # 'better' or 'worse': (V,) + evaluation_order_key
        return english == "better"
    return evaluation_order_key(candidate) < evaluation_order_key(incumbent)


# ── Day-off policy: the owner's rulings R1-R5 (2026-10-19) ───────────────────
#
# R1 The teaching week is SUN-THU. Every instructor keeps at least one day off
#    wherever possible (at most 4 working days); no optional change ADDS a 5th.
# R2 A SPARE day off (an instructor on 3 working days or fewer) may be given up,
#    never above 4 days, only for a student gain: the full score strictly better
#    and the four hard positions each no worse.
# R3 Whoever gives up a spare day may gain at most 60 idle minutes per day given
#    up, against the run's start, cumulatively and absolutely.
# R4 One instructor's idle may rise only if the TOTAL instructor idle strictly
#    falls. This replaces the strict per-instructor idle ceiling.
# R5 Compaction spends student gap only on a FIRST day off (5 -> 4 days); see
#    ``timetable_instructor_compaction``. Likewise the day trade's idle
#    allowance (255) covers only an instructor's first day off; a second or
#    third day off may raise their idle only under R4 (owner, 2026-10-20).
# Days and idle are judged per person against the run's start A, so a change of
# who teaches what between stages is judged on the same ledger.
#
# Owner ruling (2026-11-22): fixing a teaching-time rule violation may cost a
# teacher an extra working day (never the last day off: R1's fifth day stays
# forbidden). A violation stays a warning, never a publish blocker. Only the
# teaching-time repair (``repair_instructor_availability``) has this permission,
# and only when no cell the week gate allows exists. What the repair spends is
# credited to that teacher's baseline in the run's final gates
# (``DayOffPolicy.with_credit``; ``availability_repair_credit`` in the runner):
# a rise beyond the credit blocks exactly as before.

TEACHING_WEEK = 5  # R1: SUN-THU
MAX_WORKING_DAYS = 4  # R1: at least one day off
SPARE_DAY_IDLE = 60  # R3: idle minutes per spare day given up
_HARD = 4  # the hard student positions, each a gate


def is_day_off_policy_active() -> bool:
    """The day-off rulings replace the strict veto: the flag AND instructor priority."""
    return (
        bool(getattr(settings, "TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY", False))
        and is_instructor_priority_enabled()
    )


def _count(value: object) -> int | None:
    """A measured count: a non-negative int (a bool is not one)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _maps(raw_days: object, raw_idle: object) -> tuple[dict[str, int], dict[str, int]] | None:
    """Days and idle by instructor (string keys), or None: a non-int, bool or
    negative value, two keys for one instructor, or different instructors."""
    if not isinstance(raw_days, Mapping) or not isinstance(raw_idle, Mapping):
        return None
    days: dict[str, int] = {}
    idle: dict[str, int] = {}
    for target, raw in ((days, raw_days), (idle, raw_idle)):
        for teacher, value in raw.items():
            count = _count(value)
            if count is None or str(teacher) in target:
                return None
            target[str(teacher)] = count
    return (days, idle) if set(days) == set(idle) else None


def _per_teacher(metrics: object) -> tuple[dict[str, int], dict[str, int]] | None:
    """Validated ``(days, idle)`` of one schedule measurement, or None when its
    evidence is incomplete (see ``_maps``), a total is not its per-instructor
    sum, or the head count is not the number of instructors."""
    if not isinstance(metrics, Mapping):
        return None
    maps = _maps(
        metrics.get("working_days_by_instructor"), metrics.get("idle_minutes_by_instructor")
    )
    if maps is None:
        return None
    days, idle = maps
    if _count(metrics.get("working_days")) != sum(days.values()):
        return None
    if _count(metrics.get("idle_minutes")) != sum(idle.values()):
        return None
    if "affected_instructors" in metrics and _count(metrics["affected_instructors"]) != len(days):
        return None
    return days, idle


def _saved_day_idle() -> int:
    """The existing day trade's idle allowance per saved day (``teacher_bounds``)."""
    from core.services.timetable_pr4_instructor import (
        get_instructor_day_trade_config,
        is_instructor_day_trade_active,
    )

    if not is_instructor_day_trade_active():
        return 0
    return max(0, int(get_instructor_day_trade_config()["idle_allowance"]))


@dataclass(frozen=True)
class DayOffAnchor:
    """The run's start A, frozen when the run starts.

    ``days``/``idle`` cover every instructor of the run. ``padded``: with one
    teacher per section an instructor a measurement does not mention teaches
    nothing on that board and reads 0; under the union charging a missing
    instructor is missing evidence, as in the strict gates. ``saved_idle`` is
    the existing day trade's idle allowance per day saved (0 unless active).
    """

    days: dict[str, int]
    idle: dict[str, int]
    total_idle: int
    padded: bool
    saved_idle: int

    @classmethod
    def from_metrics(
        cls, metrics: Mapping, *, padded: bool, universe: Iterable = ()
    ) -> DayOffAnchor | None:
        """A from one measurement (None when its evidence is incomplete)."""
        per = _per_teacher(metrics)
        if per is None:
            return None
        days, idle = per
        if padded:
            for teacher in universe:
                days.setdefault(str(teacher), 0)
                idle.setdefault(str(teacher), 0)
        return cls(
            days=dict(sorted(days.items())),
            idle=dict(sorted(idle.items())),
            total_idle=sum(idle.values()),
            padded=padded,
            saved_idle=_saved_day_idle(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "days": dict(self.days),
            "idle": dict(self.idle),
            "total_idle": self.total_idle,
            "padded": self.padded,
            "saved_idle": self.saved_idle,
        }

    @classmethod
    def from_dict(cls, data: object) -> DayOffAnchor | None:
        if not isinstance(data, Mapping):
            return None
        maps = _maps(data.get("days"), data.get("idle"))
        padded, saved_idle = data.get("padded"), _count(data.get("saved_idle"))
        if maps is None or not isinstance(padded, bool) or saved_idle is None:
            return None
        days, idle = maps
        if _count(data.get("total_idle")) != sum(idle.values()):
            return None
        return cls(
            days=dict(sorted(days.items())),
            idle=dict(sorted(idle.items())),
            total_idle=sum(idle.values()),
            padded=padded,
            saved_idle=saved_idle,
        )

    def start_bounds(self) -> dict[str, tuple[int, int, int]]:
        """The run-start re-pick's bounds (C5): ``day_off_bounds`` at A."""
        return day_off_bounds(self, self.days, self.idle)


def _idle_allowance(start: DayOffAnchor, before: int, after: int) -> int:
    """Idle minutes an instructor may gain against the run's start: 60 a spare
    day given up (R3); the day trade's allowance for a FIRST day off (5 working
    days -> 4 or fewer); nothing for a second or third day off, whose idle may
    rise only when the total falls (R4; owner, 2026-10-20)."""
    if after > before:
        return SPARE_DAY_IDLE * (after - before)
    if before > MAX_WORKING_DAYS >= after:
        return start.saved_idle
    return 0


def day_off_bounds(
    start: DayOffAnchor, days: Mapping[str, int], idle: Mapping[str, int]
) -> dict[str, tuple[int, int, int]]:
    """``teacher_bounds`` (days, idle, idle per day saved) for a teacher re-pick
    on a board where each instructor works ``days`` with ``idle``: no
    instructor's days rise; idle up to what the ledger lets them hold there (a
    spare day given up earlier keeps its R3 minutes); and a day saved below that
    earns the day trade's allowance only while it would be a first day off."""
    return {
        i: (
            days[i],
            max(idle[i], start.idle[i] + _idle_allowance(start, before, days[i])),
            start.saved_idle if days[i] > MAX_WORKING_DAYS else 0,
        )
        for i, before in start.days.items()
    }


@dataclass(frozen=True)
class DayOffMeasure:
    """One board against the run's start: each instructor's days, idle and the
    part of their idle rise an allowance covers, the breach vector
    V = (R1, R2, R3, R4) and the idle rises nothing sanctions (E)."""

    days: dict[str, int]
    idle: dict[str, int]
    covered: dict[str, int]
    breaches: tuple[int, int, int, int]
    unsanctioned: int
    student_gain: bool

    @property
    def fives(self) -> int:
        """Instructors with no day off."""
        return sum(1 for days in self.days.values() if days > MAX_WORKING_DAYS)

    @property
    def idle_adjusted(self) -> int:
        """Idle net of the R3 and saved-day allowances actually used."""
        return sum(self.idle[i] - self.covered[i] for i in self.idle)

    @property
    def total_days(self) -> int:
        return sum(self.days.values())

    @property
    def total_idle(self) -> int:
        return sum(self.idle.values())

    def instructor_key(self) -> tuple[int, int, int, int]:
        return (self.fives, self.idle_adjusted, self.total_days, self.total_idle)


def _hard_no_worse(new: tuple, old: tuple) -> bool:
    return all(n <= o for n, o in zip(new[:_HARD], old[:_HARD], strict=True))


def _student_gain(score: tuple, start: tuple) -> bool:
    """R2's student gain: the full score strictly better, the hard positions
    each no worse."""
    return len(score) == len(start) and _hard_no_worse(score, start) and score < start


def _no_new_breach(new: DayOffMeasure, old: DayOffMeasure) -> bool:
    """The ratchet: no component of V grows."""
    return all(n <= o for n, o in zip(new.breaches, old.breaches, strict=True))


def _adds_fifth_day(new: DayOffMeasure, old: DayOffMeasure) -> bool:
    return any(days > MAX_WORKING_DAYS >= old.days[i] for i, days in new.days.items())


def _days_rise(new: DayOffMeasure, old: DayOffMeasure) -> bool:
    return any(days > old.days[i] for i, days in new.days.items())


def _spare_day_paid_in_idle(new: DayOffMeasure, old: DayOffMeasure) -> bool:
    """One change frees a second or third day off (an instructor already on at
    most 4 working days) at a rise in that instructor's own idle while the
    total does not fall. The day trade's allowance is for a first day off only
    (owner, 2026-10-20), so a later day may not spend what is left of it."""
    if new.total_idle < old.total_idle:
        return False
    return any(
        days < old.days[i] <= MAX_WORKING_DAYS and new.idle[i] > old.idle[i]
        for i, days in new.days.items()
    )


@dataclass(frozen=True)
class DayOffPolicy:
    """The one acceptance relation of a run: its start A and the start's score.

    ``key`` ranks the four hard student positions, then instructors with no day
    off (R1), then instructor idle net of the R3 and saved-day allowances, then
    the rest of the student score (``ranked_score``), then total working days (spare
    days) and raw idle. ``core`` judges a stage's output against its input: hard positions,
    overloads and V can only shrink, no 5th day is added, and the key falls (a
    strict partial order, so committed stages compose). ``step`` judges a move
    inside a scan: ``core`` against the board in hand, plus R2 per move (a day
    given up must buy a strictly better score) and no second or third day off
    paid in its teacher's idle unless the total falls. ``swap_ok`` judges a change of
    who teaches what on one layout, where the student score is fixed. ``core``
    and ``step`` read ``english_access_verdict``: the English access measure V
    (docs/ENGLISH-ACCESS-DOR.md, not the breach vector) is gated on the board in
    hand unless more sections are placed, and at equal placement ranks above the
    whole key when the hard positions are no worse; no say with its rule off.
    """

    VERSION: ClassVar[int] = 1

    anchor: DayOffAnchor
    score: tuple[int, ...]
    source: str

    def measure(self, metrics: object, score: Iterable[int]) -> DayOffMeasure | None:
        """``metrics`` against A, judged for R2 with ``score``; None when the
        evidence is incomplete or charges an instructor outside the run (one
        padded with zeros teaches nothing, so it is the same as absent)."""
        per = _per_teacher(metrics)
        if per is None:
            return None
        start = self.anchor
        outside = set(per[0]) - set(start.days)
        if outside and (not start.padded or any(per[0][i] or per[1][i] for i in outside)):
            return None
        if not start.padded and set(per[0]) != set(start.days):
            return None
        days = {i: per[0].get(i, 0) for i in start.days}
        idle = {i: per[1].get(i, 0) for i in start.days}
        covered: dict[str, int] = {}
        fifth = given_up = over_allowance = unsanctioned = 0
        for i, before in start.days.items():
            rise = idle[i] - start.idle[i]
            gave = max(0, days[i] - before)
            covered[i] = min(max(0, rise), _idle_allowance(start, before, days[i]))
            if days[i] > MAX_WORKING_DAYS >= before:
                fifth += 1
            if gave:
                over_allowance += max(0, rise - covered[i])
            else:
                unsanctioned += max(0, rise - covered[i])
            given_up += gave
        gain = _student_gain(tuple(score), self.score)
        total = sum(idle.values())
        breaches = (
            fifth,
            given_up if given_up and not gain else 0,
            over_allowance,
            total - start.total_idle + 1 if unsanctioned and total >= start.total_idle else 0,
        )
        return DayOffMeasure(days, idle, covered, breaches, unsanctioned, gain)

    @staticmethod
    def _key(score: tuple, measured: DayOffMeasure | None) -> tuple:
        if measured is None:  # a board without evidence never wins
            return score[:_HARD] + (inf, inf) + score[_HARD:] + (inf, inf)
        return (
            score[:_HARD]
            + (measured.fives, measured.idle_adjusted)
            + score[_HARD:]
            + (measured.total_days, measured.total_idle)
        )

    def key(self, evaluation: TimetableEvaluationResult) -> tuple:
        measured = self.measure(schedule_metrics_of(evaluation), evaluation.lexicographic_score)
        return self._key(ranked_score(evaluation), measured)

    def core(self, out: TimetableEvaluationResult, inp: TimetableEvaluationResult) -> bool:
        """A stage's output against its input (stage boundaries, persist gates)."""
        return self._core(out, inp, rank=True)

    def core_vetoes(self, out: TimetableEvaluationResult, inp: TimetableEvaluationResult) -> bool:
        """``core``'s vetoes alone (its ranking is not asked): hard positions,
        overloads, availability, complete evidence, no new breach or fifth day,
        and V not refused."""
        return self._core(out, inp, rank=False)

    def _core(
        self, out: TimetableEvaluationResult, inp: TimetableEvaluationResult, *, rank: bool
    ) -> bool:
        new, old = tuple(out.lexicographic_score), tuple(inp.lexicographic_score)
        if len(new) != len(old) or not _hard_no_worse(new, old):
            return False
        if out.instructor_overload_count > inp.instructor_overload_count:
            return False
        if availability_violation_count(out) > availability_violation_count(inp):
            return False
        after = self.measure(schedule_metrics_of(out), new)
        before = self.measure(schedule_metrics_of(inp), old)
        if after is None or before is None:
            return False
        if not _no_new_breach(after, before) or _adds_fifth_day(after, before):
            return False
        # (V,) + _key at equal placement: the English access measure ranks above
        # the whole key; a stage that places more sections is judged on the key.
        english = english_access_verdict(out, inp)
        if english == "refuse":
            return False  # a veto (``"refuse" == "better"`` is False when ranked too)
        if not rank:
            return True
        if english is not None:
            return english == "better"
        return self._key(ranked_score(out), after) < self._key(ranked_score(inp), before)

    def step(
        self,
        candidate: TimetableEvaluationResult,
        incumbent: TimetableEvaluationResult,
        *,
        base: TimetableEvaluationResult,
    ) -> bool:
        """One move inside a scan: gated against ``base`` (the board in hand),
        ranked against ``incumbent`` (the scan's tentative winner or ``base``)."""
        return self._step(candidate, incumbent, base=base, rank=True)

    def step_vetoes(
        self,
        candidate: TimetableEvaluationResult,
        incumbent: TimetableEvaluationResult,
        *,
        base: TimetableEvaluationResult,
    ) -> bool:
        """``step``'s vetoes alone (its ranking against ``incumbent`` is not
        asked): everything ``step`` gates on ``base``, R2 per move and the spare
        day paid in idle included."""
        return self._step(candidate, incumbent, base=base, rank=False)

    def _step(
        self,
        candidate: TimetableEvaluationResult,
        incumbent: TimetableEvaluationResult,
        *,
        base: TimetableEvaluationResult,
        rank: bool,
    ) -> bool:
        new, here = tuple(candidate.lexicographic_score), tuple(base.lexicographic_score)
        if len(new) != len(here) or len(incumbent.lexicographic_score) != len(new):
            return False
        if not _hard_no_worse(new, here):
            return False
        if candidate.instructor_overload_count > base.instructor_overload_count:
            return False
        if availability_violation_count(candidate) > availability_violation_count(base):
            return False
        english = english_access_verdict(candidate, incumbent, base)
        if english == "refuse":
            return False  # the English access measure, gated on the board in hand
        after = self.measure(schedule_metrics_of(candidate), new)
        before = self.measure(schedule_metrics_of(base), here)
        if after is None or before is None:
            return False
        if not _no_new_breach(after, before) or _adds_fifth_day(after, before):
            return False
        if _days_rise(after, before) and not new < here:
            return False  # R2 per move: a day given up buys a strictly better score
        if _spare_day_paid_in_idle(after, before):
            return False
        if not rank:
            return True
        # (V,) + _key against the incumbent, as the key itself is ranked.
        if english is not None:
            return english == "better"
        return self._key(ranked_score(candidate), after) < self.key(incumbent)

    def keeps_breaches(
        self, out: TimetableEvaluationResult, inp: TimetableEvaluationResult
    ) -> bool:
        """The ratchet alone: complete evidence and no component of V grows."""
        after = self.measure(schedule_metrics_of(out), out.lexicographic_score)
        before = self.measure(schedule_metrics_of(inp), inp.lexicographic_score)
        return after is not None and before is not None and _no_new_breach(after, before)

    def swap_ok(self, new: Mapping, old: Mapping, *, score: Iterable[int]) -> bool:
        """Map ``new`` against map ``old``, both measured on one layout whose
        student score is ``score``: no breach grows, no instructor's days rise
        (with the score fixed a day given up buys nothing, so no day-neutral
        swap), no second or third day off is paid in its teacher's idle unless
        the total falls, and (fives, idle net of allowances, days, idle) is no
        worse."""
        fixed = tuple(score)
        after, before = self.measure(new, fixed), self.measure(old, fixed)
        if after is None or before is None:
            return False
        if not _no_new_breach(after, before) or _days_rise(after, before):
            return False
        if _spare_day_paid_in_idle(after, before):
            return False
        return after.instructor_key() <= before.instructor_key()

    def swap_bounds(self, metrics: Mapping) -> dict[str, tuple[int, int, int]] | None:
        """``teacher_bounds`` for a re-pick on the board ``metrics`` measures:
        each instructor's days there, and idle up to what the ledger lets them
        hold (a spare day given up earlier keeps its R3 minutes). At A this is
        ``teacher_bounds(A)``."""
        measured = self.measure(metrics, self.score)
        if measured is None:
            return None
        return day_off_bounds(self.anchor, measured.days, measured.idle)

    def with_credit(
        self, extra_days: Mapping[str, int], idle_minutes: Mapping[str, int]
    ) -> DayOffPolicy:
        """This policy with what the teaching-time repair spent added to each
        teacher's baseline in A (owner, 2026-11-22). A teacher's days rise by the
        credit but never past ``MAX_WORKING_DAYS`` (a fifth working day is never
        credited; one already on five is left alone), idle rises by the credit,
        and the total idle follows. A teacher A does not know gets nothing. The
        run's own start score is unchanged."""
        days, idle = dict(self.anchor.days), dict(self.anchor.idle)
        for teacher, extra in extra_days.items():
            if teacher in days and extra > 0:
                days[teacher] = max(days[teacher], min(days[teacher] + extra, MAX_WORKING_DAYS))
        for teacher, minutes in idle_minutes.items():
            if teacher in idle and minutes > 0:
                idle[teacher] += minutes
        anchor = replace(self.anchor, days=days, idle=idle, total_idle=sum(idle.values()))
        return replace(self, anchor=anchor)

    def final_check(self, after: Mapping, score: Iterable[int]) -> tuple[list[dict], dict]:
        """The runner's final gate: one blocking row per non-zero component of
        V (or one evidence row), and the per-instructor report."""
        measured = self.measure(after, tuple(score))
        start = self.anchor
        if measured is None:
            row = {
                "metric": "instructor_day_off_evidence",
                "label": "Instructor day-off evidence missing",
                "before": None,
                "after": None,
                "delta": None,
            }
            return [row], {"version": self.VERSION, "evidence_complete": False}
        teachers = {
            i: {
                "days_before": before,
                "days_after": measured.days[i],
                "days_given_up": max(0, measured.days[i] - before),
                "days_saved": max(0, before - measured.days[i]),
                "idle_before": start.idle[i],
                "idle_after": measured.idle[i],
                "idle_change": measured.idle[i] - start.idle[i],
                "idle_covered": measured.covered[i],
            }
            for i, before in start.days.items()
        }
        fifth, spare, over, shortfall = measured.breaches
        rows: list[dict] = []
        if fifth:
            rows.append(
                {
                    "metric": "instructor_fifth_working_day",
                    "label": "Instructors given a fifth working day",
                    "before": 0,
                    "after": fifth,
                    "delta": fifth,
                    "instructor_ids": sorted(
                        i
                        for i, t in teachers.items()
                        if t["days_after"] > MAX_WORKING_DAYS >= t["days_before"]
                    ),
                }
            )
        if spare:
            rows.append(
                {
                    "metric": "instructor_spare_day_without_student_gain",
                    "label": "Spare days off given up without a student gain",
                    "before": 0,
                    "after": spare,
                    "delta": spare,
                    "instructor_ids": sorted(i for i, t in teachers.items() if t["days_given_up"]),
                }
            )
        if over:
            rows.append(
                {
                    "metric": "instructor_spare_day_idle_over_allowance",
                    "label": f"Idle minutes over {SPARE_DAY_IDLE} per spare day given up",
                    "before": 0,
                    "after": over,
                    "delta": over,
                    "instructor_ids": sorted(
                        i
                        for i, t in teachers.items()
                        if t["days_given_up"] and t["idle_change"] > t["idle_covered"]
                    ),
                }
            )
        if shortfall:
            rows.append(
                {
                    "metric": "instructor_idle_rise_not_offset",
                    "label": "Instructor idle rose while total instructor idle did not fall",
                    "before": start.total_idle,
                    "after": measured.total_idle,
                    "delta": measured.total_idle - start.total_idle,
                    "instructor_ids": sorted(
                        i
                        for i, t in teachers.items()
                        if not t["days_given_up"] and t["idle_change"] > t["idle_covered"]
                    ),
                }
            )
        report = {
            "version": self.VERSION,
            "evidence_complete": True,
            "teachers": teachers,
            "unsanctioned_idle_rise": measured.unsanctioned,
            "total_idle_before": start.total_idle,
            "total_idle_after": measured.total_idle,
            "five_day_before": sum(1 for d in start.days.values() if d > MAX_WORKING_DAYS),
            "five_day_after": measured.fives,
            "student_gain": measured.student_gain,
            "breaches": dict(
                zip(
                    ("fifth_day", "spare_day_no_gain", "spare_day_idle", "idle_not_offset"),
                    measured.breaches,
                    strict=True,
                )
            ),
        }
        return rows, report

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.VERSION,
            "anchor": self.anchor.to_dict(),
            "score": list(self.score),
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: object) -> DayOffPolicy | None:
        """The policy a result carries, or None when it is missing or malformed."""
        if not isinstance(data, Mapping) or data.get("version") != cls.VERSION:
            return None
        anchor = DayOffAnchor.from_dict(data.get("anchor"))
        score, source = data.get("score"), data.get("source")
        if anchor is None or not isinstance(score, list | tuple) or not isinstance(source, str):
            return None
        if any(isinstance(v, bool) or not isinstance(v, int) for v in score):
            return None
        return cls(anchor=anchor, score=tuple(score), source=source)


_DAY_OFF: ContextVar[DayOffPolicy | None] = ContextVar("day_off_policy", default=None)


@contextmanager
def day_off_scope(policy: DayOffPolicy | None) -> Iterator[None]:
    """Inside, ``evaluation_is_better`` and ``stage_is_better`` judge by
    ``policy``; ``None`` suspends an outer policy (candidate generation and the
    placers keep their own rules)."""
    token = _DAY_OFF.set(policy)
    try:
        yield
    finally:
        _DAY_OFF.reset(token)


def current_day_off_policy() -> DayOffPolicy | None:
    return _DAY_OFF.get()


_WEEK_PRESERVED: ContextVar[bool] = ContextVar("saved_week_preserved", default=False)


@contextmanager
def saved_week_scope(active: bool = True) -> Iterator[None]:
    """Inside, a run promises to keep every teacher's saved week: Optimise Current
    with the instructor priority on and no day-off policy in force. There the
    runner's final gate turns ANY rise in a teacher's working days or idle into a
    blocking row, so ``week_move_breaks_gate`` refuses such a rise for every
    optional move (a spare day is not spendable). The one exception is the
    teaching-time repair (owner, 2026-11-22): it may still take a refused cell
    when no allowed one exists, and the runner credits what it spent to that
    teacher's baseline. ``active=False`` opens nothing."""
    token = _WEEK_PRESERVED.set(bool(active))
    try:
        yield
    finally:
        _WEEK_PRESERVED.reset(token)


def saved_week_preserved() -> bool:
    return _WEEK_PRESERVED.get()


_CLOSURE_GUARD: ContextVar[bool] = ContextVar("week_closure_guarded", default=False)


@contextmanager
def week_closure_scope(active: bool = True) -> Iterator[None]:
    """Inside, a run's optional stages answer for the teachers the board will give
    sections that have none (Optimise Current, one teacher per section): a stage
    whose board lets the closure hand such a section to a teacher at a week
    ``week_move_breaks_gate`` blocks is undone (``WeekClosureGuard``). ``active=False``
    opens nothing."""
    token = _CLOSURE_GUARD.set(bool(active))
    try:
        yield
    finally:
        _CLOSURE_GUARD.reset(token)


def week_closure_guarded() -> bool:
    return _CLOSURE_GUARD.get()


def _saved_week_rises(before: Mapping, after: Mapping) -> bool:
    """Some teacher's working days or idle minutes (or either total) rose from
    ``before`` to ``after``, by the project's own ``instructor_schedule_regressions``
    (the measure behind the runner's baseline rows). A teacher a side does not
    mention reads 0, as the runner pads its baseline; a missing-evidence row is
    not a rise (a move cannot be judged by metrics another reader never wrote)."""
    from core.services.section_teacher_assignment import pad_schedule_metrics

    teachers = {
        str(i)
        for metrics in (before, after)
        for key in ("working_days_by_instructor", "idle_minutes_by_instructor")
        for i in (metrics.get(key) or {})
    }
    return any(
        not row["metric"].endswith("_evidence")
        for row in instructor_schedule_regressions(
            pad_schedule_metrics(before, teachers), pad_schedule_metrics(after, teachers)
        )
    )


def week_move_breaks_gate(
    before_metrics: Mapping,
    before_score: Iterable[int],
    after_metrics: Mapping,
    after_score: Iterable[int],
) -> bool:
    """True iff a move that turns the board measured by ``before_metrics`` into
    the one measured by ``after_metrics`` is a change the instructor-week gate
    blocks: inside a day-off scope, a breach of R1-R4 that grows or a fifth
    working day; outside one (or with incomplete evidence), a teacher newly
    working all five days. A teacher keeps at least one day off; a spare day may
    be spent. An optional move that trips the gate is left alone. The
    teaching-time repair asks the gate too, but a violation it cannot fix any
    other way may take a refused cell that does not cost a last day off
    (``takes_last_day_off``), cheapest first (``instructor_spend``); the
    runner credits that spend (owner, 2026-11-22)."""
    policy = current_day_off_policy()
    if policy is not None:
        after = policy.measure(after_metrics, tuple(after_score))
        before = policy.measure(before_metrics, tuple(before_score))
        if after is not None and before is not None:
            return not _no_new_breach(after, before) or _adds_fifth_day(after, before)
    if saved_week_preserved() and _saved_week_rises(before_metrics, after_metrics):
        # Composes with the runner's final gate: a move that raises no teacher's
        # days or idle against the board it starts from leaves every later board
        # no worse than the first, so a run made of such moves (on a board that
        # was no worse than the saved week when they began) cannot trip the
        # baseline rows ``optimiser_instructor_day_regression`` and
        # ``optimiser_instructor_idle_regression`` raise, repair or trade
        # exception included.
        return True
    return takes_last_day_off(before_metrics, after_metrics)


def instructor_spend(before_metrics: Mapping, after_metrics: Mapping) -> dict[str, dict[str, int]]:
    """What a change cost each teacher: the working days and idle minutes that
    ROSE from ``before_metrics`` to ``after_metrics`` (a fall is not netted
    against another teacher's rise), non-zero entries only, keyed by the
    teacher's string id. A teacher the before side does not mention reads 0."""
    spent: dict[str, dict[str, int]] = {"extra_days": {}, "idle_minutes": {}}
    for key, name in (
        ("working_days_by_instructor", "extra_days"),
        ("idle_minutes_by_instructor", "idle_minutes"),
    ):
        old = {str(i): int(v) for i, v in (before_metrics.get(key) or {}).items()}
        for teacher, value in (after_metrics.get(key) or {}).items():
            rise = int(value) - old.get(str(teacher), 0)
            if rise > 0:
                spent[name][str(teacher)] = rise
    return spent


def spend_is_empty(spent: Mapping) -> bool:
    return not (spent.get("extra_days") or spent.get("idle_minutes"))


def spend_order_key(spent: Mapping) -> tuple[int, int]:
    """Fewest working days added, then the smallest idle-minute rise."""
    return (
        sum((spent.get("extra_days") or {}).values()),
        sum((spent.get("idle_minutes") or {}).values()),
    )


def takes_last_day_off(before_metrics: Mapping, after_metrics: Mapping) -> bool:
    """Some teacher works more than ``MAX_WORKING_DAYS`` days after the move and
    did not before it: the move costs a last day off."""
    old_days = before_metrics.get("working_days_by_instructor") or {}
    return any(
        int(days) > MAX_WORKING_DAYS >= int(old_days.get(teacher, 0))
        for teacher, days in (after_metrics.get("working_days_by_instructor") or {}).items()
    )


def stage_is_better(out: TimetableEvaluationResult, inp: TimetableEvaluationResult) -> bool:
    """A stage boundary: ``core`` inside a day-off scope, else the unchanged
    ``evaluation_is_better``. A step relation does not compose across a stage,
    so boundaries never use it. First, as in ``evaluation_is_better``, a stage
    whose output raises the English access measure V without placing more
    sections is refused (``english_access_verdict``; no say with the rule off)."""
    return _stage_relation(out, inp, rank=True)


def stage_vetoes(out: TimetableEvaluationResult, inp: TimetableEvaluationResult) -> bool:
    """A stage boundary's vetoes alone: V not refused, then the vetoes of
    ``DayOffPolicy.core`` inside a day-off scope, else ``evaluation_vetoes``;
    the ranking is not asked. The exact seat stage holds every move to them
    against the run's baseline (docs/EXACT-OPTIMISE-DOR.md §4.3a)."""
    return _stage_relation(out, inp, rank=False)


def _stage_relation(
    out: TimetableEvaluationResult, inp: TimetableEvaluationResult, *, rank: bool
) -> bool:
    if english_access_verdict(out, inp) == "refuse":
        return False
    policy = current_day_off_policy()
    if policy is not None:
        return policy._core(out, inp, rank=rank)
    return _evaluation_relation(
        out, inp, day_ceilings=None, idle_ceilings=None, feasibility_ceilings=None, rank=rank
    )


def _finished_key(evaluation: TimetableEvaluationResult) -> tuple:
    """The rank of one finished timetable: the day-off policy's order (``DayOffPolicy._key``)
    with each teacher's idle as it is, since an allowance counts from the start of one run
    and two finished timetables have no start in common. Without that policy, the order the
    strategies' builds are ranked in."""
    if not is_day_off_policy_active():
        return evaluation_order_key(evaluation)
    score = ranked_score(evaluation)
    per = _per_teacher(schedule_metrics_of(evaluation))
    if per is None:  # nothing is known of its teachers' weeks: it loses every tie so far
        return score[:_HARD] + (inf, inf) + score[_HARD:] + (inf,)
    days, idle = list(per[0].values()), list(per[1].values())
    fives = sum(1 for worked in days if worked > MAX_WORKING_DAYS)
    return score[:_HARD] + (fives, sum(idle)) + score[_HARD:] + (sum(days),)


def finished_timetable_is_better(
    new: TimetableEvaluationResult,
    kept: TimetableEvaluationResult,
    *,
    without_time: tuple[int, int] = (0, 0),
    without_teacher: tuple[int, int] = (0, 0),
) -> bool:
    """Of two FINISHED timetables, each made by a whole run of its own and behind that run's
    gates, is ``new`` the better one (Generate's English tries, owner decision D19)?

    They are ranked, as the strategies' builds are. ``stage_is_better`` is for a step from one
    board to the next: it asks that no hard position and no teacher's week be worse than on
    the board it came from. Neither of these two came from the other. Another whole run nearly
    always gives some teacher a longer week, so that relation kept the first timetable however
    many more students a later one seated.

    ``without_time`` and ``without_teacher`` are the sections that ``new`` and ``kept`` leave
    without a time, and without a teacher beyond what D10 forces. Before the rank, as within a
    run: a section goes without a time rather than a teacher over the daily limit, but not for
    a teaching-time rule; then nothing buys more classes at a time their teacher may not teach,
    more sections without a teacher (days and idle count only those that have one) or a higher
    English access measure (``english_access_verdict``).
    """
    if new.instructor_overload_count > kept.instructor_overload_count:
        return False
    if without_time[0] != without_time[1]:
        return without_time[0] < without_time[1]
    if availability_violation_count(new) > availability_violation_count(kept):
        return False
    if without_teacher[0] > without_teacher[1]:
        return False
    english = english_access_verdict(new, kept)
    if english is not None:
        return english == "better"
    return _finished_key(new) < _finished_key(kept)
