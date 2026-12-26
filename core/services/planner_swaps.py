"""What a student could change in the sections they hold, so that a course left out fits.

ONE ANSWER for the planners and the advisor chat, from the one search of `section_swaps`. Each of
them has a student's registered rows, the sections on offer and a timetable with a course missing.
This module reads those into rows, asks, and says what came of it in plain data. The words belong
to the screens.

IT ONLY SUGGESTS. Nothing here writes or asks the student anything. A section named here is open
to the student and leaves the rest of the timetable as it is. Whether it has a seat is not said:
only the portal knows.

WHAT IS ASKED ABOUT. A course that a change of section can help: the sections it may use all meet
something. One that has no section, waits for another course or would go over the hours is not in
the answer, because no change of section would let it in.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from core.services.class_week import Facts, Section, facts_of, read_meetings
from core.services.course_identity import (
    SharedCodes,
    programme_course_names,
    registrar_course_name,
)
from core.services.section_swaps import (
    Change,
    Row,
    Steps,
    Way,
    fewest_changes,
    make_room,
    registered,
    week_after,
)
from core.services.student_helpers import normalize_code
from core.services.student_plan import online_meetings
from core.services.timetable_course_exclusion import stays_with_its_supervisor

#: How much of a search one reply may take, over all its courses, and how much of that one course.
#: The most that a search has taken for a real student is 155.
STEPS = 200_000
STEPS_OF_ONE = 20_000


@dataclass(frozen=True)
class Suggestion:
    """What would let some courses into a week that has no place for them."""

    #: One course that was left out, or those that have to be in the timetable together.
    courses: tuple[str, ...]
    #: The best one first. None at all: no change of so few sections makes room.
    ways: tuple[Way[Section], ...]
    #: For each way, which of the other courses left out fit in its week as well.
    also: tuple[tuple[str, ...], ...]
    #: Only then does no way mean that there is none (`section_swaps.Answer`).
    complete: bool


def suggest(
    week: Iterable[Row[Section]],
    left_out: Iterable[Sequence[Row[Section]]],
    *,
    now: Facts | None = None,
    hours: Mapping[str, int] | None = None,
    room: int | None = None,
    steps: Steps | None = None,
) -> list[Suggestion]:
    """What would let each of these into the week, where a change of section is what it takes.

    Every one of ``left_out`` is a course, or several that only count together. ``now`` is what
    the week asks before a change, where a course left out is not in it although the student is.
    ``room`` is how many hours the week has left, None where nobody limits them.

    Of a course the student holds in two sections nothing is said. A build has one section for a
    course, and half of this one is no place in it.
    """
    week = tuple(week)
    groups = [group for group in map(tuple, left_out) if not any(map(_in_two, group))]
    whole = steps or Steps(STEPS)

    def within(rows: Iterable[Row[Section]]) -> bool:
        return room is None or sum((hours or {}).get(row.course, 0) for row in rows) <= room

    def offered(row: Row[Section]) -> bool:
        return any(section.readable for section in (*row.free, *row.change))

    found = []
    for group in groups:
        if not within(group) or not all(map(offered, group)):
            continue
        steps = whole.share(STEPS_OF_ONE)
        answer = fewest_changes(group, week, now=now, steps=steps)
        if answer.fits:
            continue
        also = []
        for way in answer.ways:
            after = week_after((*week, *group), way)
            beside: list[Row[Section]] = []
            for other in groups:
                if other is group or not within((*group, *beside, *other)):
                    continue
                if next(make_room((*beside, *other), after, most=0, steps=steps), None):
                    beside += other
            also.append(tuple(row.course for row in beside))
        courses = tuple(row.course for row in group)
        found.append(Suggestion(courses, answer.ways, tuple(also), answer.complete))
    return found


def _in_two(row: Row[Section]) -> bool:
    """Whether the student is in two sections of the course, a lecture and its lab."""
    return len(row.here) > 1


# ---------------------------------------------------------------------------
# Reading what a planner has
# ---------------------------------------------------------------------------


def held_sections(rows: Iterable[Mapping[str, Any]]) -> dict[str, tuple[Section, ...]]:
    """The sections of a student's timetable by course, from its rows, one for each class.

    A course with no section on file is not here: nothing is known of its times.
    """
    classes: dict[tuple[str, int], list[tuple[Any, Any, Any, bool]]] = {}
    labels: dict[int, str] = {}
    for row in rows:
        course = normalize_code(row.get("course_key") or row.get("course_code") or "")
        if not course or not row.get("term_section_id"):
            continue
        section_id = int(row["term_section_id"])
        labels[section_id] = str(row.get("section") or "").strip()
        classes.setdefault((course, section_id), []).append(
            (row.get("day"), row.get("start_time"), row.get("end_time"), bool(row.get("online")))
        )
    found: dict[str, tuple[Section, ...]] = {}
    for (course, section_id), own in classes.items():
        section = Section(section_id, course, labels[section_id], *read_meetings(own))
        found[course] = (*found.get(course, ()), section)
    return found


def catalogue_sections(
    course: str, options: Iterable[Mapping[str, Any]], online: Collection[tuple[int, str, str]]
) -> tuple[Section, ...]:
    """The sections of a course as the builder's catalogue has them. ``online`` is what
    `student_plan.online_meetings` says of them."""
    found = []
    for option in options:
        section_id = int(option.get("term_section_id") or 0)
        meetings, complete = read_meetings(
            (m.day, m.start, m.end, (section_id, str(m.day).upper()[:3], m.start) in online)
            for m in option.get("meetings") or []
        )
        complete = complete and not option.get("meeting_issue_codes")
        label = str(option.get("section") or "").strip()
        found.append(Section(section_id, course, label, meetings, complete))
    return tuple(found)


def same_course_only(
    catalogue: Mapping[str, Sequence[Mapping[str, Any]]], names: Mapping[str, object]
) -> dict[str, list[Mapping[str, Any]]]:
    """The catalogue without the sections that only share their code with the course the student
    is in. Two courses can have one code, and the registrar's name tells them apart."""
    shared = SharedCodes(catalogue)
    return {
        course: [
            option
            for option in options
            if course not in shared
            or registrar_course_name(option.get("course_name"))
            == registrar_course_name(names.get(course))
        ]
        for course, options in catalogue.items()
    }


