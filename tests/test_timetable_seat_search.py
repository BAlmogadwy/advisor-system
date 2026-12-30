"""A seat for a request that found none, by letting seated students change section
(``core/services/timetable_seat_search.py``). Only a timetable of departments has it.

* SS1 — the exchanges, one by one: a chain, somebody who makes room, the own week;
* SS2 — whole or not at all;
* SS3 — many small timetables: nobody loses a seat, nothing is wrong, near to the best;
* SS4 — who comes first, whose section is taken, and when it does not run or stops.

``A9`` is the section of course A on Sunday from nine to ten, ``A9+1`` the one on Monday.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from random import Random

import pytest
from ortools.sat.python import cp_model

from core.services import timetable_seat_search as tss
from core.services import timetable_student_assignment as ssa
from core.services.timetable_assignment_models import (
    RiskTier,
    SectionMeeting,
    SectionState,
    StudentAssignmentState,
    StudentProfile,
    UnresolvedReason,
)

Seats = dict[str, dict[str, str]]


def _section(
    name: str, seats: int = 1, *more: int, home: str = "", reserve: int = 0
) -> SectionState:
    """``more``: the hours of its other classes on that day."""
    hour, _, day = name[1:].partition("+")
    return SectionState(
        section_id=name,
        course_code=name[0],
        meetings=[
            SectionMeeting(day=int(day or 0), start_min=60 * start, end_min=60 * start + 60)
            for start in (int(hour), *more)
        ],
        max_capacity=seats,
        reserve_capacity=reserve,
        home=home,
    )


def _student(sid: str, courses, *, home: str = "", tier: int = 1, score: float = 0.0):
    return StudentProfile(
        student_id=sid,
        department=home,
        recommended_courses=list(courses),
        risk_tier=RiskTier(tier),
        intra_tier_score=score,
        home=home,
    )


def _search(
    sections: list[SectionState],
    seated: Mapping[str, str],
    *,
    tiers: dict[str, str] | None = None,
    **students,
) -> Seats:
    """The search alone, on a seating as it stands: ``"s": "A8 B9 C"`` is a student who sits
    in A8 and B9 and has no seat in C. Its answer; the seating is checked on the way."""
    by_id = ssa.build_sections_by_id(sections)
    pairs = ssa._CoursePairs(ssa.build_sections_by_course(by_id), ssa._InfoMap(by_id))
    profiles, states, seats = {}, {}, {}
    for sid, week in seated.items():
        names = week.split()
        profiles[sid] = _student(sid, [name[0] for name in names], **students.get(sid, {}))
        states[sid], seats[sid] = StudentAssignmentState(student_id=sid), ssa._Seat()
        for name in names:
            if len(name) == 1:
                states[sid].unresolved_courses[name] = UnresolvedReason(name, "as before")
            else:
                ssa._apply(states[sid], seats[sid], by_id[name], pairs.infos.of(by_id[name]))
    tss.seat_the_rest(states, profiles, pairs, seats, tiers)
    _check(states, profiles, by_id)
    return {sid: dict(state.assigned_sections) for sid, state in states.items()}


def _check(states, profiles, by_id, *, searched: bool = True) -> None:
    """Every course is seated once or has a reason, a fresh one after the search; nobody is
    in two places; no section is too full; the counts are the students'."""
    there: Counter[str] = Counter()
    courses = ssa.build_sections_by_course(by_id)
    for sid, state in states.items():
        mine = [by_id[section_id] for section_id in state.assigned_sections.values()]
        assert set(state.section_ids) == {section.section_id for section in mine}
        assert {s.course_code for s in mine} == set(state.assigned_sections)
        assert sorted([*state.assigned_sections, *state.unresolved_courses]) == sorted(
            profiles[sid].recommended_courses
        )
        taken: Counter[tuple[int, int]] = Counter()
        for section in mine:
            assert sid in section.enrolled_student_ids
            there[section.section_id] += 1
            taken.update(
                (m.day, minute)
                for m in section.meetings
                for minute in range(m.start_min, m.end_min, 5)
            )
        assert max(taken.values(), default=1) == 1
        for course, why in state.unresolved_courses.items():
            fresh = ssa.diagnose_unresolved(courses[course], state, True)
            assert why.course_code == course and why.reason == fresh or not searched
    for section in by_id.values():
        assert section.current_enrollment == len(section.enrolled_student_ids)
        assert section.current_enrollment == there[section.section_id] <= section.max_capacity


def _said(seats: Seats) -> dict[str, str]:
    return {sid: " ".join(sorted(week.values())) for sid, week in seats.items()}


