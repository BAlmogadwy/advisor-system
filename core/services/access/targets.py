"""Which programmes and side a thing covers, always read from its contents.

A label, a name or an id sent by the browser never decides: a board, a section, a
placement, a job or a repair run is followed to the timetable it really belongs to.

An empty area means "cannot say": a timetable without programmes or without a side,
one whose boards name a programme it does not list, one that crosses departments.
Only a superuser opens those (``Grant.covers`` refuses an empty area).

A timetable of several departments whose sections each have one (``ScenarioSectionHome``)
stays the superuser's as a whole. Its ``parts`` are its departments: somebody of one of
them may look at all of it (``routes``, ``part``) and change that department's sections
(``placed_section`` and the finders after it).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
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
    ScenarioSectionBudget,
    ScenarioSectionHome,
    SectionPlacement,
    TermSection,
    TimetableRepairGlobalPlan,
    TimetableRepairJob,
    TimetableRepairRun,
    TimetableScenario,
)
from core.services import course_department
from core.services.access.resolver import ANY_PROGRAMME, SIDES, Access, Pair, pairs_of
from core.services.timetable_flags import is_department_sections_active

_MAX_ID = 2**63 - 1

#: The departments of one timetable by their codes, each with its programmes and side.
Parts = dict[str, frozenset[Pair]]
#: A section by its course and number, as its department is kept.
SectionKey = tuple[str, str]


@dataclass(frozen=True)
class Place:
    """Where a request works. ``exists`` False: there is no such thing, or the
    request does not name one; the page answers that itself."""

    pairs: frozenset[Pair] = frozenset()
    exists: bool = True
    thing: str = "thing"
    #: The departments of a timetable of several, whose ``pairs`` are empty.
    parts: Parts = field(default_factory=dict)
    #: Of one timetable: which.
    timetable_id: int = 0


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


def _listed(which: Q) -> dict[int, frozenset[Pair]]:
    """The programmes and the side each timetable says it is for, whatever their
    departments; nothing for one that says none, or whose boards name another."""
    rows = TimetableScenario.objects.filter(which).order_by()
    listed: dict[int, tuple[frozenset[str], str]] = {}
    on_boards: dict[int, set[str]] = {}
    for pk, programmes, side, board in rows.values_list(
        "pk", "programs", "gender", "boards__program"
    ):
        listed[pk] = (codes_of(programmes), str(side or "").strip().upper())
        on_boards.setdefault(pk, set()).update(codes_of(board))
    return {
        pk: pairs_of(codes, side) if side in SIDES and on_boards[pk] <= codes else frozenset()
        for pk, (codes, side) in listed.items()
    }


def _areas(which: Q) -> dict[int, frozenset[Pair]]:
    listed = _listed(which)
    departments = dict(Programme.objects.values_list("code", "department_id")) if listed else {}
    areas = {}
    for pk, pairs in listed.items():
        of = {departments.get(code) for code, _ in pairs}
        areas[pk] = pairs if None not in of and len(of) == 1 else frozenset()
    return areas


def scenario_parts(scenario_ids: Iterable[int]) -> dict[int, Parts]:
    """The departments of each of these timetables that has several and whose sections each
    have one. Any other timetable is left out, and all of them with
    ``TIMETABLE_DEPARTMENT_SECTIONS`` off, without a query."""
    if not is_department_sections_active():
        return {}
    counted = ScenarioSectionHome.objects.filter(
        scenario_id__in=[pk for pk in scenario_ids if 0 < pk <= _MAX_ID]
    )
    listed = _listed(Q(pk__in=counted.values("scenario_id")))
    home = course_department.homes() if listed else {}
    found: dict[int, Parts] = {}
    for pk, pairs in listed.items():
        parts: dict[str, set[Pair]] = {}
        for code, side in pairs:
            parts.setdefault(home.get(code, ""), set()).add((code, side))
        if "" not in parts and len(parts) > 1:
            found[pk] = {code: frozenset(own) for code, own in sorted(parts.items())}
    return found


def _timetables(named: Iterable[Q | None]) -> Place:
    """The area of several timetables together: all of them must be covered. Each is
    named by a filter, so following a board or a job to its timetable costs no query."""
    wanted = [which for which in named if which is not None]
    if not wanted:
        return NOWHERE
    areas = _areas(reduce(or_, wanted))
    if not areas:
        return NOWHERE
    if len(areas) == 1:
        return next(iter(_places(areas).values()))
    if any(not area for area in areas.values()):
        return Place(thing="timetable")
    return Place(frozenset().union(*areas.values()), thing="timetable")


def _places(areas: dict[int, frozenset[Pair]]) -> dict[int, Place]:
    parts = scenario_parts(pk for pk, area in areas.items() if not area)
    return {
        pk: Place(area, thing="timetable", parts=parts.get(pk, {}), timetable_id=pk)
        for pk, area in areas.items()
    }


def scenario_places(scenario_ids: Iterable[int]) -> dict[int, Place]:
    """What each of these timetables covers now."""
    return _places(scenario_areas(scenario_ids))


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


def _sections_in(values: dict[str, Any]) -> list[object]:
    """The ids of the sections a body names, as they were sent."""
    items = values.get("assignments")
    several = items if isinstance(items, list) else []
    named = [values, *(item for item in several if isinstance(item, dict))]
    return [one["term_section_id"] for one in named if one.get("term_section_id") is not None]


def _in(values: dict[str, Any]) -> Place:
    """Every timetable a body or query points at, by whichever id it names."""
    named = [
        _named(values.get("scenario_id")),
        _of_board(values.get("board_id")),
        _of_placement(values.get("placement_id")),
    ]
    return _timetables([*named, _of_sections(_sections_in(values))])


def in_body(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    return _in(body_of(request))


# ── One section of a timetable of several departments ──
#
# Each finder below is one of those above for any other timetable. In one of several
# departments, a change of single sections is a matter of the departments they are of.


def _of_departments(joint: Place, sections: Iterable[SectionKey | None]) -> Place:
    """The departments of these sections. One without a department, or not of this
    timetable (None), leaves the change to the superuser."""
    from core.services.section_home_plan import section_homes

    homes, wanted = section_homes(joint.timetable_id), set(sections)
    areas = [joint.parts.get(homes.get(one, "") if one else "") for one in wanted]
    known = [area for area in areas if area]
    if len(known) < len(wanted):
        return Place(thing="section")
    return Place(frozenset().union(*known), thing="section")


def _keys(joint: Place, section_ids: Iterable[object]) -> list[SectionKey | None]:
    from core.services.timetable_section_capacity import section_capacity_key

    ids = [_whole(value) for value in section_ids]
    owned = TermSection.objects.filter(
        pk__in=[pk for pk in ids if pk is not None], scenario_id=joint.timetable_id
    )
    found = {section.pk: section_capacity_key(section) for section in owned}
    return [found.get(pk) if pk is not None else None for pk in ids]


def placed_section(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """The section of the class in the address."""
    place = placement(request, kwargs)
    if not place.parts:
        return place
    row = SectionPlacement.objects.filter(pk=kwargs["placement_id"])  # `placement` found it
    return _of_departments(place, _keys(place, row.values_list("term_section_id", flat=True)))


def sections_in_body(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """Every section the body names."""
    body = body_of(request)
    place = _in(body)
    return _of_departments(place, _keys(place, _sections_in(body))) if place.parts else place


def planned_of(body: dict[str, Any]) -> tuple[str, str, str]:
    """The course code, course key and number of the planned section a body places. The
    gate and the page read it here, so they cannot differ."""
    code = str(body.get("course_code", "")).strip().upper()
    key = str(body.get("course_key") or code).strip().upper()
    return code, key, str(body.get("section_label", "")).strip().upper()


def planned_section(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """The planned section the body places. The code it sends must be the course's own:
    the new section would be stored under it."""
    body = body_of(request)
    place = _in(body)
    if not place.parts:
        return place
    code, key, label = planned_of(body)
    own_code = {
        str(course_key or course_code).upper(): str(course_code).upper()
        for course_key, course_code in ScenarioSectionBudget.objects.filter(
            scenario_id=place.timetable_id
        ).values_list("course_key", "course_code")
    }.get(key)
    return _of_departments(place, [(key, label) if code and own_code == code else None])


def department_of(body: dict[str, Any]) -> str:
    """The department a body asks more sections for; the page reads it here too."""
    return str(body.get("department") or "").strip().upper()


def more_sections(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """More sections of a course, for the department the body names."""
    place = scenario(request, kwargs)
    if not place.parts:
        return place
    own = place.parts.get(department_of(body_of(request)), frozenset())
    return Place(own, thing="section")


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
    """One programme's own data, for men and women together: the catalogue of its electives."""
    return _list_of(body_of(request).get("programme"), "")


def programme_and_side_in_body(request: HttpRequest, kwargs: dict[str, Any]) -> Place:
    """One programme's own data of one side: the electives of a term. Both, when it names none."""
    body = body_of(request)
    return _list_of(body.get("programme"), body.get("section"))


def _list_of(programme: object, side: object) -> Place:
    codes = codes_of([programme])
    return Place(pairs_of(codes, side), thing="programme") if codes else NOWHERE
