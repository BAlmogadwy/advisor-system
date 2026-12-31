"""A timetable's student groups, counted the department's way (owner, 2026-12-22).

"The regular students in this term are 85; programming 2 has max 20 students a
section, the smallest section of the term: 85/20 = 5 groups. Are they real
students seated? No, they are only the regular students' section demand, each
group showing the full list of courses."

* SG1 how many groups a level has, alone, sharing a course, and by electives;
* SG2 what a group holds: a section of every course, and how many students;
* SG3 which sections go together: capacity, no clash, marks, every section used,
  least waiting, in that order;
* SG4 what is read of a scenario: its regular students, limits, marks, electives;
* SG5 the groups are for the Excel: no engine reads them, they read no seating.
"""

from __future__ import annotations

import random
import re
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

import pytest
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from core.models import ScenarioSectionBudget, ScenarioSectionCapacity, TermSection
from core.services import timetable_student_groups as groups_module
from core.services.timetable_student_groups import (
    GroupSection,
    LevelDemand,
    elective_shares,
    electives_per_group,
    group_counts,
    plan_groups,
    scenario_groups,
    usual_limit,
)
from tests.student_groups_support import GroupScenario

ROOT = Path(__file__).resolve().parents[1]
DAYS = ("SUN", "MON", "TUE", "WED", "THU")


# ── small timetables ─────────────────────────────────────────────────────────


def _meeting(text: str, *, campus: bool) -> tuple[int, int, int, bool]:
    """``"SUN 09:00-10:15"`` as the groups read it."""
    day, hours = text.split()
    start, end = (int(part[:2]) * 60 + int(part[3:]) for part in hours.split("-"))
    return DAYS.index(day), start, end, campus


def _hour(number: int) -> str:
    """The week's teaching hour ``number`` (0 to 49): no two of them clash."""
    day, hour = divmod(number, 10)
    return f"{DAYS[day]} {8 + hour:02d}:00-{8 + hour:02d}:50"


class Table:
    """The sections; their ids follow the order they are added in."""

    def __init__(self) -> None:
        self.sections: list[GroupSection] = []

    def add(self, course, label, *times, limit=40, mark="", online=False) -> None:
        meetings = tuple(_meeting(text, campus=not online) for text in times)
        self.sections.append(
            GroupSection(len(self.sections) + 1, course, label, limit, mark, meetings)
        )

    def not_placed(self, course, *, limit=40) -> None:
        self.sections.append(GroupSection(-len(self.sections) - 1, course, "", limit))

    def groups(self, plan, program: str, term: int) -> list[dict[str, str | None]]:
        """The section each group has of each course, in group order; ``None`` for
        a course that is not placed."""
        labels = {section.id: section.label for section in self.sections} | {None: None}
        return [
            {course.course_key: labels[course.section_id] for course in group.courses}
            for group in plan.levels[program, term].groups
        ]


def _level(program, term, regular, electives=None, **courses) -> LevelDemand:
    return LevelDemand(program, term, regular, courses, electives or {})


# ── SG1: how many groups ─────────────────────────────────────────────────────


def test_the_owners_example_is_five_groups() -> None:
    """85 regular students, 20 a section in the smallest course: 5 groups, each
    with its own section of it; the course of 50 a section is shared."""
    table = Table()
    for n in range(5):
        table.add("CS222", f"S{n + 1}", _hour(n), limit=20)
        table.add("AI471", f"S{n + 1}", _hour(10 + n), limit=25)
    for n in range(2):
        table.add("AI481", f"S{n + 1}", _hour(20 + n), limit=50)

    plan = plan_groups([_level("AI", 9, 85, CS222=85, AI471=85, AI481=85)], table.sections)

    nine = plan.levels["AI", 9]
    assert (nine.regular, nine.limit_course, nine.limit) == (85, "CS222", 20)
    assert nine.counted_with == ()
    assert [(group.number, group.students) for group in nine.groups] == [
        (n, 17) for n in range(1, 6)
    ]
    groups = table.groups(plan, "AI", 9)
    assert all(set(group) == {"CS222", "AI471", "AI481"} for group in groups)
    assert [group["CS222"] for group in groups] == ["S1", "S2", "S3", "S4", "S5"]
    assert sorted(group["AI471"] for group in groups) == ["S1", "S2", "S3", "S4", "S5"]
    assert sorted(Counter(group["AI481"] for group in groups).values()) == [2, 3]


@pytest.mark.parametrize(
    ("regular", "limit", "groups"),
    [(85, 20, 5), (81, 20, 5), (80, 20, 4), (54, 20, 3), (21, 20, 2), (20, 20, 1), (3, 20, 1)],
)
def test_a_programme_alone_has_its_students_over_the_limit_rounded_up(
    regular, limit, groups
) -> None:
    limits = {"CS222": limit, "AI481": 50}
    level = _level("AI", 9, regular, CS222=regular, AI481=regular)
    assert group_counts([level], limits) == {("AI", 9): (groups, "CS222")}
    # The same when the smallest course is an elective they all take.
    level = _level("AI", 9, regular, {"CS222": regular}, AI481=regular)
    assert group_counts([level], limits)["AI", 9][0] == groups


def test_programmes_sharing_the_smallest_course_are_counted_on_it_together() -> None:
    """The department's Term 2 sheets: 57 AI2 and 43 DS2 students on 27 seats a
    section are two groups each, not three AI2 groups and two DS2 ones."""
    levels = [_level("AI2", 2, 57, CS112=57), _level("DS2", 2, 43, CS112=43)]
    assert group_counts(levels, {"CS112": 27}) == {
        ("AI2", 2): (2, "CS112"),
        ("DS2", 2): (2, "CS112"),
    }
    assert group_counts(levels[:1], {"CS112": 27}) == {("AI2", 2): (3, "CS112")}

    table = Table()
    for n in range(4):
        table.add("CS112", f"S{n + 1}", _hour(n), limit=27)
    plan = plan_groups(levels, table.sections)
    assert plan.levels["AI2", 2].counted_with == (("DS2", 2),)
    assert [group.students for group in plan.levels["AI2", 2].groups] == [29, 28]
    used = [group["CS112"] for p in ("AI2", "DS2") for group in table.groups(plan, p, 2)]
    assert sorted(used) == ["S1", "S2", "S3", "S4"]