def registered_week(
    kept: Iterable[Mapping[str, Any]],
    open_to_held: Mapping[str, Sequence[Mapping[str, Any]]],
    program: str,
    *,
    online: Collection[tuple[int, str, str]],
    held_ids: Collection[int] = (),
) -> dict[str, Row[Section]]:
    """The courses a student holds, each with the sections it could change to.

    ``kept`` are the rows of their timetable, and ``open_to_held`` all the sections of those
    courses that are open to them. A course they hold that is no row of ``kept`` has its own
    sections among ``held_ids``.

    A project or training stays, whether it is the registrar or the student's plan that names it
    so.
    """
    kept = list(kept)
    held = held_sections(kept)
    names = {normalize_code(row.get("course_key")): row.get("course_name") for row in kept}
    for course, options in open_to_held.items():
        own = [option for option in options if int(option["term_section_id"]) in held_ids]
        if own:
            held[course] = catalogue_sections(course, own, online)
            names[course] = own[0].get("course_name")
    elsewhere = same_course_only(open_to_held, names)
    in_plan = programme_course_names(program, held) if held else {}
    return {
        course: registered(
            course,
            here,
            catalogue_sections(course, elsewhere.get(course, ()), online),
            tied=stays_with_its_supervisor([names.get(course), in_plan.get(course)]),
        )
        for course, here in held.items()
    }


def _online(*catalogues: Mapping[str, Sequence[Mapping[str, Any]]]) -> set[tuple[int, str, str]]:
    return online_meetings(
        {
            int(option["term_section_id"])
            for catalogue in catalogues
            for options in catalogue.values()
            for option in options
        }
    )


