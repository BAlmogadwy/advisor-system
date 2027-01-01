"""A study plan's exam buckets, and the elective alternatives inside them.

A ``(programme, term)`` bucket holds the exams a student following that plan
sits in that term, and two of them may not share a day (hard rule B). A plan
lists elective SLOTS, and each term the department maps real courses onto them
(``term_electives``): when two or more running courses fill the same one
slot - AI1 offering AI463 and AI481 - a student takes ONE of them, never two.
Those courses are alternatives: they may share a day with each other, and
with nothing else in the bucket (owner, 2026-12-01).

So a bucket's exams fall into PARTS. Each exam is a part of its own, except
alternatives, which form one part per slot. Rule B is: on any day, a bucket's
exams that sit then all belong to ONE part. An exam's bucket-mates - the
exams it may not share a day with - are the bucket's exams in other parts.

A course mapped onto two slots of one term (AI2 and AI3 are both term 10) is
never an alternative there: a student owing both slots can sit it beside any
course of either slot. Nor is a course the plan lists as a row of its own.

Men and women have mappings of their own. An exam timetable for both holds the
courses of both, and a course may fill one slot for the men and another for the
women. ``slot_label`` says what it is an alternative to then.

A plain ``set`` is a bucket without alternatives, and every function here
reads it exactly as the rule has always been read; a :class:`PlanTermBucket`
carries its alternatives wherever the bucket is passed, so the rule needs no
new argument on any path that only hands buckets on.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Hashable, Iterable, Mapping
from typing import TypeVar

Part = Hashable
Day = TypeVar("Day", bound=Hashable)


class PlanTermBucket(set):
    """One bucket's exams, and which of them are alternatives for one slot.

    ``alternatives`` maps an exam to its slot's label; only a label two or
    more of the bucket's exams share is kept, because one course alone on a
    slot is an alternative to nothing. Every other exam is a part of its own.
    """

    def __init__(
        self,
        members: Iterable[str] = (),
        alternatives: Mapping[str, Part] | None = None,
    ) -> None:
        super().__init__(members)
        counts: dict[Part, int] = {}
        for exam, label in (alternatives or {}).items():
            if exam in self:
                counts[label] = counts.get(label, 0) + 1
        self.alternatives: dict[str, Part] = {
            exam: label
            for exam, label in sorted((alternatives or {}).items())
            if exam in self and counts[label] >= 2
        }


def slot_label(slots_of_side: Mapping[str, Collection[str]]) -> Part | None:
    """What a course is an alternative of in one bucket: courses with the same label may share a
    day. None when it is one of nothing.

    ``slots_of_side`` are the slots of the bucket it fills for each side that is offered it.
    No student is of both sides, so a course of the men and one of the women for the same slot
    are as good as alternatives. One that fills AI1 for the men and AI2 for the women is an
    alternative only to those that do so too: what it may share a day with has to be right for
    the men and for the women.
    """
    if any(len(slots) != 1 for slots in slots_of_side.values()):
        return None
    filled = [slot for _side, slots in sorted(slots_of_side.items()) for slot in slots]
    return ("slot", *filled) if len(set(filled)) > 1 else ("slot", filled[0])


def has_alternatives(members: Iterable[str]) -> bool:
    """Whether any two of this bucket's exams may share a day."""
    return bool(getattr(members, "alternatives", None))


def part_of(members: Iterable[str], exam: str) -> Part:
    """``exam``'s part in this bucket: its slot's label, or the exam itself."""
    alternatives = getattr(members, "alternatives", None)
    return alternatives.get(exam, exam) if alternatives else exam


def mates_of(members: Iterable[str], exam: str) -> set[str]:
    """The bucket's exams that may not share a day with ``exam``."""
    if not has_alternatives(members):
        return set(members) - {exam}
    own = part_of(members, exam)
    return {mate for mate in members if mate != exam and part_of(members, mate) != own}


def bucket_mates(buckets: Mapping[object, Iterable[str]] | None) -> dict[str, set[str]]:
    """Every exam's bucket-mates across all of its buckets."""
    mates: dict[str, set[str]] = {}
    for members in (buckets or {}).values():
        for exam in members:
            mates.setdefault(exam, set()).update(mates_of(members, exam))
    return mates


def parts(members: Iterable[str], exams: Iterable[str]) -> list[list[str]]:
    """``exams`` (members of this bucket) grouped by part, in exam order.

    Each part lists its exams in the order given, and the parts come in the
    order of their first exam, so a caller that passes sorted exams gets the
    same order every time.
    """
    grouped: dict[Part, list[str]] = {}
    for exam in exams:
        grouped.setdefault(part_of(members, exam), []).append(exam)
    return list(grouped.values())


def crowded_days(
    members: Iterable[str], day_of: Callable[[str], Day | None]
) -> dict[Day, list[str]]:
    """The days on which exams of two or more parts of this bucket sit.

    ``day_of`` gives an exam's day, or ``None`` when it has none (unplaced).
    Each day's exams are listed in code order, every part included.
    """
    by_day: dict[Day, list[str]] = {}
    for exam in sorted(members):
        day = day_of(exam)
        if day is not None:
            by_day.setdefault(day, []).append(exam)
    return {
        day: exams
        for day, exams in by_day.items()
        if len(exams) >= 2 and len({part_of(members, exam) for exam in exams}) >= 2
    }


def summary_row(program: str, term: int, members: Iterable[str]) -> dict:
    """One ``buckets_summary`` entry: the bucket's exams, and its alternatives.

    ``alternatives`` - each part of two or more exams, in code order - is
    there only when the bucket has some. The summary is hashed into a run's
    input fingerprint, so a board without alternatives keeps the fingerprint
    it always had, and a Save is never accepted against a Check that read the
    plan's alternatives differently.
    """
    row: dict = {
        "program": program,
        "programme_term": term,
        "course_count": len(set(members)),
        "courses": sorted(members),
    }
    if has_alternatives(members):
        row["alternatives"] = sorted(
            sorted(part) for part in parts(members, sorted(members)) if len(part) >= 2
        )
    return row


def restrict(members: Iterable[str], keep: Iterable[str]) -> set[str]:
    """This bucket's exams in ``keep``, still knowing their alternatives."""
    kept = set(members) & set(keep)
    if not has_alternatives(members):
        return kept
    return PlanTermBucket(kept, members.alternatives)  # type: ignore[attr-defined]


def over_units(members: Iterable[str], unit_of: Callable[[str], str]) -> set[str]:
    """This bucket over linked-exam units: a link sits once, as one exam.

    A unit is an alternative when every member it has in the bucket is an
    alternative of one slot; a unit that joins two parts is a part of its own.
    """
    units = {unit_of(exam) for exam in members}
    if not has_alternatives(members):
        return units
    labels: dict[str, set[Part | None]] = {}
    for exam in members:
        labels.setdefault(unit_of(exam), set()).add(members.alternatives.get(exam))  # type: ignore[attr-defined]
    return PlanTermBucket(
        units,
        {
            unit: next(iter(found))
            for unit, found in labels.items()
            if len(found) == 1 and None not in found
        },
    )