def test_a_shared_course_short_of_groups_gives_one_more_to_the_fullest_level() -> None:
    # 43 students on 20 a section need three groups; alone, each level has one.
    levels = [_level("AI2", 2, 21, CS112=21), _level("DS2", 2, 22, CS112=22)]
    counts = group_counts(levels, {"CS112": 20})
    assert {key: groups for key, (groups, _by) in counts.items()} == {("AI2", 2): 1, ("DS2", 2): 2}


def test_the_course_that_sets_the_number_is_the_one_named() -> None:
    """X and Y are as full for AI. Its second group is for Y, which it shares with
    DS and which needs three; X, shared with CS, needs two and has them."""
    levels = [_level("AI", 2, 43, X=43, Y=43), _level("CS", 2, 10, X=10), _level("DS", 2, 43, Y=43)]
    table = Table()
    for n in range(3):
        table.add("X", f"S{n + 1}", _hour(n))
        table.add("Y", f"S{n + 1}", _hour(10 + n))
    ai = plan_groups(levels, table.sections).levels["AI", 2]
    assert (len(ai.groups), ai.limit_course, ai.counted_with) == (2, "Y", (("DS", 2),))


def test_the_tightest_of_two_shared_courses_is_counted_first() -> None:
    # Both need three groups for the 58 students, and each level starts with one.
    levels = [_level("AI2", 2, 29, AA=29, ZZ=29), _level("DS2", 2, 29, AA=29, ZZ=29)]
    assert group_counts(levels, {"AA": 28, "ZZ": 27})["AI2", 2] == (2, "ZZ")


def test_a_courses_limit_is_the_one_most_of_its_sections_have() -> None:
    def limit(*limits: int) -> int:
        return usual_limit(GroupSection(n, "CS112", f"S{n}", x) for n, x in enumerate(limits))

    assert limit(27, 27, 12) == 27  # one section in a small room
    assert limit(20, 40) == 20  # a tie: the smaller
    assert limit() == 0


def test_electives_can_set_the_number_of_groups() -> None:
    """A group holds one of the two electives, each of 20 a section and taken by
    40 students: they need two groups each, so four."""
    level = _level("DS", 10, 80, {"DS482": 40, "DS484": 40}, IS482=80)
    limits = {"IS482": 50, "DS482": 20, "DS484": 20}
    assert group_counts([level], limits) == {("DS", 10): (4, "")}  # the two together
    # Every student takes both: the one of 20 a section alone needs four.
    both = _level("DS", 10, 80, {"DS482": 80, "DS484": 80})
    assert group_counts([both], {"DS482": 20, "DS484": 80}) == {("DS", 10): (4, "DS482")}
    # The electives need no more groups than IS482 does: it is counted on that.
    limits = {"IS482": 50, "DS482": 50, "DS484": 50}
    assert group_counts([level], limits) == {("DS", 10): (2, "IS482")}


def test_a_count_set_by_an_elective_names_no_other_level() -> None:
    table = Table()
    for n in range(2):
        table.add("DS482", f"S{n + 1}", _hour(n), limit=20)
    table.add("IS482", "S1", _hour(10), limit=80)
    plan = plan_groups(
        [_level("DS", 10, 40, {"DS482": 40}, IS482=40), _level("IS", 8, 5, DS482=5)],
        table.sections,
    )
    ten = plan.levels["DS", 10]
    assert (ten.limit_course, ten.limit, len(ten.groups)) == ("DS482", 20, 2)
    assert ten.counted_with == ()


def test_a_course_not_placed_yet_still_counts() -> None:
    """The groups are what the students need: 54 on CS112's 20 a section are three
    groups before any section of it is placed."""
    table = Table()
    table.not_placed("CS112", limit=20)
    table.add("STAT103", "S1", _hour(0), limit=60)
    plan = plan_groups([_level("IS2", 2, 54, CS112=54, STAT103=54)], table.sections)
    level = plan.levels["IS2", 2]
    assert (level.limit_course, level.limit) == ("CS112", 20)
    assert table.groups(plan, "IS2", 2) == [{"CS112": None, "STAT103": "S1"}] * 3
    assert [c.students for group in level.groups for c in group.courses] == [18] * 6
    assert level.groups[0].section_ids == {2}


def test_a_level_with_no_regular_student_or_no_usual_course_has_no_groups() -> None:
    table = Table()
    table.add("CS112", "S1", _hour(0))
    plan = plan_groups(
        [
            _level("DS", 2, 0, CS112=0),
            # One in ten takes an elective: a group of the level holds none.
            _level("IS", 2, 10, {"CS112": 1}),
            _level("CS", 2, 1, CS112=1),
        ],
        table.sections,
    )
    assert list(plan.levels) == [("CS", 2)]
    assert [group.students for group in plan.levels["CS", 2].groups] == [1]


# ── SG2: what a group holds ──────────────────────────────────────────────────


def test_the_numbers_are_the_regular_students_who_take_each_course() -> None:
    """54 regular students, one of whom has passed ENG102 already."""
    table = Table()
    for n in range(3):
        table.add("CS112", f"S{n + 1}", _hour(n), limit=20)
    table.add("ENG102", "S1", _hour(20), limit=60)

    plan = plan_groups([_level("IS2", 2, 54, CS112=54, ENG102=53)], table.sections)

    level = plan.levels["IS2", 2]
    assert [group.students for group in level.groups] == [18, 18, 18]
    numbers = [{c.course_key: c.students for c in group.courses} for group in level.groups]
    assert [n["CS112"] for n in numbers] == [18, 18, 18]
    assert [n["ENG102"] for n in numbers] == [18, 18, 17]


def test_half_the_groups_hold_each_elective_when_half_the_level_takes_it() -> None:
    table = Table()
    for n in range(2):
        table.add("IS482", f"S{n + 1}", _hour(n), limit=50)
    table.add("DS482", "S1", _hour(10), limit=50)
    table.add("DS484", "S1", _hour(11), limit=50)

    plan = plan_groups([_level("DS", 10, 80, {"DS482": 40, "DS484": 40}, IS482=80)], table.sections)

    groups = table.groups(plan, "DS", 10)
    assert [set(group) for group in groups] in (
        [{"IS482", "DS482"}, {"IS482", "DS484"}],
        [{"IS482", "DS484"}, {"IS482", "DS482"}],
    )
    assert all(c.students == 40 for g in plan.levels["DS", 10].groups for c in g.courses)


