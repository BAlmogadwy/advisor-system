"""The lab of a course stands at the hour of its lectures (``_generate_meeting_options``),
with the same-time rule.

A new timetable has seven lecture times (10:30 and 10:50 are one class time, 14:30 and 14:45
too) and five for labs. Without the rule the generator takes the lab at the same PLACE of its
own grid: lectures at 10:50 have their lab at 13:00, those at 13:00 at 14:45, and the last two at
09:00. There it must stay so. No two sections of a course may meet then, and with every lab at the
hour of its lectures only five sections of a course would have a time.
"""

from __future__ import annotations

import itertools

import pytest

from core.services import timetable_autoplace, timetable_workspace
from core.services.timetable_autoplace import (
    DEFAULT_LAB_SLOTS,
    DEFAULT_SLOTS,
    _generate_meeting_options,
    _score_option,
)
from core.services.timetable_pattern_catalog import build_canonical_pattern_catalog
from tests.one_teacher_support import FLAG_ON
from tests.test_timetable_workspace_room_availability import _workspace

#: The class times of the saved timetables: as many for labs as for lectures.
EQUAL = [
    [{"label": start, "start": start, "end": end} for start, end in times]
    for times in (
        (("09:00", "10:15"), ("10:50", "12:05"), ("13:00", "14:15"), ("14:45", "16:00")),
        (("09:00", "10:40"), ("10:45", "12:25"), ("13:00", "14:40"), ("14:45", "16:25")),
    )
]
LAB_OF = {
    "09:00": "09:00",
    "10:30": "10:45",
    "10:50": "10:45",
    "13:00": "13:00",
    "14:30": "14:45",
    "14:45": "14:45",
    "16:00": "16:30",
}


@pytest.fixture(autouse=True)
def rule_on(settings):
    for name, value in {**FLAG_ON, "TIMETABLE_SAME_TIME_TEACHERS": True}.items():
        setattr(settings, name, value)
    return settings


def _hours(option: list[dict], labs=DEFAULT_LAB_SLOTS) -> tuple[tuple[str, ...], str]:
    """When the lectures of a week start, and when its lab does."""
    lab = next(m for m in option if m["end"] in {s["end"] for s in labs})
    return tuple(m["start"] for m in option if m is not lab), lab["start"]


def _more_hours(lectures: tuple[str, ...], lab: str, lab_of: dict[str, str] = LAB_OF) -> int:
    """How many class times the week has beside its first one."""
    return len(set(lectures)) + (lab not in {lab_of[start] for start in lectures}) - 1


def test_the_lab_is_at_the_hour_of_its_lectures() -> None:
    weeks = _generate_meeting_options([75, 75, 100], DEFAULT_SLOTS, DEFAULT_LAB_SLOTS)
    hours = {_hours(week) for week in weeks}
    assert hours == {((start, start), lab) for start, lab in LAB_OF.items()}
    # Ten choices of three days and the lab on any of them.
    days = {(tuple(m["day"] for m in week), _hours(week)[1], _hours(week)[0]) for week in weeks}
    assert len({(on, hour) for on, _lab, hour in days}) == 10 * len(LAB_OF)
    for week in weeks:
        assert _score_option(week, [], {}, set(), my_code="X")[4] == 0


def test_the_improvement_searches_have_the_same_weeks() -> None:
    catalog = build_canonical_pattern_catalog(
        [
            {
                "course_code": "CS112",
                "durations": [75, 75, 100],
                "has_lab": True,
                "allow_permutations": True,
            }
        ],
        slot_config=DEFAULT_SLOTS,
        lab_slot_config=DEFAULT_LAB_SLOTS,
    )
    (patterns,) = catalog.values()
    clock = {
        int(a[:2]) * 60 + int(a[3:]): (int(b[:2]) * 60 + int(b[3:])) for a, b in LAB_OF.items()
    }
    seen = set()
    for pattern in patterns:
        (lab,) = [m for m in pattern.meetings if m.end_min - m.start_min == 100]
        lectures = {m.start_min for m in pattern.meetings if m is not lab}
        assert len(lectures) == 1
        assert clock[min(lectures)] == lab.start_min
        seen |= lectures
    assert seen == set(clock)