# ── SS1: the exchanges ───────────────────────────────────────────────────


def test_ss1_one_after_another_goes_to_the_next_section() -> None:
    """``new`` can come at eight only, ``one`` at eight or nine, ``two`` at nine or ten."""
    sections = [_section(name) for name in ("A8", "A9", "A10", "X9", "Y10", "Z10")]
    seated = {"new": "A X9 Y10", "one": "A8 Z10", "two": "A9"}
    assert _said(_search(sections, seated)) == {
        "new": "A8 X9 Y10",
        "one": "A9 Z10",
        "two": "A10",
    }


def test_ss1b_the_shortest_chain() -> None:
    """``far`` could go to A9 and on, ``near`` straight to a free seat."""
    sections = [_section("A8", 2), *map(_section, ("A9", "A10", "X9", "X10", "Y10", "Z9"))]
    seated = {"new": "A X9 Y10", "far": "A8 X10", "near": "A8 Z9", "two": "A9"}
    assert _said(_search(sections, seated)) == {
        "new": "A8 X9 Y10",
        "far": "A8 X10",
        "near": "A10 Z9",
        "two": "A9",
    }


def test_ss1b2_any_of_the_full_sections_will_do() -> None:
    """Nobody can leave A8, but ``two`` can leave A9 when ``three`` goes on to A12."""
    sections = [_section(f"A{hour}") for hour in (8, 9, 11, 12)]
    sections += [_section(name) for name in ("P9", "Q11", "R12", "S12", "X11", "Y12")]
    seated = {"new": "A X11 Y12", "one": "A8 P9 Q11 R12", "two": "A9 S12", "three": "A11"}
    assert _said(_search(sections, seated)) == {
        "new": "A9 X11 Y12",
        "one": "A8 P9 Q11 R12",
        "two": "A11 S12",
        "three": "A12",
    }


def test_ss1b3_the_class_that_is_left_is_not_in_the_way() -> None:
    """``one`` goes from eight and nine to nine and ten, where ``two`` was."""
    sections = [_section("A8", 1, 9), _section("A9", 1, 10)]
    sections += [_section(name) for name in ("A12", "X10", "Y12", "Z12")]
    seated = {"new": "A X10 Y12", "one": "A8 Z12", "two": "A9"}
    assert _said(_search(sections, seated)) == {
        "new": "A8 X10 Y12",
        "one": "A9 Z12",
        "two": "A12",
    }


@pytest.mark.parametrize("more", ["", " B9"])
def test_ss1b4_of_many_who_could_move_the_first_number_moves(more) -> None:
    """Straight to A9, or with a class that is in the way there."""
    crowd = [f"s{n:02}" for n in range(30)]
    sections = [_section("A8", 30), _section("X9"), *(_section(n, 30) for n in ("A9", "B9", "B10"))]
    seats = _search(sections, {"new": "A X9", **dict.fromkeys(crowd[::-1], f"A8{more}")})
    assert seats["new"] == {"A": "A8", "X": "X9"}
    assert [sid for sid in crowd if seats[sid]["A"] == "A9"] == ["s00"]


@pytest.mark.parametrize("reserve", [0, 1])
def test_ss1c_somebody_makes_room_and_moves_what_is_in_the_way(reserve) -> None:
    """``one`` leaves A8 for A9, and B9 for B10; a seat past the regular limit will do.
    What is at that hour on another day (C) is not in the way."""
    sections = [_section(name) for name in ("A8", "A9", "B9", "X9", "C9+1")]
    sections.append(_section("B10", reserve=reserve))
    assert _said(_search(sections, {"new": "A X9", "one": "A8 B9 C9+1"})) == {
        "new": "A8 X9",
        "one": "A9 B10 C9+1",
    }


def test_ss1d_the_own_week_makes_room() -> None:
    """A8 has a free seat and B8 is in its way. B10 is not possible, and B9 is full until
    ``one`` goes to B10."""
    sections = [_section(name) for name in ("A8", "B8", "B9", "B10", "X10")]
    assert _said(_search(sections, {"new": "A B8 X10", "one": "B9"})) == {
        "new": "A8 B9 X10",
        "one": "B10",
    }


