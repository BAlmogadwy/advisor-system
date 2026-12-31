"""The week planned group by group (``core.services.timetable_group_week``; owner, 2026-12-30:
the regular students of a department together, each with one full week, then the others).

* GW1 — what the week must have: a seat for everybody, a full week for each group, the two
  sections of one teacher back to back, a free day, rooms, nobody in two places;
* GW2 — the groups themselves, and who joins later;
* GW3 — the price of each change is exactly the change of the whole price;
* GW4 — the same problem and the same random numbers give the same weeks; told to stop, it
  keeps the finished ones.

Pure: no database. The way to and from a timetable: ``tests/test_group_week_candidates.py``.
"""

from __future__ import annotations

import itertools
import os
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from random import Random
from types import SimpleNamespace

import pytest

from core.services import timetable_group_week as tgw
from core.services.timetable_group_week import PlanSection, PlanStudent, WeekProblem, plan_weeks
from core.services.timetable_section_holders import SectionHolders

#: Five class times a day, as the registrar's own week has them; noon after the second.
WINDOWS = ((540, 615), (650, 725), (780, 855), (885, 960), (990, 1065))
STARTS = tuple((start,) for start, _end in WINDOWS)
FOLLOWS = SectionHolders(of={}, windows=WINDOWS).meetings_adjacency


def week(*classes: tuple[int, int]) -> tgw.Week:
    """A week from (day, class time) pairs."""
    return tuple((day, *WINDOWS[window]) for day, window in sorted(classes))


#: Every week of two classes on two days, and every week of one class.
TWO = tuple(
    week((a, w), (b, v))
    for a, b in itertools.combinations(range(5), 2)
    for w, v in itertools.product(range(5), repeat=2)
)
ONE = tuple(week((day, window)) for day in range(5) for window in range(5))
AT_NINE = week((0, 0), (2, 0))


def make(course: str, label: str, home: str = "", **more) -> PlanSection:
    facts = {"limit": 40, "now": AT_NINE, "weeks": TWO, **more}
    return PlanSection(key=f"{course}_{label}", course=course, home=home, **facts)


def people(count: int, courses, home: str = "", **more) -> list[PlanStudent]:
    name = more.pop("name", home or "S")
    return [PlanStudent(f"{name}{n:03}", tuple(courses), home, home, **more) for n in range(count)]


def problem(sections, students, **more) -> WeekProblem:
    facts = {"starts": STARTS, "follows": FOLLOWS, **more}
    return WeekProblem(sections=tuple(sections), students=tuple(students), **facts)


def one_week(given: WeekProblem, seed: int = 1) -> tgw.PlannedWeek:
    (made,) = plan_weeks(given, Random(seed), starts=1).starts
    return made


def meet(a: tgw.Week, b: tgw.Week) -> bool:
    return any(x[0] == y[0] and x[1] < y[2] and y[1] < x[2] for x in a for y in b)


def days_of(*weeks: tgw.Week) -> set[int]:
    return {day for one in weeks for day, _start, _end in one}


# ── GW1: what the week must have ─────────────────────────────────────────


def _two_departments() -> WeekProblem:
    """CS and IS open one section of each of five courses; 40 regular students of each take
    all five, and 5 irregular ones of IS take three. Everything starts at one time."""
    sections = [make(c, home, home, limit=45) for c in "ABCDE" for home in ("CS", "IS")]
    students = [
        *people(40, "ABCDE", "CS"),
        *people(40, "ABCDE", "IS"),
        *people(5, "ACE", "IS", name="late", regular=False, in_groups=False),
    ]
    return problem(sections, students)


def test_gw1_everybody_has_a_seat_and_each_group_a_full_week() -> None:
    given = _two_departments()
    made = one_week(given)
    assert (made.no_seat, made.forbidden) == (0, (0, 0, 0))
    # Seen from outside: one section of each course, no two of them at one time.
    for mine in range(2):
        weeks = made.weeks[mine::2]
        assert not any(meet(a, b) for a, b in itertools.combinations(weeks, 2))
    # Ten classes in five days: a student waits no more than the short breaks between two
    # classes, of 30 to 55 minutes (150 a week is the least there is).
    assert made.waiting_regular <= 200
    assert all(len({start for _day, start, _end in w}) <= 2 for w in made.weeks)


