"""The rules of `section_moves`: who could leave a section, what it does to their week, and who
could take a place in it.

Three ways to be sure of them. Small weeks written out here, each made for one rule. A few
hundred weeks drawn at random, where every way the search gives, and every one it does not, is
checked against trying everything. And the made-up term of `section_moves_support`, read from
the database, where each student is there for one answer.
"""

from __future__ import annotations

import copy
import itertools
import random
from dataclasses import replace

import pytest

from core.models import ProgrammeRequirement, Student
from core.services import section_moves as moves
from core.services import timetable_request_checks as checks
from core.services.academic_settings import save_defaults
from core.services.class_week import DAYS, Facts, facts_of
from core.services.section_register import Person, Section
from core.services.section_swaps import CLEAR_WAITING, Way
from core.services.student_plan_page import campus_facts
from tests import section_moves_support as mv


class Term:
    """A register in memory: sections by name with their times. All are open to everybody but
    the ``closed`` ones, the ``tied`` courses are projects, the ``electives`` stand under their
    own code, and of the ``partly`` read sections one class more is on record, at a time nobody
    can read."""

    def __init__(
        self,
        sections: dict[str, str],
        *,
        tied=(),
        electives=(),
        closed=(),
        partly=(),
        students=None,
    ) -> None:
        self.tied, self.electives, self.closed = set(tied), set(electives), set(closed)
        self.sections = {
            name: replace(
                mv.in_memory(times, name, pk=pk, students=(students or {}).get(name, 1)),
                complete=name not in partly,
            )
            for pk, (name, times) in enumerate(sections.items(), 1)
        }

    def __getitem__(self, name: str) -> Section:
        return self.sections[name]

    def open_sections(self, course: str, person: Person) -> tuple[Section, ...]:
        return tuple(
            section
            for name, section in self.sections.items()
            if section.course == course and name not in self.closed
        )

    def is_tied(self, course: str) -> bool:
        return course in self.tied

    def is_elective(self, course: str) -> bool:
        return course in self.electives

    def person(self, *names: str) -> Person:
        week: dict[str, tuple[Section, ...]] = {}
        for name in names:
            section = self.sections[name]
            week[section.course] = (*week.get(section.course, ()), section)
        return Person(1, "SAMPLE", mv.OWN, "M", "", week)

    def verdict(self, *names: str, limit: int | None = None, only: str = "") -> moves.Verdict:
        """Whoever has these sections, about leaving the first of them."""
        search = moves.Search(self, limit=limit)
        return search.verdict(
            self.person(*names), self[names[0]], self.sections[only] if only else None
        )


def moved(way: Way | None) -> str:
    """ "CS901 M1>M2, CS902 M2>M1"."""
    return ", ".join(
        f"{c.course} {c.old.label if c.old else ''}>{c.new.label}"
        for c in (way.changes if way else ())
    )


# ---------------------------------------------------------------------------
# A week in numbers
# ---------------------------------------------------------------------------


def test_waiting_and_days_are_those_of_the_classes_on_campus():
    week = [
        mv.in_memory("SUN 08:00-09:15; TUE 13:00-14:00", "CS901 M1"),
        mv.in_memory("SUN 10:00-11:00; SUN 09:20-09:40 online", "CS902 M1"),
        mv.in_memory("MON 18:00-19:40 online", "CS903 M1"),
    ]
    assert facts_of(week) == Facts((0, 2), waiting=45, first=8 * 60, last=14 * 60)
    assert facts_of([]) == Facts((), waiting=0, first=None, last=None)
    assert facts_of(week[2:]) == Facts((), waiting=0, first=None, last=None)


def test_a_week_has_the_numbers_the_student_planner_gives_it():
    draw = random.Random(7)
    for _ in range(200):
        week = [
            mv.in_memory(_random_times(draw, online=True), f"CS90{n} M1", pk=n)
            for n in range(draw.randrange(6))
        ]
        facts = facts_of(week)
        said = campus_facts([row for section in week for row in section.times])
        assert [DAYS[day] for day in facts.days] == said["days"]
        assert facts.waiting == said["idle_minutes"]
        for mine, theirs in ((facts.first, "earliest_start"), (facts.last, "latest_end")):
            assert (None if mine is None else f"{mine // 60:02}:{mine % 60:02}") == said[theirs]


# ---------------------------------------------------------------------------
# What counts as better
# ---------------------------------------------------------------------------