@pytest.mark.parametrize(
    ("others", "after"),
    [
        ({"one": "A8 C9"}, {"one": "A9 C10"}),  # one makes room
        ({"one": "A8 Z10", "two": "A9"}, {"one": "A9 Z10", "two": "A10"}),  # a chain
    ],
)
def test_ss1e_both_at_once(others, after) -> None:
    """A8 is full, and B8 is in the way of the student who wants it."""
    names = ["A8", "A9", "B8", "B11", "X9", "Y10", "C9", "C10", "Z10"]
    sections = [_section(name) for name in (*names, *(["A10"] if "two" in others else []))]
    assert _said(_search(sections, {"new": "A B8 X9 Y10", **others})) == {
        "new": "A8 B11 X9 Y10",
        **after,
    }


@pytest.mark.parametrize("more", [False, True])
def test_ss1f_the_own_week_moves_up_and_so_often_only(more) -> None:
    """A at eight: B goes to nine, C to ten, D to eleven. A fourth one is too many."""
    names = ["A8", "B8", "B9", "C9", "C10", "D10", "D11"]
    week, moved = "A B8 C9 D10", "A8 B9 C10 D11"
    if more:
        names += ["E11", "E12"]
        week, moved = week + " E11", "B8 C9 D10 E11"
    assert _said(_search([_section(name) for name in names], {"new": week})) == {"new": moved}


def test_ss1g_a_seat_past_the_regular_limit_may_be_taken() -> None:
    sections = [_section("A8", reserve=1), _section("X9"), _section("A9")]
    assert _said(_search(sections, {"new": "A X9"})) == {"new": "A8 X9"}


# ── SS2: whole or not at all ─────────────────────────────────────────────


@pytest.mark.parametrize("gone", ["", "B10", "C12"])
def test_ss2_somebody_with_nowhere_to_go_stays(gone) -> None:
    """``one`` may leave A8 for A9 (and eleven) when B9 and C11 both have another place."""
    names = [name for name in ("A8", "B9", "B10", "C11", "C12", "X9") if name != gone]
    sections = [_section("A9", 1, 11), *map(_section, names)]
    assert _said(_search(sections, {"new": "A X9", "one": "A8 B9 C11"})) == (
        {"new": "X9", "one": "A8 B9 C11"} if gone else {"new": "A8 X9", "one": "A9 B10 C12"}
    )


@pytest.mark.parametrize("gone", ["", "B10", "C12"])
def test_ss2b_the_own_week_stays_when_one_class_has_nowhere_to_go(gone) -> None:
    names = [name for name in ("B9", "B10", "C11", "C12") if name != gone]
    sections = [_section("A9", 1, 11), *map(_section, names)]
    assert _said(_search(sections, {"new": "A B9 C11"})) == {
        "new": "B9 C11" if gone else "A9 B10 C12"
    }


def test_ss2b2_two_classes_in_the_way_may_take_each_others_hour() -> None:
    """B leaves nine and ten for twelve, where C was; C leaves eleven and twelve for ten."""
    sections = [
        *(_section("A8"), _section("X9"), _section("A9", 1, 11)),
        *(_section("B9", 1, 10), _section("B12"), _section("C11", 1, 12), _section("C10")),
    ]
    assert _said(_search(sections, {"new": "A X9", "one": "A8 B9 C11"})) == {
        "new": "A8 X9",
        "one": "A9 B12 C10",
    }


def test_ss2c_nothing_to_do_is_left_alone(monkeypatch) -> None:
    monkeypatch.setattr(tss, "_Exchange", None)  # not even begun
    assert _said(_search([_section("A8")], {"one": "A8"})) == {"one": "A8"}


# ── SS3: many small timetables ───────────────────────────────────────────


def _college(
    number: int, days: Sequence[tuple[int, int]] = ((0, 2), (1, 3))
) -> tuple[list[StudentProfile], list[SectionState]]:
    """Forty students of two departments, seven courses of two classes a week, and just as
    many seats as requests. ``days`` are the pairs of days a section may have."""
    pick = Random(number)
    students = [
        _student(
            f"s{n:02}",
            pick.sample("ABCDEFG", 5),
            home=pick.choice(("CS", "IS")),
            tier=pick.choice((1, 1, 2, 3)),
            score=pick.random(),
        )
        for n in range(40)
    ]
    wanted = Counter(course for student in students for course in student.recommended_courses)
    sections = []
    for course, many in sorted(wanted.items()):
        parts = pick.choice((2, 3, 3, 4))
        for n in range(parts):
            pair, hour = pick.choice(days), pick.choice((8, 9, 10, 11, 13, 14))
            sections.append(
                SectionState(
                    section_id=f"{course}_{n}",
                    course_code=course,
                    meetings=[SectionMeeting(d, hour * 60, hour * 60 + 50) for d in pair],
                    max_capacity=many // parts + (n < many % parts),
                    reserve_capacity=pick.choice((0, 1)),
                    home=pick.choice(("CS", "IS")),
                )
            )
    return students, sections


