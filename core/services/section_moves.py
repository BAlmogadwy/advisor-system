"""Who could leave a section, what it would do to their week, and who could take a place in it.

IT ONLY LOOKS. Nothing here writes, asks a student anything or keeps what it found. The portal
is where a student changes section, and only the portal knows how many seats are left: this
module knows how many students of this college sit in a section (`section_register`), and the
limit that the person looking typed for the course they are looking at.

THE RULES OF A MOVE
- A student may go to a running section of the same course, on their own side and open to their
  programme (`section_is_open_to`), that is not full when a limit is given. A section whose times
  are not all on file is compared with nothing, and named as such.
- At most TWO courses change: the one asked about, and one other when that is what makes it fit,
  or when it makes the week clearly better than changing the one alone.
- Projects and training never change section: they belong to a supervisor or a place of work.
- A course held in two sections, a lecture and its lab, stays as it is.
- What might make room and says too little to be offered (`section_swaps`) is named as such.
- An online class takes time like any other, but no day on campus and no waiting between classes.

The search itself, and what counts as a better week, is `section_swaps`, which the planners ask
too. The first and the last class of the week are shown beside it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from core.services import timetable_request_checks as checks
from core.services.class_week import Facts, facts_of, label_order
from core.services.section_register import Person, Register, Section, code_of
from core.services.section_swaps import (
    GAIN,
    LOSE,
    SAME,
    Row,
    Steps,
    Way,
    make_room,
    registered,
)

#: What a move does to the student's week, best first (`section_swaps`). `CANNOT` is no way at all.
CANNOT = "cannot"
GROUPS = (GAIN, SAME, LOSE, CANNOT)

#: Why a student has no way out of the section.
NO_OTHER_SECTION = "no_other_section"
ONLY_FULL = "only_full"
CLASHES = "clashes"
TWO_SECTIONS = "two_sections"
#: Something that might do says too little to be compared, and nothing else would do. What came
#: of looking for a place as well.
NO_TIMES = "no_times"
#: The section is not on the student's own side, so one of the two records is wrong.
OTHER_SIDE = "other_side"

#: What came of looking for a place for a student.
SEATED = "seated"
NOT_OPEN = "not_open"
NOTHING = "nothing"
#: Something fits, and without a limit nobody here can tell whether it has a seat.
UNKNOWN = "unknown"
#: Something with a place fits, so nobody has to move.
FREE = "free"
#: Only full sections fit: this one among them, or only others.
HERE = "here"
ELSEWHERE = "elsewhere"


@dataclass(frozen=True)
class Blocked:
    """A section a student cannot take as their week is, and the courses in the way."""

    section: Section
    courses: tuple[str, ...]
    #: Their courses that might make room for it, for all that is on file (`section_swaps`, WHAT IS
    #: PASSED OVER). Without any, nothing does.
    perhaps: tuple[str, ...] = ()


@dataclass(frozen=True)
class Verdict:
    """What the page says of one student of the section."""

    person: Person
    now: Facts
    #: Every way worth showing, the best first.
    ways: tuple[Way[Section], ...]
    #: Without a way: why, one of the six above.
    why_not: str = ""
    blocked: tuple[Blocked, ...] = ()
    #: Without a way: the sections open to them that could not be compared.
    unknown: tuple[Section, ...] = ()

    @property
    def best(self) -> Way[Section] | None:
        return self.ways[0] if self.ways else None

    @property
    def group(self) -> str:
        return self.ways[0].group if self.ways else CANNOT


@dataclass(frozen=True)
class Need:
    """Every way to give a place in the course to somebody who has none."""

    person: Person
    now: Facts
    #: The sections with the course's code they sit in already, which ends the question.
    seated: tuple[Section, ...]
    #: One way into each section they could take: those with a place first.
    ways: tuple[Way[Section], ...] = ()
    #: The sections there is no way into.
    blocked: tuple[Blocked, ...] = ()
    #: The sections open to them that could not be compared.
    unknown: tuple[Section, ...] = ()

    @property
    def unsure(self) -> tuple[Section, ...]:
        """The sections of which nobody can say whether they would do."""
        return (*self.unknown, *(one.section for one in self.blocked if one.perhaps))


class Search:
    """The search itself, over one register.

    ``limit`` is how many students a section of the course being looked at may hold. It is never
    applied to the other course of a student: nobody typed that one's limit.
    """

    def __init__(self, register: Register, *, limit: int | None = None) -> None:
        self.register = register
        self.limit = limit

    def must_leave(self, section: Section) -> int:
        """How many students have to leave a section before one more can sit in it: more than one
        where it holds more than the limit. 0 where one can now, or nobody typed a limit."""
        return max(0, section.students - self.limit + 1) if self.limit is not None else 0

    def is_full(self, section: Section) -> bool:
        return self.must_leave(section) > 0

    def verdict(self, person: Person, section: Section, only: Section | None = None) -> Verdict:
        """Whether this student could leave the section, and what it would do to their week.

        With ``only`` that one section is the only place to go.
        """
        now = facts_of(person.sections)
        held = person.week.get(section.course, ())
        if section not in held:
            return Verdict(person, now, (), OTHER_SIDE)
        if len(held) > 1:
            return Verdict(person, now, (), TWO_SECTIONS)
        elsewhere = [
            other
            for other in self.register.open_sections(section.course, person)
            if other.id != section.id and (only is None or other.id == only.id)
        ]
        with_a_place = [other for other in elsewhere if not self.is_full(other)]
        targets = [other for other in with_a_place if other.readable]
        ways, perhaps = self._ways(person, targets, improve=True)
        if ways:
            ways.sort(key=lambda way: way.order)
            alone = next((way for way in ways if len(way.changes) == 1), None)
            if alone is not None and not ways[0].clearly_better_than(alone):
                # A few minutes are no reason to change a second course.
                ways.remove(alone)
                ways.insert(0, alone)
            return Verdict(person, now, tuple(ways))
        if not elsewhere:
            return Verdict(person, now, (), NO_OTHER_SECTION)
        if not with_a_place:
            return Verdict(person, now, (), ONLY_FULL)
        unknown = tuple(other for other in with_a_place if not other.readable)
        blocked = _blocked(person, targets, perhaps)
        why = NO_TIMES if unknown or any(one.perhaps for one in blocked) else CLASHES
        return Verdict(person, now, (), why, blocked, unknown)

    def need(self, person: Person, course: str) -> Need:
        """Whether this student can have a place in the course, section by section.

        Another course of theirs changes only where it has to. The full sections come last, those
        that the fewest have to leave before the others.
        """
        now = facts_of(person.sections)
        # Nobody sits twice under one code, even where it is the code of two courses.
        held = (*person.sections, *person.misplaced)
        seated = tuple(s for s in held if code_of(s.course) == code_of(course))
        if seated:
            return Need(person, now, seated)
        found = self.register.open_sections(course, person)
        targets = [target for target in found if target.readable]
        ways, perhaps = self._ways(person, targets, improve=False)
        ways.sort(
            key=lambda way: (
                self.must_leave(way.changes[0].new),
                len(way.changes),
                way.asks,
                label_order(way.changes[0].new.label),
            )
        )
        reached = {way.changes[0].new.id for way in ways}
        left = [target for target in targets if target.id not in reached]
        unknown = tuple(target for target in found if not target.readable)
        return Need(person, now, (), tuple(ways), _blocked(person, left, perhaps), unknown)

    def outcome(self, need: Need, section: Section) -> str:
        """What came of it, seen from the section being looked at."""
        if need.seated:
            return SEATED
        if not need.ways:
            if need.unsure:
                return NO_TIMES
            return NOTHING if need.blocked else NOT_OPEN
        if self.limit is None:
            return UNKNOWN
        targets = [way.changes[0].new for way in need.ways]
        if not all(self.is_full(target) for target in targets):
            return FREE
        return HERE if any(target.id == section.id for target in targets) else ELSEWHERE

    def _ways(
        self, person: Person, targets: Sequence[Section], *, improve: bool
    ) -> tuple[list[Way[Section]], dict[int, set[str]]]:
        """The ways into each of these sections of one course, and for a section without one the
        courses that might make room for it.

        Into each: changing that course alone when it fits, and with one other course when that
        is the only way. With ``improve`` also when the other course makes a clearly better week.
        Without it nobody leaves anything, so there is no week to be better than: the other course
        goes where the new week asks least.
        """
        if not targets:
            return [], {}
        course = targets[0].course
        week = [self._row(person, code) for code in person.week if code != course]
        now = facts_of(person.sections)

        def rank(way: Way[Section]) -> tuple[Any, ...]:
            return way.order if improve else (way.asks, way.order)

        ways: list[Way[Section]] = []
        perhaps: dict[int, set[str]] = {}
        for target in targets:
            steps = Steps()
            asked = Row(course, person.week.get(course, ()), free=(target,))
            found = make_room([asked], week, now=now, steps=steps)
            best = min(found, key=rank, default=None)
            if best is None:
                perhaps[target.id] = steps.passed_over
                continue
            ways.append(best)
            if not improve or len(best.changes) > 1:
                continue
            # It fits alone. Another course that nothing pushes may still make a better week.
            both = (
                way
                for other in week
                if other.change
                for way in make_room([asked, other], [r for r in week if r is not other], now=now)
            )
            better = min(both, key=rank, default=None)
            if better is not None and better.clearly_better_than(best):
                ways.append(better)
        return ways, perhaps

    def _row(self, person: Person, course: str) -> Row[Section]:
        """A course the student has, with the sections it could go to."""
        return registered(
            course,
            person.week[course],
            self.register.open_sections(course, person),
            tied=self.register.is_tied(course),
            elective=self.register.is_elective(course),
        )


def _blocked(
    person: Person, targets: Iterable[Section], perhaps: Mapping[int, set[str]]
) -> tuple[Blocked, ...]:
    """For each of these sections, which of the student's courses meet at the same time."""
    return tuple(
        Blocked(
            target,
            tuple(
                code
                for code, own in person.week.items()
                if code != target.course and target.meets_with(own)
            ),
            tuple(sorted(perhaps[target.id])),
        )
        for target in targets
    )