def _way(now: tuple[int, int], after: tuple[int, int], *hours: int) -> Way:
    """A way from (days, waiting) to (days, waiting)."""
    first_now, first_after = hours or (480, 480)
    return Way(
        (),
        Facts(tuple(range(now[0])), now[1], first_now, 900),
        Facts(tuple(range(after[0])), after[1], first_after, 900),
    )


@pytest.mark.parametrize(
    ("after", "group"),
    [
        ((3, 70), "gain"),
        ((3, 71), "same"),
        ((3, 100), "same"),
        ((3, 129), "same"),
        ((3, 130), "lose"),
        ((2, 129), "gain"),
        # A free day that is paid for with half an hour of waiting is no clear gain.
        ((2, 130), "lose"),
        ((4, 0), "lose"),
    ],
)
def test_a_day_or_half_an_hour_of_waiting_is_what_counts(after, group):
    assert _way((3, 100), after).group == group
    # One early or late class says little about a week.
    assert _way((3, 100), after, 480, 780).group == group
    assert _way((3, 100), after, 780, 480).group == group


def test_the_best_way_frees_most_days_then_waits_least_then_keeps_the_day_short():
    ways = [
        _way((4, 100), (2, 110)),
        _way((4, 100), (3, 0)),
        _way((4, 100), (3, 20)),
        _way((4, 100), (3, 20), 480, 420),
        _way((4, 100), (4, 0)),
        _way((4, 100), (4, 100)),
        _way((4, 100), (3, 300)),
        _way((4, 100), (5, 0)),
    ]
    assert sorted(reversed(ways), key=lambda way: way.order) == ways


# ---------------------------------------------------------------------------
# Leaving a section
# ---------------------------------------------------------------------------

#: The course that is left, and one other.
WEEK = {
    "CS901 M1": "SUN 08:00-09:00",
    "CS901 M2": "MON 10:00-11:00",
    "CS902 M1": "MON 10:30-11:30",
}


def test_what_is_in_the_way_changes_too_where_it_can():
    alone = Term(WEEK)
    assert alone.verdict("CS901 M1", "CS902 M1").why_not == moves.CLASHES
    both = Term({**WEEK, "CS902 M2": "MON 11:00-12:00"})
    assert moved(both.verdict("CS901 M1", "CS902 M1").best) == "CS901 M1>M2, CS902 M1>M2"


def test_the_other_course_goes_only_where_there_is_room_for_it():
    term = Term({**WEEK, "CS902 M2": "MON 11:00-12:00", "CS903 M1": "MON 11:30-12:30"})
    assert term.verdict("CS901 M1", "CS902 M1", "CS903 M1").why_not == moves.CLASHES
    # The section that is left makes room as well.
    term = Term({**WEEK, "CS902 M2": "SUN 08:30-09:30"})
    assert moved(term.verdict("CS901 M1", "CS902 M1").best) == "CS901 M1>M2, CS902 M1>M2"


def test_two_courses_in_the_way_are_too_many():
    term = Term(
        {
            **WEEK,
            "CS902 M2": "TUE 08:00-09:00",
            "CS903 M1": "MON 09:30-10:15",
            "CS903 M2": "TUE 10:00-11:00",
        }
    )
    assert term.verdict("CS901 M1", "CS902 M1").best is not None
    found = term.verdict("CS901 M1", "CS902 M1", "CS903 M1")
    assert found.best is None and found.blocked[0].courses == ("CS902", "CS903")


def test_a_project_a_course_with_its_lab_and_one_without_times_stay_where_they_are():
    sections = {**WEEK, "CS902 M2": "MON 11:00-12:00"}
    assert Term(sections, tied=["CS902"]).verdict("CS901 M1", "CS902 M1").best is None
    # Of an elective under its own code nobody can say which course the other section is.
    assert Term(sections, electives=["CS902"]).verdict("CS901 M1", "CS902 M1").best is None
    lab = Term({**sections, "CS902 ML1": "WED 08:00-09:00"})
    assert lab.verdict("CS901 M1", "CS902 M1", "CS902 ML1").best is None
    # Nor is such a course a reason to change anything, however much better a week it would make:
    # here three hours of waiting would be gone.
    apart = {
        "CS901 M1": "SUN 08:00-09:00",
        "CS901 M2": "MON 08:00-09:00; MON 12:00-13:00",
        "CS902 M1": "",
        "CS902 M2": "MON 09:00-12:00",
    }
    assert moved(Term(apart).verdict("CS901 M1", "CS902 M1").best) == "CS901 M1>M2"