def test_an_elective_not_placed_yet_keeps_the_groups_that_take_it() -> None:
    table = Table()
    for n in range(2):
        table.add("IS482", f"S{n + 1}", _hour(n), limit=20)
    table.add("DS482", "S1", _hour(10), limit=50)
    table.not_placed("DS484", limit=50)

    plan = plan_groups([_level("DS", 10, 40, {"DS482": 20, "DS484": 20}, IS482=40)], table.sections)

    groups = table.groups(plan, "DS", 10)
    assert sorted(tuple(sorted(set(group) - {"IS482"})) for group in groups) == [
        ("DS482",),
        ("DS484",),
    ]
    assert {group["DS484"] for group in groups if "DS484" in group} == {None}
    assert all(c.students == 20 for g in plan.levels["DS", 10].groups for c in g.courses)


def test_the_shares_of_the_electives_hold_whatever_the_waiting() -> None:
    """Three students in four take A, whose section makes them wait all day."""
    table = Table()
    for n in range(4):
        table.add("IS482", f"S{n + 1}", _hour(n), limit=20)
    table.add("A", "S1", "TUE 08:00-09:00", "TUE 15:00-16:00", limit=80)
    table.add("B", "S1", "TUE 08:00-09:00", limit=80)
    plan = plan_groups([_level("DS", 10, 80, {"A": 60, "B": 20}, IS482=80)], table.sections)
    held = Counter(course for group in table.groups(plan, "DS", 10) for course in group)
    assert held == {"IS482": 4, "A": 3, "B": 1}


@pytest.mark.parametrize(
    ("takers", "groups", "each", "held"),
    [
        ({"A": 40, "B": 40}, 2, 1, {"A": 1, "B": 1}),
        ({"A": 60, "B": 20}, 4, 1, {"A": 3, "B": 1}),
        ({"A": 50, "B": 30}, 2, 1, {"A": 1, "B": 1}),  # 1.25 and 0.75 groups
        ({"A": 80, "B": 80}, 2, 2, {"A": 2, "B": 2}),  # every student takes both
        ({"A": 80, "B": 40}, 3, 2, {"A": 3, "B": 3}),  # never one of them twice
        ({"A": 70, "B": 5, "C": 5}, 2, 1, {"A": 2}),  # B and C are nobody's usual week
        ({"A": 1}, 2, 0, {}),
        ({}, 2, 0, {}),
    ],
)
def test_electives_are_held_by_how_many_take_them(takers, groups, each, held) -> None:
    level = _level("DS", 10, 80, takers)
    assert electives_per_group(level) == each
    assert elective_shares(level, groups) == held


def test_an_elective_taken_by_more_than_its_groups_counts_its_groups_only() -> None:
    # 30 students: 20 take A, 10 take B, and there is one group, which holds A.
    table = Table()
    table.add("A", "S1", _hour(0))
    table.add("B", "S1", _hour(1))
    plan = plan_groups([_level("DS", 10, 15, {"A": 20, "B": 1})], table.sections)
    [group] = plan.levels["DS", 10].groups
    assert [(c.course_key, c.students) for c in group.courses] == [("A", 15)]


# ── SG3: which sections go together ──────────────────────────────────────────


@pytest.fixture(params=["the solver", "one after another", "exchanges"])
def chosen_by(request, monkeypatch) -> None:
    """The goals are the same whoever chooses the weeks: the solver, or in a timetable too
    large for it one group after another, and then by exchanges."""
    if request.param != "the solver":
        monkeypatch.setattr(groups_module, "SOLVER_WEEKS", 0)
    if request.param == "one after another":
        monkeypatch.setattr(groups_module, "EXCHANGES", 0)


def _one_week(table: Table, regular: int = 20, **courses) -> dict[str, str]:
    """The only group's sections, for a level taking ``courses`` (all by default)."""
    wanted = courses or {section.course_key: regular for section in table.sections}
    [group] = table.groups(
        plan_groups([_level("AI", 2, regular, **wanted)], table.sections), "AI", 2
    )
    return group


def test_a_section_over_its_limit_is_worse_than_a_clash(chosen_by) -> None:
    table = Table()
    table.add("A", "S1", "SUN 09:00-10:00", limit=20)
    table.add("A", "S2", "SUN 11:00-12:00", limit=20)
    table.add("B", "S1", "MON 09:00-10:00", limit=20)
    table.add("B", "S2", "SUN 09:30-10:30", "SUN 11:30-12:30", limit=20)  # clashes with both

    plan = plan_groups([_level("AI", 2, 40, A=40, B=40)], table.sections)

    assert sorted(group["B"] for group in table.groups(plan, "AI", 2)) == ["S1", "S2"]
    assert [len(group.clashes) for group in plan.levels["AI", 2].groups].count(1) == 1


def test_a_group_may_run_a_tenth_over_a_limit(chosen_by) -> None:
    """The department accepts 28 or 29 students on 27 seats: B S2 clashes, so both
    groups of 21 share B S1 at 42 of 40, and at 45 of 40 they do not."""
    for regular, sections in ((42, ["S1", "S1"]), (45, ["S1", "S2"])):
        table = Table()
        table.add("A", "S1", "SUN 09:00-10:00", limit=23)
        table.add("A", "S2", "SUN 11:00-12:00", limit=23)
        table.add("B", "S1", "MON 09:00-10:00")
        table.add("B", "S2", "SUN 09:30-10:30", "SUN 11:30-12:30")
        plan = plan_groups([_level("AI", 2, regular, A=regular, B=regular)], table.sections)
        assert sorted(g["B"] for g in table.groups(plan, "AI", 2)) == sections, regular


def test_a_week_with_no_clash_beats_the_programmes_own_section(chosen_by) -> None:
    table = Table()
    table.add("A", "S1", "SUN 09:00-10:00")
    table.add("B", "S1", "SUN 09:30-10:30", mark="AI")
    table.add("B", "S2", "MON 09:00-10:00", mark="DS")
    assert _one_week(table) == {"A": "S1", "B": "S2"}


def test_fewer_clashes_beat_shorter_ones(chosen_by) -> None:
    table = Table()
    table.add("A", "S1", "SUN 09:00-10:00")
    table.add("C", "S1", "MON 09:00-10:00")
    table.add("B", "S1", "SUN 09:50-10:50", "MON 09:50-10:50")  # two clashes, 20 minutes
    table.add("B", "S2", "SUN 09:00-10:00")  # one clash, an hour
    assert _one_week(table)["B"] == "S2"


