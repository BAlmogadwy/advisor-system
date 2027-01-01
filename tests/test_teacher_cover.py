"""How the sections of a plan are shared out among their teachers before there are times
(``core.services.teacher_cover``), as "Term setup" shows it."""

from __future__ import annotations

import itertools
import random

import pytest

from core.services import section_teacher_assignment as sta
from core.services.teacher_cover import Taught, share_out
from core.services.timetable_autoplace import get_meeting_pattern
from core.services.timetable_meeting_shape import SHAPES

A, B, C = 1, 2, 3


def course(sections: int, *teachers: int, most: int | None = None, **more) -> Taught:
    """A course of 3 credit hours and two classes a week, each teacher with ``most`` sections."""
    week = {"classes": 2, "hours": 3, **more}
    return Taught(sections, most=dict.fromkeys(teachers, most or sections), **week)


def without(courses: list[Taught], shares: list[dict[int, int]]) -> list[int]:
    return [one.sections - sum(share.values()) for one, share in zip(courses, shares, strict=True)]


def test_the_sections_of_a_course_are_shared_out_evenly() -> None:
    assert share_out([course(4, A, B)], {}) == [{A: 2, B: 2}]


def test_the_teacher_named_first_gets_the_odd_section() -> None:
    assert share_out([course(3, B, A)], {}) == [{B: 2, A: 1}]


def test_a_course_without_a_teacher_gets_nobody() -> None:
    assert share_out([course(3), course(1, A)], {}) == [{}, {A: 1}]


def test_nobody_gets_more_sections_of_a_course_than_they_may() -> None:
    courses = [Taught(6, 2, 3, {A: 2, B: 3})]
    assert share_out(courses, {}) == [{A: 2, B: 3}]


def test_nobody_gets_more_hours_than_their_week_has() -> None:
    courses = [course(4, A, B)]
    assert share_out(courses, {A: 3, B: 8}) == [{A: 1, B: 2}]  # A third one would be 9 hours.


def test_nobody_gets_more_classes_than_a_week_can_hold() -> None:
    assert sta.weekly_ceiling() == 15
    assert share_out([course(9, A)], {}) == [{A: 7}]
    assert share_out([course(9, A, classes=3, hours=4)], {}) == [{A: 5}]


def test_the_ceiling_follows_the_timetables_own(settings) -> None:
    settings.TIMETABLE_INSTRUCTOR_DAILY_CAP = 2
    assert share_out([course(9, A)], {}) == [{A: 5}]


def test_our_own_courses_come_before_those_of_other_departments() -> None:
    courses = [course(2, A, ours=False), course(2, A)]
    assert share_out(courses, {A: 9}) == [{A: 1}, {A: 2}]
    # Also where fewer sections would stay without a teacher the other way round.
    courses = [course(3, A, classes=1, hours=1, ours=False), course(1, A)]
    assert share_out(courses, {A: 3}) == [{A: 0}, {A: 1}]


def test_rather_one_section_of_two_courses_stays_without_than_two_of_one() -> None:
    courses = [course(2, A), course(2, A)]
    assert without(courses, share_out(courses, {A: 6})) == [1, 1]


def test_everybody_named_for_a_course_gets_a_section_where_that_can_be() -> None:
    courses = [course(2, A, B), course(2, A, B)]
    assert share_out(courses, {}) == [{A: 1, B: 1}, {A: 1, B: 1}]
    # B has the other course alone: still one each, though the hours are less even then.
    courses = [course(2, A, B), course(3, B)]
    assert share_out(courses, {}) == [{A: 1, B: 1}, {B: 3}]


def test_the_hours_are_shared_out_evenly_over_the_courses() -> None:
    courses = [course(3, A, B), course(2, A)]
    # A section each, and the third goes to the teacher with less to teach.
    assert share_out(courses, {}) == [{A: 1, B: 2}, {A: 2}]


def test_a_name_added_to_one_course_changes_nothing_that_has_nothing_to_do_with_it() -> None:
    rest = [course(3, A, B), course(5, A, B, most=2)]
    before = share_out(rest, {A: 9, B: 9})
    for other in (course(4, C), course(1, C, ours=False), course(2)):
        assert share_out([other, *rest], {A: 9, B: 9, C: 3})[1:] == before


def test_the_same_names_always_get_the_same_answer() -> None:
    pick = random.Random(11)
    courses = [
        course(pick.randint(1, 6), *pick.sample(range(9), 3), most=2, ours=pick.random() < 0.6)
        for _ in range(14)
    ]
    weekly = dict.fromkeys(range(9), 10)
    first = share_out(courses, weekly)
    assert all(share_out(courses, weekly) == first for _ in range(3))


# ── Against a count of every possibility ─────────────────────────────────