@pytest.mark.parametrize(
    "little", [{"partly": ["CS902 M2"]}, {"partly": ["CS902 M1"]}, {"electives": ["CS902"]}]
)
def test_what_might_make_room_is_named_and_not_offered(little):
    """Not all the times of CS902 M2 are on file, or of the section they are in, or nothing says
    which course M2 is."""
    sections = {**WEEK, "CS902 M2": "MON 11:00-12:00"}
    term = Term(sections, **little)
    unsure = moves.Blocked(term["CS901 M2"], ("CS902",), perhaps=("CS902",))
    found = term.verdict("CS901 M1", "CS902 M1")
    assert (found.ways, found.why_not, found.blocked) == ((), moves.NO_TIMES, (unsure,))
    search = moves.Search(Term(sections, closed=["CS901 M1"], **little))
    need = search.need(term.person("CS902 M1"), "CS901")
    assert (need.ways, need.blocked, need.unsure) == ((), (unsure,), (unsure.section,))
    assert search.outcome(need, unsure.section) == moves.NO_TIMES
    # Beside a section that does, of the other one it is still not known.
    need = moves.Search(term).need(term.person("CS902 M1"), "CS901")
    assert [moved(way) for way in need.ways] == ["CS901 >M1"]
    assert (need.blocked, need.unsure) == ((unsure,), (unsure.section,))
    # Where it would be in the way again, whatever else it may be, nothing helps.
    again = Term({**WEEK, "CS902 M2": WEEK["CS902 M1"]}, closed=["CS901 M1"], **little)
    blocked = moves.Blocked(again["CS901 M2"], ("CS902",))
    found = again.verdict("CS901 M1", "CS902 M1")
    assert (found.why_not, found.blocked) == (moves.CLASHES, (blocked,))
    search = moves.Search(again)
    need = search.need(again.person("CS902 M1"), "CS901")
    assert (need.blocked, need.unsure) == ((blocked,), ())
    assert search.outcome(need, blocked.section) == moves.NOTHING


def test_the_way_of_a_course_in_the_way_must_be_open_to_the_student():
    sections = {**WEEK, "CS902 M2": "MON 11:00-12:00"}
    assert Term(sections, closed=["CS902 M2"]).verdict("CS901 M1", "CS902 M1").best is None


@pytest.mark.parametrize(
    ("start", "best"),
    [
        # Waiting from 11:00: half an hour less is worth a second change, less is not.
        ("11:35", "CS901 M1>M2"),
        ("11:30", "CS901 M1>M2, CS902 M1>M2"),
        ("11:00", "CS901 M1>M2, CS902 M1>M2"),
    ],
)
def test_a_second_course_changes_only_for_a_clearly_better_week(start, best):
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:00",
            "CS901 M2": "MON 10:00-11:00",
            "CS902 M1": "MON 12:00-13:00",
            "CS902 M2": f"MON {start}-12:55",
        }
    )
    assert moved(term.verdict("CS901 M1", "CS902 M1").best) == best


@pytest.mark.parametrize(
    ("start", "best"),
    [
        # M3 is only for who changes CS902 too, and then they wait from 13:00 on.
        ("13:31", ["CS901 M1>M2", "CS901 M1>M3, CS902 M1>M2"]),
        ("13:30", ["CS901 M1>M3, CS902 M1>M2", "CS901 M1>M2"]),
    ],
)
def test_changing_one_course_comes_first_unless_two_are_clearly_better(start, best):
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:00",
            "CS901 M2": "SUN 10:00-11:00",
            "CS901 M3": "SUN 12:00-13:00",
            "CS902 M1": "SUN 12:00-13:00",
            "CS902 M2": f"SUN {start}-14:30",
        }
    )
    found = term.verdict("CS901 M1", "CS902 M1")
    assert [moved(way) for way in found.ways] == best and found.group == moves.GAIN


def test_who_needs_a_place_changes_another_course_only_where_they_have_to():
    term = Term({**WEEK, "CS902 M2": "MON 11:00-12:00"})
    need = moves.Search(term).need(term.person("CS902 M1"), "CS901")
    # The second would be one day on campus instead of two, and still it comes second.
    assert [moved(way) for way in need.ways] == ["CS901 >M1", "CS901 >M2, CS902 M1>M2"]
    assert [way.asks for way in need.ways] == [(2, 0), (1, 0)]