def test_the_programmes_own_sections_beat_using_every_section(chosen_by) -> None:
    table = Table()
    for n in range(2):
        table.add("A", f"S{n + 1}", _hour(n), limit=20)
    table.add("B", "S1", _hour(10), mark="AI")
    table.add("B", "S2", _hour(11), mark="DS")
    plan = plan_groups([_level("AI", 2, 40, A=40, B=40)], table.sections)
    assert [group["B"] for group in table.groups(plan, "AI", 2)] == ["S1", "S1"]


def test_every_section_is_used_before_waiting_counts(chosen_by) -> None:
    table = Table()
    for n in range(2):
        table.add("A", f"S{n + 1}", _hour(n), limit=20)
    table.add("B", "S1", "TUE 10:00-11:00")
    table.add("B", "S2", "TUE 08:00-09:00", "TUE 15:00-16:00")  # six hours of waiting
    plan = plan_groups([_level("AI", 2, 40, A=40, B=40)], table.sections)
    assert sorted(group["B"] for group in table.groups(plan, "AI", 2)) == ["S1", "S2"]


def test_the_week_with_least_waiting_then_fewest_days_wins(chosen_by) -> None:
    table = Table()
    table.add("A", "S1", "SUN 09:00-10:00")
    table.add("B", "S1", "SUN 14:00-15:00")
    table.add("B", "S2", "SUN 10:00-11:00")
    table.add("C", "S1", "MON 09:00-10:00")  # no waiting either, but one more day
    table.add("C", "S2", "SUN 11:00-12:00")
    assert _one_week(table) == {"A": "S1", "B": "S2", "C": "S2"}


def test_an_online_class_makes_nobody_wait_on_campus(chosen_by) -> None:
    table = Table()
    table.add("A", "S1", "SUN 09:00-10:00")
    table.add("B", "S1", "SUN 19:00-20:40", online=True)
    table.add("B", "S2", "MON 09:00-10:00")
    assert _one_week(table) == {"A": "S1", "B": "S1"}


def test_waiting_is_counted_around_overlapping_classes() -> None:
    waiting, days = groups_module._waiting(
        [
            GroupSection(1, "A", "S1", 40, "", (_meeting("SUN 09:00-12:00", campus=True),)),
            GroupSection(2, "B", "S1", 40, "", (_meeting("SUN 10:00-11:00", campus=True),)),
            GroupSection(3, "C", "S1", 40, "", (_meeting("SUN 13:00-14:00", campus=True),)),
        ]
    )
    assert (waiting, days) == (60, 1)


def test_programmes_that_share_a_course_are_planned_together(chosen_by) -> None:
    """Planned one after the other, both would take S1, the section with no
    waiting; it holds one group."""
    table = Table()
    for program in ("AI", "DS"):
        table.add(f"{program}101", "S1", "SUN 09:00-10:00", limit=20)
    table.add("GS112", "S1", "SUN 10:00-11:00", limit=20)
    table.add("GS112", "S2", "SUN 15:00-16:00", limit=20)
    plan = plan_groups(
        [_level("AI", 2, 20, AI101=20, GS112=20), _level("DS", 2, 20, DS101=20, GS112=20)],
        table.sections,
    )
    taken = [table.groups(plan, program, 2)[0]["GS112"] for program in ("AI", "DS")]
    assert sorted(taken) == ["S1", "S2"]


def test_the_groups_that_use_a_section_are_named() -> None:
    table = Table()
    for n in range(2):
        table.add("A", f"S{n + 1}", _hour(n), limit=20)
    table.add("B", "S1", _hour(10), limit=60)
    plan = plan_groups([_level("AI", 2, 40, A=40, B=40), _level("DS", 4, 10, B=10)], table.sections)
    shared = next(section.id for section in table.sections if section.course_key == "B")
    assert plan.sharers(shared) == [("AI", 2, 1), ("AI", 2, 2), ("DS", 4, 1)]
    assert plan.programme(" ds ") == {4: plan.levels["DS", 4]}
    # AI is counted on A, which DS does not take; DS on B, which AI takes too.
    assert plan.levels["AI", 2].counted_with == ()
    assert plan.levels["DS", 4].counted_with == (("AI", 2),)


def test_group_numbers_follow_the_sections_of_the_smallest_course() -> None:
    table = Table()
    for n, label in enumerate(("S10", "S2", "S1")):
        table.add("ZZ900", label, _hour(n), limit=20)
        table.add("AA100", f"S{n + 1}", _hour(10 + n), limit=25)
    plan = plan_groups([_level("AI", 2, 60, ZZ900=60, AA100=60)], table.sections)
    assert plan.levels["AI", 2].limit_course == "ZZ900"
    assert [group["ZZ900"] for group in table.groups(plan, "AI", 2)] == ["S1", "S2", "S10"]


def test_the_same_timetable_gives_the_same_groups_in_any_order(chosen_by) -> None:
    table = Table()
    for n in range(4):
        for course, limit in (("A", 20), ("B", 25), ("C", 40)):
            table.add(course, f"S{n + 1}", _hour(len(table.sections)), limit=limit)
    levels = [_level("AI", 2, 45, A=45, B=45, C=45), _level("DS", 2, 31, A=31, C=31)]
    first = plan_groups(levels, table.sections)
    assert plan_groups(levels, table.sections) == first
    assert plan_groups(levels[::-1], table.sections[::-1]) == first


def test_two_classes_at_one_time_are_reported() -> None:
    table = Table()
    table.add("A", "S1", "SUN 09:00-10:00", "TUE 09:00-10:00")
    table.add("B", "S1", "SUN 10:00-11:00", "TUE 09:30-10:30")
    plan = plan_groups([_level("AI", 2, 20, A=20, B=20)], table.sections)
    [clash] = plan.levels["AI", 2].groups[0].clashes
    assert (clash.first, clash.second) == (1, 2)
    assert (clash.day, clash.start, clash.end) == (2, 9 * 60 + 30, 10 * 60)