@dataclass(frozen=True)
class Record:
    """What the student's record says about taking a course. It refuses nothing: the person who
    gives the place reads it and decides."""

    problems: tuple[checks.Problem, ...]
    #: The hours of the course, and of everything registered with it.
    hours: int
    hours_after: int


def record_of(person: Person, course: str, academic_year: str, term: str) -> Record:
    """The course against the student's record, by the rules a timetable request is checked by.

    Whether it is in their plan is not said: a free elective is in none, and an elective nobody
    has entered yet looks the same. One real registration in seven would be warned about.
    """
    from core.services.credit_policy import MAIN_TERMS
    from core.services.planner_drafts import credit_ceiling
    from core.services.student_plan import current_courses_will_be_done, prerequisite_facts
    from core.services.student_planner import kept_course_credits

    # A record and one plan know a course by its code alone.
    code = code_of(course)
    held = {code_of(own) for own in (*person.week, *person.untimed)}
    hours = kept_course_credits(person.programme, {*held, code})
    after = sum(hours.values())
    problems: list[checks.Problem] = []
    needs = prerequisite_facts(person.id, person.programme, [code])
    later = current_courses_will_be_done(academic_year, term)
    if code in needs.passed:
        problems.append(checks.Problem(checks.PASSED_SINCE, code))
    elif gaps := needs.missing([code], passed_only=not later)[code]:
        problems.append(checks.Problem(checks.PREREQUISITES, code, others=tuple(gaps)))
    limit = credit_ceiling(int(term)) if term.isdigit() and int(term) in MAIN_TERMS else None
    if limit is not None and after > limit:
        problems.append(checks.Problem(checks.HOURS, hours=after, limit=limit))
    return Record(tuple(problems), hours[code], after)