def _standing(courses: list[Taught], shares: list[dict[int, int]]) -> tuple[int, ...]:
    """What a share is judged by, in this order; the lowest is the best."""
    left = without(courses, shares)
    loads: dict[int, int] = {}
    for one, share in zip(courses, shares, strict=True):
        for teacher, number in share.items():
            loads[teacher] = loads.get(teacher, 0) + number * one.hours
    return (
        sum(n for one, n in zip(courses, left, strict=True) if one.ours),
        sum(n for one, n in zip(courses, left, strict=True) if not one.ours),
        sum(n * n for n in left),
        sum(number == 0 for share in shares for number in share.values()),
        sum(hours * hours for hours in loads.values()),
        sum(place * n for share in shares for place, n in enumerate(share.values())),
    )


def _every_share(courses: list[Taught], weekly: dict[int, int]):
    def of(one: Taught):
        most = [range(min(n, one.sections) + 1) for n in one.most.values()]
        for numbers in itertools.product(*most):
            if sum(numbers) <= one.sections:
                yield dict(zip(one.most, numbers, strict=True))

    for shares in itertools.product(*map(of, courses)):
        pairs = list(zip(courses, shares, strict=True))
        people = {teacher for share in shares for teacher in share}
        if all(
            sum(one.classes * share.get(t, 0) for one, share in pairs) <= 15
            and sum(one.hours * share.get(t, 0) for one, share in pairs) <= weekly.get(t, 99)
            for t in people
        ):
            yield list(shares)


@pytest.mark.parametrize("seed", range(40))
def test_no_other_share_is_better(seed: int) -> None:
    pick = random.Random(seed)
    courses = []
    for _ in range(3):
        classes, hours = pick.choice(((2, 3), (2, 3), (3, 4), (1, 2)))
        people = pick.sample((A, B, C), pick.randint(0, 3))
        most = {teacher: pick.randint(1, 3) for teacher in people}
        courses.append(Taught(pick.randint(1, 5), classes, hours, most, pick.random() < 0.7))
    weekly = {teacher: pick.randint(3, 12) for teacher in (A, B, C) if pick.random() < 0.7}
    best = min(_standing(courses, shares) for shares in _every_share(courses, weekly))
    assert _standing(courses, share_out(courses, weekly)) == best


# ── Against the timetable's own pick ─────────────────────────────────────


@pytest.mark.parametrize("seed", range(25))
def test_it_leaves_as_many_as_the_timetables_own_pick_does_without_times(seed: int) -> None:
    """Sections that have no times yet: nothing but the numbers this goes by can stop the pick."""
    pick = random.Random(seed)
    staff = range(1, 7)
    weekly = {teacher: pick.randint(6, 14) for teacher in staff if pick.random() < 0.7}
    courses, slots = [], []
    for number in range(5):
        sections, hours = pick.randint(1, 6), pick.choice((1, 2, 3, 3, 4))
        classes, _policy = sta.weekly_sessions(f"XX{number}", f"XX{number}::A COURSE", hours, "")
        people = tuple(sorted(pick.sample(staff, pick.randint(0, 3))))
        own = tuple((teacher, pick.randint(1, 4)) for teacher in people if pick.random() < 0.3)
        anybody, own = sta.most_sections(sections, None, own)
        most = {teacher: dict(own).get(teacher, anybody or sections) for teacher in people}
        courses.append(Taught(sections, classes, hours, most))
        slots += [
            sta.Slot(
                course_key=f"XX{number}::A COURSE",
                label=f"M{rank}",
                rank=rank,
                n_c=sections,
                term_section_id=None,
                owner_scenario_id=None,
                placed=False,
                campus=True,
                meetings=(),
                nominal_sessions=classes,
                eligible=people,
                course_sections=sections,
                course_cap=anybody,
                teacher_caps=own,
                hours=hours,
                teacher_hours=tuple((t, weekly[t]) for t in people if t in weekly),
            )
            for rank in range(1, sections + 1)
        ]
    picked = sta.solve_layout_aware(slots)
    assert picked.report["proven"] is True
    left = [
        sum(picked.teacher[slot.key] is None for slot in slots if slot.course_key == key)
        for key in dict.fromkeys(slot.course_key for slot in slots)
    ]
    mine = without(courses, share_out(courses, weekly))
    assert sum(mine) == sum(left)
    assert sum(n * n for n in mine) == sum(n * n for n in left)


def test_a_course_with_fixed_weeks_has_the_classes_of_such_a_week() -> None:
    """Two weeks are possible for it, at two times, so nobody has more than two of its sections."""
    classes, policy = sta.weekly_sessions("ENG101", "ENG101::ENGLISH", 3, "")
    assert policy is not None
    assert (classes, len(policy.patterns)) == (4, 2)
    assert sta.most_sections(3, policy, [(A, 1), (B, 5)]) == (2, ((A, 1), (B, 2)))
    assert sta.most_sections(3, None, [(A, 1), (B, 5)]) == (None, ((A, 1), (B, 5)))


def test_no_weekly_pattern_has_another_number_of_classes_than_its_credit_hours() -> None:
    """The page reads no votes for the weekly pattern: whichever a department chooses, a section
    takes the same number of classes of its teacher's week."""
    for name, shape in SHAPES.items():
        by_credit = get_meeting_pattern(shape.credit_hours, meeting_pattern="")
        assert len(shape.durations) == len(by_credit), name