def test_a_level_with_too_many_weeks_drops_the_sections_that_clash_most(monkeypatch) -> None:
    table = Table()
    for n in range(3):
        table.add("A", f"S{n + 1}", _hour(n))
    table.add("B", "S1", _hour(0), _hour(1))  # clashes with two sections of A
    table.add("B", "S2", _hour(11))
    table.add("B", "S3", _hour(12))
    by_course = {c: [s for s in table.sections if s.course_key == c] for c in ("A", "B")}
    level = _level("AI", 2, 20, A=20, B=20)
    assert len(groups_module._level_weeks(level, {}, by_course)) == 9

    monkeypatch.setattr(groups_module, "MAX_WEEKS", 6)
    weeks = groups_module._level_weeks(level, {}, by_course)
    assert len(weeks) == 6 and all(4 not in week.sections for week in weeks)
    # However low the ceiling, a section of every course stays.
    monkeypatch.setattr(groups_module, "MAX_WEEKS", 0)
    assert [len(week.sections) for week in groups_module._level_weeks(level, {}, by_course)] == [2]


@pytest.fixture
def no_solver(monkeypatch) -> None:
    """The solver finds nothing in the time allowed."""
    from ortools.sat.python import cp_model

    monkeypatch.setattr(cp_model.CpSolver, "Solve", lambda *_args: cp_model.UNKNOWN)


def test_no_answer_in_time_still_gives_the_groups(no_solver) -> None:
    table = Table()
    for section in range(1, 4):
        table.add("A", f"S{section}", _hour(section), limit=20)
    table.add("B", "S1", _hour(1))  # with A S1 at the same time
    table.add("B", "S2", _hour(5))
    plan = plan_groups([_level("AI", 2, 60, A=60, B=60)], table.sections)
    assert not plan.settled
    groups = table.groups(plan, "AI", 2)
    assert [group["A"] for group in groups] == ["S1", "S2", "S3"]
    assert all(not group.clashes for group in plan.levels["AI", 2].groups)
    assert groups[0]["B"] == "S2"


@pytest.mark.parametrize(
    "takers",
    [{"E1": 10, "E2": 30}, {"E1": 40}, {"E1": 13, "E2": 13, "E3": 14}, {"E1": 1, "E2": 39}],
)
def test_the_electives_keep_their_groups_when_the_solver_finds_nothing(no_solver, takers) -> None:
    table = Table()
    for section in range(1, 5):
        table.add("A", f"S{section}", _hour(section), limit=10)
    for n, course in enumerate(takers):
        table.add(course, "S1", _hour(10 + n))
    level = _level("AI", 8, 40, takers, A=40)
    plan = plan_groups([level], table.sections)
    groups = table.groups(plan, "AI", 8)
    held = Counter(course for group in groups for course in group if course != "A")
    assert held == elective_shares(level, len(groups))
    assert sorted(group["A"] for group in groups) == ["S1", "S2", "S3", "S4"]


@pytest.mark.parametrize(
    ("limit_s1", "in_s1"),
    [
        (20, 1),  # S1 holds one group of 20: the third goes to S2 too
        (60, 2),  # room for all in S1, with no waiting: S2 is used once all the same
    ],
)
def test_without_the_solver_a_section_is_filled_and_none_left_empty(
    no_solver, limit_s1, in_s1
) -> None:
    table = Table()
    table.add("A", "S1", "SUN 09:00-10:00", limit=60)
    table.add("B", "S1", "SUN 10:00-11:00", limit=limit_s1)
    table.add("B", "S2", "SUN 15:00-16:00", limit=60)
    course_a, *course_b = table.sections
    level = _level("AI", 2, 60, A=60, B=60)
    weeks, _proven = groups_module.choose_weeks(
        [level], {level.key: 3}, {"A": [course_a], "B": course_b}
    )
    taken = Counter({2: "S1", 3: "S2"}[week[1]] for week in weeks[level.key])
    assert taken == {"S1": in_s1, "S2": 3 - in_s1}


@pytest.mark.parametrize(
    ("groups", "clashing", "takers"),
    [
        # One each: E1, the only one without a clash, is not taken twice.
        (3, "E2 E3", {"E1": 10, "E2": 10, "E3": 10}),
        # Two each: E3, which clashes, is in both groups.
        (2, "E3", {"E1": 10, "E2": 10, "E3": 20}),
    ],
)
def test_without_the_solver_an_elective_that_clashes_keeps_its_groups(
    no_solver, groups, clashing, takers
) -> None:
    table = Table()
    for section in range(groups):
        table.add("A", f"S{section + 1}", _hour(0), limit=10)
    for number, course in enumerate(takers, start=1):
        table.add(course, "S1", _hour(0 if course in clashing else number))
    level = _level("AI", 8, 10 * groups, takers, A=10 * groups)
    plan = plan_groups([level], table.sections)
    made = table.groups(plan, "AI", 8)
    assert len(made) == groups
    held = Counter(course for group in made for course in group if course != "A")
    assert held == elective_shares(level, groups)


@pytest.mark.parametrize(
    ("s1", "s2"),
    [
        (("SUN 10:00-11:00", "DS"), ("SUN 15:00-16:00", "AI")),  # its own, before no waiting
        (("SUN 15:00-16:00", ""), ("SUN 10:00-11:00", "")),  # the least waiting
    ],
)
def test_without_the_solver_marks_come_before_waiting(no_solver, s1, s2) -> None:
    table = Table()
    table.add("A", "S1", "SUN 09:00-10:00")
    for label, (time, mark) in (("S1", s1), ("S2", s2)):
        table.add("B", label, time, mark=mark)
    assert _one_week(table, A=20, B=20)["B"] == "S2"


def test_without_the_solver_the_level_with_the_fewest_weeks_chooses_first(no_solver) -> None:
    table = Table()
    for section in (1, 2):
        table.add("GS112", f"S{section}", _hour(section), limit=20)
        table.add("AI101", f"S{section}", _hour(10 + section), limit=20)
    plan = plan_groups(
        [_level("AI", 2, 20, GS112=20, AI101=20), _level("DS", 2, 20, GS112=20)], table.sections
    )
    assert table.groups(plan, "DS", 2) == [{"GS112": "S1"}]
    assert table.groups(plan, "AI", 2)[0]["GS112"] == "S2"


def test_without_the_solver_programmes_go_around_each_others_students(no_solver) -> None:
    """Eight programmes at once found no groups in the time allowed (online, 2026-12-30),
    so the boards could show none and the Excel packed by time. GS112 S1, the one with no waiting,
    holds one group; S2 is used by DS alone and holds one more."""
    table = Table()
    for program in ("AI", "DS", "IS"):
        table.add(f"{program}101", "S1", "SUN 09:00-10:00", limit=20)
    table.add("GS112", "S1", "SUN 10:00-11:00", limit=20)
    table.add("GS112", "S2", "SUN 15:00-16:00", limit=40)
    levels = [_level(p, 2, 20, **{f"{p}101": 20, "GS112": 20}) for p in ("AI", "DS", "IS")]
    plan = plan_groups(levels, table.sections)
    taken = [table.groups(plan, program, 2)[0]["GS112"] for program in ("AI", "DS", "IS")]
    assert taken == ["S1", "S2", "S2"]