def test_gw1b_nobody_sits_past_the_limit_of_a_section() -> None:
    """90 students, two sections of 45: with one person more, one is without a seat."""
    sections = [make("A", "S1", limit=45), make("A", "S2", limit=45)]
    assert one_week(problem(sections, people(90, "A"))).no_seat == 0
    assert one_week(problem(sections, people(91, "A"))).no_seat == 1


def test_gw1c_the_two_sections_of_one_teacher_stand_back_to_back() -> None:
    """Of two departments too. Over the noon break only when there is no other way."""
    sections = [
        make("A", "S1", "CS", teachers=("ann",)),
        make("A", "S2", "IS", teachers=("ann",)),
        make("A", "S3", "CS"),
        make("A", "S4", "IS"),
    ]
    given = problem(
        sections,
        people(150, "A"),
        never_together=frozenset({(0, 1), (2, 3)}),
        pairs=((0, 1), (2, 3)),
    )
    made = one_week(given)
    for a, b in given.pairs:
        first, second = made.weeks[a], made.weeks[b]
        assert [FOLLOWS(x, y) for x, y in zip(first, second, strict=True)] == [2, 2]
    # Only the two class times around noon are left: then the break lies between them.
    around_noon = tuple(w for w in TWO if {start for _d, start, _e in w} <= {650, 780})
    made = one_week(
        problem(
            [
                make("A", label, home, weeks=around_noon)
                for label, home in (("S1", "CS"), ("S2", "IS"))
            ],
            people(70, "A"),
            never_together=frozenset({(0, 1)}),
            pairs=((0, 1),),
        )
    )
    assert [FOLLOWS(x, y) for x, y in zip(*made.weeks, strict=True)] == [1, 1]


def test_gw1d_a_teacher_keeps_a_free_day_and_at_most_three_classes_a_day() -> None:
    """Six sections of one class each would fit two days; four days are the owner's rule for
    more: here twelve classes, three a day. One day more would be a fifth."""
    sections = [
        make(c, "S1", now=week((n % 5, n % 3)), teachers=(7,)) for n, c in enumerate("ABCDEF")
    ]
    sections = [replace(s, now=week((n % 5, 0), ((n + 2) % 5, 1))) for n, s in enumerate(sections)]
    given = problem(
        sections,
        people(30, "ABCDEF"),
        never_together=frozenset(itertools.combinations(range(6), 2)),
    )
    assert len(days_of(*(s.now for s in sections))) == 5
    made = one_week(given)
    assert (made.forbidden, made.teachers_on_every_day) == ((0, 0, 0), 0)
    classes = Counter(day for w in made.weeks for day, _start, _end in w)
    assert sum(classes.values()) == 12
    assert len(classes) == 4
    assert max(classes.values()) == 3


def test_gw1e_who_can_have_no_free_day_is_named() -> None:
    """Teacher 7 has a section on each day that nobody may move; teacher 8 could be free."""
    fixed = [
        make(c, "S1", now=w, weeks=(), teachers=(7,))
        for c, w in zip(
            "ABC", (week((0, 0), (1, 0)), week((2, 0), (3, 0)), week((4, 0))), strict=True
        )
    ]
    loose = [
        make(c, "S1", now=w, teachers=(8,))
        for c, w in zip(
            "DEF", (week((0, 1), (1, 1)), week((2, 1), (3, 1)), week((4, 1), (0, 2))), strict=True
        )
    ]
    apart = frozenset(
        {*itertools.combinations(range(3), 2), *itertools.combinations(range(3, 6), 2)}
    )
    plan = plan_weeks(
        problem([*fixed, *loose], people(20, "ABCDEF"), never_together=apart), Random(1), starts=1
    )
    assert plan.never_free == (7,)
    (made,) = plan.starts
    assert made.teachers_on_every_day == 1
    assert days_of(*made.weeks[:3]) == set(range(5))
    assert len(days_of(*made.weeks[3:])) < 5


