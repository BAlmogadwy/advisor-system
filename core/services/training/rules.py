"""Whether a student meets the conditions for a training letter, and what is missing.

The hours count what is passed and what is registered now, as everywhere in the app
(``eligibility.hour_gate``). A letter is asked for in January and the training is in the summer.
So a condition that the main terms before that summer can still bring counts as on its way: it
does not stop the request, and the committee sees it.

Our copy of the record can be older than the university portal. So a missing condition never ends
the matter: the student can say that the portal shows more, or ask for an exception.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

from core.services import real_sections
from core.services.credit_policy import REGULATORY_MAX_CREDITS
from core.services.eligibility import hour_gate
from core.services.student_helpers import get_student_passed_and_studying, normalize_code
from core.services.training.setup import Rule, year_of

MET, SOON, MISSING = "met", "soon", "missing"
#: Conditions about the record: the portal can show more than our copy.
OF_THE_RECORD = frozenset({"hours", "course"})
#: Letters of one student for one summer that wait or count.
MOST_LETTERS = 5


@dataclass(frozen=True)
class Condition:
    #: "programme", "hours", "course", "passed" or "letters".
    key: str
    state: str
    have: int = 0
    need: int = 0
    #: The code that it is about: a course, or the programme of the record.
    course: str = ""

    @property
    def missing(self) -> int:
        return max(0, self.need - self.have)


@dataclass(frozen=True)
class Standing:
    """Where one student stands."""

    conditions: tuple[Condition, ...]

    @property
    def is_met(self) -> bool:
        """Nothing is missing; something can be on its way."""
        return not self.missing

    @property
    def missing(self) -> tuple[Condition, ...]:
        return tuple(one for one in self.conditions if one.state == MISSING)

    @property
    def soon(self) -> tuple[Condition, ...]:
        return tuple(one for one in self.conditions if one.state == SOON)

    @property
    def record_only(self) -> bool:
        """Whether a newer copy of the record could put all of it right."""
        return bool(self.missing) and all(one.key in OF_THE_RECORD for one in self.missing)

    def kept(self) -> list[dict[str, Any]]:
        return [asdict(one) for one in self.conditions]


def from_kept(rows: Iterable[object]) -> Standing:
    """The standing a request was sent with."""
    names = ("key", "state", "have", "need", "course")
    return Standing(
        tuple(
            Condition(**{name: row[name] for name in names if name in row})
            for row in rows
            if isinstance(row, dict)
        )
    )


def terms_left(period: str) -> int:
    """How many main terms come after the running one and before this summer."""
    now = real_sections.running()
    first = int(now.year) * 2 + min(int(now.term), 2)
    last = year_of(period) * 2 + 2
    return max(0, last - first)


def check(
    student_id: int, rule: Rule, *, period: str, letters: int, moved_to: str = ""
) -> Standing:
    """``letters``: how many of this summer's letters already wait or count. ``moved_to``: the
    programme of the record, where it is no longer the one that the letter names."""
    left = terms_left(period)
    gate = hour_gate(student_id, rule.hours)
    have = int(str(gate["effective"]))
    if have >= rule.hours:
        state = MET
    else:
        state = SOON if have + left * REGULATORY_MAX_CREDITS >= rule.hours else MISSING
    found = [Condition("programme", MISSING, course=moved_to)] if moved_to else []
    if rule.hours:
        found.append(Condition("hours", state, have=have, need=rule.hours))
    passed, studying = get_student_passed_and_studying(student_id)
    for code in rule.needed:
        if code in passed or code in studying:
            state = MET
        else:
            state = SOON if left else MISSING
        found.append(Condition("course", state, course=code))
    if normalize_code(rule.course) in passed:
        found.append(Condition("passed", MISSING, course=rule.course))
    if letters >= MOST_LETTERS:
        found.append(Condition("letters", MISSING, have=letters, need=MOST_LETTERS))
    return Standing(tuple(found))


__all__ = [
    "MET",
    "MISSING",
    "MOST_LETTERS",
    "SOON",
    "Condition",
    "Standing",
    "check",
    "from_kept",
    "terms_left",
]