# A timetable with too many weeks for the solver: the groups exchange their weeks.


@pytest.fixture
def large(monkeypatch) -> None:
    """Every timetable is too large for the solver, which is not asked."""
    from ortools.sat.python import cp_model

    monkeypatch.setattr(groups_module, "SOLVER_WEEKS", 0)
    monkeypatch.setattr(
        cp_model.CpSolver, "Solve", lambda *_args: pytest.fail("the solver was asked")
    )


@pytest.mark.parametrize(("most", "asked"), [(5, True), (4, False)])
def test_the_solver_is_asked_for_a_timetable_of_its_size_only(monkeypatch, most, asked) -> None:
    from ortools.sat.python import cp_model

    table = Table()
    for section in (1, 2, 3):
        table.add("GS112", f"S{section}", _hour(section))
    for section in (1, 2):
        table.add("AI101", f"S{section}", _hour(10 + section))
    calls: list[int] = []
    solve = cp_model.CpSolver.Solve
    monkeypatch.setattr(cp_model.CpSolver, "Solve", lambda *args: calls.append(1) or solve(*args))
    monkeypatch.setattr(groups_module, "SOLVER_WEEKS", most)
    # Three weeks and two: five in the whole timetable, under the limit in each level.
    plan = plan_groups(
        [_level("AI", 2, 20, AI101=20), _level("DS", 2, 20, GS112=20)], table.sections
    )
    assert plan.settled
    assert bool(calls) is asked


def test_groups_exchange_their_sections_to_lose_a_clash(large, monkeypatch) -> None:
    """AI chooses first and takes GS112 S1, with no waiting. S1 is full then, and S2 is at
    the time of DS's own class. Timetable 82 (online, 2026-12-31) showed 5 of its 47 groups
    with two classes at one time, and only one of them had to have them."""
    table = Table()
    table.add("AI101", "S1", _hour(0), limit=20)
    table.add("DS101", "S1", _hour(2), limit=20)
    table.add("GS112", "S1", _hour(1), limit=20)
    table.add("GS112", "S2", _hour(2), limit=20)
    levels = [_level(p, 2, 20, **{f"{p}101": 20, "GS112": 20}) for p in ("AI", "DS")]

    def taken() -> list[str | None]:
        plan = plan_groups(levels, table.sections)
        return [table.groups(plan, program, 2)[0]["GS112"] for program in ("AI", "DS")]

    assert taken() == ["S2", "S1"]
    monkeypatch.setattr(groups_module, "EXCHANGES", 0)
    assert taken() == ["S1", "S2"]  # one after another


@pytest.mark.parametrize(
    ("ds_free_from", "taken"),
    [
        ("11:20", ["S1", "S2"]),  # DS waits 40 minutes, AI would wait 10: 30 saved
        ("10:50", ["S2", "S1"]),  # DS waits 70: 60 saved
    ],
)
def test_groups_exchange_their_sections_for_an_hour_of_waiting(large, ds_free_from, taken) -> None:
    """With smaller gains one moved class changed the weeks of many more groups."""
    table = Table()
    for program, free_from in (("AI", "11:50"), ("DS", ds_free_from)):
        table.add(f"{program}101", "S1", "SUN 09:00-10:00", f"MON 08:00-{free_from}", limit=20)
    table.add("GS112", "S1", "SUN 10:00-11:00", limit=20)
    table.add("GS112", "S2", "MON 12:00-13:00", limit=20)
    levels = [_level(p, 2, 20, **{f"{p}101": 20, "GS112": 20}) for p in ("AI", "DS")]
    plan = plan_groups(levels, table.sections)
    assert [table.groups(plan, p, 2)[0]["GS112"] for p in ("AI", "DS")] == taken


def test_every_group_gets_the_full_week_there_is(large, monkeypatch) -> None:
    """Timetables of six programmes built around a full week for each of their 18 groups:
    every section exactly full, 2,187 weeks a programme. The groups find such weeks again."""
    monkeypatch.setattr(groups_module, "EXCHANGES", 400)
    for seed in range(12):
        draw = random.Random(seed)
        table = Table()
        busy: list[set[int]] = [set() for _ in range(18)]  # the hours of each group

        def add(course, label, members, draw=draw, table=table, busy=busy) -> None:
            free = [hour for hour in range(24) if all(hour not in busy[m] for m in members)]
            hours = draw.sample(free, 2)
            for member in members:
                busy[member].update(hours)
            table.add(course, label, *map(_hour, hours), limit=20 * len(members))

        for course in ("GS1", "GS2"):  # a section for two groups of any programme
            order = draw.sample(range(18), 18)
            for n in range(9):
                add(course, f"S{n + 1}", order[2 * n : 2 * n + 2])
        levels = []
        for program in range(6):
            own = [f"P{program}C{n}" for n in range(3)]
            for course in own:
                for n, member in enumerate(draw.sample(range(3), 3)):
                    add(course, f"S{n + 1}", [3 * program + member])
            courses = dict.fromkeys([*own, "GS1", "GS2"], 60)
            levels.append(_level(f"P{program}", 2, 60, **courses))

        plan = plan_groups(levels, table.sections)
        groups = [group for level in plan.levels.values() for group in level.groups]
        assert len(groups) == 18 and not any(group.clashes for group in groups), seed
        students: Counter[int] = Counter()
        for group in groups:
            students.update({course.section_id: course.students for course in group.courses})
        assert students == {section.id: section.limit for section in table.sections}, seed