@pytest.mark.parametrize(
    ("sections", "cap", "days"),
    [
        # Five classes, any hour: four days are enough for them, and any day can be free.
        ([ONE] * 5, 3, [0, 1, 2, 3, 4]),
        # One class a day at most: then they need five.
        ([ONE] * 5, 1, []),
        # All at nine: two of them cannot be on one day.
        ([ONE[::5]] * 5, 3, []),
        ([ONE[::5]] * 4, 3, [0, 1, 2, 3, 4]),
        # One that nobody may move, on Monday; one that is on Tuesday or on Thursday.
        ([(), ONE], 3, [0, 2, 3, 4]),
        ([(), (ONE[10], ONE[20])], 3, [0, 2, 3, 4]),
        ([(), (ONE[10],)], 3, [0, 3, 4]),
    ],
)
def test_gw1e2_the_days_that_can_be_free(sections, cap, days) -> None:
    made = [
        make("ABCDE"[n], "S1", now=ONE[5], weeks=weeks, teachers=(7,))
        for n, weeks in enumerate(sections)
    ]
    given = problem(made, people(5, "A"), daily_cap=cap)
    assert tgw._Search(given, Random(1), lambda _tries: False).days_that_can_be_free(7) == days


def test_gw1f_a_section_without_other_weeks_stays() -> None:
    """A locked one, for instance; the others go around it."""
    sections = [make("A", "S1", weeks=()), make("B", "S1")]
    made = one_week(problem(sections, people(20, "AB")))
    assert made.weeks[0] == AT_NINE
    assert not meet(*made.weeks)
    # Nothing at all to move: no start is made, and nothing is planned.
    still = plan_weeks(problem(sections[:1], people(20, "A")), Random(1), starts=2)
    assert (still.starts, still.groups) == ((), 0)


def test_gw1g_two_large_classes_do_not_share_the_one_large_room() -> None:
    """Three classes of 45 and one lecture room of 50 (two smaller ones say nothing)."""
    sections = [make(c, "S1", limit=45, chairs=45) for c in "ABC"]
    students = [s for c in "ABC" for s in people(45, c, name=c)]
    given = problem(sections, students, rooms={"lecture": [50, 30, 30], "lab": []})
    made = one_week(given)
    assert made.forbidden == (0, 0, 0)
    assert not any(meet(a, b) for a, b in itertools.combinations(made.weeks, 2))
    # A class in a lab asks for a lab. There is none, so no hour is better than another.
    in_a_lab = tuple(replace(s, lab_lengths=frozenset({75})) for s in sections)
    assert one_week(replace(given, sections=in_a_lab)).forbidden == (0, 0, 0)


def test_gw1g2_it_says_what_may_not_be_in_the_week_it_began_with() -> None:
    """At nine on Sunday and Tuesday: two of one teacher at one time, two classes in the one
    large room (once for each of the two days), and four classes a day where two may be."""
    sections = [
        make("A", "S1", teachers=("ann",), chairs=60),
        make("B", "S1", teachers=("ann",), chairs=60),
        make("C", "S1", teachers=("ann",)),
        make("D", "S1", teachers=("ann",)),
    ]
    given = problem(
        sections,
        people(20, "ABCD"),
        never_together=frozenset({(0, 1)}),
        rooms={"lecture": [60, 30]},
        daily_cap=2,
    )
    plan = plan_weeks(given, Random(1), starts=2)
    assert plan.forbidden_before == (1, 2, 2 * 2)
    assert [start.forbidden for start in plan.starts] == [(0, 0, 0)] * 2
    # Nothing planned, nothing counted.
    assert plan_weeks(given, Random(1), starts=0).forbidden_before == (0, 0, 0)


def test_gw1h_a_seat_at_home_when_nothing_speaks_against_it() -> None:
    sections = [
        make("A", home, home, limit=30, weeks=(AT_NINE, week((1, 0), (3, 0))))
        for home in ("CS", "IS")
    ]
    given = problem(sections, [*people(25, "A", "CS"), *people(25, "A", "IS")])
    search = tgw._Search(given, Random(2), lambda _tries: False)
    made = search.start()
    assert made is not None
    at_home = sum(
        given.sections[seats["A"]].home == home
        for seats, home in zip(search.sits, search.unit_home, strict=True)
    )
    assert at_home >= 45  # of 50; a few still wander while the search is warm
    # Nothing else has a price here: one hour all week, no teacher, and nobody waits.
    assert made.price == (50 - at_home) * tgw.ELSEWHERE


