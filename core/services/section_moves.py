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
- An online class takes time like any other, but no day on campus and no waiting between classes.

WHAT COUNTS AS BETTER. A day less on campus, or at least `CLEAR_WAITING` minutes less waiting
between classes in the week, with neither of the two clearly worse. The first and the last class
of the week are shown beside it and decide between two equal weeks. They never decide the group:
one early morning says little about a whole week.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from core.services import timetable_request_checks as checks
from core.services.section_register import Person, Register, Section, code_of, label_order

#: Minutes of waiting in a week that a student would notice. Less than this is no difference.
CLEAR_WAITING = 30

#: What a move does to the student's week, best first. `CANNOT` is no way at all.
GAIN, SAME, LOSE, CANNOT = "gain", "same", "lose", "cannot"
GROUPS = (GAIN, SAME, LOSE, CANNOT)
_RANK = {GAIN: 0, SAME: 1, LOSE: 2}

#: Why a student has no way out of the section.
NO_OTHER_SECTION = "no_other_section"
ONLY_FULL = "only_full"
CLASHES = "clashes"
TWO_SECTIONS = "two_sections"
#: Something open to them has no times to compare, and nothing else would do. What came of
#: looking for a place as well.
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
class Facts:
    """What a week asks of a student: `student_plan_page.campus_facts`, in minutes."""

    #: The days with a class on campus.
    days: tuple[int, ...]
    #: Minutes between classes, over the whole week.
    waiting: int
    first: int | None
    last: int | None


def facts_of(sections: Iterable[Section]) -> Facts:
    by_day: dict[int, list[tuple[int, int]]] = {}
    for section in sections:
        for m in section.meetings:
            if not m.online:
                by_day.setdefault(m.day, []).append((m.start, m.end))
    waiting = 0
    for classes in by_day.values():
        classes.sort()
        for before, after in zip(classes, classes[1:], strict=False):
            waiting += max(0, after[0] - before[1])
    everything = [entry for classes in by_day.values() for entry in classes]
    return Facts(
        days=tuple(sorted(by_day)),
        waiting=waiting,
        first=min((start for start, _end in everything), default=None),
        last=max((end for _start, end in everything), default=None),
    )


@dataclass(frozen=True)
class Change:
    """One course in another section."""

    #: None when the student has no place in the course yet.
    old: Section | None
    new: Section

    @property
    def course(self) -> str:
        return self.new.course


@dataclass(frozen=True)
class Way:
    """A way to give a student another section, and the week that comes of it."""

    #: The course asked about first, then the other one when a second changes.
    changes: tuple[Change, ...]
    now: Facts
    after: Facts

    @property
    def fewer_days(self) -> int:
        return len(self.now.days) - len(self.after.days)

    @property
    def less_waiting(self) -> int:
        return self.now.waiting - self.after.waiting

    @property
    def later_start(self) -> int:
        """Minutes by which the first class of the week is later. 0 when one week has none."""
        if self.now.first is None or self.after.first is None:
            return 0
        return self.after.first - self.now.first

    @property
    def later_end(self) -> int:
        if self.now.last is None or self.after.last is None:
            return 0
        return self.after.last - self.now.last

    @property
    def group(self) -> str:
        if self.fewer_days < 0 or self.less_waiting <= -CLEAR_WAITING:
            return LOSE
        if self.fewer_days > 0 or self.less_waiting >= CLEAR_WAITING:
            return GAIN
        return SAME

    @property
    def order(self) -> tuple[Any, ...]:
        """Best first: a free day counts most, then less waiting, then a day not made longer."""
        return (
            _RANK[self.group],
            -self.fewer_days,
            -self.less_waiting,
            max(0, -self.later_start) + max(0, self.later_end),
            len(self.changes),
            tuple((change.course, label_order(change.new.label)) for change in self.changes),
        )

    @property
    def asks(self) -> tuple[int, int]:
        """What the week after it asks of the student: days on campus, then waiting."""
        return len(self.after.days), self.after.waiting

    def clearly_better_than(self, other: Way) -> bool:
        """Whether it is worth asking a student to change one course more for it."""
        if self.group != other.group and LOSE in (self.group, other.group):
            return other.group == LOSE
        if len(self.after.days) != len(other.after.days):
            return len(self.after.days) < len(other.after.days)
        return other.after.waiting - self.after.waiting >= CLEAR_WAITING