# ---------------------------------------------------------------------------
# Beside the week a student holds
# ---------------------------------------------------------------------------


def for_courses(
    asked: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    kept: Sequence[Mapping[str, Any]],
    open_to_held: Mapping[str, Sequence[Mapping[str, Any]]],
    program: str,
) -> dict[str, dict[str, Any]]:
    """What could change so that a course fits the week a student holds, for each course by itself.

    ``asked`` are the sections of each that they may use. One that fits as the week is, or has no
    section with known times, is not in the answer. A course they hold is asked about for its
    other sections, and it is not in its own way.
    """
    online = _online(asked, open_to_held)
    rows = registered_week(kept, open_to_held, program, online=online)
    steps = Steps(STEPS)
    found = {}
    for course, options in asked.items():
        own = rows.get(course)
        wanted = (
            replace(own, free=own.change, change=())
            if own
            else Row(course, free=catalogue_sections(course, options, online))
        )
        week = [row for code, row in rows.items() if code != course]
        for suggestion in as_data(suggest(week, [[wanted]], steps=steps)):
            found[course] = {name: suggestion[name] for name in ("complete", "ways")}
    return found


# ---------------------------------------------------------------------------
# Beside the timetables of a build
# ---------------------------------------------------------------------------


def for_build(
    options: Sequence[dict[str, Any]],
    *,
    shortlist: Iterable[Mapping[str, Any]],
    usable: Mapping[str, Sequence[Mapping[str, Any]]],
    kept: Sequence[Mapping[str, Any]],
    held_ids: Collection[int],
    open_to_held: Mapping[str, Sequence[Mapping[str, Any]]],
    program: str,
    hours: Mapping[str, int],
    room: int | None,
) -> list[dict[str, Any]]:
    """What could change so that a build leaves out less (`planner_builder.build_plans`).

    Every option is given its own ``swap_suggestions``: what makes room in one week does not in
    another. One that places fewer courses than another is asked only about those that no option
    has. For each of the others there is an option, and nobody has to change anything for it.
    Returned are those of the best option.

    Where there is no option at all they are about what kept the build from one: the required
    courses together, or else each course by itself, beside what the student holds.

    ``usable`` are the sections the build could choose from, and with them any it had to leave
    aside because their times are unknown. ``kept`` are the registered rows it worked around.
    Where registered courses are rows of the shortlist instead, ``held_ids`` are their sections.
    ``open_to_held`` are all the sections of the registered courses, of unknown times too.
    """
    online = _online(usable, open_to_held)
    rows = registered_week(kept, open_to_held, program, online=online, held_ids=held_ids)
    keeps = tuple(held_sections(kept))
    asked: dict[str, Row[Section]] = {}
    required: list[str] = []
    for item in shortlist:
        course = normalize_code(item.get("course_code"))
        if item.get("must_take"):
            required.append(course)
        if str(item.get("status", "Eligible")) == "Eligible":
            allowed = catalogue_sections(course, usable.get(course, ()), online)
            asked[course] = _asked(course, allowed, rows.get(course))
    kept_rows = [rows[course] for course in keeps]
    steps = Steps(STEPS)

    if options:
        weeks = [
            {normalize_code(m["course_key"]): int(m["term_section_id"]) for m in option["mappings"]}
            for option in options
        ]
        somewhere = set(keeps).union(*weeks)
        most = max(option["scheduled"] for option in options)
        found: dict[frozenset[int], list[dict[str, Any]]] = {}
        # The fullest first: its answer is the reply's own, and all of them share the steps.
        for option, placed in sorted(
            zip(options, weeks, strict=True), key=lambda one: -one[0]["scheduled"]
        ):
            week = frozenset(placed.values())
            if week not in found:
                own = [*kept_rows, *(_in(asked[c], section) for c, section in placed.items())]
                had = {*keeps, *placed} if option["scheduled"] == most else somewhere
                found[week] = as_data(
                    suggest(
                        own,
                        [[_wanted(row)] for course, row in asked.items() if course not in had],
                        now=facts_of(section for row in own for section in row.here),
                        hours=hours,
                        room=_left(room, hours, placed),
                        steps=steps,
                    )
                )
            option["swap_suggestions"] = found[week]
        return next(iter(found.values()))

    if any(course not in asked for course in required):
        return []  # One of them waits for another course, and no timetable has it.
    # A course held in two sections stays in both, so the others are placed around it.
    standing = [Row(course, asked[course].here) for course in required if _in_two(asked[course])]
    together: list[Row[Section]] = []
    for course in required:
        row = asked[course]
        if not _in_two(row):
            stands = row.here and not any(row.busy & other.busy for other in standing)
            (standing if stands else together).append(row)
    if required:
        groups = [together] if together else []
    else:
        groups = [[row] for course, row in asked.items() if course not in keeps]
    return as_data(
        suggest(
            [*kept_rows, *standing],
            [[_wanted(row) for row in group] for group in groups],
            hours=hours,
            room=_left(room, hours, [row.course for row in standing]),
            steps=steps,
        )
    )