def test_gw1i_what_a_day_costs() -> None:
    """The minutes between classes; an online class makes nobody wait, and still nobody can
    be in two places; a teacher's day, and one class too many on it."""
    windows = [(540, 615, False), (650, 725, False), (885, 960, False), (600, 700, True)]
    nine, ten, three, online = (1 << (tgw._BITS * n) for n in range(4))
    student = tgw._DayPrice(windows, minute=1, overlap=tgw.NO_SEAT)
    assert student[0] == student[nine] == student[online + three] == 0
    assert student[nine + ten] == 35
    assert student[nine + three] == 270
    assert student[nine + ten + three] == 35 + 160
    assert student[nine + online] == tgw.NO_SEAT
    assert student[2 * nine + online] == 3 * tgw.NO_SEAT
    teacher = tgw._DayPrice(windows, minute=8, overlap=0, day=80, most=2)
    assert teacher[0] == teacher[online] == 0
    assert teacher[nine] == 80
    assert teacher[nine + ten] == 80 + 8 * 35
    assert teacher[nine + ten + three] == 80 + 8 * 195 + tgw.FORBIDDEN


@pytest.mark.parametrize(
    ("classes", "price"),
    [
        (((0, 0),), 0),
        (((0, 0), (2, 0)), 0),
        (((0, 0), (1, 0)), tgw.NEXT_DAY),
        (((0, 0), (2, 1)), tgw.OFF_ITS_HOUR),
        (((0, 0), (2, 2)), 2 * tgw.OFF_ITS_HOUR + tgw.FAR_FROM_ITS_HOUR),
        (((0, 1), (2, 0), (4, 1)), tgw.OFF_ITS_HOUR),
        (((0, 1), (1, 1), (4, 1)), 0),  # three classes: some two days are always near
    ],
)
def test_gw1j_one_hour_all_week_or_one_class_time_beside_it(classes, price) -> None:
    given = problem([make("A", "S1", now=week(*classes), weeks=())], people(5, "A"))
    search = tgw._Search(given, Random(1), lambda _tries: False)
    assert search.own_price == [price]
    # A lab that starts five minutes earlier is at the same hour, and so is a late class.
    for minutes in (-5, 15):
        moved = tuple((day, start + minutes, end) for day, start, end in week(*classes))
        given = problem([make("A", "S1", now=moved, weeks=())], people(5, "A"))
        assert tgw._Search(given, Random(1), lambda _tries: False).own_price == [price]


def test_gw1j2_a_class_a_few_minutes_off_belongs_to_the_nearest_class_time() -> None:
    """A section may have its own times: five past nine is still the first class time."""
    a_little_later = ((0, 545, 620), (2, 540, 615))
    given = problem([make("A", "S1", now=a_little_later)], people(5, "A"))
    search = tgw._Search(given, Random(1), lambda _tries: False)
    assert search.own_price[search.first[0]] == 0


@pytest.mark.parametrize(
    ("starts", "price"),
    [
        ((630, 650), 0),
        ((630, 645), 0),  # a lab between the two
        ((540, 650), tgw.OFF_ITS_HOUR),
        ((650, 780), tgw.OFF_ITS_HOUR),
        ((540, 780), 2 * tgw.OFF_ITS_HOUR + tgw.FAR_FROM_ITS_HOUR),
        # Between two class times the nearest start decides, be it the first or the second.
        ((885, 920), 0),
        ((870, 828), 0),
    ],
)
def test_gw1j3_a_class_time_may_have_two_starts(starts, price) -> None:
    """A new timetable has 10:30 and 10:50: one class time."""
    first, second = starts
    classes = ((0, first, first + 75), (2, second, second + 75))
    given = problem(
        [make("A", "S1", now=classes, weeks=())],
        people(5, "A"),
        starts=((540,), (630, 650), (780,), (870, 885), (960,)),
    )
    assert tgw._Search(given, Random(1), lambda _tries: False).own_price == [price]


def test_gw1k_the_online_classes_have_hours_of_their_own() -> None:
    evenings = ((950,), (1060,), (1170,))
    for start, price in ((950, 0), (1060, tgw.OFF_ITS_HOUR)):
        classes = ((0, 950, 1025), (2, start, start + 75))
        given = problem(
            [make("A", "S1", now=classes, weeks=(), online=True)],
            people(5, "A"),
            online_starts=evenings,
        )
        assert tgw._Search(given, Random(1), lambda _tries: False).own_price == [price]


# ── GW2: the groups ──────────────────────────────────────────────────────


def _groups(given: WeekProblem) -> list[list[PlanStudent]]:
    search = tgw._Search(given, Random(1), lambda _tries: False)
    search.week = list(search.first)
    search._make_groups()
    return [[given.students[i] for i in unit] for unit in search.units]