@dataclass(frozen=True)
class Blocked:
    """A section a student cannot take as their week is, and the courses in the way."""

    section: Section
    courses: tuple[str, ...]


@dataclass(frozen=True)
class Verdict:
    """What the page says of one student of the section."""

    person: Person
    now: Facts
    #: Every way worth showing, the best first.
    ways: tuple[Way, ...]
    #: Without a way: why, one of the six above.
    why_not: str = ""
    blocked: tuple[Blocked, ...] = ()
    #: Without a way: the sections open to them that could not be compared.
    unknown: tuple[Section, ...] = ()

    @property
    def best(self) -> Way | None:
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
    ways: tuple[Way, ...] = ()
    #: The sections nothing makes room for in their week.
    blocked: tuple[Blocked, ...] = ()
    #: The sections open to them that could not be compared.
    unknown: tuple[Section, ...] = ()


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
        ways = self._ways(person, targets, improve=True)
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
        why = NO_TIMES if unknown else CLASHES
        return Verdict(person, now, (), why, _blocked(person, targets), unknown)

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
        ways = self._ways(person, targets, improve=False)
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
        return Need(person, now, (), tuple(ways), _blocked(person, left), unknown)

    def outcome(self, need: Need, section: Section) -> str:
        """What came of it, seen from the section being looked at."""
        if need.seated:
            return SEATED
        if not need.ways:
            return NO_TIMES if need.unknown else NOTHING if need.blocked else NOT_OPEN
        if self.limit is None:
            return UNKNOWN
        targets = [way.changes[0].new for way in need.ways]
        if not all(self.is_full(target) for target in targets):
            return FREE
        return HERE if any(target.id == section.id for target in targets) else ELSEWHERE

    def _ways(self, person: Person, targets: Sequence[Section], *, improve: bool) -> list[Way]:
        """The ways into each of these sections of one course.

        Into each: changing that course alone when it fits, and with one other course when that
        is the only way. With ``improve`` also when the other course makes a clearly better week.
        Without it nobody leaves anything, so there is no week to be better than: the other course
        goes where the new week asks least.
        """
        if not targets:
            return []
        course = targets[0].course
        held = person.week.get(course, ())
        leaving = held[0] if held else None
        rest = {code: own for code, own in person.week.items() if code != course}
        staying_all = [section for own in rest.values() for section in own]
        now = facts_of(person.sections)
        # The other courses that may change, each with the sections it could go to.
        others = {
            code: (
                own[0],
                [
                    section
                    for section in self.register.open_sections(code, person)
                    if section.id != own[0].id and section.readable
                ],
            )
            for code, own in rest.items()
            if len(own) == 1 and own[0].readable and not self.register.is_tied(code)
        }

        def rank(way: Way) -> tuple[Any, ...]:
            return way.order if improve else (way.asks, way.order)

        ways: list[Way] = []
        for target in targets:
            entry = Change(leaving, target)
            in_the_way = [code for code, own in rest.items() if target.meets_with(own)]
            alone = None
            if not in_the_way:
                alone = Way((entry,), now, facts_of([*staying_all, target]))
                ways.append(alone)
            if len(in_the_way) > 1 or (alone is not None and not improve):
                continue
            best: Way | None = None
            for code in in_the_way or others:
                if code not in others:
                    continue
                mine, choices = others[code]
                staying = [s for other, own in rest.items() if other != code for s in own]
                taken = target.busy
                for section in staying:
                    taken |= section.busy
                for section in choices:
                    if section.busy & taken:
                        continue
                    after = facts_of([*staying, target, section])
                    way = Way((entry, Change(mine, section)), now, after)
                    if best is None or rank(way) < rank(best):
                        best = way
            if best is not None and (alone is None or best.clearly_better_than(alone)):
                ways.append(best)
        return ways


def _blocked(person: Person, targets: Iterable[Section]) -> tuple[Blocked, ...]:
    """For each of these sections, which of the student's courses meet at the same time."""
    return tuple(
        Blocked(
            target,
            tuple(
                code
                for code, own in person.week.items()
                if code != target.course and target.meets_with(own)
            ),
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