def test_a_free_day_is_worth_a_second_change_and_the_single_one_stays_on_offer():
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:00",
            "CS901 M2": "MON 10:00-11:00",
            "CS902 M1": "SUN 09:00-10:00",
            "CS902 M2": "MON 09:00-10:00",
        }
    )
    found = term.verdict("CS901 M1", "CS902 M1")
    # Alone it would add a day; together they are the one day they were.
    assert [moved(way) for way in found.ways] == ["CS901 M1>M2, CS902 M1>M2", "CS901 M1>M2"]
    assert [way.group for way in found.ways] == ["same", "lose"]


def test_a_full_section_takes_nobody_and_the_limit_is_for_this_course_alone():
    term = Term(
        {**WEEK, "CS901 M3": "TUE 10:00-11:00", "CS902 M2": "MON 11:00-12:00"},
        students={"CS901 M2": 30, "CS901 M3": 31, "CS902 M2": 99},
    )
    held = ("CS901 M1", "CS902 M1")
    assert len(term.verdict(*held).ways) == 2
    # CS902 M2 is no way out of its limit: nobody typed that one's.
    assert moved(term.verdict(*held, limit=31).best) == "CS901 M1>M2, CS902 M1>M2"
    assert len(term.verdict(*held, limit=31).ways) == 1
    found = term.verdict(*held, limit=30)
    assert (found.ways, found.why_not) == ((), moves.ONLY_FULL)


def test_one_place_to_go_is_the_only_one_looked_at():
    term = Term({**WEEK, "CS901 M3": "TUE 10:00-11:00"}, students={"CS901 M3": 30})
    held = ("CS901 M1", "CS902 M1")
    assert moved(term.verdict(*held, only="CS901 M3").best) == "CS901 M1>M3"
    blocked = term.verdict(*held, only="CS901 M2")
    assert blocked.why_not == moves.CLASHES and [b.section.label for b in blocked.blocked] == ["M2"]
    assert term.verdict(*held, only="CS901 M3", limit=30).why_not == moves.ONLY_FULL
    assert Term(WEEK, closed=["CS901 M2"]).verdict(*held).why_not == moves.NO_OTHER_SECTION


def test_a_section_that_cannot_be_compared_is_no_way_and_is_not_forgotten():
    """Neither "nothing else is open" nor "nothing fits" would be true."""
    week = {**WEEK, "CS901 M3": "", "CS901 M4": "TUE 08:00-09:00"}
    held = ("CS901 M1", "CS902 M1")

    def said(term: Term, **asked) -> tuple[object, ...]:
        found = term.verdict(*held, **asked)
        blocked = [b.section.label for b in found.blocked]
        return moved(found.best), found.why_not, blocked, [s.label for s in found.unknown]

    # M4 has one class more, and nobody knows when.
    term = Term(week, partly=["CS901 M4"], students={"CS901 M3": 30})
    assert said(term) == ("", moves.NO_TIMES, ["M2"], ["M3", "M4"])
    assert said(term, only="CS901 M4") == ("", moves.NO_TIMES, [], ["M4"])
    assert said(term, only="CS901 M2") == ("", moves.CLASHES, ["M2"], [])
    # A full one is out of the question whatever its times are.
    assert said(term, limit=30) == ("", moves.NO_TIMES, ["M2"], ["M4"])
    assert said(term, limit=1) == ("", moves.ONLY_FULL, [], [])
    # Where there is a way, that is the answer.
    assert said(Term(week)) == ("CS901 M1>M4", "", [], [])

    needs = moves.Search(term).need(term.person("CS902 M1"), "CS901")
    assert [moved(way) for way in needs.ways] == ["CS901 >M1"]
    assert [s.label for s in needs.unknown] == ["M3", "M4"]
    # M1 is out of the question too, and still nobody can say that nothing fits.
    term = Term({**week, "CS903 M1": "SUN 08:00-09:00"}, partly=["CS901 M4"])
    search = moves.Search(term)
    needs = search.need(term.person("CS902 M1", "CS903 M1"), "CS901")
    assert (needs.ways, [b.section.label for b in needs.blocked]) == ((), ["M1", "M2"])
    assert search.outcome(needs, term["CS901 M1"]) == moves.NO_TIMES


def test_a_course_with_half_its_times_stays_where_it_is_and_keeps_the_time_it_has():
    sections = {**WEEK, "CS902 M2": "MON 11:00-12:00"}
    held = ("CS901 M1", "CS902 M1")
    assert Term(sections).verdict(*held).best is not None
    # Half of CS902 M1 is known, and it is in the way of M2 as it was.
    found = Term(sections, partly=["CS902 M1"]).verdict(*held)
    assert found.best is None and found.blocked[0].courses == ("CS902",)
    # Nor can CS902 go to a section that is only half known.
    assert Term(sections, partly=["CS902 M2"]).verdict(*held).best is None


