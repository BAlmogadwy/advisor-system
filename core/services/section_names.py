"""The names of a course's sections, and those its next sections get.

A section is known by its name (``TermSection.section``) inside its course and
its timetable: its teacher, its seat limit and its lane are stored under that
name. The engines call the sections they make S1, S2, …, but a name can be
anything: the registrar's M26, an imported F3. So a course's sections are the
ones it has, never "S1 to S<planned>".

One rule (:func:`next_section_names`) names the sections a course still has to
get, for everyone who needs their names before they stand on a board: the
placers and the teacher step (:func:`names_to_place`), the budget rows both
workspace pages read, and the refusal of a name in use. In this order:

1. in a rebuild, the sections that stood on the boards when it began
   (:func:`keeping_section_names`);
2. the course's other own sections, those that somebody took off the boards among
   them;
3. only then new ones, called by the first S-numbers no section of it has.

A course whose sections are S1..Sn, none missing between, gets the first
S-numbers its board does not hold, as it did before there was a rule for other
names. Two things differ: a rebuild brings back the sections that stood there, not
the lowest numbers, and a section that is locked on another board is not placed a
second time.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import NamedTuple

from core.models import DeliveryBoard, SectionPlacement, TermSection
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
    kept: Iterable[str] = (),
    own: Iterable[str] = (),
) -> list[str]:
    """The names of the ``count`` sections a course gets next, in natural order.

    ``in_use`` are the names that are taken where the question is asked (a board,
    or the whole timetable), ``kept`` those a rebuild brings back
    (:func:`kept_section_names`), ``own`` all sections of the course in this
    timetable, on a board or not. A name may stand in more than one of the three.
    """
    if count <= 0:
        return []
    taken = {normalise_section_label(name) for name in in_use}
    names: list[str] = []
    for group in (kept, own):
        for name in sorted(group, key=lambda name: (natural_key(name), name)):
            label = normalise_section_label(name)
            if label and label not in taken:
                taken.add(label)
                names.append(name)
    names += first_free_section_labels(taken, count - len(names))
    return sorted(names[:count], key=natural_key)


class Placed(NamedTuple):
    """A section of a course on a board of its timetable."""

    board_id: int | None
    section_id: object
    own: bool  # the timetable's own; another owner's is placed as it is, never by its name
    locked: bool
    name: str


def names_to_place(
    planned: int,
    board_id: int | None,
    placed: Collection[Placed],
    *,
    kept: Iterable[str] = (),
    own: Iterable[str] = (),
) -> list[str]:
    """The names of the sections of a course that a board places next.

    As many as are planned, less those that stand on the board, less those that
    are locked on another one: a locked section stays where it is, and placed
    here as well it would meet at two times of the week. One that stands on
    another board without a lock is not counted, as it never was: this board gets
    the course's next names all the same, be it a copy of that section
    (``timetable_autoplace.aligning_shared_section_days``) or another one.
    Without a board (None) the question is for the timetable as a whole.

    The placers ask this for the board they fill (:func:`board_names_to_place`),
    and before them the teacher step, to keep a teacher free for each: both
    have to mean the same sections.

    Numbering on from how many are placed (``already + 1``) collides when the
    kept ones are not S1..Sn: with S2 alone locked it named the new sections S2
    and S3, so every pass of a full rebuild added another meeting pattern to the
    locked S2 (18 meetings after eight passes) and S1 was never placed
    (scenario 52, STAT103).
    """
    settled = {
        p.section_id for p in placed if board_id is None or p.locked or p.board_id == board_id
    }
    return next_section_names(
        planned - len(settled),
        in_use=[p.name for p in placed if p.section_id in settled or not p.own],
        kept=kept,
        own=own,
    )


def board_names_to_place(board: DeliveryBoard, course_key: str, planned: int) -> list[str]:
    """:func:`names_to_place` for ``board`` as it is stored now."""
    scenario_id = board.scenario_id
    rows = (
        SectionPlacement.objects.filter(
            board__scenario_id=scenario_id, term_section__course_key=course_key
        )
        .values_list(
            "board_id",
            "term_section_id",
            "term_section__scenario_id",
            "is_locked",
            "term_section__section",
        )
        .distinct()
    )
    own = TermSection.objects.filter(scenario_id=scenario_id, course_key=course_key)
    return names_to_place(
        planned,
        board.pk,
        [
            Placed(on, pk, owner == scenario_id, locked, name)
            for on, pk, owner, locked, name in rows
        ],
        kept=kept_section_names(scenario_id, course_key),
        own=own.values_list("section", flat=True),
    )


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