def _any_timetable(seed: int):
    """A small timetable by chance: three programmes that share two courses, with their own
    courses, marks, electives and a course not placed yet, in a week of ten hours."""
    draw = random.Random(seed)
    table = Table()

    def course(name: str, sections: int) -> str:
        limit = draw.choice((15, 20, 25, 40))
        for section in range(sections):
            hours = draw.sample(range(10), draw.choice((1, 2)))
            mark = draw.choice(("", "", "AI", "DS"))
            table.add(name, f"S{section + 1}", *map(_hour, hours), limit=limit, mark=mark)
        return name

    shared = [course("GS1", draw.randint(1, 3)), course("GS2", draw.randint(1, 3))]
    table.not_placed("GS3", limit=30)
    levels = []
    for program in ("AI", "DS", "IS"):
        regular = draw.randint(10, 60)
        own = [course(f"{program}{n}", draw.randint(1, 3)) for n in (1, 2)]
        plan_courses = [*own, *draw.sample(shared, draw.randint(1, 2)), "GS3"][: draw.randint(3, 5)]
        electives = {}
        if draw.random() < 0.6:
            first = draw.randint(1, regular)
            electives = {
                course(f"{program}E1", 1): first,
                course(f"{program}E2", 1): regular - first,
            }
            electives = {name: takers for name, takers in electives.items() if takers}
        levels.append(
            _level(program, 2, regular, electives, **dict.fromkeys(plan_courses, regular))
        )
    by_course = defaultdict(list)
    for section in table.sections:
        by_course[section.course_key].append(section)
    limits = {name: usual_limit(options) for name, options in by_course.items()}
    counts = {key: groups for key, (groups, _by) in group_counts(levels, limits).items()}
    return levels, counts, dict(by_course)


def _faults(levels, counts, by_course, weeks) -> tuple[int, int, int, int]:
    """The first four goals, counted from the chosen sections alone: tenths of a student too
    many, clashes, sections marked for another programme, and empty sections."""
    sections = {section.id: section for options in by_course.values() for section in options}
    load: Counter[int] = Counter()
    clash = foreign = 0
    for level in levels:
        groups = counts[level.key]
        tenths = groups_module._tenths(level, groups, elective_shares(level, groups))
        for week in weeks[level.key]:
            chosen = [sections[i] for i in week]
            for section in chosen:
                load[section.id] += tenths[section.course_key]
                foreign += section.mark not in ("", level.program)
            for first, second in combinations(chosen, 2):
                minutes = groups_module._overlap(first, second)
                clash += (10_000 + minutes) if minutes else 0
    over = sum(max(0, load[i] - groups_module._room(section)) for i, section in sections.items())
    return over, clash, foreign, sum(1 for i in sections if not load[i])


def test_the_exchanges_are_nearly_always_as_good_as_the_solver(monkeypatch) -> None:
    """On timetables small enough for the proven best, in every goal before the waiting.
    Whatever they find, no section is fuller, and every elective is in exactly its groups."""
    as_good = one_after_another = 0
    for seed in range(30):
        levels, counts, by_course = _any_timetable(seed)
        course_of = {s.id: name for name, options in by_course.items() for s in options}
        faults = []
        for solver_weeks, exchanges in ((10_000, 0), (0, 0), (0, 400)):
            monkeypatch.setattr(groups_module, "SOLVER_WEEKS", solver_weeks)
            monkeypatch.setattr(groups_module, "EXCHANGES", exchanges)
            weeks, settled = groups_module.choose_weeks(levels, counts, by_course)
            assert settled, seed
            faults.append(_faults(levels, counts, by_course, weeks))
            for level in levels:
                assert len(weeks[level.key]) == counts[level.key], seed
                taken = Counter(course_of[i] for week in weeks[level.key] for i in week)
                held = {course: taken[course] for course in level.electives if taken[course]}
                assert held == elective_shares(level, counts[level.key]), seed
        best, start, reached = faults
        assert best <= reached <= start, seed
        assert reached[0] == best[0], seed
        as_good += reached == best
        one_after_another += start == best
    assert as_good >= 27  # 28 of the 30
    assert one_after_another <= 20  # 16: the others need an exchange


def test_the_draws_of_the_exchanges_are_fixed(large, monkeypatch) -> None:
    """The Excel and the pages show the same groups, whichever process chose them."""
    monkeypatch.setattr(groups_module, "EXCHANGES", 25)  # too few for one best answer
    for seed in range(10):
        timetable = _any_timetable(seed)
        first = groups_module.choose_weeks(*timetable)
        assert all(groups_module.choose_weeks(*timetable) == first for _ in range(3)), seed


# ── SG4: what is read of a scenario ──────────────────────────────────────────


