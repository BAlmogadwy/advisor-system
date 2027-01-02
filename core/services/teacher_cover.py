"""How many sections of each course every teacher would get, before a timetable gives them times.

"Term setup" asks it while somebody names the teachers: does every section have one? The answer
goes by what the timetable's own pick (``section_teacher_assignment``) never breaks: the most
sections of one course for a teacher, the classes of a week, and a teacher's own limit of credit
hours. What hangs on times is left out: two classes at once, the classes of one day, the hours at
which somebody may teach. And our own courses come first here, where a timetable counts every
section alike. So with the same names a timetable can leave more of our own sections without a
teacher, never fewer, unless there are too many names here to search them all (``_WORK``).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import inf
from typing import Any

from core.services.section_teacher_assignment import weekly_ceiling

#: The most work for courses that have teachers in common: the best that is found by then counts.
#: The solver measures it itself and goes by no clock, so the same names always get the same
#: answer. A department mostly needs a hundredth of it. All of it takes some seconds.
_WORK = 2.0


@dataclass(frozen=True)
class Taught:
    """A course and who may teach it.

    A section takes ``classes`` and credit ``hours`` of a teacher's week. ``most`` has how many
    of the sections each teacher may have, the first-named first. ``ours`` is a course of the
    department that asks.
    """

    sections: int
    classes: int
    hours: int
    most: Mapping[int, int]
    ours: bool = True


def share_out(courses: Sequence[Taught], weekly_hours: Mapping[int, int]) -> list[dict[int, int]]:
    """For each course, how many of its sections each of its teachers gets, also where it is none.

    As few sections as possible stay without a teacher: first of our own courses, then of the
    others, and then rather one of two courses each than two of one, as in a timetable. What that
    leaves open is for the reader: everybody named for a course gets a section of it where that
    can be, and the hours are as even as can be. With too many names to search them all
    (``_WORK``) it is the best that was found. ``weekly_hours`` has the limit of each teacher
    who has one.
    """
    shares: list[dict[int, int]] = [{} for _ in courses]
    for group in _groups(courses):
        solved = _solve([courses[index] for index in group], weekly_hours)
        for index, share in zip(group, solved, strict=True):
            shares[index] = share
    return shares


def _groups(courses: Sequence[Taught]) -> list[list[int]]:
    """The courses with a teacher, apart where they have nobody in common: then a name that is
    added to one course changes no number that has nothing to do with it."""
    groups: list[tuple[set[int], list[int]]] = []
    for index, course in enumerate(courses):
        people, members = set(course.most), [index]
        for group in [group for group in groups if group[0] & people]:
            groups.remove(group)
            people |= group[0]
            members += group[1]
        if people:
            groups.append((people, members))
    return [sorted(members) for _people, members in groups]


def _solve(courses: list[Taught], weekly_hours: Mapping[int, int]) -> list[dict[int, int]]:
    """The shares of courses that have teachers in common: a first answer, made better goal by
    goal. Each goal begins with the best answer so far and keeps what that one reached, and when
    one finds nothing, that one counts. So there is an answer whatever the names."""
    shares = _in_turn(courses, weekly_hours)
    if len(courses) == 1:
        return shares
    from ortools.sat.python import cp_model

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    # It goes up from the least there can be, which mostly can be had: that proves it at once.
    solver.parameters.use_objective_lb_search = True
    solver.parameters.linearization_level = 2
    left = _WORK
    model, given, goals = _goals(courses, weekly_hours)
    for place, goal in goals:
        solver.parameters.max_deterministic_time = left
        model.clear_hints()
        for numbers, share in zip(given, shares, strict=True):
            for teacher, number in numbers.items():
                model.add_hint(number, share[teacher])
        model.minimize(goal)
        if solver.solve(model) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        found = [
            {teacher: solver.value(number) for teacher, number in numbers.items()}
            for numbers in given
        ]
        # One that is the best for this goal can be far worse for the next ones.
        shares = min(shares, found, key=lambda one: _reached(courses, one))
        model.add(goal <= _reached(courses, shares)[place])
        left = max(0.0, left - solver.deterministic_time)
    return shares


def _in_turn(courses: list[Taught], weekly_hours: Mapping[int, int]) -> list[dict[int, int]]:
    """A first answer: each section goes to who has the fewest hours by then, our own courses
    first. For one course alone there is no better one."""
    classes: Counter[int] = Counter()
    hours: Counter[int] = Counter()
    shares = [dict.fromkeys(course.most, 0) for course in courses]
    for course, share in sorted(zip(courses, shares, strict=True), key=lambda one: not one[0].ours):
        for _section in range(course.sections):
            free = [
                teacher
                for teacher, most in course.most.items()
                if share[teacher] < most
                and classes[teacher] + course.classes <= weekly_ceiling()
                and hours[teacher] + course.hours <= weekly_hours.get(teacher, inf)
            ]
            if not free:
                break
            one = min(free, key=lambda teacher: hours[teacher])
            share[one] += 1
            classes[one] += course.classes
            hours[one] += course.hours
    return shares


def _reached(courses: list[Taught], shares: list[dict[int, int]]) -> tuple[int, ...]:
    """What an answer comes to in each of the goals of ``_goals``."""
    left = [
        (course.ours, course.sections - sum(share.values()))
        for course, share in zip(courses, shares, strict=True)
    ]
    hours: Counter[int] = Counter()
    for course, share in zip(courses, shares, strict=True):
        for teacher, number in share.items():
            hours[teacher] += course.hours * number
    late = (place * number for share in shares for place, number in enumerate(share.values()))
    return (
        sum(without for ours, without in left if ours),
        sum(without for ours, without in left if not ours),
        sum(without**2 for _ours, without in left),
        sum(not number for share in shares for number in share.values()),
        _hour(courses) * sum(one**2 for one in hours.values()) + sum(late),
    )


def _hour(courses: list[Taught]) -> int:
    """What one hour weighs: more than the whole order of the names, which settles what is
    still open."""
    return 1 + sum(course.sections * len(course.most) for course in courses)


def _goals(courses: list[Taught], weekly_hours: Mapping[int, int]) -> tuple[Any, list, list]:
    """The model, its numbers (by course, how many sections each teacher gets), and what is
    brought as low as it goes, the most important first, each with its place in ``_reached``."""
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    given = [
        {
            teacher: model.new_int_var(0, min(most, course.sections), "")
            for teacher, most in course.most.items()
        }
        for course in courses
    ]
    teaches: defaultdict[int, list[tuple[Taught, Any]]] = defaultdict(list)
    for course, numbers in zip(courses, given, strict=True):
        for teacher, number in numbers.items():
            teaches[teacher].append((course, number))

    def squared(number: Any, most: int) -> list[Any]:
        """The square of a number that is kept low, and not over ``most``: 1, then 3 more, then
        5 more."""
        steps = [model.new_bool_var("") for _ in range(most)]
        model.add(sum(steps) == number)
        return [(2 * place + 1) * step for place, step in enumerate(steps)]

    # Our own courses and the others are two goals, not one sum in which ours weigh more. On some
    # hard lists that sum was not proved in 20 seconds, and these were in two.
    wanted: tuple[list[Any], ...] = ([], [], [], [], [])
    ours, others, spread, nothing, uneven = wanted
    for course, numbers in zip(courses, given, strict=True):
        without = course.sections - sum(numbers.values())
        (ours if course.ours else others).append(without)
        spread += squared(without, course.sections)
        for number in numbers.values():
            nothing.append(model.new_bool_var(""))
            model.add(number + nothing[-1] >= 1)
    for teacher, taught in teaches.items():
        model.add(sum(course.classes * number for course, number in taught) <= weekly_ceiling())
        # No more than the limit, the sections there are, or what so many classes can come to.
        most = min(
            weekly_hours.get(teacher, inf),
            sum(course.hours * course.sections for course, _number in taught),
            max(weekly_ceiling() * course.hours // course.classes for course, _number in taught),
        )
        uneven += squared(sum(course.hours * number for course, number in taught), int(most))
    late = [place * number for numbers in given for place, number in enumerate(numbers.values())]
    even = [_hour(courses) * one for one in uneven] + late
    goals = enumerate((ours, others, spread, nothing, even))
    return model, given, [(place, sum(goal)) for place, goal in goals if goal]