def test_who_sits_on_the_other_side_is_not_told_that_nothing_fits():
    term = Term(WEEK)
    person = replace(term.person("CS902 M1"), misplaced=(term["CS901 M1"],))
    found = moves.Search(term).verdict(person, term["CS901 M1"])
    assert (found.group, found.why_not, found.ways) == (moves.CANNOT, moves.OTHER_SIDE, ())
    # They have their place, although it is not one of their week.
    assert moves.Search(term).need(person, "CS901").seated == (term["CS901 M1"],)


def test_nobody_gets_a_second_place_under_one_code():
    """CS901 is the code of two courses here, and an academic record cannot tell them apart."""
    term = Term({"CS901::SHAPES M1": "SUN 08:00-09:00", "CS901::GARDENS M2": "MON 08:00-09:00"})
    search = moves.Search(term)
    needs = search.need(term.person("CS901::GARDENS M2"), "CS901::SHAPES")
    assert [s.label for s in needs.seated] == ["M2"]
    assert search.outcome(needs, term["CS901::SHAPES M1"]) == moves.SEATED


@pytest.mark.parametrize(
    ("students", "limit", "leaving"),
    [(30, 31, 0), (30, 30, 1), (30, 29, 2), (30, 27, 4), (1, 1, 1), (30, None, 0)],
)
def test_a_section_over_its_limit_has_a_place_only_when_several_have_left(students, limit, leaving):
    search = moves.Search(Term({}), limit=limit)
    section = mv.in_memory("", students=students)
    assert search.must_leave(section) == leaving
    assert search.is_full(section) is (leaving > 0)


def test_of_the_full_sections_the_one_that_fewest_have_to_leave_comes_first():
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:00",
            "CS901 M2": "MON 10:00-11:00",
            "CS901 M3": "TUE 08:00-09:00",
            "CS902 M1": "MON 10:30-11:30",
            "CS902 M2": "MON 11:00-12:00",
        },
        students={"CS901 M1": 33, "CS901 M2": 30, "CS901 M3": 31},
    )
    needs = moves.Search(term, limit=30).need(term.person("CS902 M1"), "CS901")
    # Even where another course has to change for it.
    assert [moved(way) for way in needs.ways] == [
        "CS901 >M2, CS902 M1>M2",
        "CS901 >M3",
        "CS901 >M1",
    ]


# ---------------------------------------------------------------------------
# Against trying everything
# ---------------------------------------------------------------------------


def _random_times(draw: random.Random, *, online: bool = False) -> str:
    """One to three classes, on a grid of quarter hours."""
    parts = []
    for day in draw.sample(DAYS[:5], draw.choice([1, 2, 2, 3])):
        start = draw.randrange(8 * 4, 16 * 4) * 15
        end = start + draw.choice([50, 75, 100])
        where = " online" if online and draw.random() < 0.2 else ""
        parts.append(f"{day} {start // 60:02}:{start % 60:02}-{end // 60:02}:{end % 60:02}{where}")
    return "; ".join(parts)


def _clash(one: Section, other: Section) -> bool:
    """Minute by minute, without the arithmetic of the search."""
    return any(
        a.day == b.day and set(range(a.start, a.end)) & set(range(b.start, b.end))
        for a in one.meetings
        for b in other.meetings
    )


def _everything(term: Term, person: Person, target: Section) -> list[tuple[Section, ...]]:
    """Every week with ``target`` in it that changes at most one other course."""
    rest = {code: own for code, own in person.week.items() if code != target.course}
    found = []
    choices = [None, *(code for code in rest if len(rest[code]) == 1 and code not in term.tied)]
    for code in choices:
        staying = [s for other, own in rest.items() if other != code for s in own]
        for new in term.open_sections(code, person) if code else [None]:
            if new is not None and new in rest[code]:
                continue
            put = [target, new] if new else [target]
            fits = not any(_clash(a, b) for a in put for b in staying)
            if fits and not (new and _clash(target, new)):
                found.append((*staying, *put))
    return found


def _worth(week) -> tuple[int, int]:
    facts = facts_of(week)
    return len(facts.days), facts.waiting