def _seat_all(students, sections, **how) -> Seats:
    profiles = {student.student_id: student for student in students}
    by_id = ssa.build_sections_by_id(sections)
    states, _left = ssa.assign_students_to_sections(
        profiles, by_id, ssa.build_sections_by_course(by_id), {}
    )
    _check(states, profiles, by_id, **how)
    return {sid: dict(state.assigned_sections) for sid, state in states.items()}


def _most_seats(students, sections) -> int:
    """The proven most requests that can have a seat at once."""
    model = cp_model.CpModel()
    sits = {
        (student.student_id, section.section_id): model.new_bool_var("")
        for student in students
        for section in sections
        if section.course_code in student.recommended_courses
    }
    for section in sections:
        here = [sits[key] for key in sits if key[1] == section.section_id]
        model.add(sum(here) <= section.max_capacity)
    for student in students:
        mine = [s for s in sections if (student.student_id, s.section_id) in sits]
        groups = [[s for s in mine if s.course_code == c] for c in student.recommended_courses]
        moments = {(m.day, m.start_min) for s in mine for m in s.meetings}
        groups += [
            [s for s in mine if at in {(m.day, m.start_min) for m in s.meetings}] for at in moments
        ]
        for group in groups:
            model.add_at_most_one(sits[student.student_id, s.section_id] for s in group)
    model.maximize(sum(sits.values()))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_deterministic_time = 5
    assert solver.solve(model) == cp_model.OPTIMAL
    return round(solver.objective_value)


def test_ss3_nobody_loses_a_seat_and_nearly_everybody_gets_one(monkeypatch) -> None:
    left: Counter[str] = Counter()
    for number in (1, 3, 6, 7, 8, 9, 11, 12, 13, 14, 15):  # the best is quickly proven
        students, sections = _college(number)
        most = _most_seats(students, sections)
        with monkeypatch.context() as without:
            without.setattr(tss, "seat_the_rest", lambda *_args: None)
            before = _seat_all(students, _college(number)[1], searched=False)
        after = _seat_all(students, sections)
        for sid, week in before.items():
            assert set(week) <= set(after[sid])
        left["before"] += most - sum(map(len, before.values()))
        left["after"] += most - sum(map(len, after.values()))
    assert left["before"] > 50
    assert left["after"] <= 2


def test_ss3b_the_same_week_gives_the_same_seats() -> None:
    for number in range(3):
        first = _seat_all(*_college(number))
        students, sections = _college(number)
        assert _seat_all(students[::-1], sections[::-1]) == first


def test_ss3c_in_another_process_too() -> None:
    """Python orders the names in a set another way in each process. With such days two
    classes are often in the way at once."""
    code = (
        "import django; django.setup();"
        "import tests.test_timetable_seat_search as t;"
        "days = ((0, 2), (1, 3), (0, 3), (1, 2));"
        "print([sorted(t._seat_all(*t._college(n, days)).items()) for n in range(40)])"
    )
    said = {
        subprocess.run(  # noqa: S603 - our own interpreter and code
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parent.parent,
            env={
                **os.environ,
                "PYTHONHASHSEED": seed,
                "DJANGO_SETTINGS_MODULE": "config.settings",
            },
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("1", "2", "3")
    }
    assert len(said) == 1 and "s00" in said.pop()


def test_ss3d_the_quick_no_is_right(monkeypatch) -> None:
    """It never hides a seat: always going on gives the same seats. And after a yes for one
    class in the way the exchange is made."""
    quick, open_by_one = tss._Exchange._each_finds_room, tss._Exchange._open_by_one
    said: Counter[bool] = Counter()
    sure: list[bool] = []

    def ask(self, week, in_the_way, taken) -> bool:
        yes = quick(self, week, in_the_way, taken)
        said[yes] += 1
        sure.append(yes and len(in_the_way) < 2)
        return yes

    def watched(self, section) -> bool:
        sure.clear()
        opened = open_by_one(self, section)
        assert opened or not any(sure)
        return opened

    for number in range(6):
        with monkeypatch.context() as patch:
            patch.setattr(tss._Exchange, "_each_finds_room", ask)
            patch.setattr(tss._Exchange, "_open_by_one", watched)
            seats = _seat_all(*_college(number))
        with monkeypatch.context() as patch:
            patch.setattr(tss._Exchange, "_each_finds_room", lambda *_args: True)
            assert _seat_all(*_college(number)) == seats
    assert min(said[True], said[False]) > 20


# ── SS4: who, where and when ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("first", "options"),
    [
        ("later", {"tier": 3}),  # high risk
        ("later", {"score": 1.0}),
        ("early", {}),
    ],
)
def test_ss4_one_seat_and_two_who_want_it(first, options) -> None:
    sections = [_section(name) for name in ("A8", "A9", "X9", "Y9")]
    seated = {"later": "A X9", "early": "A Y9", "one": "A8"}
    seats = _search(sections, seated, later=options)
    assert {sid for sid in ("later", "early") if "A" in seats[sid]} == {first}
    assert seats["one"] == {"A": "A9"}


