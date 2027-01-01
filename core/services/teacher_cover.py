"""How many sections of each course every teacher would get, before a timetable gives them times.

"Term setup" asks it while somebody names the teachers: does every section have one? The answer
goes by what the timetable's own pick (``section_teacher_assignment``) never breaks: the most
sections of one course for a teacher, the classes of a week, and a teacher's own limit of credit
hours. What hangs on times is left out: two classes at once, the classes of one day, the hours at
which somebody may teach. So with the same names a timetable can leave more sections without a
teacher, never fewer.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ortools.sat.python import cp_model

from core.services.section_teacher_assignment import weekly_ceiling

#: What one solve may take, in the solver's own measure, so that the same names always get the
#: same answer. Who stays without a teacher is settled in a hundredth of it; only the fairest
#: shares of a very full plan are cut short, after about a quarter of a second.
_WORK = 0.1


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
    model = cp_model.CpModel()
    given = [
        {
            teacher: model.new_int_var(0, min(most, course.sections), "")
            for teacher, most in course.most.items()
        }
        for course in courses
    ]
    without = [model.new_int_var(0, course.sections, "") for course in courses]
    for course, share, left in zip(courses, given, without, strict=True):
        model.add(sum(share.values()) + left == course.sections)

    uneven = []
    for teacher in sorted({teacher for share in given for teacher in share}):
        taught = [
            (course, share[teacher])
            for course, share in zip(courses, given, strict=True)
            if teacher in share
        ]
        model.add(sum(course.classes * number for course, number in taught) <= weekly_ceiling())
        most = sum(course.hours * course.sections for course, _number in taught)
        most = min(most, weekly_hours.get(teacher, most))
        hours = model.new_int_var(0, most, "")
        model.add(hours == sum(course.hours * number for course, number in taught))
        uneven.append(_squared(model, hours, most))

    # Each stage keeps what the ones before it reached.
    others = sum(course.sections for course in courses if not course.ours)
    fewest = sum(
        (others + 1 if course.ours else 1) * left
        for course, left in zip(courses, without, strict=True)
    )
    spread = sum(
        _squared(model, left, course.sections)
        for course, left in zip(courses, without, strict=True)
    )
    nothing, late = [], []
    for share in given:
        for place, number in enumerate(share.values()):
            nothing.append(model.new_bool_var(""))
            model.add(number >= 1 - nothing[-1])
            late.append(place * number)
    # Somebody without a section weighs more than any unevenness, and that more than the order
    # of the names, which settles what is still open.
    order = 1 + sum(course.sections * len(course.most) for course in courses)
    evenness = 1 + sum(course.hours * course.sections for course in courses) ** 2
    fair: list[cp_model.LinearExprT] = [order * evenness * one for one in nothing]
    fair += [order * one for one in uneven]
    fair += late

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 42
    solver.parameters.max_deterministic_time = _WORK
    numbers = [*without, *(number for share in given for number in share.values())]
    for stage in (fewest, spread, sum(fair)):
        model.minimize(stage)
        status = solver.solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise RuntimeError(f"no shares were found: {solver.status_name(status)}")
        model.clear_hints()
        for number in numbers:
            model.add_hint(number, solver.value(number))
        model.add(stage <= round(solver.objective_value))
    return [{teacher: solver.value(number) for teacher, number in share.items()} for share in given]


def _squared(model: cp_model.CpModel, number: cp_model.IntVar, most: int) -> cp_model.LinearExprT:
    """The square of a number that is being kept low: 1, then 3 more, then 5 more, up to ``most``."""
    steps = [model.new_bool_var("") for _ in range(most)]
    model.add(sum(steps) == number)
    return sum((2 * place + 1) * step for place, step in enumerate(steps))
