"""The names of a course's sections, and those its next sections get.

A section is known by its name (``TermSection.section``) inside its course and
its timetable: its teacher, its seat limit and its lane are stored under that
name. The engines call the sections they make S1, S2, …, but a name can be
anything: the registrar's M26, an imported F3. So a course's sections are the
ones it has, never "S1 to S<planned>".

One rule (:func:`next_section_names`) names the sections a course still has to
get, for everyone who needs their names before they stand on a board: the
placers, the teacher step, the budget rows both workspace pages read, and the
refusal of a name in use. In this order:

1. the course's sections that are part of the timetable: those the rebuild under
   way took off its boards (:func:`keeping_section_names`), and those on another
   board than the one asked about;
2. its other sections, which are on no board: somebody took them off;
3. only then new ones, called by the first S-numbers no section of it has.

A course whose sections are S1..Sn gets the first S-numbers its board does not
hold, as it did before there was a rule for other names.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from core.models import SectionPlacement
from core.services.natural_order import natural_key

#: The rebuild under way: its scenario, and the names each course had on the boards.
_KEPT: ContextVar[tuple[int, dict[str, set[str]]] | None] = ContextVar(
    "kept_section_names", default=None
)


def normalise_section_label(value: object) -> str:
    """A section label (or a course key) as the page compares it: trimmed, upper case."""

    return str(value or "").strip().upper()


def first_free_section_labels(used: Iterable[object], count: object) -> list[str]:
    """The first ``count`` labels S1, S2, … that ``used`` does not hold.

    The page's rule (``freeSectionLabels`` in page-timetable-workspace.js): with
    S1 and S3 used the next are S2 and S4, never S3 again. A label is compared
    trimmed and upper-cased; any other label (M1, A, S01) takes no S-number.
    ``tests/fixtures/section_label_cases.json`` runs both against one table.
    """

    taken = {normalise_section_label(label) for label in used}
    try:
        wanted = max(int(count), 0)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        wanted = 0
    free: list[str] = []
    number = 1
    while len(free) < wanted:
        label = f"S{number}"
        if label not in taken:
            free.append(label)
        number += 1
    return free


def next_section_names(
    count: int,
    *,
    in_use: Iterable[str],
    timetabled: Iterable[str] = (),
    others: Iterable[str] = (),
) -> list[str]:
    """The names of the ``count`` sections a course gets next, in natural order.

    ``in_use`` are the names that are taken where the question is asked (a board,
    or the whole timetable). ``timetabled`` and ``others`` are the course's own
    sections, first those that are part of the timetable (see the module's rule).
    A name may stand in more than one of the three.
    """
    wanted = max(count, 0)
    taken = {normalise_section_label(name) for name in in_use}
    names: list[str] = []
    for own in (timetabled, others):
        for name in sorted(own, key=lambda name: (natural_key(name), name)):
            label = normalise_section_label(name)
            if label and label not in taken:
                taken.add(label)
                names.append(name)
    names += first_free_section_labels(taken, wanted - len(names))
    return sorted(names[:wanted], key=natural_key)


@contextmanager
def keeping_section_names(scenario_id: int) -> Iterator[None]:
    """Inside, a rebuild of ``scenario_id`` places its sections under the names they had.

    To open before the rebuild empties the first board: what it keeps are the
    names that stand on the boards at that moment. A rebuild empties and fills
    them several times, so opening it again inside changes nothing. A worker
    thread does not inherit it.
    """
    kept = _KEPT.get()
    if kept is not None and kept[0] == scenario_id:
        yield
        return
    names: dict[str, set[str]] = defaultdict(set)
    for course_key, course_code, name in (
        SectionPlacement.objects.filter(
            board__scenario_id=scenario_id, term_section__scenario_id=scenario_id
        )
        .values_list(
            "term_section__course_key", "term_section__course_code", "term_section__section"
        )
        .distinct()
    ):
        names[course_key or course_code].add(name)
    token = _KEPT.set((scenario_id, dict(names)))
    try:
        yield
    finally:
        _KEPT.reset(token)


def kept_section_names(scenario_id: int, course_key: str) -> set[str]:
    """The names the rebuild under way gives the course's sections back; none outside one."""
    kept = _KEPT.get()
    if kept is None or kept[0] != scenario_id:
        return set()
    return set(kept[1].get(course_key, ()))