def test_ss4b_a_main_course_comes_first() -> None:
    """``new`` can have A at eight or B at eight; ``one`` and ``two`` would make room."""
    sections = [_section(name) for name in ("A8", "A9", "B8", "B9", "X9")]
    seated = {"new": "A B X9", "one": "A8", "two": "B8"}
    for tiers, got in (({"A": "T1", "B": "T3"}, "A8"), ({"A": "T3", "B": "T1"}, "B8")):
        assert _said(_search(list(map(_copy, sections)), seated, tiers=tiers))["new"] == f"{got} X9"


def _copy(section: SectionState) -> SectionState:
    return _section(section.section_id, section.max_capacity, home=section.home)


def test_ss4b2_a_request_like_one_that_failed_is_looked_at_once_a_round(monkeypatch) -> None:
    """``c`` and ``d`` wait for the seat ``a`` could not get, with the same week; ``e`` has
    another week and gets one."""
    asked: list[str] = []
    find = tss._Exchange._seat

    def watched(self, student_id, course, *rest) -> bool:
        asked.extend([student_id] * (course == "A"))
        return find(self, student_id, course, *rest)

    monkeypatch.setattr(tss._Exchange, "_seat", watched)
    sections = [_section("A8", 1), _section("X9", 3), _section("Y9"), _section("A9")]
    sections += [_section("B8", 3), _section("B9")]
    seated = {"one": "A8 Y9", **dict.fromkeys(("a", "c", "d"), "A B8 X9"), "e": "A"}
    seats = _search(sections, seated)
    assert seats["e"] == {"A": "A9"}
    assert sorted(asked) == ["a", "a", "e"]  # two rounds


def test_ss4b3_the_other_courses_of_the_same_student_are_looked_at() -> None:
    """Nobody has a seat in A for ``new``, but ``one`` makes room in B."""
    sections = [_section(name) for name in ("A8", "B9", "B10", "X10", "Y8")]
    assert _said(_search(sections, {"new": "A B X10 Y8", "one": "B9", "two": "A8"})) == {
        "new": "B9 X10 Y8",
        "one": "B10",
        "two": "A8",
    }


def test_ss4c_who_moves_goes_to_the_own_department() -> None:
    """B8 is in the way of A8. B9 follows A8 just as B7 comes before it."""
    for home, there in (("CS", "B7"), ("IS", "B9")):
        sections = [
            *(_section("A8"), _section("B8")),
            *(_section("B7", home="CS"), _section("B9", home="IS")),
        ]
        seats = _search(sections, {"new": "A B8"}, new={"home": home})
        assert seats["new"] == {"A": "A8", "B": there}


def test_ss4d_a_timetable_without_departments_has_no_search(monkeypatch) -> None:
    students, sections = _college(1)
    asked: list[int] = []
    monkeypatch.setattr(tss, "seat_the_rest", lambda *_args: asked.append(1))
    _seat_all(students, sections)
    assert asked == [1]
    for section in sections:
        section.home, section.current_enrollment, section.enrolled_student_ids = "", 0, set()
    _seat_all(students, sections)
    assert asked == [1]


def test_ss4e_it_stops_when_its_tries_are_used_up(monkeypatch) -> None:
    """Chains cost no tries, so the first exchange is still found."""
    monkeypatch.setattr(tss, "TRIES", 0)
    sections = [_section(name) for name in ("A8", "A9", "X9")]
    assert _said(_search(sections, {"new": "A X9", "one": "A8"}))["new"] == "A8 X9"
    sections = [_section(name) for name in ("A8", "A9", "B9", "B10", "X9")]
    assert _said(_search(sections, {"new": "A X9", "one": "A8 B9"}))["new"] == "X9"
    sections = [_section(name) for name in ("A8", "B8", "B9")]
    assert _said(_search(sections, {"new": "A B8"}))["new"] == "B8"