@pytest.mark.django_db
def test_only_regular_students_are_counted() -> None:
    fx = GroupScenario(2, 4, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15", "S2": "MON 09:00-10:15"}, limit=20)
    fx.course(2, "ENG102", {"S1": "TUE 09:00-10:15"}, limit=60)
    fx.plan("AI2", 2, "CS112", "ENG102")
    fx.course(4, "CS114", {"S1": "WED 09:00-10:15"})
    fx.plan("AI2", 4, "CS114")
    regular = fx.students("AI2", 2, 28, "CS112", "ENG102")
    # Two take a Term 4 course besides: regular, and it is not in their week.
    fx.students("AI2", 2, 2, "CS112", "ENG102", "CS114")
    fx.students("AI2", 2, 25, "CS112")  # do not take ENG102: not regular
    fx.passed(regular[0], "ENG102")

    plan = scenario_groups(fx.scenario)

    level = plan.levels["AI2", 2]
    assert (level.regular, level.limit_course, level.limit) == (30, "CS112", 20)
    assert [group.students for group in level.groups] == [15, 15]
    numbers = [{c.course_key: c.students for c in group.courses} for group in level.groups]
    # One has passed ENG102 and does not ask for it: still regular.
    assert numbers == [{"CS112": 15, "ENG102": 15}, {"CS112": 15, "ENG102": 14}]


@pytest.mark.django_db
def test_a_timetable_that_stores_no_demand_is_unknown() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.plan("AI2", 2, "CS112")
    assert scenario_groups(fx.scenario).known is False


@pytest.mark.django_db
def test_a_course_not_placed_yet_is_in_its_groups_with_its_own_limit() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    made = fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"}, limit=60)
    fx.course(2, "CS163", {"S1": ""}, limit=25)
    fx.course(2, "STAT103", {"S1": "SUN 11:45-10:30"})  # ends before it starts
    fx.plan("AI2", 2, "CS112", "CS163", "STAT103")
    fx.students("AI2", 2, 50, "CS112", "CS163", "STAT103")
    level = scenario_groups(fx.scenario).levels["AI2", 2]
    assert (len(level.groups), level.limit_course, level.limit) == (2, "CS163", 25)
    for group in level.groups:
        assert {c.course_key: c.section_id for c in group.courses} == {
            "CS112": made["S1"].id,
            "CS163": None,
            "STAT103": None,
        }
    # A course with no number of its own is one of 40 a section.
    ScenarioSectionBudget.objects.filter(course_key="CS163").delete()
    level = scenario_groups(fx.scenario).levels["AI2", 2]
    assert (len(level.groups), level.limit_course, level.limit) == (2, "CS163", 40)


@pytest.mark.django_db
def test_a_section_reads_its_own_limit_then_its_courses() -> None:
    fx = GroupScenario(2, 4, programs=("AI2",))
    made = fx.course(
        2, "CS112", {"S1": "SUN 09:00-10:15", "S2": "MON 09:00-10:15, WED 09:00-10:15"}, limit=27
    )
    ScenarioSectionCapacity.objects.create(
        scenario=fx.scenario, course_key="CS112", section_label="S2", max_students=12
    )
    limits = {s.label: s.limit for s in groups_module._placed_sections(fx.scenario.id)}
    assert limits == {"S1": 27, "S2": 12}
    # Two rows of one meeting (a section placed on two boards) are one meeting.
    fx.place(4, made["S2"], "MON 09:00-10:15")
    [second] = [s for s in groups_module._placed_sections(fx.scenario.id) if s.id == made["S2"].id]
    assert second.meetings == ((1, 540, 615, True), (3, 540, 615, True))


@pytest.mark.django_db
def test_marks_count_only_with_the_switch_on() -> None:
    fx = GroupScenario(2, programs=("AI2", "DS2"))
    made = fx.course(2, "CS112", {"S1": "SUN 09:00-10:15", "S2": "MON 09:00-10:15"})
    TermSection.objects.filter(id=made["S1"].id).update(preferred_programme="ds2")
    for on, marks in ((True, ["DS2", ""]), (False, ["", ""])):
        with override_settings(TIMETABLE_SECTION_PROGRAMME_PREFERENCE=on):
            sections = groups_module._placed_sections(fx.scenario.id)
            assert [s.mark for s in sorted(sections, key=lambda s: s.label)] == marks


@pytest.mark.django_db
def test_an_online_course_is_read_as_off_campus() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "GS104", {"S1": "SUN 19:30-21:10"})
    fx.plan("AI2", 2, "GS104", online=True)
    [section] = groups_module._placed_sections(fx.scenario.id)
    assert section.meetings == ((0, 19 * 60 + 30, 21 * 60 + 10, False),)


@pytest.mark.django_db
def test_a_level_with_a_slot_uses_any_of_the_programmes_electives() -> None:
    """DS482 fills the Term 10 slot and DS484 a Term 8 one; half of Term 10 takes
    each. Term 2 has no slot: its student's extra elective is not in its week."""
    fx = GroupScenario(2, 8, 10, programs=("DS",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.course(10, "IS482", {"S1": "MON 09:00-10:15", "S2": "MON 10:30-11:45"})
    fx.course(10, "DS482", {"S1": "TUE 09:00-10:15"})
    fx.course(8, "DS484", {"S1": "WED 09:00-10:15"})
    fx.plan("DS", 2, "CS112")
    fx.plan("DS", 8, "DS1")
    fx.plan("DS", 10, "IS482", "DS2")
    fx.elective("DS", "DS2", "DS482")
    fx.elective("DS", "DS1", "DS484")
    fx.students("DS", 10, 30, "IS482", "DS482")
    fx.students("DS", 10, 30, "IS482", "DS484")
    fx.students("DS", 2, 1, "CS112", "DS484")

    plan = scenario_groups(fx.scenario)

    ten = plan.levels["DS", 10]
    assert (ten.regular, len(ten.groups)) == (60, 2)
    held = sorted(c.course_key for g in ten.groups for c in g.courses if c.course_key != "IS482")
    assert held == ["DS482", "DS484"]
    [two] = plan.levels["DS", 2].groups
    assert [c.course_key for c in two.courses] == ["CS112"]


@pytest.mark.django_db
def test_a_programme_with_no_board_has_no_groups() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    for program in ("AI2", "CS2"):
        fx.plan(program, 2, "CS112")
        fx.students(program, 2, 5, "CS112")
    assert list(scenario_groups(fx.scenario).levels) == [("AI2", 2)]


# ── SG5: for the Excel and the workspace's boards only ───────────────────────


def test_only_the_excel_and_the_boards_read_the_groups() -> None:
    """The groups show the regular students' demand. No optimiser, seating,
    scheduler or planner module may name them."""
    export, sheet, boards = (
        f"core/services/{name}.py"
        for name in (
            "timetable_per_plan_export",
            "timetable_group_sheet",
            "timetable_board_groups",
        )
    )
    for module, readers in (
        ("timetable_student_groups", {export, sheet, boards}),
        ("timetable_group_sheet", {export}),
        ("timetable_board_groups", {"core/timetable_workspace_views.py"}),
    ):
        found = {
            path.relative_to(ROOT).as_posix()
            for folder in ("core", "scheduler", "config")
            for path in (ROOT / folder).rglob("*.py")
            if module in path.read_text(encoding="utf-8")
        }
        assert found - {f"core/services/{module}.py"} == readers
    # In the workspace's views, the endpoint that sends them to the page.
    views = (ROOT / "core/timetable_workspace_views.py").read_text(encoding="utf-8")
    endpoint = views[views.index("def tw_scenario_student_groups_view") :]
    assert views.count("timetable_board_groups") == 1
    assert "timetable_board_groups" in endpoint[: endpoint.index("\ndef ")]


def test_the_groups_never_read_who_is_seated() -> None:
    source = (ROOT / "core/services/timetable_student_groups.py").read_text(encoding="utf-8")
    read = re.findall(r"^\s*from (core[\w.]*) import", source, flags=re.MULTILINE)
    assert "core.services.timetable_regular_students" in read
    for seating in ("plan_lens", "candidate_eval", "student_assignment", "scenario_quality"):
        assert not [module for module in read if seating in module], seating


@pytest.mark.django_db
def test_planning_the_groups_writes_nothing() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.plan("AI2", 2, "CS112")
    fx.students("AI2", 2, 5, "CS112")
    with CaptureQueriesContext(connection) as seen:
        assert len(scenario_groups(fx.scenario).levels) == 1
    assert seen.captured_queries
    assert all(q["sql"].lstrip().upper().startswith("SELECT") for q in seen.captured_queries)