def test_gw2_like_students_go_together_and_nobody_else() -> None:
    """One department, programme and list of courses; regular apart from irregular; and no
    group larger than ``GROUP``."""
    sections = [make(c, "S1", limit=60) for c in "ABC"]
    students = [
        *people(60, "ABC", "CS"),
        *people(3, "CBA", "CS", name="same courses"),
        *people(4, "AB", "CS", name="fewer courses"),
        *people(5, "ABC", "IS"),
        *(replace(s, programme="CS2") for s in people(6, "ABC", "CS", name="second plan")),
        *(replace(s, home="IS") for s in people(2, "ABC", "CS", name="other department")),
        *people(7, "ABC", "CS", name="irregular", regular=False),
        *people(8, "ABC", "CS", name="later", regular=False, in_groups=False),
    ]
    groups = _groups(problem(sections, students))
    assert Counter(len(group) for group in groups) == Counter([21, 21, 21, 4, 5, 6, 2, 7])
    for group in groups:
        assert len({(s.home, s.programme, s.regular, tuple(sorted(s.courses))) for s in group}) == 1
    assert sum(map(len, groups)) == 87  # those of the second stage are not in it


def test_gw2b_a_group_fits_into_one_section_of_each_course() -> None:
    """The smallest course has sections of 10: 25 students are three groups."""
    sections = [make("A", "S1"), *(make("B", f"S{n}", limit=10) for n in range(1, 4))]
    assert sorted(map(len, _groups(problem(sections, people(25, "AB"))))) == [8, 8, 9]


def test_gw2c_who_is_in_no_group_has_a_seat_in_the_end() -> None:
    """The second stage takes them in: 30 regular students and 10 others fill 40 seats."""
    students = [*people(30, "AB", "CS"), *people(10, "AB", "IS", regular=False, in_groups=False)]
    given = problem([make("A", "S1", "CS"), make("B", "S1", "CS")], students)
    search = tgw._Search(given, Random(1), lambda _tries: False)
    made = search.start()
    assert made is not None and made.no_seat == 0
    assert (search.groups, len(search.units), search.load) == (2, 40, [40, 40])


@pytest.mark.parametrize("late_from", [None, 945], ids=["any hour", "late avoided"])
def test_gw2d_no_place_is_as_bad_as_two_courses_at_one_time(late_from) -> None:
    """Who joins later begins where it costs least. Both ways one seat is missing here, and at
    one time nobody waits."""
    sections = [
        make("A", "S1", now=week((0, 0))),
        make("A", "S2", now=week((0, 4)), limit=0),
        make("B", "S1", now=week((0, 0))),
    ]
    student = people(1, "AB", regular=False, in_groups=False)
    search = tgw._Search(problem(sections, student, late_from=late_from), Random(1), bool)
    search.week = list(search.first)
    search._make_groups()
    search._take_groups_apart()
    assert search.sits == [{"A": 0, "B": 2}]


# ── GW3: every change is priced exactly ──────────────────────────────────


def _busy(**more) -> WeekProblem:
    """A small week with a little of everything: two departments, teachers with several
    sections, pairs, a lab too few, an online course, a fixed section, short limits."""
    online = tuple(((day, 1050, 1125),) for day in range(5))
    sections = [
        make("A", "S1", "CS", limit=20, teachers=(1,), chairs=22),
        make("A", "S2", "IS", limit=20, teachers=(1,), chairs=22),
        make("B", "S1", "CS", limit=25, teachers=(1, 2), chairs=30),
        make("B", "S2", "IS", limit=15, chairs=30),
        make("C", "S1", "CS", limit=12, now=week((0, 2)), weeks=ONE, lab_lengths=frozenset({75}), chairs=12),
        make("C", "S2", "CS", limit=12, now=week((0, 2)), weeks=ONE, lab_lengths=frozenset({75}), chairs=12),
        make("C", "S3", "", limit=15, now=week((0, 2)), weeks=ONE, lab_lengths=frozenset({75}), chairs=15),
        make("D", "S1", "IS", limit=60, now=online[0], weeks=online, online=True, teachers=(2,)),
        make("E", "S1", "IS", limit=30, weeks=(), teachers=(2,)),
        make("E", "S2", "CS", limit=30, now=week((1, 1), (3, 1), (4, 1)), weeks=(week((0, 1), (2, 1), (4, 1)),)),
    ]  # fmt: skip
    students = [
        *people(18, "ABCDE", "CS"),
        *people(15, "ABDE", "IS"),
        *people(6, "BCE", "", name="nobody's"),
        *people(5, "ACD", "IS", name="late", regular=False, in_groups=False),
    ]
    return problem(
        sections,
        students,
        never_together=frozenset({(0, 1), (0, 2), (1, 2), (2, 7), (7, 8), (2, 8), (4, 5)}),
        pairs=((0, 1), (4, 5), (3, 6)),
        online_starts=((1050,),),
        rooms={"lab": [15, 12], "lecture": [30, 25, 20]},
        daily_cap=2,
        **more,
    )


