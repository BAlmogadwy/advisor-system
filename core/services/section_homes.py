"""How many sections of one course each department opens (owner, 2026-12-30).

"The regular students should be planned together in each department; also if we have
irregular students required course section and they can fill we will open a course for
them under their department. What they can share: if we have some seats left, other
department students can register in this. Sometimes regular students in some courses
are just over the limit of the section, so instead of opening a new section we might
be able to register them in other department sections."

One course at a time, each department with its own students and its own limit:

1. A department opens a section for every full limit of its students.
2. Of the students left over, half a section or more opens one more at home.
3. Fewer than that take the free seats of the other departments' sections.
4. Only when those seats are too few do more sections open, each in a department with
   students still over: as few as possible, and where the fewest regular students have
   to leave their department.

So a course that one department needs keeps all its sections there, and a course that
anybody needs has at least one section.

Pure: numbers in, numbers out. Who is a regular student, the limits and the students
come from the callers (``section_home_plan``).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

#: A raise of a limit is worth showing when it is at most this many seats.
SMALL_RAISE = 5
#: A section that stands for this many students or fewer is worth showing.
FEW_STUDENTS = 5


@dataclass(frozen=True)
class Need:
    """What one department asks of one course."""

    department: str
    regular: int
    irregular: int
    #: The most students one section of this department takes.
    limit: int

    def __post_init__(self) -> None:
        if self.limit < 1:
            raise ValueError("a section takes at least one student")
        if self.regular < 0 or self.irregular < 0:
            raise ValueError("the number of students cannot be negative")

    @property
    def students(self) -> int:
        return self.regular + self.irregular


@dataclass(frozen=True)
class Share:
    """What one department opens of one course, and how many of its students leave.

    The irregular students leave first, so a regular one leaves only when the regular
    students alone are more than the seats at home.
    """

    need: Need
    sections: int

    @property
    def department(self) -> str:
        return self.need.department

    @property
    def limit(self) -> int:
        return self.need.limit

    @property
    def seats(self) -> int:
        return self.sections * self.need.limit

    @property
    def away(self) -> int:
        """Its students who need a seat in another department."""
        return max(0, self.need.students - self.seats)

    @property
    def regular_away(self) -> int:
        return max(0, self.need.regular - self.seats)

    @property
    def free(self) -> int:
        """Its seats that its own students leave empty."""
        return max(0, self.seats - self.need.students)


def share_sections(needs: Iterable[Need]) -> tuple[Share, ...]:
    """The sections each department opens, in the order of the departments' codes.

    A department without students of the course is left out.
    """
    asking = sorted((need for need in needs if need.students), key=lambda n: n.department)
    if len({need.department for need in asking}) != len(asking):
        raise ValueError("a department is counted once for a course")
    if not asking:
        return ()
    left = [need.students % need.limit for need in asking]
    at_home = [
        need.students // need.limit + (rest > 0 and 2 * rest >= need.limit)
        for need, rest in zip(asking, left, strict=True)
    ]
    # Only a department with students still without a section may open one more.
    may_open = [i for i, need in enumerate(asking) if need.students > at_home[i] * need.limit]
    # One more at each of them seats everybody at home: that many always end the search.
    for extra in range(len(may_open) + 1):
        best = min(
            (
                _judged(asking, at_home, opened)
                for opened in _dealt(extra, may_open)
                if _everybody_has_a_seat(asking, at_home, opened)
            ),
            default=None,
        )
        if best is not None:
            return tuple(
                Share(need, sections) for need, sections in zip(asking, best[1], strict=True)
            )
    raise AssertionError("one more section in each department always has enough seats")


def _dealt(extra: int, departments: Sequence[int]) -> Iterator[dict[int, int]]:
    """Every way to give ``extra`` sections to these departments."""
    if not departments:
        if extra == 0:
            yield {}
        return
    first, *others = departments
    for here in range(extra, -1, -1):
        for rest in _dealt(extra - here, others):
            yield {first: here, **rest}


def _with(at_home: Sequence[int], opened: dict[int, int]) -> tuple[int, ...]:
    return tuple(n + opened.get(i, 0) for i, n in enumerate(at_home))


def _everybody_has_a_seat(
    asking: Sequence[Need], at_home: Sequence[int], opened: dict[int, int]
) -> bool:
    sections = _with(at_home, opened)
    seats = sum(n * need.limit for n, need in zip(sections, asking, strict=True))
    return seats >= sum(need.students for need in asking)


def _judged(
    asking: Sequence[Need], at_home: Sequence[int], opened: dict[int, int]
) -> tuple[tuple[int, int, int, tuple[int, ...]], tuple[int, ...]]:
    """What decides between two ways, best first, with the way itself.

    The fewest regular students who leave, then the fewest students who leave, then the
    most free seats, then the departments in their order.
    """
    sections = _with(at_home, opened)
    shares = [Share(need, n) for need, n in zip(asking, sections, strict=True)]
    return (
        sum(share.regular_away for share in shares),
        sum(share.away for share in shares),
        -sum(share.free for share in shares),
        tuple(-n for n in sections),
    ), sections


@dataclass(frozen=True)
class Raise:
    """A small raise of one department's limit that saves a section."""

    department: str
    limit: int
    raised: int
    sections: int
    sections_then: int


def small_raises(needs: Iterable[Need], *, highest: int | None = None) -> tuple[Raise, ...]:
    """The smallest raise of each department's limit that saves a section, if it is small.

    ``highest``: no limit above it (the chairs of the largest lab).
    """
    needs = [need for need in needs if need.students]
    now = sum(share.sections for share in share_sections(needs))
    found = []
    for i, need in enumerate(needs):
        top = need.limit + SMALL_RAISE
        for limit in range(need.limit + 1, (top if highest is None else min(top, highest)) + 1):
            raised = [*needs[:i], replace(need, limit=limit), *needs[i + 1 :]]
            then = sum(share.sections for share in share_sections(raised))
            if then < now:
                found.append(Raise(need.department, need.limit, limit, now, then))
                break
    return tuple(sorted(found, key=lambda r: (r.raised - r.limit, r.department)))


def students_of_the_last_section(students: int, limits: Iterable[int]) -> int:
    """The fewest of a course's students who would have no seat with one section less.

    ``limits``: the most students of each of its sections; the smallest one goes. 0 when
    everybody still had a seat (a section is open because half of one or more is left over
    at home).
    """
    limits = list(limits)
    return max(0, students - (sum(limits) - min(limits, default=0)))


def deal_departments(shares: Iterable[Share]) -> list[str]:
    """The department of a course's first section, of its second one, and so on.

    They take turns, the one with the most sections first. The placer places the first
    section of every course, then every second one, so each department has its first
    section placed before anybody's last one.
    """
    opening = sorted(
        (share for share in shares if share.sections),
        key=lambda share: (-share.sections, share.department),
    )
    turns = max((share.sections for share in opening), default=0)
    return [share.department for turn in range(turns) for share in opening if turn < share.sections]


__all__ = [
    "FEW_STUDENTS",
    "SMALL_RAISE",
    "Need",
    "Raise",
    "Share",
    "deal_departments",
    "share_sections",
    "small_raises",
    "students_of_the_last_section",
]
