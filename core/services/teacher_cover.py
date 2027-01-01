"""How many sections of each course every teacher would get, before a timetable gives them times.

"Term setup" asks it while somebody names the teachers: does every section have one? The answer
goes by what the timetable's own pick (``section_teacher_assignment``) never breaks: the most
sections of one course for a teacher, the classes of a week, and a teacher's own limit of credit
hours. What hangs on times is left out: two classes at once, the classes of one day, the hours at
which somebody may teach. So with the same names a timetable can leave more sections without a
teacher, never fewer.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from math import inf
from typing import Any, NamedTuple

from core.services.section_teacher_assignment import weekly_ceiling

#: How many sections have no teacher, and of which courses, is proved. The two goals that are
#: only for the reader end after so many branches, and with more than so many names in a group
#: they may miss the best by one part in 500: the page asks again after every name, and the
#: whole proof would take seconds.
_BRANCHES = 50
_PROVED = 60
_NEARLY = 1 / 500
#: No goal takes longer than this. Only long lists come to it, such as 300 names for 60 courses:
#: then the next time the same names may get another answer, about as good.
_LONGEST = timedelta(seconds=3)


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
    can be, and the hours are as even as can be. ``weekly_hours`` has the limit of each teacher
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
    goal. Each goal keeps what the ones before it reached, and when one finds nothing, what there
    is counts. So there is an answer whatever the names."""
    shares = _in_turn(courses, weekly_hours)
    if len(courses) == 1:
        return shares
    from ortools.math_opt.python import mathopt  # type: ignore[import-untyped]

    model, given, goals = _goals(courses, weekly_hours)
    for goal in goals:
        params = mathopt.SolveParameters(
            time_limit=_LONGEST,
            node_limit=goal.branches,
            absolute_gap_tolerance=goal.apart,
            relative_gap_tolerance=goal.nearly,
        )
        # One thread, as for every caller of HiGHS, which takes it through its own options.
        params.highs.int_options["threads"] = 1
        start = {
            number: float(share[teacher])
            for numbers, share in zip(given, shares, strict=True)
            for teacher, number in numbers.items()
        }
        model.minimize(goal.low)
        found = mathopt.solve(
            model,
            mathopt.SolverType.HIGHS,
            params=params,
            model_params=mathopt.ModelSolveParameters(
                solution_hints=[mathopt.SolutionHint(variable_values=start)]
            ),
        )
        if not found.has_primal_feasible_solution():
            break
        values = found.variable_values()
        shares = [
            {teacher: round(values[number]) for teacher, number in numbers.items()}
            for numbers in given
        ]
        # Whole numbers all, but for the last one, which nothing comes after.
        model.add_linear_constraint(goal.low <= round(found.objective_value()))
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


class _Goal(NamedTuple):
    """What is brought as ``low`` as it goes, until that is proved to less than ``apart``, or to
    a part of it (``nearly``), or after so many ``branches``."""

    low: Any
    apart: float = 0.5
    nearly: float = 0.0
    branches: int | None = None


def _goals(courses: list[Taught], weekly_hours: Mapping[int, int]) -> tuple[Any, list, list[_Goal]]:
    """The model, its numbers (by course, how many sections each teacher gets), and what is
    wanted of them, the most important first."""
    from ortools.math_opt.python import mathopt

    # Only the shares must be whole numbers: what is counted from them is whole by itself.
    model = mathopt.Model()
    given = [
        {
            teacher: model.add_integer_variable(lb=0, ub=min(most, course.sections))
            for teacher, most in course.most.items()
        }
        for course in courses
    ]
    without = [model.add_variable(lb=0, ub=course.sections) for course in courses]
    teaches: defaultdict[int, list[tuple[Taught, Any]]] = defaultdict(list)
    for course, numbers, left in zip(courses, given, without, strict=True):
        model.add_linear_constraint(mathopt.fast_sum(numbers.values()) + left == course.sections)
        for teacher, number in numbers.items():
            teaches[teacher].append((course, number))

    def squared(number: Any, most: int) -> Any:
        """The square of a number that is kept low: 1, then 3 more, then 5 more, up to ``most``."""
        steps = [model.add_variable(lb=0, ub=1) for _ in range(most)]
        model.add_linear_constraint(mathopt.fast_sum(steps) == number)
        return mathopt.fast_sum((2 * place + 1) * step for place, step in enumerate(steps))

    uneven = []
    for teacher, taught in teaches.items():
        classes = mathopt.fast_sum(course.classes * number for course, number in taught)
        model.add_linear_constraint(classes <= weekly_ceiling())
        hours = mathopt.fast_sum(course.hours * number for course, number in taught)
        # No more than the limit, the sections there are, or what so many classes can come to.
        most = min(
            weekly_hours.get(teacher, inf),
            sum(course.hours * course.sections for course, _number in taught),
            max(weekly_ceiling() * course.hours // course.classes for course, _number in taught),
        )
        uneven.append(squared(hours, int(most)))
    nothing = []
    for numbers in given:
        for number in numbers.values():
            nothing.append(model.add_variable(lb=0, ub=1))
            model.add_linear_constraint(number + nothing[-1] >= 1)
    others = sum(course.sections for course in courses if not course.ours)
    fewest = [
        (others + 1 if course.ours else 1) * left
        for course, left in zip(courses, without, strict=True)
    ]
    spread = [squared(left, course.sections) for course, left in zip(courses, without, strict=True)]
    # The order of the names settles what is still open: all of it together weighs less than one.
    weight = 1 / (1 + sum(course.sections * len(course.most) for course in courses))
    late = [weight * place * one for numbers in given for place, one in enumerate(numbers.values())]

    proved = len(nothing) <= _PROVED
    nearly = 0.0 if proved else _NEARLY
    return (
        model,
        given,
        [
            _Goal(mathopt.fast_sum(fewest)),
            _Goal(mathopt.fast_sum(spread)),
            _Goal(mathopt.fast_sum(nothing), nearly=nearly, branches=_BRANCHES),
            _Goal(
                mathopt.fast_sum([*uneven, *late]),
                apart=weight / 2 if proved else 0.5,
                nearly=nearly,
                branches=_BRANCHES,
            ),
        ],
    )