#: Each stage, and a timetable that avoids late classes: a seat has another price there.
AT_WORK = pytest.mark.parametrize(
    ("stage", "more"),
    [("groups", {}), ("students", {}), ("groups", {"late_from": 945}), ("students", {"late_from": 945})],
    ids=["groups", "students", "groups, late avoided", "students, late avoided"],
)  # fmt: skip


def _at_work(stage: str, seed: int = 3, **more) -> tgw._Search:
    search = tgw._Search(_busy(**more), Random(seed), lambda _tries: False)
    search.week = list(search.first)
    search._make_groups()
    if stage == "students":
        search._take_groups_apart()
    return search


def _waiting(classes: list[tuple[int, int, int]]) -> int:
    """The minutes between the classes of one person's week."""
    return sum(
        max(0, later[1] - before[2])
        for before, later in itertools.pairwise(sorted(classes))
        if before[0] == later[0]
    )


def _in_plain_words(search: tgw._Search) -> dict[str, int]:
    """The facts and the whole price of the week a search stands at, added up without any of
    its tables. (No two classes of a person overlap in part in these problems.)"""
    given, weeks = search.problem, [search.weeks[number] for number in search.week]
    seats = [
        (given.students[i], list(sits.values()))
        for unit, sits in zip(search.units, search.sits, strict=True)
        for i in unit
    ]
    load = Counter(s for _student, sections in seats for s in sections)
    clashes = elsewhere = 0
    waited: dict[bool, list[int]] = {True: [], False: []}
    for student, sections in seats:
        classes = [one for s in sections for one in weeks[s]]
        clashes += sum(
            a[0] == b[0] and a[1] < b[2] and b[1] < a[2]
            for a, b in itertools.combinations(classes, 2)
        )
        on_campus = {one for s in sections if not given.sections[s].online for one in weeks[s]}
        waited[student.regular].append(_waiting(list(on_campus)))
        if student.home:
            elsewhere += sum(given.sections[s].home not in ("", student.home) for s in sections)
    no_seat = clashes + sum(max(0, load[s] - one.limit) for s, one in enumerate(given.sections))

    together = sum(meet(weeks[a], weeks[b]) for a, b in given.never_together)
    without_room = too_many = 0
    moments = {
        (day, start)
        for one, section in zip(weeks, given.sections, strict=True)
        for day, start, _end in one
        if not section.online
    }
    for kind, rooms in (given.rooms or {}).items():
        asking = [
            (one.chairs, weeks[s])
            for s, one in enumerate(given.sections)
            if one.chairs and not one.online and bool(one.lab_lengths) == (kind == "lab")
        ]
        for chairs in {chairs for chairs, _week in asking}:
            there = sum(size >= chairs for size in rooms)
            for moment in moments if there else ():
                asked = sum(
                    asks >= chairs and any(d == moment[0] and s <= moment[1] < e for d, s, e in one)
                    for asks, one in asking
                )
                without_room += max(0, asked - there)

    price = sum(map(sum, waited.values())) + tgw.ELSEWHERE * elsewhere
    if given.late_from is None:
        price += tgw.NO_SEAT * no_seat
    else:
        price += tgw.NO_SEAT_AVOIDING_LATE * no_seat
        price += tgw.LATE_CLASS * sum(
            start >= given.late_from
            for one, section in zip(weeks, given.sections, strict=True)
            for _day, start, _end in one
            if not section.online
        )
    every_day = 0
    for teacher in {t for one in given.sections if not one.online for t in one.teachers}:
        classes = [
            one
            for s, section in enumerate(given.sections)
            if teacher in section.teachers and not section.online
            for one in weeks[s]
        ]
        a_day = Counter(day for day, _start, _end in classes)
        too_many += sum(max(0, count - given.daily_cap) for count in a_day.values())
        every_day += len(a_day) == 5
        price += tgw.TEACHER_DAY * len(a_day) + tgw.TEACHER_MINUTE * _waiting(list(set(classes)))
    for a, b in given.pairs:
        shorter, longer = sorted((weeks[a], weeks[b]), key=len)
        for one in shorter:
            near = max(FOLLOWS(one, other) for other in longer)
            price += {2: 0, 1: tgw.CLASS_OVER_NOON, 0: tgw.CLASS_APART}[near]
    for section, one in zip(given.sections, weeks, strict=True):
        times = given.online_starts if section.online else given.starts
        hours = [times.index((start,)) for _day, start, _end in one]
        off, days = max(hours) - min(hours), [day for day, _start, _end in one]
        price += tgw.OFF_ITS_HOUR * off + tgw.FAR_FROM_ITS_HOUR * (off > 1)
        price += tgw.NEXT_DAY * (len(days) == 2 and max(days) - min(days) == 1)
    forbidden = (together, without_room, too_many)
    return {
        "price": price + tgw.FORBIDDEN * sum(forbidden) + tgw.NO_FREE_DAY * every_day,
        "no_seat": no_seat,
        "forbidden": forbidden,
        "waiting_regular": round(sum(waited[True]) / max(1, len(waited[True]))),
        "waiting_others": round(sum(waited[False]) / max(1, len(waited[False]))),
        "teachers_on_every_day": every_day,
    }


