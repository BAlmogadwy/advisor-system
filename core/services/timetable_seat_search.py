"""A seat for a request that found none, by letting seated students change section.

The seating (``timetable_student_assignment``) gives each student the best seat that is
free at their turn. So the last ones may find every section that suits them full, while
somebody sits there who could as well sit elsewhere. This search runs after the seating's
own repair pass and looks for such exchanges:

* students of the course change section one after another until a seat is free: each goes
  straight to another section of the course, without a clash;
* somebody in the full section goes to a free one, and what stands in the way there goes to
  a free seat of its own course;
* what stands in the way in the student's own week goes to another section of its course,
  where the same exchanges may be needed again: ``ROUNDS`` says how often.

An exchange happens whole or not at all. Nobody loses a seat, no section passes its
capacity and nobody gets a clash, so no position of the objective before the waiting time
gets worse. A seat past a section's regular limit may be taken, as in the repair pass.

Measured on timetable 82 (1,142 students, 181 sections, 2026-12-30): in 24 weeks planned
group by group 935 requests had no seat before it and 108 after it, for 15 ms more in one
seating; in the weaker weeks of the other builders half of them, for 70 ms.

The same week always gives the same seats: a round stops on counted tries, never on a
clock.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping, Sequence

from core.services import timetable_student_assignment as ssa
from core.services.timetable_assignment_models import (
    SectionState,
    StudentAssignmentState,
    StudentProfile,
    UnresolvedReason,
)

#: How often in a row something that moves may move something itself. The easy exchanges
#: come first, for all students; then the rest is looked at more deeply.
ROUNDS = (1, 3)
#: What one round may try: one section for one student who has no seat, or one free section
#: for one student who might leave a full one.
TRIES = 6_000

_Pair = tuple[SectionState, "ssa._SecInfo"]


def seat_the_rest(
    states: dict[str, StudentAssignmentState],
    profiles: Mapping[str, StudentProfile],
    pairs_by_course: ssa._CoursePairs,
    seats: dict[str, ssa._Seat],
    course_tiers: dict[str, str] | None,
) -> None:
    """Look for a seat for every request that has none, in place (module docstring)."""
    if not any(state.unresolved_courses for state in states.values()):
        return
    search = _Exchange(states, profiles, pairs_by_course, seats)
    for depth in ROUNDS:
        # The repair pass's order: high risk first, then a student's main courses.
        waiting = sorted(
            (
                -profiles[student_id].risk_tier,
                -profiles[student_id].intra_tier_score,
                ssa._tier_rank(course_tiers, course),
                student_id,
                course,
            )
            for student_id, state in states.items()
            for course in state.unresolved_courses
        )
        search.begin_round()
        for *_order, student_id, course in waiting:
            search.find_seat(student_id, course, depth)
    for state in states.values():
        for course in state.unresolved_courses:
            why = ssa._diagnose(pairs_by_course[course], state.occupied_mask_by_day, True)
            state.unresolved_courses[course] = UnresolvedReason(course, why)


class _Exchange:
    """Changes of section that can be taken back, and the search for the right ones."""

    def __init__(
        self,
        states: dict[str, StudentAssignmentState],
        profiles: Mapping[str, StudentProfile],
        pairs_by_course: ssa._CoursePairs,
        seats: dict[str, ssa._Seat],
    ) -> None:
        self.states = states
        self.profiles = profiles
        self.pairs_by_course = pairs_by_course
        self.seats = seats
        self.infos = pairs_by_course.infos
        #: The changes so far, to take back the last ones: (student, section, taken or left).
        self.done: list[tuple[str, SectionState, bool]] = []
        self.begin_round()

    def begin_round(self) -> None:
        self.tries = TRIES
        self._no_seat_for: set[tuple[str, frozenset[str]]] = set()

    def find_seat(self, student_id: str, course: str, depth: int) -> None:
        """Seat one request, or leave everything as it is. A request like one that failed in
        this round (same course, same sections) is not tried again."""
        state = self.states[student_id]
        like = (course, frozenset(state.section_ids))
        if like in self._no_seat_for:
            return
        reason = state.unresolved_courses[course]
        if not self._seat(student_id, course, depth):
            state.unresolved_courses[course] = reason
            self._no_seat_for.add(like)

    # ── Changes, and taking them back ────────────────────────────────────

    def _leave(self, student_id: str, section: SectionState) -> None:
        ssa._remove(self.states[student_id], self.seats[student_id], section, self.infos)
        self.done.append((student_id, section, False))

    def _take(self, student_id: str, section: SectionState) -> None:
        info = self.infos.of(section)
        ssa._apply(self.states[student_id], self.seats[student_id], section, info)
        self.done.append((student_id, section, True))

    def _back_to(self, mark: int) -> None:
        while len(self.done) > mark:
            student_id, section, taken = self.done.pop()
            state, seat = self.states[student_id], self.seats[student_id]
            if taken:
                ssa._remove(state, seat, section, self.infos)
            else:
                ssa._apply(state, seat, section, self.infos.of(section))

    # ── The search ───────────────────────────────────────────────────────

    def _seat(
        self, student_id: str, course: str, depth: int, not_in: SectionState | None = None
    ) -> bool:
        """A seat for the student in some section of ``course``. (``not_in``: the section
        that was just left. What it had to make room for is there now.)"""
        if self._free_seat(student_id, course):
            return True
        occupied = self.states[student_id].occupied_mask_by_day
        pairs = self.pairs_by_course[course]
        # Every section that suits the week is full: no free seat was found above.
        full = [section for section, info in pairs if not ssa._clashes(occupied, info)]
        opened = self._open_by_chain(full)
        if opened is None and depth:
            opened = next((s for s in full if self._open_by_one(s)), None)
        if opened is not None:
            self._take(student_id, opened)
            return True
        if not depth:
            return False
        for section, info in pairs:
            if section is not not_in and ssa._clashes(occupied, info):
                if self._with_the_own_week(student_id, section, info, depth):
                    return True
        return False

    def _free_seat(self, student_id: str, course: str) -> bool:
        """The best free seat of the course that suits the week, if there is one."""
        best = ssa._pick_among(
            ssa._seatable(self.pairs_by_course[course], True),
            self.states[student_id].occupied_mask_by_day,
            self.seats[student_id],
            self.profiles[student_id].home,
        )
        if best is None:
            return False
        self._take(student_id, best[0])
        return True

    def _with_the_own_week(
        self, student_id: str, section: SectionState, info: ssa._SecInfo, depth: int
    ) -> bool:
        """The student sits in ``section``, and what stands in its way goes elsewhere."""
        if self.tries <= 0:
            return False
        self.tries -= 1
        state = self.states[student_id]
        in_the_way = [
            self.infos.sections_by_id[state.assigned_sections[course]]
            for course in sorted(ssa._blocking_courses(state, info, self.infos))
        ]
        mark = len(self.done)
        for other in in_the_way:
            self._leave(student_id, other)
        if self._has_a_seat(section):
            self._take(student_id, section)
            if all(
                self._seat(student_id, other.course_code, depth - 1, other) for other in in_the_way
            ):
                return True
        self._back_to(mark)
        return False

    def _has_a_seat(self, section: SectionState) -> bool:
        """``section`` has a free seat, or somebody opens one."""
        return self._open_by_chain([section]) is not None or self._open_by_one(section)

    def _open_by_chain(self, full: Sequence[SectionState]) -> SectionState | None:
        """One of these full sections of a course, with a seat now: a student leaves it for
        another section, somebody there goes on to a third, until a seat is free. The
        shortest such chain."""
        if not full:
            return None
        came: dict[str, tuple[SectionState, str] | None] = {s.section_id: None for s in full}
        left = [p for p in self.pairs_by_course[full[0].course_code] if p[0].section_id not in came]
        queue = deque(full)
        while queue:
            section = queue.popleft()
            if section.current_enrollment < section.max_capacity:
                step = came[section.section_id]
                while step is not None:
                    before, student_id = step
                    self._leave(student_id, before)
                    self._take(student_id, section)
                    section, step = before, came[before.section_id]
                return section
            own = _by_day([self.infos.of(section)])
            for student_id in sorted(section.enrolled_student_ids):
                occupied = self.states[student_id].occupied_mask_by_day
                for pair in list(left):
                    if any(occupied[d] & ~own.get(d, 0) & mask for d, mask in pair[1].dm):
                        continue
                    came[pair[0].section_id] = (section, student_id)
                    queue.append(pair[0])
                    left.remove(pair)
        return None

    def _open_by_one(self, section: SectionState) -> bool:
        """Somebody leaves the full ``section`` for a free one of the course, and what stands
        in the way there goes to a free seat of its own course."""
        free = [
            (other, info)
            for other, info in self.pairs_by_course[section.course_code]
            if other is not section and other.current_enrollment < other.max_capacity
        ]
        for student_id in sorted(section.enrolled_student_ids) if free else ():
            week = [
                self.infos.seated(section_id)
                for section_id in sorted(self.states[student_id].section_ids)
                if section_id != section.section_id
            ]
            for other, info in free:
                if self.tries <= 0:
                    return False
                self.tries -= 1
                in_the_way = [i for i in week if _overlap(i, info)]
                if not self._each_finds_room(week, in_the_way, info):
                    continue
                mark = len(self.done)
                self._leave(student_id, section)
                for blocker in in_the_way:
                    self._leave(student_id, blocker.section)
                self._take(student_id, other)
                if all(
                    self._free_seat(student_id, blocker.section.course_code)
                    for blocker in in_the_way
                ):
                    return True
                self._back_to(mark)
        return False

    def _each_finds_room(
        self, week: list[ssa._SecInfo], in_the_way: list[ssa._SecInfo], taken: ssa._SecInfo
    ) -> bool:
        """Has each class in the way, taken alone, a free seat elsewhere that suits the rest
        of the week? A quick no: most of the tries end here, before anything is changed."""
        occupied = _by_day([i for i in week if i not in in_the_way] + [taken])
        return all(
            any(
                other.current_enrollment < other.max_capacity
                and not any(occupied.get(d, 0) & mask for d, mask in info.dm)
                for other, info in self.pairs_by_course[blocker.section.course_code]
            )
            for blocker in in_the_way
        )


def _by_day(infos: Iterable[ssa._SecInfo]) -> dict[int, int]:
    """The time these sections take, one mask a day."""
    out: dict[int, int] = {}
    for info in infos:
        for day, mask in info.dm:
            out[day] = out.get(day, 0) | mask
    return out


def _overlap(left: ssa._SecInfo, right: ssa._SecInfo) -> bool:
    return any(d == e and a & b for d, a in left.dm for e, b in right.dm)