def _random_term(draw: random.Random) -> tuple[Term, list[str]]:
    """Five courses with one to four sections each, and what somebody holds of them."""
    sections = {
        f"CS90{course} M{label}": _random_times(draw, online=True)
        for course in range(1, 6)
        for label in range(1, draw.randrange(2, 6))
    }
    # CS905 is a project, and CS904 is sometimes held with its lab.
    sections["CS904 ML1"] = _random_times(draw)
    term = Term(
        sections, tied=["CS905"], students={name: draw.randrange(20, 40) for name in sections}
    )
    held = [draw.choice([n for n in sections if n.startswith(f"CS90{c} M")]) for c in range(1, 6)]
    if draw.random() < 0.3:
        held.append("CS904 ML1")
    return term, list(dict.fromkeys(held))


@pytest.mark.parametrize("limit", [None, 30])
def test_every_way_is_found_and_none_is_better_than_the_first(limit):
    draw = random.Random(20261224)
    seen: set[str] = set()
    for _ in range(300):
        term, held = _random_term(draw)
        person, section = term.person(*held), term[held[0]]
        search = moves.Search(term, limit=limit)
        found = search.verdict(person, section)
        targets = [
            other
            for other in term.open_sections("CS901", person)
            if other != section and not (limit and other.students >= limit)
        ]
        possible = {target.id: _everything(term, person, target) for target in targets}
        # A way into each section there is a way into, and into no other.
        assert {way.changes[0].new.id for way in found.ways} == {
            target for target, weeks in possible.items() if weeks
        }
        for way in found.ways:
            week = next(
                week
                for week in possible[way.changes[0].new.id]
                if {c.new.id for c in way.changes}
                == {s.id for s in week if s not in person.sections}
            )
            assert way.after == facts_of(week) and way.now == facts_of(person.sections)
            assert all(change.old in person.sections for change in way.changes)
        if found.best is None:
            assert found.why_not in (moves.CLASHES, moves.ONLY_FULL, moves.NO_OTHER_SECTION)
            if found.why_not == moves.CLASHES:
                assert [b.section for b in found.blocked] == targets
                for blocked in found.blocked:
                    assert blocked.courses == tuple(
                        code
                        for code, own in person.week.items()
                        if code != "CS901" and any(_clash(blocked.section, s) for s in own)
                    )
        else:
            days, waiting = _worth(person.sections)
            best_days, best_waiting = len(found.best.after.days), found.best.after.waiting
            for week in itertools.chain(*possible.values()):
                less_days, less_waiting = days - _worth(week)[0], waiting - _worth(week)[1]
                if less_days >= 0 and less_waiting > -CLEAR_WAITING:
                    # Not worse than the week now: so the first is not, and has no more days.
                    assert found.group != moves.LOSE
                    assert best_days <= _worth(week)[0]
                    if best_days == _worth(week)[0]:
                        assert best_waiting - _worth(week)[1] < CLEAR_WAITING
        seen.add(found.group)
    assert seen == set(moves.GROUPS), "the weeks drawn did not show every answer"


@pytest.mark.parametrize("limit", [None, 30])
def test_a_place_is_found_wherever_there_is_one(limit):
    draw = random.Random(1224)
    outcomes: set[str] = set()
    for _ in range(300):
        term, held = _random_term(draw)
        here, person = term[held[0]], term.person(*held[1:])
        search = moves.Search(term, limit=limit)
        need = search.need(person, "CS901")
        possible = {
            target.id: _everything(term, person, target)
            for target in term.open_sections("CS901", person)
        }
        reached = [way.changes[0].new for way in need.ways]
        assert {s.id for s in reached} == {pk for pk, weeks in possible.items() if weeks}
        assert {b.section.id for b in need.blocked} == {pk for pk, w in possible.items() if not w}
        for way in need.ways:
            weeks = possible[way.changes[0].new.id]
            assert way.changes[0].old is None
            # Nothing else changes where nothing has to.
            alone = [week for week in weeks if set(person.sections) <= set(week)]
            assert (len(way.changes) == 1) == bool(alone)
            assert _worth_of(way) == min(map(_worth, alone or weeks))
        full = [search.is_full(s) for s in reached]
        assert full == sorted(full), "the sections with a place come first"
        outcome = search.outcome(need, here)
        outcomes.add(outcome)
        if not reached:
            assert outcome == moves.NOTHING
        elif limit is None:
            assert outcome == moves.UNKNOWN
        elif not all(full):
            assert outcome == moves.FREE
        else:
            assert outcome == (moves.HERE if here in reached else moves.ELSEWHERE)
    assert outcomes == (
        {moves.NOTHING, moves.UNKNOWN}
        if limit is None
        else {moves.NOTHING, moves.FREE, moves.HERE, moves.ELSEWHERE}
    )