def _says(search: tgw._Search) -> dict[str, int]:
    made = search._result()
    assert made.weeks == tuple(search.weeks[number] for number in search.week)
    return {name: getattr(made, name) for name in _in_plain_words(search)}


def _counted(search: tgw._Search) -> dict:
    """What a search keeps count of, in an order of its own."""
    return {
        "days": [list(codes) for codes in search.day],
        "load": list(search.load),
        "rooms": list(search.rooms_used),
        "work": {teacher: list(days) for teacher, days in search.work.items()},
        "seated": [
            sorted(zip(units, sizes, strict=True))
            for units, sizes in zip(search.seated, search.seated_size, strict=True)
        ],
    }


def _counts_are_right(search: tgw._Search) -> bool:
    kept = _counted(search)
    search._count_everything()
    return kept == _counted(search)


@AT_WORK
def test_gw3_the_whole_price_is_the_sum_of_what_is_said(stage, more) -> None:
    """At the beginning, in the heat, where nearly everything is wrong, and at the end."""
    search = _at_work(stage, **more)
    assert _says(search) == _in_plain_words(search)
    wrong: Counter[str] = Counter()
    for _ in range(80):
        search._move_sections(40, 1e6)
        search._move_students(200, 1e6)
        said = _says(search)
        assert said == _in_plain_words(search)
        wrong.update(name for name, much in said.items() if much)
        wrong.update(kind for kind, much in enumerate(said["forbidden"]) if much)
    assert all(wrong[name] for name in (0, 1, 2, "no_seat", "teachers_on_every_day"))
    assert search.start() is not None
    assert _says(search) == _in_plain_words(search)


@AT_WORK
def test_gw3a_another_week_costs_what_the_whole_price_changes(stage, more) -> None:
    search = _at_work(stage, **more)
    pick = Random(4)
    seen = set()
    for _ in range(400):
        section = pick.choice(search.movable)
        to = pick.choice(search.may_have[section])
        before = search._result()
        price, shift = search._price(section, to)
        search._put(section, to, shift)
        after = search._result()
        assert after.price - before.price == price
        worse = sum(after.forbidden) > sum(before.forbidden)
        seen.add((worse, after.no_seat > before.no_seat))
    assert len(seen) == 4  # all kinds of change came by
    assert _counts_are_right(search)


@AT_WORK
def test_gw3b_another_section_costs_what_the_whole_price_changes(stage, more, monkeypatch) -> None:
    """The students' turn works its price out inside; a change that costs something shows it
    when it asks for its luck. Here every such change is made."""
    search = _at_work(stage, **more)
    asked: list[float] = []
    monkeypatch.setattr(tgw, "math", SimpleNamespace(exp=lambda x: asked.append(-x) or 2.0))
    pick, costly = Random(6), 0
    for turn in range(3_000):
        if turn % 40 == 0:  # other weeks, or most changes would cost nothing
            section = pick.choice(search.movable)
            to = pick.choice(search.may_have[section])
            search._put(section, to, search._price(section, to)[1])
            search._shifts.clear()
        before = search._result().price
        asked.clear()
        search._move_students(1, 1.0)
        change = search._result().price - before
        if asked:
            costly += 1
            assert asked == [change]
        else:
            assert change <= 0
    assert costly > 500
    assert _counts_are_right(search)