def _asked(course: str, allowed: tuple[Section, ...], held: Row[Section] | None) -> Row[Section]:
    """A course of the shortlist. ``held`` is its row where the student is registered in it.

    One that may only stay where it is asks for a change like any registered course. One that was
    given other sections goes where it was allowed to and nowhere else. A plan names one section
    of a course, also where the student is in two, so one that is named stands for both.
    """
    if held is None:
        return Row(course, free=allowed)
    own, open_to_it = {s.id for s in held.here}, {s.id for s in allowed}
    if own == open_to_it:
        return held
    return Row(course, held.here if own & open_to_it else (), free=allowed)


def _in(row: Row[Section], section_id: int) -> Row[Section]:
    """The course where a timetable has it. One that is held in two sections is in both of them,
    or in the one it was given instead, and stays there."""
    if _in_two(row) and any(s.id == section_id for s in row.here):
        return Row(row.course, row.here)
    placed = tuple(s for s in (*row.free, *row.here) if s.id == section_id)[:1]
    return Row(row.course, placed) if _in_two(row) else replace(row, here=placed)


def _wanted(row: Row[Section]) -> Row[Section]:
    """The course as one that is to be placed: where the student is in it is no change."""
    return replace(row, free=(*row.here, *(s for s in row.free if s not in row.here)))


def _left(room: int | None, hours: Mapping[str, int], placed: Iterable[str]) -> int | None:
    return None if room is None else room - sum(hours.get(course, 0) for course in placed)


# ---------------------------------------------------------------------------
# As plain data
# ---------------------------------------------------------------------------


def as_data(suggestions: Iterable[Suggestion]) -> list[dict[str, Any]]:
    """Suggestions in a reply. Their classes are written like those of a build's options."""
    return [
        {
            "course_codes": list(suggestion.courses),
            "complete": suggestion.complete,
            "ways": [
                {
                    # Where the courses asked about go. One that is held is among the changes.
                    "places": [_place(c) for c in way.changes if c.old is None],
                    "changes": [_from_to(c) for c in way.switches],
                    "moved": [_from_to(c) for c in way.moved],
                    "now": way.now.row,
                    "after": way.after.row,
                    "also": list(also),
                }
                for way, also in zip(suggestion.ways, suggestion.also, strict=True)
            ],
        }
        for suggestion in suggestions
    ]


def _place(change: Change[Section]) -> dict[str, Any]:
    return {
        "course_code": change.course,
        "section": change.new.label,
        "term_section_id": change.new.id,
        "meetings": [
            {
                "day": row["day"],
                "start_time": row["start"],
                "end_time": row["end"],
                "online": row["online"],
            }
            for row in change.new.times
        ],
        "same_times": [{"section": s.label, "term_section_id": s.id} for s in change.same_times],
    }


def _from_to(change: Change[Section]) -> dict[str, Any]:
    old = change.old
    return {
        **_place(change),
        "from_section": old.label if old else "",
        "from_term_section_id": old.id if old else None,
    }
