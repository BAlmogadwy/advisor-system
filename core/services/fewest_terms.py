"""In how few terms can the rest of a study plan be taken, and which courses keep that possible?

The forecast (`student_graduation`) fills one later term after the other with the courses that the
recommender puts first. It does not look ahead, and that can cost a term: an elective that could
wait takes the last hours of a term, and a course that runs once a year waits for the next year.
This module looks ahead (ADR-028).

THE RULES are those of the forecast:

* a term has at most so many hours;
* a required course runs in the odd or in the even terms, as its own term of the plan is, and the
  electives in both. Nothing is taken before its own term (ADR-022);
* a term has no more electives of the programme than the plan has in that half of the year (ADR-027);
* what a course needs, courses and hours, is done before its term begins;
* Graduation Project II is taken in the term right after Project I.

HOW IT SEARCHES. Term after term, the courses that cannot wait first. A choice leaves out only what
no longer fits, since taking a course earlier never makes the rest longer. Before each choice it
works out the terms in which every course can still be taken, and whether these terms have the hours
for all of them. Where they have not, it goes back to the choice before. So where it finds no plan,
there is none. One such look is enough for 95 of 100 students (2026-12-31). What it has worked out it
keeps, for the many forecasts that one report can make. A search that gets long gives up, and the
forecast keeps its own plan.

It reads no database, and nothing in it is specific to a programme.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass

#: No plan is looked for with more terms than these: each one doubles the work. The most a student
#: has left today are 11.
MOST_TERMS = 12
#: The work after which a search gives up: half a second, where a whole plan of courses is left. One
#: look at 10 terms is 1024 of it, one at 5 terms 32. No student needs a tenth of this.
MOST_WORK = 32_000

#: A bit for every second term, from the first one on.
_EVERY_OTHER = int("01" * MOST_TERMS, 2)


@dataclass(frozen=True)
class OpenCourse:
    """A course of the plan, or an elective row of it."""

    code: str
    credits: int
    #: Its term in the plan.
    term: int
    #: The courses it needs.
    needs: frozenset[str] = frozenset()
    #: The hours it needs.
    hours: int = 0
    #: It can be taken in both halves of the year.
    any_half: bool = False
    #: It is an elective of the programme, and a term has only so many of them.
    elective: bool = False
    #: Of its needs, Graduation Project I, which it has to follow at once.
    right_after: str = ""


@dataclass(frozen=True)
class Standing:
    """Where the student stands when a term begins."""

    #: The term of the plan that begins.
    term: int
    hours: int
    #: What was taken in the term before. Of it, only Project I matters.
    just_taken: frozenset[str] = frozenset()


class LookAhead:
    """The courses of a plan, and how those a student has left can be taken.

    A course that is not ``left`` is passed. One that is ``left`` and not of the plan can never be.
    """

    def __init__(
        self, courses: Iterable[OpenCourse], *, max_credits: int, electives: tuple[int, int]
    ) -> None:
        """``electives``: how many of the programme an even term has at most, and an odd one."""
        self.courses = {course.code: course for course in courses}
        self.max_credits = max_credits
        self.electives = electives
        self._first_projects = frozenset(
            course.right_after for course in self.courses.values() if course.right_after
        )
        self._opens = {
            code: {course.code for course in self.courses.values() if code in course.needs}
            for code in self.courses
        }
        self._known: dict[tuple[frozenset[str], Standing, int], list[list[str]] | None] = {}
        self._work_left = 0

    def fewest_terms(self, left: Collection[str], start: Standing, *, below: int) -> int | None:
        """The fewest terms in which ``left`` can be taken, if these are fewer than ``below``."""
        fewest = None
        terms = below - 1
        while terms > 0 and (plan := self.plan(left, start, terms)) is not None:
            fewest = len(plan)
            terms = fewest - 1
        return fewest

    def nearest(
        self, usual: Sequence[str], left: Collection[str], start: Standing, terms: int
    ) -> list[str]:
        """What to take in the coming term, for ``left`` to be done in ``terms`` with this one.

        ``usual`` where that leaves it possible, and else as much of it as can be, the first courses of
        it before the others.
        """
        rest = set(left) - set(usual)
        if self.plan(rest, self._after(start, usual), terms - 1) is not None:
            return list(usual)
        plan = self.plan(left, start, terms, wanted=usual)
        if not plan:
            return list(usual)
        added = sorted(set(plan[0]) - set(usual), key=lambda code: (self.courses[code].term, code))
        return [code for code in usual if code in plan[0]] + added

    def plan(
        self, left: Collection[str], start: Standing, terms: int, wanted: Sequence[str] = ()
    ) -> list[list[str]] | None:
        """The courses of each term if ``left`` can be taken in at most ``terms`` of them, else None.

        The coming term gets as many of ``wanted`` as it can, the first of them before the others.
        """
        self._work_left = MOST_WORK
        return self._from(frozenset(left), start, min(terms, MOST_TERMS), wanted)

    def _from(
        self, left: frozenset[str], start: Standing, terms: int, wanted: Sequence[str] = ()
    ) -> list[list[str]] | None:
        if not left:
            return []
        if terms <= 0 or self._work_left <= 0:
            return None
        self._work_left -= 1 << terms
        windows = self._windows(left, start, terms)
        if windows is not None:
            for chosen in self._choices(left, start, windows, wanted):
                rest = self._rest(left - set(chosen), self._after(start, chosen), terms - 1)
                if rest is not None:
                    return [chosen, *rest]
        return None

    def _rest(self, left: frozenset[str], start: Standing, terms: int) -> list[list[str]] | None:
        """The terms after a choice. Many choices lead to the same rest: it is worked out once."""
        asked = (left, start, terms)
        if asked not in self._known:
            plan = self._from(left, start, terms)
            if plan is None and self._work_left <= 0:
                return None  # It gave up, and that says nothing about the next search.
            self._known[asked] = plan
        return self._known[asked]

    def _after(self, start: Standing, chosen: Collection[str]) -> Standing:
        hours = start.hours + sum(self.courses[code].credits for code in chosen)
        return Standing(start.term + 1, hours, self._first_projects.intersection(chosen))

    # ── the terms in which a course can be taken ─────────────────

    def _windows(self, left: frozenset[str], start: Standing, terms: int) -> dict[str, int] | None:
        """The terms in which each course can still be taken, a bit for each and the first for the
        coming one. None where a course has none, or where these terms cannot hold all of them."""
        every = (1 << terms) - 1
        windows: dict[str, int] = {}
        for code in left:
            course = self.courses.get(code)
            if course is None:
                return None
            wait = course.term - start.term
            if course.right_after in start.just_taken:
                window = 1
            elif course.right_after in left:
                window = every
            else:
                window = every >> max(0, wait) << max(0, wait)
                if not course.any_half:
                    window &= _EVERY_OTHER << wait % 2
            if not window:
                return None
            windows[code] = window
        fits = self._narrow(windows, start, terms) and self._have_room(windows, start, terms)
        return windows if fits else None

    def _narrow(self, windows: dict[str, int], start: Standing, terms: int) -> bool:
        """Take out of each window what the courses before and after it, and its hours, rule out.
        False where nothing is left of one."""
        linked = [
            (course, course.needs & windows.keys())
            for code in windows
            if (course := self.courses[code]).needs & windows.keys()
        ]
        gated = [course for code in windows if (course := self.courses[code]).hours > start.hours]
        before: dict[str, int] = {}
        while before != windows:
            before = dict(windows)
            for course, needs in linked:
                for need in needs:
                    # After the first term of what it needs; and that one before its own last term.
                    first = windows[need] & -windows[need]
                    windows[course.code] &= ~(2 * first - 1)
                    if need == course.right_after:
                        windows[course.code] &= windows[need] << 1
                        windows[need] &= windows[course.code] >> 1
                    last = 1 << windows[course.code].bit_length() >> 1
                    windows[need] &= max(0, last - 1)
                    if not windows[course.code] or not windows[need]:
                        return False
            for course in gated:
                windows[course.code] &= self._terms_with(course.hours, windows, start, terms)
                if not windows[course.code]:
                    return False
        return True

    def _terms_with(self, hours: int, windows: dict[str, int], start: Standing, terms: int) -> int:
        """The terms at whose beginning the student can have ``hours``."""

        def credits_in(some: int) -> int:
            return sum(self.courses[code].credits for code in windows if windows[code] & some)

        found, most = 0, start.hours
        for term in range(terms):
            begun = (1 << term) - 1
            if min(most, start.hours + credits_in(begun)) >= hours:
                found |= 1 << term
            most += min(self.max_credits, credits_in(1 << term))
        return found

    def _have_room(self, windows: dict[str, int], start: Standing, terms: int) -> bool:
        """Whether every set of terms can hold the courses that can be taken nowhere else: their
        hours, and the electives among them."""
        size = 1 << terms
        hours, electives = [0] * size, [0] * size
        for code, window in windows.items():
            hours[window] += self.courses[code].credits
            electives[window] += self.courses[code].elective
        # Each set gets what its subsets have.
        for bit in (1 << term for term in range(terms)):
            for some in range(size):
                if some & bit:
                    hours[some] += hours[some ^ bit]
                    electives[some] += electives[some ^ bit]
        room, places = [0] * size, [0] * size
        for some in range(1, size):
            last = some.bit_length() - 1
            others = some ^ (1 << last)
            room[some] = room[others] + self.max_credits
            places[some] = places[others] + self.electives[(start.term + last) % 2]
            if hours[some] > room[some] or electives[some] > places[some]:
                return False
        return True

    # ── the courses of one term ──────────────────────────────────

    def _choices(
        self, left: frozenset[str], start: Standing, windows: dict[str, int], wanted: Sequence[str]
    ) -> Iterator[list[str]]:
        """What can be taken in the coming term: the wanted courses first, then those that have to be
        taken soon."""
        ready = [self.courses[code] for code in sorted(left) if windows[code] & 1]
        must = [course for course in ready if windows[course.code] == 1]
        credits = self.max_credits - sum(course.credits for course in must)
        electives = self.electives[start.term % 2] - sum(course.elective for course in must)
        if credits < 0 or electives < 0:
            return
        place = {code: index for index, code in enumerate(wanted)}
        can = sorted(
            (course for course in ready if windows[course.code] != 1),
            key=lambda course: (
                place.get(course.code, len(place)),
                windows[course.code].bit_length(),
            ),
        )
        # Of two courses that are alike, the second is never taken without the first.
        alike = {
            course.code: (
                windows[course.code],
                course.credits,
                course.elective,
                self._opens[course.code] & left,
                course.code in self._first_projects,
            )
            for course in can
        }

        def choose(
            rest: list[OpenCourse], credits: int, electives: int, out: list[OpenCourse]
        ) -> Iterator[list[str]]:
            # What stays free even with all of the rest. Nothing is left out that fits in there but
            # Project I, which may have to wait because Project II follows it at once.
            free = credits - sum(course.credits for course in rest)
            places = electives - sum(course.elective for course in rest)
            if any(
                _fits(course, free, places) and course.code not in self._first_projects
                for course in out
            ):
                return
            if not rest:
                yield []
                return
            course, *others = rest
            if _fits(course, credits, electives) and all(
                alike[course.code] != alike[other.code] for other in out
            ):
                for more in choose(
                    others, credits - course.credits, electives - course.elective, out
                ):
                    yield [course.code, *more]
            yield from choose(others, credits, electives, [*out, course])

        for chosen in choose(can, credits, electives, []):
            yield [*(course.code for course in must), *chosen]


def _fits(course: OpenCourse, credits: int, electives: int) -> bool:
    return course.credits <= credits and (electives > 0 or not course.elective)