def _hangs_on(week: tuple[Section, ...], gaps: Term, person: Person) -> str:
    """The course that changes in this week, where a gap leaves open whether it can."""
    for new in week:
        if new.course != "CS901" and new not in person.sections:
            (old,) = person.week[new.course]
            if new.course in gaps.electives or not (old.readable and new.readable):
                return new.course
    return ""


def test_of_what_a_gap_in_the_data_leaves_open_nothing_is_claimed():
    """Weeks like those above, with sections of which half is known, and courses that are an
    elective under its own code. Every week is tried as if nothing were missing. Where one is
    left that hangs on no gap, there is a way; where all of them do, nobody can be sure."""
    draw = random.Random(20261226)
    seen: set[str] = set()
    for _ in range(400):
        term, held = _random_term(draw)
        gaps = copy.copy(term)
        gaps.electives = {code for code in ("CS902", "CS903", "CS904") if draw.random() < 0.2}
        gaps.sections = {
            name: replace(section, complete=name == held[0] or draw.random() < 0.8)
            for name, section in term.sections.items()
        }
        for names in (held, held[1:]):
            person, search = gaps.person(*names), moves.Search(gaps)
            targets = [s for s in gaps.open_sections("CS901", person) if s not in person.sections]
            open_ = {
                target.id: {
                    _hangs_on(week, gaps, person) for week in _everything(gaps, person, target)
                }
                for target in targets
                if target.readable
            }
            unknown = [target.id for target in targets if not target.readable]
            unsure = {pk: tuple(sorted(on)) for pk, on in open_.items() if on and "" not in on}
            sure = {pk for pk, on in open_.items() if "" in on}
            found = search.verdict(person, gaps[held[0]]) if names is held else None
            need = found or search.need(person, "CS901")
            assert {way.changes[0].new.id for way in need.ways} == sure
            if found is None or not sure:
                left = {b.section.id: b.perhaps for b in need.blocked}
                assert left == {pk: unsure.get(pk, ()) for pk in open_ if pk not in sure}
                assert [section.id for section in need.unknown] == unknown
            if found is None:
                assert {section.id for section in need.unsure} == {*unknown, *unsure}
            if not sure and targets:
                said = found.why_not if found else search.outcome(need, gaps[held[0]])
                nothing = moves.CLASHES if found else moves.NOTHING
                assert said == (moves.NO_TIMES if unknown or unsure else nothing)
                seen.add(said)
            seen |= {"beside a way"} if sure and unsure else set()
    assert seen == {moves.NO_TIMES, moves.CLASHES, moves.NOTHING, "beside a way"}


def _worth_of(way: Way) -> tuple[int, int]:
    return len(way.after.days), way.after.waiting


# ---------------------------------------------------------------------------
# The made-up term
# ---------------------------------------------------------------------------


@pytest.fixture
def world():
    return mv.build_world()


@pytest.mark.django_db
def test_each_student_of_the_section_has_the_answer_they_are_there_for(world):
    register = mv.the_register()
    section = register.section(world.sections["CS901 M1"].pk)
    search = moves.Search(register)
    people = register.people(register.student_ids(section))
    found = {sid: search.verdict(person, section) for sid, person in people.items()}
    assert {sid: (v.group, moved(v.best) or v.why_not) for sid, v in found.items()} == {
        mv.GAIN: ("gain", "CS901 M1>M2"),
        mv.WITH_ONE: ("gain", "CS901 M1>M2, CS902 M2>M1"),
        mv.SAME: ("same", "CS901 M1>M3"),
        mv.LOSE: ("lose", "CS901 M1>M11"),
        mv.CLASH: ("cannot", moves.CLASHES),
        mv.LAB: ("cannot", moves.TWO_SECTIONS),
        mv.ONLY: ("cannot", moves.NO_OTHER_SECTION),
        mv.OUTSIDE: ("gain", "CS901 M1>M2"),
        mv.BY_HAND: ("gain", "CS901 M1>M2"),
    }
    assert [(b.section.label, b.courses) for b in found[mv.CLASH].blocked] == [
        ("M2", ("CS905",)),
        ("M3", ("CS904",)),
        ("M11", ("CS906",)),
    ]
    best = found[mv.GAIN].best
    assert (best.fewer_days, best.less_waiting, best.later_start, best.later_end) == (
        2,
        -10,
        40,
        80,
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("sid", "limit", "outcome", "ways"),
    [
        (mv.FITS_ANY, None, moves.UNKNOWN, ["M2", "M11", "M1", "M3"]),
        # M1 has nine students, M2 two, M3 and M11 one each.
        (mv.FITS_ANY, 2, moves.FREE, ["M11", "M3", "M2", "M1"]),
        (mv.FITS_ANY, 1, moves.HERE, ["M11", "M3", "M2", "M1"]),
        (mv.FITS_M1, None, moves.UNKNOWN, ["M1"]),
        (mv.FITS_M1, 10, moves.FREE, ["M1"]),
        (mv.FITS_M1, 9, moves.HERE, ["M1"]),
        (mv.FITS_M2, 3, moves.FREE, ["M2"]),
        (mv.FITS_M2, 2, moves.ELSEWHERE, ["M2"]),
        (mv.NOTHING, 9, moves.NOTHING, []),
        (mv.CHANGES, 9, moves.FREE, ["M2"]),
        (mv.CLOSED, 9, moves.NOT_OPEN, []),
        (mv.SEATED, 9, moves.SEATED, []),
        (mv.NEW, None, moves.UNKNOWN, ["M11", "M1", "M2", "M3"]),
    ],
)
def test_somebody_who_needs_a_place_is_told_where_there_is_one(world, sid, limit, outcome, ways):
    register = mv.the_register()
    section = register.section(world.sections["CS901 M1"].pk)
    search = moves.Search(register, limit=limit)
    need = search.need(register.people([sid])[sid], "CS901")
    assert search.outcome(need, section) == outcome
    assert [way.changes[0].new.label for way in need.ways] == ways
    if sid == mv.CHANGES:
        assert moved(need.ways[0]) == "CS901 >M2, CS902 M2>M1"