def test_gw3c_a_change_that_is_not_kept_leaves_nothing_behind() -> None:
    """At next to no warmth only what costs nothing is kept; a pair moves whole or not."""
    search = _at_work("students")
    price = search._result().price
    kept = 0
    for _ in range(600):
        weeks = list(search.week)
        search._move_sections(1, 1e-6)
        now = search._result().price
        assert now <= price
        assert now < price or search.week == weeks or now == price
        kept += now < price
        price = now
    assert kept > 5
    assert _counts_are_right(search)


def test_gw3d_a_section_is_only_ever_offered_a_week_it_may_have(monkeypatch) -> None:
    """One section alone, two that change places, and the two of one teacher together, to
    weeks that stand back to back."""
    search = _at_work("students")
    search._move_sections(200, 1e6)
    offered: list = []
    monkeypatch.setattr(search, "_try", lambda moves, _heat: offered.append(moves))
    search._move_sections(4_000, 1.0)
    kinds: Counter[str] = Counter()
    for moves in offered:
        assert all(to in search.may_have[s] or to == search.week[s] for s, to in moves)
        if len(moves) == 1:
            kinds["alone"] += 1
        elif [to for _s, to in moves] == [search.week[s] for s, _to in reversed(moves)]:
            kinds["change places"] += 1
        else:
            (a, to_a), (b, to_b) = moves
            assert b in search.partner[a]
            assert search._apart_price(to_a, to_b) == 0
            assert not meet(search.weeks[to_a], search.weeks[to_b])
            kinds["back to back"] += 1
    assert min(kinds[k] for k in ("alone", "change places", "back to back")) > 100


# ── GW4: the same again, and an end ──────────────────────────────────────


def test_gw4_the_same_numbers_give_the_same_weeks() -> None:
    given = _two_departments()
    first = plan_weeks(given, Random(5), starts=2)
    assert plan_weeks(given, Random(5), starts=2) == first
    assert first.starts[0] != first.starts[1]
    assert plan_weeks(given, Random(6), starts=1).starts[0] != first.starts[0]


def test_gw4b_in_another_process_too() -> None:
    """Python orders the names in a set another way in each process."""
    code = (
        "from random import Random; from tests.test_group_week import _busy;"
        "from core.services.timetable_group_week import plan_weeks;"
        "print(plan_weeks(_busy(), Random(5), starts=1))"
    )
    said = [
        subprocess.run(  # noqa: S603 - our own interpreter and code
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parent.parent,
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("1", "2")
    ]
    assert said[0].startswith("Plan(starts=(PlannedWeek(")
    assert said[0] == said[1]


def test_gw4c_told_to_stop_it_keeps_the_finished_weeks(monkeypatch) -> None:
    # A stage whose last tries are fewer than it takes to ask.
    monkeypatch.setattr(tgw, "TRIES_A_SECTION", 1_810)
    given = _two_departments()
    assert tgw.TRIES_A_SECTION * len(given.sections) % tgw.ASK_EVERY
    a_start = 2 * tgw.TRIES_A_SECTION * len(given.sections)
    calls: list[int] = []

    def count_only(tries: int) -> bool:
        calls.append(tries)
        return False

    one = plan_weeks(given, Random(5), starts=1, stop=count_only)
    assert sum(calls) == a_start
    assert max(calls) <= tgw.ASK_EVERY  # asked often: a cancelled run ends soon

    def stop_after(most: int) -> tgw.Plan:
        calls.clear()
        return plan_weeks(
            given, Random(5), starts=3, stop=lambda tries: calls.append(tries) or sum(calls) >= most
        )

    # In the first stage, in the second, and in the second start: at once each time.
    for most, finished in ((1, 0), (a_start * 3 // 4, 0), (a_start * 3 // 2, 1)):
        assert len(stop_after(most).starts) == finished
        assert most <= sum(calls) < most + tgw.ASK_EVERY
    assert stop_after(a_start * 3 // 2).starts == one.starts
