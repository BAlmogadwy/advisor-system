"""Which programmes and side a thing covers, always read from its contents.

A label, a name or an id sent by the browser never decides: a board, a section, a
placement, a job or a repair run is followed to the timetable it really belongs to.

An empty area means "cannot say": a timetable without programmes or without a side,
one whose boards name a programme it does not list, one that crosses departments.
Only a superuser opens those (``Grant.covers`` refuses an empty area).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import reduce
from operator import or_
from typing import Any

from django.db.models import Q
from django.http import HttpRequest

from core.models import (
    DeliveryBoard,
    ExamRunArea,
    ExamTimetableJob,
    ExamTimetableRun,
    PlannerJob,
    Programme,
    SectionPlacement,
    TermSection,
    TimetableRepairGlobalPlan,
    TimetableRepairJob,
    TimetableRepairRun,
    TimetableScenario,
)
from core.services.access.resolver import ANY_PROGRAMME, SIDES, Access, Pair, pairs_of

_MAX_ID = 2**63 - 1


@dataclass(frozen=True)
class Place:
    """Where a request works. ``exists`` False: there is no such thing, or the
    request does not name one; the page answers that itself."""

    pairs: frozenset[Pair] = frozenset()
    exists: bool = True
    thing: str = "thing"


NOWHERE = Place(exists=False)

Finder = Callable[[HttpRequest, dict[str, Any]], Place]


def codes_of(text: object) -> frozenset[str]:
    """The programme codes of ``"CS, cs2"`` or of a list of codes."""
    parts: Iterable[object]
    if isinstance(text, list | tuple | set | frozenset):
        parts = text
    else:
        parts = str(text or "").split(",")
    return frozenset(code for part in parts if (code := str(part or "").strip().upper()))


def one_department(codes: Iterable[str]) -> bool:
    """Whether every code is a known programme and they share one department."""
    wanted = set(codes)
    found = dict(Programme.objects.filter(code__in=wanted).values_list("code", "department_id"))
    return bool(wanted) and set(found) == wanted and len(set(found.values())) == 1


def scenario_areas(
    scenario_ids: Iterable[int] | None = None,
) -> dict[int, frozenset[Pair]]:
    """The area of each timetable; empty where it cannot be told. Two queries."""
    if scenario_ids is None:
        return _areas(Q())
    return _areas(Q(pk__in=[pk for pk in scenario_ids if 0 < pk <= _MAX_ID]))


def _areas(which: Q) -> dict[int, frozenset[Pair]]:
    rows = TimetableScenario.objects.filter(which).order_by()
    listed: dict[int, tuple[frozenset[str], str]] = {}
    on_boards: dict[int, set[str]] = {}
    for pk, programmes, side, board in rows.values_list(
        "pk", "programs", "gender", "boards__program"
    ):
        listed[pk] = (codes_of(programmes), str(side or "").strip().upper())
        on_boards.setdefault(pk, set()).update(codes_of(board))
    departments = dict(Programme.objects.values_list("code", "department_id")) if listed else {}
    areas = {}
    for pk, (codes, side) in listed.items():
        known = codes and side in SIDES and on_boards[pk] <= codes
        of = {departments.get(code) for code in codes}
        areas[pk] = (
            pairs_of(codes, side) if known and None not in of and len(of) == 1 else frozenset()
        )
    return areas


def _timetables(named: Iterable[Q | None]) -> Place:
    """The area of several timetables together: all of them must be covered. Each is
    named by a filter, so following a board or a job to its timetable costs no query."""
    wanted = [which for which in named if which is not None]
    if not wanted:
        return NOWHERE
    areas = _areas(reduce(or_, wanted))
    if not areas:
        return NOWHERE
    if any(not area for area in areas.values()):
        return Place(thing="timetable")
    return Place(frozenset().union(*areas.values()), thing="timetable")


def timetable(scenario_id: int) -> Place:
    """What this timetable covers now."""
    return _timetables([_named(scenario_id)])


def _whole(value: object) -> int | None:
    """An id as every page reads one: ``int(value)``, or nothing."""
    try:
        number = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 0 < number <= _MAX_ID else None


def body_of(request: HttpRequest) -> dict[str, Any]:
    """The JSON body, or nothing: a page that needs one answers a bad body itself.

    From the bytes, so that UTF-16 and a byte-order mark are read as well: some pages
    take them, and what a page can read this must not miss."""
    try:
        data = json.loads(request.body) if request.body else {}
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _named(value: object) -> Q | None:
    pk = _whole(value)
    return None if pk is None else Q(pk=pk)


def _of_board(value: object) -> Q | None:
    pk = _whole(value)
    if pk is None:
        return None
    return Q(pk__in=DeliveryBoard.objects.filter(pk=pk).values("scenario_id"))


def _of_placement(value: object) -> Q | None:
    pk = _whole(value)
    if pk is None:
        return None
    return Q(pk__in=SectionPlacement.objects.filter(pk=pk).values("board__scenario_id"))


def _of_sections(values: Iterable[object]) -> Q | None:
    """The timetables that own these sections, and every one that places them."""
    ids = {pk for value in values if (pk := _whole(value)) is not None}
    if not ids:
        return None
    owners = TermSection.objects.filter(pk__in=ids, scenario__isnull=False)
    placed = SectionPlacement.objects.filter(term_section_id__in=ids)
    return Q(pk__in=owners.values("scenario_id")) | Q(pk__in=placed.values("board__scenario_id"))


def scenario(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _timetables([_named(kwargs.get("scenario_id"))])


def board(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _timetables([_of_board(kwargs.get("board_id"))])


def placement(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _timetables([_of_placement(kwargs.get("placement_id"))])


def _of_row(model: Any, pk: object) -> Place:
    return _timetables([Q(pk__in=model.objects.filter(pk=pk).values("scenario_id"))])


def repair_job(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _of_row(TimetableRepairJob, kwargs.get("job_id"))


def repair_plan(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _of_row(TimetableRepairGlobalPlan, kwargs.get("plan_id"))


def repair_run(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _of_row(TimetableRepairRun, kwargs.get("run_id"))


def planner_job(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _of_row(PlannerJob, kwargs.get("job_id"))


def scenario_in_query(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _timetables([_named(request.GET.get("scenario_id"))])


def _in(values: dict[str, Any]) -> Place:
    """Every timetable a body or query points at, by whichever id it names."""
    named = [
        _named(values.get("scenario_id")),
        _of_board(values.get("board_id")),
        _of_placement(values.get("placement_id")),
    ]
    sections = [values.get("term_section_id")]
    items = values.get("assignments")
    if isinstance(items, list):
        sections += [item.get("term_section_id") for item in items if isinstance(item, dict)]
    return _timetables([*named, _of_sections(sections)])


def in_body(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _in(body_of(request))


def scenario_and_body(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """The timetable of the address together with any board or section of the body."""
    body = _in(body_of(request))
    named = scenario(request, kwargs)
    if not named.exists or not body.exists:
        return named
    if not named.pairs or not body.pairs:
        return Place(thing="timetable")
    return Place(named.pairs | body.pairs, thing="timetable")


def new_side(body: dict[str, Any]) -> str:
    """The side of a timetable about to be made, "" when the request names none or two.
    The gate and the pages that make one read it here, so they cannot differ."""
    named = {str(body.get(key) or "").strip().upper() for key in ("section", "gender")} - {""}
    side = named.pop() if len(named) == 1 else ""
    return side if side in SIDES else ""


def new_timetable(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """A timetable about to be made: the programmes and side the request asks for."""
    body = body_of(request)
    codes = codes_of(body.get("program") or body.get("programs"))
    side = new_side(body)
    if not side or not one_department(codes):
        return Place(thing="new_timetable")
    return Place(pairs_of(codes, side), thing="new_timetable")


def section_plan(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """The programmes and side of a section plan; none named is every programme."""
    body = body_of(request)
    codes = codes_of(body.get("program"))
    return Place(pairs_of(codes or {"*"}, body.get("section")), thing="section_plan")


def exam_run_areas(run_ids: Iterable[int]) -> dict[int, frozenset[Pair]]:
    """Whom each saved exam timetable covers; nothing for one that cannot say."""
    found: dict[int, set[Pair]] = {run_id: set() for run_id in run_ids}
    rows = ExamRunArea.objects.filter(run_id__in=found)
    for run_id, code, side in rows.values_list("run_id", "programme", "side"):
        found[run_id].add((str(code), str(side)))
    return {run_id: frozenset(pairs) for run_id, pairs in found.items()}


def exam_run_area(run_id: int) -> frozenset[Pair]:
    return exam_run_areas([run_id])[run_id]


def runs_touched(access: Access, ability: str) -> Q:
    """The exam timetables of which this person covers at least a part."""
    if access.is_superuser:
        return Q()
    held = access.area(ability)
    whole = {side for code, side in held if code == ANY_PROGRAMME}
    sides = {side for _, side in held}
    wanted = [Q(areas__side__in=whole), Q(areas__programme=ANY_PROGRAMME, areas__side__in=sides)]
    wanted += [
        Q(areas__side=side, areas__programme__in={code for code, one in held if one == side})
        for side in sides
    ]
    return Q(pk__in=ExamTimetableRun.objects.filter(reduce(or_, wanted)).values("pk"))


def exam_run(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    pk = _whole(kwargs.get("run_id"))
    if pk is None:
        return NOWHERE
    area = exam_run_area(pk)
    if not area and not ExamTimetableRun.objects.filter(pk=pk).exists():
        return NOWHERE
    return Place(area, thing="exam_timetable")


def _as_list(value: object) -> list[object]:
    if value is None or value == "":
        return []
    return [*value] if isinstance(value, list | tuple) else [*str(value).split(",")]


def exam_action_area(body: dict[str, Any]) -> Place:
    """Whom an exam action covers: the programmes and sides it asks for, and the run
    it starts from. An action on a saved run may leave the first out (its scope is
    then the run's own); a new build may not, and the page refuses it."""
    asked_codes, asked_sides = body.get("programs"), body.get("sections")
    started = _whole(body.get("previous_run_id"))
    area: frozenset[Pair] = frozenset()
    exists = False
    if asked_codes is not None or asked_sides is not None:
        codes = codes_of(_as_list(asked_codes)) or {"*"}
        sides = codes_of(_as_list(asked_sides)) or SIDES
        if not sides <= SIDES:
            return Place(thing="exam_timetable")
        area, exists = frozenset((code, side) for code in codes for side in sides), True
    if started is not None and ExamTimetableRun.objects.filter(pk=started).exists():
        before = exam_run_area(started)
        if not before:
            return Place(thing="exam_timetable")
        area, exists = area | before, True
    return Place(area, exists=exists, thing="exam_timetable")


def exam_scope(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return exam_action_area(body_of(request))


def area_rows(pairs: Iterable[Pair]) -> list[list[str]]:
    """An area as a job keeps it."""
    return [list(pair) for pair in sorted(pairs)]


def exam_job_area(area: Iterable[Iterable[object]] | None, run_id: int | None) -> frozenset[Pair]:
    """What a job covers: what it was asked for, and the run it saved as that is now.
    Neither known, or a run that cannot say: nothing, which only a superuser opens."""
    asked = frozenset((str(code), str(side)) for code, side in area or ())
    if run_id is None:
        return asked
    after = exam_run_area(run_id)
    return asked | after if after else frozenset()


def exam_job(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    row = (
        ExamTimetableJob.objects.filter(pk=kwargs["job_id"])
        .values_list("area", "result_run_id")
        .first()
    )
    if row is None:
        return NOWHERE
    return Place(exam_job_area(*row), thing="exam_timetable")


def programme_in_body(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """One programme's own data, for men and women together: electives."""
    codes = codes_of([body_of(request).get("programme")])
    if not codes:
        return NOWHERE
    return Place(pairs_of(codes), thing="programme")
