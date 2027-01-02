"""How the sections of a plan are shared out among their teachers before there are times
(``core.services.teacher_cover``), as "Term setup" shows it."""

from __future__ import annotations

import itertools
import random

import pytest
from ortools.sat.python import cp_model

from core.services import section_teacher_assignment as sta
from core.services import teacher_cover
from core.services.teacher_cover import Taught, share_out
from core.services.timetable_autoplace import get_meeting_pattern
from core.services.timetable_meeting_shape import SHAPES

A, B, C = 1, 2, 3


@pytest.fixture
def ended(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """How the search for each goal ends."""
    solve, found = cp_model.CpSolver.solve, []

    def noted(solver, model):
        status = solve(solver, model)
        found.append(solver.status_name(status))
        return status

    monkeypatch.setattr(cp_model.CpSolver, "solve", noted)
    return found


def course(sections: int, *teachers: int, most: int | None = None, **more) -> Taught:
    """A course of 3 credit hours and two classes a week, each teacher with ``most`` sections."""
    week = {"classes": 2, "hours": 3, **more}
    return Taught(sections, most=dict.fromkeys(teachers, most or sections), **week)


def without(courses: list[Taught], shares: list[dict[int, int]]) -> list[int]:
    return [one.sections - sum(share.values()) for one, share in zip(courses, shares, strict=True)]


def test_the_sections_of_a_course_are_shared_out_evenly(ended) -> None:
    assert share_out([course(4, A, B)], {}) == [{A: 2, B: 2}]
    assert ended == [], "for one course alone nothing has to be searched"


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
    # However many hours these classes come to: 14 of them, and then 16.
    courses = [course(2, A, classes=3, hours=4), course(8, A, classes=1, hours=2)]
    assert share_out(courses, {}) == [{A: 2}, {A: 8}]
    courses = [course(4, A, classes=3, hours=4), course(4, A, classes=1, hours=2)]
    assert share_out(courses, {}) == [{A: 3}, {A: 4}]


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
    # However many were named before the one who has nothing to teach yet.
    busy = [course(1, teacher, classes=1, hours=1) for teacher in range(1, 10)]
    assert share_out([course(1, *range(1, 11)), *busy], {})[0][10] == 1


def test_a_name_added_to_one_course_changes_nothing_that_has_nothing_to_do_with_it() -> None:
    rest = [course(3, A, B), course(5, A, B, most=2)]
    before = share_out(rest, {A: 9, B: 9})
    for other in (course(4, C), course(1, C, ours=False), course(2)):
        assert share_out([other, *rest], {A: 9, B: 9, C: 3})[1:] == before


# ── A department that names many ──────────────────────────────────────


def _many_names() -> list[Taught]:
    """40 courses of 4 sections, each with 10 of the 30 teachers. Nobody gets more than 2 of one."""
    pick = random.Random(1)
    return [course(4, *pick.sample(range(30), 10), most=2) for _ in range(40)]


def _hours(courses: list[Taught], shares: list[dict[int, int]]) -> list[int]:
    loads = dict.fromkeys(range(30), 0)
    for one, share in zip(courses, shares, strict=True):
        for teacher, number in share.items():
            loads[teacher] += one.hours * number
    return sorted(loads.values())


def test_many_names_for_every_course_are_shared_out_as_few_are() -> None:
    courses = _many_names()
    shares = share_out(courses, {})
    assert not any(without(courses, shares))
    assert all(max(share.values()) == 1 for share in shares)  # Four sections, four of the ten.
    assert _hours(courses, shares) == [15] * 20 + [18] * 10  # 160 sections among 30.


def test_many_names_do_not_hide_how_many_sections_have_nobody() -> None:
    """With 12 hours each, 30 teachers take 120 of the 160 sections: one is left of every course."""
    courses = _many_names()
    shares = share_out(courses, dict.fromkeys(range(30), 12))
    assert without(courses, shares) == [1] * 40
    assert all(max(share.values()) == 1 for share in shares)
    assert _hours(courses, shares) == [12] * 30


def test_nobody_is_missed_where_everybody_can_have_a_teacher() -> None:
    """The solver that did this at first left one of these sections without, and called it proved."""
    courses = [
        course(1, A, B),
        course(1, B),
        course(2, B, classes=1, hours=2, ours=False),
        course(3, C, A, B),
        course(2, B),
        course(1, C),
    ]
    assert without(courses, share_out(courses, {A: 10})) == [0] * 6


def _short_of_staff(seed: int) -> tuple[list[Taught], dict[int, int]]:
    """30 to 60 courses with up to 6 of the teachers each, who have not the hours for all."""
    pick = random.Random(seed)
    people, courses = range(pick.randint(15, 35)), []
    for _ in range(pick.randint(30, 60)):
        sections = pick.randint(1, 7)
        classes, hours = pick.choice(((2, 3), (2, 3), (3, 4), (1, 2)))
        named = pick.sample(people, pick.randint(1, 6))
        most = dict.fromkeys(named, 2 if sections > 3 else sections)
        courses.append(Taught(sections, classes, hours, most, pick.random() < 0.75))
    return courses, {one: pick.choice((9, 12, 15)) for one in people}


def _everybody_for_everything(seed: int) -> tuple[list[Taught], dict[int, int]]:
    pick = random.Random(seed)
    people, courses = range(pick.choice((8, 14, 20))), []
    for _ in range(pick.choice((20, 30, 45))):
        classes, hours = pick.choice(((2, 3), (2, 3), (3, 4), (1, 2)))
        sections = pick.randint(1, 5)
        most = dict.fromkeys(people, 2 if sections > 3 else sections)
        courses.append(Taught(sections, classes, hours, most, pick.random() < 0.8))
    return courses, {one: pick.choice((9, 12, 15)) for one in people}


@pytest.mark.parametrize(
    ("names", "seed"),
    [(_short_of_staff, seed) for seed in (54, 84, 315)]
    + [(_everybody_for_everything, seed) for seed in (20, 37)],
)
def test_the_best_answer_is_proved_for_a_large_department(ended, names, seed) -> None:
    """Each of these is too much for the solver with one of its settings less."""
    share_out(*names(seed))
    assert ended == ["OPTIMAL"] * 5


# ── A search that does not come to its end ───────────────────────────


def test_the_goals_have_one_amount_of_work_between_them(monkeypatch) -> None:
    solve, had, used = cp_model.CpSolver.solve, [], []

    def noted(solver, model):
        had.append(solver.parameters.max_deterministic_time)
        status = solve(solver, model)
        used.append(solver.deterministic_time)
        return status

    monkeypatch.setattr(cp_model.CpSolver, "solve", noted)
    share_out(*_short_of_staff(54))
    assert all(used)
    assert had == pytest.approx([teacher_cover._WORK - sum(used[:goal]) for goal in range(5)])


def test_what_is_found_by_the_end_of_the_work_counts(monkeypatch, ended) -> None:
    """Each goal begins with the answer there is: so much work is not enough to find one anew."""
    courses, weekly = _short_of_staff(0)
    best = _standing(courses, share_out(courses, weekly))
    ended.clear()
    monkeypatch.setattr(teacher_cover, "_WORK", 0.12)
    found = _standing(courses, share_out(courses, weekly))
    assert ended == ["OPTIMAL"] * 3 + ["FEASIBLE", "UNKNOWN"]
    assert found[:3] == best[:3] and found > best


def test_without_any_work_there_is_an_answer(monkeypatch, ended) -> None:
    """Not the best one, but nobody who could take one more section of a course is left out."""
    monkeypatch.setattr(teacher_cover, "_WORK", 0.0)
    courses, weekly = _many_names(), dict.fromkeys(range(30), 12)
    shares = share_out(courses, weekly)
    assert ended == ["UNKNOWN"] and max(without(courses, shares)) > 1
    hours = dict.fromkeys(range(30), 0)
    for share in shares:
        for teacher, number in share.items():
            assert number <= 2
            hours[teacher] += 3 * number
    assert max(hours.values()) <= 12
    for share, left in zip(shares, without(courses, shares), strict=True):
        assert left >= 0
        assert not left or all(number == 2 or hours[one] > 9 for one, number in share.items())


def _finds_nothing(_solver, _model) -> cp_model.cp_model_pb2.CpSolverStatus:
    return cp_model.UNKNOWN


def test_an_answer_without_a_search_has_our_own_courses_first(monkeypatch) -> None:
    monkeypatch.setattr(cp_model.CpSolver, "solve", _finds_nothing)
    courses = [course(2, A, ours=False), course(2, A)]
    assert share_out(courses, {A: 9}) == [{A: 1}, {A: 2}]


@pytest.mark.parametrize("seed", range(60))
def test_the_best_answer_so_far_is_never_lost(monkeypatch, seed) -> None:
    """The search for a goal comes to its end, or it is cut short with a poor answer or with none.

    Each one begins with the best answer there is, be it the very first: what is the best for
    one goal can be far worse for the next ones.
    """
    pick, courses = random.Random(seed), []
    for ours in (True, False, True, False, True):
        classes, hours = pick.choice(((2, 3), (2, 3), (3, 4), (1, 2)))
        named = [A, *pick.sample((B, C, 4), pick.randint(0, 3))]
        most = {teacher: pick.randint(1, 3) for teacher in named}
        courses.append(Taught(pick.randint(1, 5), classes, hours, most, ours))
    weekly = {teacher: pick.randint(3, 12) for teacher in (A, B, C, 4) if pick.random() < 0.7}
    ends = [pick.choice(("best", "poor", "poor", "none")) for _goal in range(5)]
    solve, reached, kept = cp_model.CpSolver.solve, [], []

    def standing(numbers) -> tuple[int, ...]:
        each = iter(numbers)
        return _standing(courses, [{t: next(each) for t in one.most} for one in courses])

    def search(solver, model):
        hint, end = model.proto.solution_hint, ends.pop(0)
        if not reached:
            reached.append(standing(hint.values))
        assert standing(hint.values) == min(reached)
        begun = model.clone()
        for index, value in zip(hint.vars, hint.values, strict=True):
            begun.add(begun.get_int_var_from_proto_index(index) == value)
        assert solve(cp_model.CpSolver(), begun) == cp_model.OPTIMAL
        if end == "none":
            ends.clear()  # There is no goal after it.
            return cp_model.UNKNOWN
        if end == "poor":
            model = model.clone()
            model.clear_hints()
            model.clear_objective()
        solve(solver, model)
        found = standing(list(solver.response_proto.solution)[: len(hint.vars)])
        assert all(new <= old for new, old in zip(found, kept, strict=False))
        reached.append(found)
        kept.append(min(reached)[len(kept)])  # Of this goal, for all that come after it.
        return cp_model.FEASIBLE

    monkeypatch.setattr(cp_model.CpSolver, "solve", search)
    shares = share_out(courses, weekly)
    assert _standing(courses, shares) == min(reached)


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


@pytest.mark.parametrize("number", [1, 3])
@pytest.mark.parametrize("seed", range(40))
def test_no_other_share_is_better(seed: int, number: int) -> None:
    pick = random.Random(seed)
    courses = []
    for _ in range(number):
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