@pytest.mark.parametrize("blocked", [(), (("TUE", "13:00"),), (("TUE", "09:00"), ("SUN", "10:45"))])
@pytest.mark.parametrize("pattern", [[75, 75, 100], [75, 75], [100, 100], [75]])
def test_grids_of_the_same_times_give_the_same_weeks_as_before(pattern, blocked) -> None:
    """The place in the grid is right there: every week, its order and its keys stay."""
    lectures, labs = EQUAL
    shut = [{"day": day, "start": start} for day, start in blocked]
    made = _generate_meeting_options(pattern, lectures, labs, shut)
    assert made == _by_place(pattern, lectures, labs, set(blocked))


@pytest.mark.parametrize("blocked", [(), (("THU", "09:00"), ("THU", "10:45"), ("TUE", "10:50"))])
@pytest.mark.parametrize("pattern", [[75, 75, 100], [100, 100], [75]])
@pytest.mark.parametrize(
    "off", ["TIMETABLE_SAME_TIME_TEACHERS", "TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED"]
)
def test_without_the_rule_a_lab_keeps_its_place_in_the_list(rule_on, off, pattern, blocked) -> None:
    """Every week, its order and its keys, with the class times of a new timetable too. The
    rule is off as well while a switch it needs is off."""
    setattr(rule_on, off, False)
    labs = [slot for slot in DEFAULT_LAB_SLOTS if not slot.get("online_only")]
    shut = [{"day": day, "start": start} for day, start in blocked]
    made = _generate_meeting_options(pattern, DEFAULT_SLOTS, DEFAULT_LAB_SLOTS, shut)
    assert made == _by_place(pattern, DEFAULT_SLOTS, labs, set(blocked))
    everything = _generate_meeting_options(pattern, DEFAULT_SLOTS, DEFAULT_LAB_SLOTS, complete=True)
    assert not [meeting for week in everything for meeting in week if "hour_idx" in meeting]


@pytest.mark.parametrize(("on", "most"), [(True, 5), (False, 7)])
def test_how_many_sections_of_a_course_fit_side_by_side(rule_on, on, most) -> None:
    """Why the rule decides it: this many weeks of a course with a lab have no hour in
    common. With the rule sections of different teachers may have one."""
    from ortools.sat.python import cp_model

    rule_on.TIMETABLE_SAME_TIME_TEACHERS = on
    weeks = _generate_meeting_options([75, 75, 100], DEFAULT_SLOTS, DEFAULT_LAB_SLOTS)

    def cells(week) -> set[tuple[str, int]]:
        clock = [
            (m["day"], *(int(t[:2]) * 60 + int(t[3:]) for t in (m["start"], m["end"])))
            for m in week
        ]
        return {(day, at) for day, start, end in clock for at in range(start, end, 5)}

    model = cp_model.CpModel()
    chosen = {cell: [] for week in weeks for cell in cells(week)}
    picks = [model.new_bool_var("") for _ in weeks]
    for week, pick in zip(weeks, picks, strict=True):
        for cell in cells(week):
            chosen[cell].append(pick)
    for at_once in chosen.values():
        model.add_at_most_one(at_once)
    model.maximize(sum(picks))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    assert solver.solve(model) == cp_model.OPTIMAL
    assert solver.objective_value == most


def _by_place(pattern, lectures, labs, blocked) -> list[list[dict]]:
    """The generator without the rule: the same place in both grids, else the first open cell."""
    days = ("SUN", "MON", "TUE", "WED", "THU")
    combos = sorted(
        itertools.combinations(days, len(pattern)),
        key=lambda on: sum(days.index(b) - days.index(a) == 1 for a, b in itertools.pairwise(on)),
    )
    out = []
    for lengths in dict.fromkeys(itertools.permutations(pattern)):
        grids = [labs if length > 75 else lectures for length in lengths]
        for on in combos:
            for place in range(len(grids[0])):
                week = []
                for day, grid in zip(on, grids, strict=True):
                    open_at = [i for i, s in enumerate(grid) if (day, s["start"]) not in blocked]
                    at = place if place in open_at else open_at[0]
                    slot = grid[at]
                    week.append(
                        {"day": day, "start": slot["start"], "end": slot["end"], "slot_idx": at}
                    )
                out.append(week)
    return out


