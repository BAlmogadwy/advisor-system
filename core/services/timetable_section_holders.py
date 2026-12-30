"""Who teaches a section, or who is supposed to: may two sections of one course meet?

Owner, 2026-12-30: "same courses sections can be in the same time even for the
same programm; if they were assigned to a teacher and they will be taught by
different teacher; but if the course not assigned to any we will suppose they
might be assigned to the same teacher so we avoid putting them in the same time.
If we have like more than 3 sections in total for the same course across many
department, we can put them in the same time if that the best choice because ...
we supposed each 2 sections for the same teacher unless we assigned specific
teacher like 3 sections. We try our best to keep each 2 sections back to back."

As a rule, with ``n`` = all the sections of the course in the timetable:

* two sections that have a teacher each may meet when the teachers differ;
* ``n`` up to 3: the sections without a teacher have one supposed teacher, who may
  turn out to be anybody: such a section meets no other section of the course;
* ``n`` above 3: the sections without a teacher go two by two. Each two have one
  SUPPOSED teacher, so those two never meet; an odd one has a supposed teacher of
  its own. Sections of different people, real or supposed, may meet;
* a section somebody teaches whose name is not known meets no other section;
* the sections of one person, real or supposed, want to stand back to back.

:class:`SectionHolders` is that answer for one timetable. Every copy of the
same-course rule (the placers, the solvers, the searches, the repairs, the checks
of the pages) asks :func:`may_meet`, and every price for closeness asks
:func:`belong_together`. Outside a :func:`holders_scope` they give the old rule
(no two sections of a course ever meet; all of them want to be close), so a stage
that forgets the scope is strict, never unsafe. Only
``section_teacher_assignment`` opens scopes, and only while
``TIMETABLE_SAME_TIME_TEACHERS`` is on.

The two sections of one supposed teacher are never stored. They are worked out
from the week as it stands (:func:`build_holders`): as many pairs as can be made
without a clash, then the pairs that stand back to back.

Pure: no Django, no settings, no queries.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Hashable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

#: The sections one supposed teacher takes, once the course has more than
#: ``SUPPOSED_ABOVE`` of them. The same two numbers as D10
#: (``section_teacher_assignment.D10_MAX_SECTIONS`` / ``D10_APPLIES_ABOVE``).
SUPPOSED_SECTIONS = 2
SUPPOSED_ABOVE = 3

#: The afternoon starts here: two classes on either side of it have the noon
#: break between them, the second choice for "back to back".
NOON_MIN = 13 * 60
#: Without the timetable's own class times, two classes this close are back to back.
GRACE_MINUTES = 15
#: Never back to back past this gap, whatever the class times are.
LONGEST_GAP_MINUTES = 90

DIRECT = 2
OVER_NOON = 1
NOT_ADJACENT = 0

#: A supposed teacher is ``(_SUPPOSED_MARK, course key, number)``.
_SUPPOSED_MARK = "supposed"

#: Why two sections may not stand at one time (:meth:`SectionHolders.why_not`).
ONE_TEACHER = "one_teacher"
SUPPOSED = "supposed_teacher"
NO_TEACHER = "no_teacher"
NOT_KNOWN = "teacher_not_known"

#: ``(day, start minute, end minute)``; the day is any value that compares equal
#: to itself (a weekday's index or its name).
Meeting = tuple[Any, int, int]


@dataclass(frozen=True)
class SectionFacts:
    """What the rule needs to know about one section.

    ``key`` is the V2 section id (``course_key_label``), ``rank`` its place among
    the sections of its course, ``course_sections`` the course's ``n``.
    ``people`` identifies who teaches it (empty: nobody yet) and ``unknown`` says
    that somebody does whose name is not known. ``helpers`` are the people of its
    co-teaching and lab rows: they are busy with the section too, but do not make
    it a section with a teacher. ``typed``: a person gave the teacher, not the
    planner. ``meetings`` is empty for a section not placed yet.
    """

    key: str
    course_key: str
    rank: int
    course_sections: int
    people: frozenset[Hashable] = frozenset()
    helpers: frozenset[Hashable] = frozenset()
    unknown: bool = False
    typed: bool = False
    meetings: tuple[Meeting, ...] = ()

    @property
    def is_nameless(self) -> bool:
        return not self.people and not self.unknown


def _is_supposed(person: Hashable) -> bool:
    return isinstance(person, tuple) and person[0] == _SUPPOSED_MARK


def meetings_clash(left: Iterable[Meeting], right: Iterable[Meeting]) -> bool:
    """Whether some meeting of ``left`` overlaps one of ``right``."""
    return overlapping_meetings(left, right) > 0


def overlapping_meetings(left: Iterable[Meeting], right: Iterable[Meeting]) -> int:
    """How many pairs of meetings of the two sections overlap."""
    others = list(right)
    return sum(
        1
        for day, start, end in left
        for other_day, other_start, other_end in others
        if day == other_day and start < other_end and other_start < end
    )


@dataclass(frozen=True)
class SectionHolders:
    """Who holds each section of one timetable, for one map of teachers.

    ``of`` maps a V2 section id to the people who hold it, a real teacher or a
    supposed one and its helpers (empty: not known, so it meets nobody).
    ``team`` maps it to the person whose sections want to stand back to back: the
    same without helpers, and one supposed teacher for the nameless sections of a
    small course. ``mates`` gives, for a section without a teacher, the others of
    the same supposed teacher. ``extra`` is, per course, how many teachers its
    nameless sections need beyond one for each two of them: more of them stand at
    one time than that. ``windows`` are the class times ``(start, end)`` in
    minutes. ``released`` holds the sections a run took from their teacher since:
    they meet nobody any more.
    """

    of: dict[str, frozenset]
    team: dict[str, frozenset] = field(default_factory=dict)
    mates: dict[str, tuple[str, ...]] = field(default_factory=dict)
    extra: dict[str, int] = field(default_factory=dict)
    windows: tuple[tuple[int, int], ...] = ()
    scenario_id: int | None = None
    released: set[str] = field(default_factory=set)
    _adjacent: dict[tuple[int, int], int] = field(default_factory=dict, repr=False, compare=False)

    def may_meet(self, section_a: str, section_b: str) -> bool:
        """Whether two sections of one course may stand at the same time: both are
        held by somebody, and by nobody in common."""
        a, b = self.of.get(section_a), self.of.get(section_b)
        if not a or not b or not a.isdisjoint(b):
            return False
        return not self.released or not self.released & {section_a, section_b}

    def why_not(self, section_a: str, section_b: str) -> str:
        """Why two sections of one course may not stand at one time, for the words of
        the pages: :data:`ONE_TEACHER` (somebody known has both), :data:`SUPPOSED`
        (neither has a teacher, and one is supposed for the two), :data:`NO_TEACHER`
        (one of a small course has none, so it may get the other's), else
        :data:`NOT_KNOWN`."""
        a, b = self.team.get(section_a), self.team.get(section_b)
        if not a or not b:
            return NOT_KNOWN
        both = (self.of.get(section_a) or frozenset()) & (self.of.get(section_b) or frozenset())
        if any(not _is_supposed(person) for person in both):
            return ONE_TEACHER
        return SUPPOSED if a & b else NO_TEACHER

    def one_person(self, section_a: str, section_b: str) -> bool:
        """Whether one person, real or supposed, has both sections."""
        a, b = self.team.get(section_a), self.team.get(section_b)
        return a is not None and b is not None and not a.isdisjoint(b)

    def adjacency(self, end_min: int, start_min: int) -> int:
        """How a class that starts at ``start_min`` follows one that ends at
        ``end_min`` on the same day: :data:`DIRECT` when it is the next class time
        (no class time fits between them), :data:`OVER_NOON` when only the noon
        break lies between, else :data:`NOT_ADJACENT`."""
        gap = start_min - end_min
        if gap < 0 or gap > LONGEST_GAP_MINUTES:
            return NOT_ADJACENT
        key = (end_min, start_min)
        known = self._adjacent.get(key)
        if known is None:
            if self.windows:
                close = not any(
                    end_min <= start and end <= start_min for start, end in self.windows
                )
            else:
                close = gap <= GRACE_MINUTES
            if not close:
                known = NOT_ADJACENT
            else:
                known = OVER_NOON if end_min < NOON_MIN <= start_min else DIRECT
            self._adjacent[key] = known
        return known

    def meetings_adjacency(self, left: Meeting, right: Meeting) -> int:
        """:meth:`adjacency` of two meetings, in either order."""
        if left[0] != right[0]:
            return NOT_ADJACENT
        if left[2] <= right[1]:
            return self.adjacency(left[2], right[1])
        if right[2] <= left[1]:
            return self.adjacency(right[2], left[1])
        return NOT_ADJACENT

    def links(self, left: Iterable[Meeting], right: Iterable[Meeting]) -> int:
        """How much of the week two sections stand back to back: the sum of the
        :meth:`meetings_adjacency` of their meetings."""
        others = list(right)
        return sum(self.meetings_adjacency(meeting, other) for meeting in left for other in others)

    def two_by_two(self, sections: Mapping[str, Sequence[Meeting]]) -> list[tuple[str, str]]:
        """The sections ``{V2 id: meetings}`` of one course, each person's two by two:
        the pairs the week shows best back to back. A person's odd one is alone."""
        by_person: dict[Hashable, list[str]] = defaultdict(list)
        for key in sorted(sections):
            for person in self.team.get(key, ()):
                by_person[person].append(key)
        out: set[tuple[str, str]] = set()
        for keys in by_person.values():
            count = len(keys)
            if count < SUPPOSED_SECTIONS:
                continue
            worth = [
                [
                    0 if a == b else 1_000 * self.links(sections[a], sections[b]) - abs(j - i)
                    for j, b in enumerate(keys)
                ]
                for i, a in enumerate(keys)
            ]
            fits = [[i != j for j in range(count)] for i in range(count)]
            for i, j in enumerate(_best_pairs(count, fits, worth)):
                if i < j:
                    out.add((keys[i], keys[j]))
        return sorted(out)


# ── The scope: the holders in force ──────────────────────────────────────

_IN_FORCE: ContextVar[SectionHolders | None] = ContextVar("section_holders", default=None)


@contextmanager
def holders_scope(holders: SectionHolders | None) -> Iterator[None]:
    """Inside, the rule is asked of ``holders`` (None: the old rule)."""
    token = _IN_FORCE.set(holders)
    try:
        yield
    finally:
        _IN_FORCE.reset(token)


def holders_in_force() -> SectionHolders | None:
    """The holders of the scope, or None: the old rule."""
    return _IN_FORCE.get()


def may_meet(section_a: str, section_b: str) -> bool:
    """The one question of the same-course rule: may these two sections of ONE
    course (V2 section ids) stand at the same time? False outside a scope."""
    holders = _IN_FORCE.get()
    return holders is not None and holders.may_meet(section_a, section_b)


def belong_together(section_a: str, section_b: str) -> bool:
    """Whether these two sections of ONE course (V2 section ids) want to stand back
    to back. Outside a scope every two sections of a course do; inside, the two of
    one person, real or supposed."""
    holders = _IN_FORCE.get()
    return holders is None or holders.one_person(section_a, section_b)


# ── Making the holders ───────────────────────────────────────────────────


def build_holders(
    sections: Iterable[SectionFacts],
    *,
    windows: Iterable[tuple[int, int]] = (),
    scenario_id: int | None = None,
) -> SectionHolders:
    """The holders of every section, on the week as it stands. The same week and the
    same teachers always give the same answer."""
    out = SectionHolders(of={}, windows=tuple(sorted(set(windows))), scenario_id=scenario_id)
    for course_key, members in _by_course(sections).items():
        for section in members:
            out.of[section.key] = (
                section.people | section.helpers if section.people else frozenset()
            )
            out.team[section.key] = section.people
        nameless = sorted((s for s in members if s.is_nameless), key=lambda s: (s.rank, s.key))
        if not nameless:
            continue
        if is_large(members):
            teams = _supposed_teams(nameless, sum(1 for s in members if s.typed), out)
            needed = len(teams) - supposed_allowed(len(nameless))
            if needed > 0:
                out.extra[course_key] = needed
        else:
            teams = [tuple(nameless)]  # one supposed teacher, who may be anybody
        for number, team in enumerate(teams, start=1):
            person = frozenset({(_SUPPOSED_MARK, course_key, number)})
            for section in team:
                if is_large(members):
                    out.of[section.key] = person | section.helpers
                out.team[section.key] = person
                if len(team) > 1:
                    out.mates[section.key] = tuple(s.key for s in team if s is not section)
    return out


def forbidden_pairs(
    sections: Iterable[SectionFacts], holders: SectionHolders
) -> list[tuple[str, str]]:
    """The pairs of one course that stand at the same time although they may not:
    what the checks of the pages report, counted once per pair of sections."""
    out = []
    for members in _by_course(sections).values():
        placed = sorted((s for s in members if s.meetings), key=lambda s: (s.rank, s.key))
        for index, a in enumerate(placed):
            for b in placed[index + 1 :]:
                if meetings_clash(a.meetings, b.meetings) and not holders.may_meet(a.key, b.key):
                    out.append((a.key, b.key))
    return out


def supposed_allowed(nameless: int, typed: int = 0) -> int:
    """The supposed teachers the rule allows a course: one for each two of its
    sections without a teacher. A name a person typed on one section of a pair
    leaves the other alone, and that is no fault of the week, so the ``typed``
    sections count too: typing a name never makes the week wrong."""
    return (nameless + typed + SUPPOSED_SECTIONS - 1) // SUPPOSED_SECTIONS


def _by_course(sections: Iterable[SectionFacts]) -> dict[str, list[SectionFacts]]:
    out: dict[str, list[SectionFacts]] = defaultdict(list)
    for section in sections:
        out[section.course_key].append(section)
    return out


def is_large(members: Iterable[SectionFacts]) -> bool:
    """A course of more than :data:`SUPPOSED_ABOVE` sections: supposed teachers
    take its nameless sections two by two."""
    return max(section.course_sections for section in members) > SUPPOSED_ABOVE


def _supposed_teams(
    nameless: Sequence[SectionFacts], typed: int, times: SectionHolders
) -> list[tuple[SectionFacts, ...]]:
    """The nameless sections of one course, two by two.

    As many pairs as can be made of sections that do not meet; among those, the
    most back to back, then the nearest labels. A section left over has a supposed
    teacher of its own, as long as they are no more than :func:`supposed_allowed`.
    Past that number two that meet are one person's, which is what the checks
    report.
    """
    count = len(nameless)
    fits = [[False] * count for _ in range(count)]
    worth = [[0] * count for _ in range(count)]
    for i in range(count):
        for j in range(i + 1, count):
            a, b = nameless[i], nameless[j]
            fits[i][j] = fits[j][i] = not meetings_clash(a.meetings, b.meetings)
            worth[i][j] = worth[j][i] = 1_000 * times.links(a.meetings, b.meetings) - (j - i)
    mate = _best_pairs(count, fits, worth)

    teams: list[tuple[SectionFacts, ...]] = []
    alone: list[int] = []
    for i in range(count):
        if mate[i] < 0:
            alone.append(i)
        elif i < mate[i]:
            teams.append((nameless[i], nameless[mate[i]]))
    # Too many left alone: the two that overlap least are one person's, and so on.
    while len(alone) > 1 and len(teams) + len(alone) > supposed_allowed(count, typed):
        i, j = min(
            ((i, j) for at, i in enumerate(alone) for j in alone[at + 1 :]),
            key=lambda pair: (
                overlapping_meetings(nameless[pair[0]].meetings, nameless[pair[1]].meetings),
                pair,
            ),
        )
        alone.remove(i)
        alone.remove(j)
        teams.append((nameless[i], nameless[j]))
    teams.extend((nameless[i],) for i in alone)
    return sorted(teams, key=lambda team: (team[0].rank, team[0].key))


def _best_pairs(count: int, fits: list[list[bool]], worth: list[list[int]]) -> list[int]:
    """``mate[i]`` (-1: alone): a largest set of pairs that ``fits``, improved by
    exchanges until no exchange of two pairs, or of a pair and one left alone,
    raises the total ``worth``. The same input always gives the same pairs."""
    mate = [-1] * count
    best_first = sorted(
        (-worth[a][b], a, b) for a in range(count) for b in range(a + 1, count) if fits[a][b]
    )
    for _worth, a, b in best_first:
        if mate[a] < 0 and mate[b] < 0:
            mate[a], mate[b] = b, a
    _to_largest(mate, fits)

    improved = True
    while improved:
        improved = False
        for a in range(count):
            b = mate[a]
            if b < 0:
                continue
            for c in range(count):
                if c in (a, b) or mate[a] != b:
                    continue
                d = mate[c]
                if d < 0:
                    # a leaves b for c, who is alone.
                    if fits[a][c] and worth[a][c] > worth[a][b]:
                        mate[a], mate[c], mate[b] = c, a, -1
                        improved = True
                        break
                elif (
                    fits[a][c]
                    and fits[b][d]
                    and worth[a][c] + worth[b][d] > worth[a][b] + worth[c][d]
                ):
                    mate[a], mate[c], mate[b], mate[d] = c, a, d, b
                    improved = True
                    break
    return mate


def _to_largest(mate: list[int], fits: list[list[bool]]) -> None:
    """Grow ``mate`` in place to a maximum matching of the graph ``fits``
    (Edmonds: an augmenting path from each node left alone, odd cycles shrunk)."""
    count = len(mate)
    for root in range(count):
        if mate[root] >= 0:
            continue
        parent = [-1] * count
        base = list(range(count))
        inside = [False] * count
        inside[root] = True
        queue = [root]
        end = -1
        while queue and end < 0:
            node = queue.pop(0)
            for other in range(count):
                if not fits[node][other] or base[node] == base[other] or mate[node] == other:
                    continue
                if other == root or (mate[other] >= 0 and parent[mate[other]] >= 0):
                    # An odd cycle: both ends reach the root; shrink it to one node.
                    top = _common_base(node, other, base, mate, parent)
                    blossom = [False] * count
                    _mark_path(node, top, other, base, mate, parent, blossom)
                    _mark_path(other, top, node, base, mate, parent, blossom)
                    for i in range(count):
                        if blossom[base[i]]:
                            base[i] = top
                            if not inside[i]:
                                inside[i] = True
                                queue.append(i)
                elif parent[other] < 0:
                    parent[other] = node
                    if mate[other] < 0:
                        end = other
                        break
                    inside[mate[other]] = True
                    queue.append(mate[other])
        while end >= 0:  # turn the path round: every second pair changes
            before = parent[end]
            following = mate[before]
            mate[end], mate[before] = before, end
            end = following


def _common_base(a: int, b: int, base: list[int], mate: list[int], parent: list[int]) -> int:
    seen: set[int] = set()
    while True:
        a = base[a]
        seen.add(a)
        if mate[a] < 0:
            break
        a = parent[mate[a]]
    while base[b] not in seen:
        b = parent[mate[base[b]]]
    return base[b]


def _mark_path(
    node: int,
    top: int,
    child: int,
    base: list[int],
    mate: list[int],
    parent: list[int],
    blossom: list[bool],
) -> None:
    while base[node] != top:
        blossom[base[node]] = blossom[base[mate[node]]] = True
        parent[node] = child
        child = mate[node]
        node = parent[mate[node]]


__all__ = [
    "DIRECT",
    "NOT_ADJACENT",
    "NOT_KNOWN",
    "NO_TEACHER",
    "ONE_TEACHER",
    "OVER_NOON",
    "SUPPOSED",
    "SUPPOSED_ABOVE",
    "SUPPOSED_SECTIONS",
    "SectionFacts",
    "SectionHolders",
    "belong_together",
    "build_holders",
    "forbidden_pairs",
    "holders_in_force",
    "holders_scope",
    "is_large",
    "may_meet",
    "meetings_clash",
    "overlapping_meetings",
    "supposed_allowed",
]