# ---------------------------------------------------------------------------
# What their record says
# ---------------------------------------------------------------------------


def _record(sid: int, term: str = mv.TERM, course: str = "CS901") -> moves.Record:
    person = mv.the_register().people([sid])[sid]
    return moves.record_of(person, course, mv.YEAR, term)


@pytest.mark.django_db
def test_the_record_says_what_is_still_to_be_passed(world):
    assert _record(mv.FITS_M1).problems == ()
    assert _record(mv.FITS_ANY).problems == (
        checks.Problem(checks.PREREQUISITES, "CS901", others=("CS801",)),
    )
    # Studied now, it is not passed before a term that is running; before a later one it is.
    mv.record(mv.FITS_ANY, "CS801", "studying")
    assert _record(mv.FITS_ANY).problems != ()
    save_defaults(1448, 1, 1447, 2)
    assert _record(mv.FITS_ANY).problems == ()
    mv.record(mv.FITS_ANY, "CS901", "passed")
    assert [p.code for p in _record(mv.FITS_ANY).problems] == [checks.PASSED_SINCE]


@pytest.mark.django_db
def test_a_course_that_is_in_no_plan_of_theirs_is_nothing_to_warn_about(world):
    """A free elective is in none, and an elective nobody has entered yet looks the same."""
    ProgrammeRequirement.objects.filter(course_code="CS901").delete()
    assert _record(mv.FITS_M1).problems == ()
    Student.objects.filter(student_id=mv.FITS_M1).update(program="")
    assert _record(mv.FITS_M1).problems == ()


@pytest.mark.django_db
def test_the_hours_count_everything_that_is_registered(world):
    assert (_record(mv.FITS_M1).hours, _record(mv.FITS_M1).hours_after) == (3, 9)
    # Without a section on file it is registered all the same.
    mv.record(mv.FITS_M1, "CS960", "studying")
    assert _record(mv.FITS_M1).hours_after == 12
    for number in (961, 962):
        mv.record(mv.FITS_M1, f"CS{number}", "studying")
    assert _record(mv.FITS_M1).problems == (), "18 of 19 hours"
    mv.record(mv.FITS_M1, "CS963", "studying")
    assert _record(mv.FITS_M1).problems == (checks.Problem(checks.HOURS, hours=21, limit=19),)
    # What it is called beside its code changes nothing about its hours or what it needs.
    two = mv.add_section("CS904 M9", "FRI 12:00-13:00", course_name="ANOTHER COURSE")
    mv.register(mv.NEW, two)
    assert _record(mv.FITS_ANY).problems and _record(mv.FITS_ANY) == _record(
        mv.FITS_ANY, course="CS901::SHAPES"
    )
    assert _record(mv.FITS_M1).hours_after == 21
    # No limit is known here for a summer term.
    save_defaults(1448, 3, 1448, 3)
    mv.register(mv.FITS_M1, *(world.sections[f"CS90{n} M1"] for n in (4, 5, 6)), term="3")
    assert _record(mv.FITS_M1, "3").problems == ()