def test_a_lab_at_another_hour_counts_as_one() -> None:
    """With the lab's hour shut it takes the first open cell of its day, as before, and the
    score knows that the week has two hours: 13:00 is the lab at the third place, and the
    lectures at the third place are those of 10:50."""
    shut = [{"day": "THU", "start": start} for start in ("09:00", "10:45")]
    weeks = _generate_meeting_options([75, 75, 100], DEFAULT_SLOTS, DEFAULT_LAB_SLOTS, shut)
    (week,) = [
        week
        for week in weeks
        if [m["day"] for m in week] == ["SUN", "TUE", "THU"]
        and _hours(week) == (("10:50", "10:50"), "13:00")
        and week[2]["start"] == "13:00"
        and week[2]["end"] == "14:40"
    ]
    assert week[2]["slot_idx"] == week[0]["slot_idx"] == 2
    assert _score_option(week, [], {}, set(), my_code="X")[4] == 1


@pytest.mark.parametrize("grids", [(DEFAULT_SLOTS, DEFAULT_LAB_SLOTS), EQUAL])
def test_every_legal_week_of_a_teacher_with_rules_counts_its_hours_by_the_clock(grids) -> None:
    """The full list of weeks (``complete``) has every mix of class times. Each lecture time
    counts, and a lab only where it stands at the time of no lecture."""
    lectures, labs = grids[0], [slot for slot in grids[1] if not slot.get("online_only")]
    lab_of = LAB_OF
    if grids is EQUAL:
        lab_of = {a["start"]: b["start"] for a, b in zip(lectures, labs, strict=True)}
    weeks = _generate_meeting_options([75, 75, 100], lectures, labs, complete=True)
    assert len(weeks) == 30 * len(lectures) ** 2 * len(labs)
    seen = set()
    for week in weeks:
        expected = _more_hours(*_hours(week, labs), lab_of)
        assert _score_option(week, [], {}, set(), my_code="X")[4] == expected, week
        seen.add(expected)
    assert seen == {0, 1, 2}


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("shut", "seen"), [((), {0}), (("THU 09:00", "THU 10:45", "TUE 10:50"), {0, 1, 2})]
)
def test_the_list_for_a_section_added_by_hand_judges_the_hour_by_the_clock(
    monkeypatch, shut, seen
) -> None:
    """Each class time more costs a week 25 points and says "Mixed slot pattern"; a lab at its
    lectures' hour is none."""
    _scenario, board, _other = _workspace()
    blocked = [dict(zip(("day", "start"), cell.split(), strict=True)) for cell in shut]
    monkeypatch.setattr(
        timetable_autoplace,
        "generate_meeting_options",
        lambda pattern, slots, labs: _generate_meeting_options(pattern, slots, labs, blocked),
    )
    listed = timetable_workspace.preview_planned_section_slot_candidates(
        board.id, course_code="AI401", course_key="AI401", credit_hours=4, limit=500
    )["candidates"]
    assert len(listed) == 190
    for week in listed:
        more = _more_hours(*_hours(week["meetings"]))
        assert week["pattern_quality"]["slot_consistency_penalty"] == 25 * more, week["meetings"]
        said = "pattern_consistency" in {reason["kind"] for reason in week["ranking_reasons"]}
        assert said == bool(more)
    assert {_more_hours(*_hours(week["meetings"])) for week in listed} == seen


def test_a_timetable_without_lab_times_still_has_its_weeks_of_lectures() -> None:
    online = [slot for slot in DEFAULT_LAB_SLOTS if slot.get("online_only")]
    assert online  # the placers skip these, so no lab time is left
    assert _generate_meeting_options([75, 75], DEFAULT_SLOTS, online) == (
        _generate_meeting_options([75, 75], DEFAULT_SLOTS, DEFAULT_LAB_SLOTS)
    )
    assert _generate_meeting_options([75, 75, 100], DEFAULT_SLOTS, online) == []


def test_with_every_lab_time_shut_no_week_is_made() -> None:
    """Every lab time shut on every day: no week, as before."""
    shut = [
        {"day": day, "start": slot["start"]}
        for day in ("SUN", "MON", "TUE", "WED", "THU")
        for slot in DEFAULT_LAB_SLOTS
    ]
    assert not [
        week
        for week in _generate_meeting_options([75, 75, 100], DEFAULT_SLOTS, DEFAULT_LAB_SLOTS, shut)
        if any(m["end"] == slot["end"] for m in week for slot in DEFAULT_LAB_SLOTS)
    ]
