"""A placed section asks only WHETHER its teacher has a legal week, not for all of them.

``section_teacher_assignment._with_availability`` writes a teacher's teaching-time
rules into the slots. For a section not placed yet it needs the teacher's complete
legal set; for a placed one only "no legal week at all" is written, so
``_Static.has_teacher_option`` (``timetable_autoplace.availability_has_option``)
stops at the first legal week. Listing them all made every display read of a
scenario with ruled teachers about a second slower, and a board opens with several.

Pinned here: the question has the very answer the complete list gives, the slots are
those the lists give, and a display read of a placed board lists nothing and stops at
the first week it finds (counted in calls and weeks, never in seconds).
"""

from __future__ import annotations

import random

import pytest

from core.services import section_teacher_assignment as sta
from core.services import timetable_autoplace as autoplace
from core.services import timetable_instructor_availability as helper
from core.services.instructor_availability import (
    EMPTY_AVAILABILITY,
    KIND_AVAILABLE_ONLY,
    KIND_UNAVAILABLE,
)
from tests import one_teacher_support as ots
from tests._instructor_availability_fixture import ALL_DAYS, AVAILABILITY_FLAGS, rule
from tests.test_instructor_availability_engine import _av, _ruled_board

TEACHER = 7
#: (display code, credit hours, weekly shape): every pattern the generator knows,
#: and the meeting-policy course with its own bundles.
COURSES = (
    ("CS101", 1, ""),
    ("CS102", 2, ""),
    ("CS103", 3, ""),
    ("CS104", 4, ""),
    ("CS105", 3, "2x100"),
    ("ENG101", 0, ""),
)
SHORT_LECTURES = [
    {"label": "1", "start": "08:00", "end": "09:15"},
    {"label": "2", "start": "13:00", "end": "14:15"},
]
SHORT_LABS = [
    {"label": "L1", "start": "09:00", "end": "10:40"},
    {"label": "Online", "start": "17:40", "end": "19:20", "online_only": True},
]
GRIDS = (
    (autoplace.DEFAULT_SLOTS, autoplace.DEFAULT_LAB_SLOTS, []),
    (SHORT_LECTURES, SHORT_LABS, []),
    (
        autoplace.DEFAULT_SLOTS,
        autoplace.DEFAULT_LAB_SLOTS,
        [
            {"day": day, "start": start, "end": end}
            for day in ("SUN", "TUE", "WED")
            for start, end in (("09:00", "10:15"), ("09:00", "10:40"), ("13:00", "14:40"))
        ],
    ),
)


@pytest.fixture
def av_on(settings):
    for name, value in AVAILABILITY_FLAGS.items():
        setattr(settings, name, value)
    return settings


def _random_rules(rng: random.Random):
    """One to three rules of teacher 7: whole days, half days or single windows."""
    rows = []
    for _ in range(rng.randint(1, 3)):
        kind = rng.choice((KIND_UNAVAILABLE, KIND_AVAILABLE_ONLY))
        days = tuple(rng.sample(ALL_DAYS, rng.randint(1, 5)))
        start, end = rng.choice(
            ((0, 1440), (0, 780), (780, 1440), (540, 640), (780, 885), (1140, 1440))
        )
        rows.append((TEACHER, kind, days, start, end))
    return _av(*rows)


def _ask(availability, course, grid):
    """(does any option exist, the complete list) for one course on one grid."""
    code, credit, shape = course
    lectures, labs, blocked = grid
    args = (availability, (TEACHER,), code, credit, lectures, labs, blocked)
    named = {"course_key": code, "meeting_pattern": shape}
    bundles = autoplace.generate_course_meeting_options(
        code, credit, lectures, labs, blocked, **named
    )
    listed = autoplace.availability_complete_options(*args, course_options=bundles, **named)
    return autoplace.availability_has_option(*args, **named), listed


@pytest.mark.parametrize("course", COURSES, ids=lambda c: f"{c[0]}-{c[2] or 'standard'}")
def test_the_question_has_the_answer_the_complete_list_gives(course) -> None:
    rng = random.Random(f"has option {course}")
    answers = set()
    for number in range(120):
        found, listed = _ask(_random_rules(rng), course, GRIDS[number % len(GRIDS)])
        assert found is bool(listed), (course, number)
        answers.add(found)
    # The rules above really leave some teachers a week and some none.
    assert answers == {True, False}
    # No rule at all: every course has a week on the default grids.
    assert _ask(EMPTY_AVAILABILITY, course, GRIDS[0])[0] is True


def test_the_search_stops_at_the_first_week_of_the_complete_list() -> None:
    asked = []

    def never(day, start, end):
        asked.append((day, start, end))
        return False

    def weeks(**how):
        asked.clear()
        found = autoplace._generate_meeting_options(
            [75, 75, 100],
            autoplace.DEFAULT_SLOTS,
            autoplace.DEFAULT_LAB_SLOTS,
            [],
            cell_blocked=never,
            complete=True,
            **how,
        )
        return found, len(asked)

    every, all_cells = weeks()
    first, first_cells = weeks(first_only=True)

    assert first == every[:1] and len(every) > 1000
    # One day combination: each meeting's own grid once (7 + 7 lecture cells, 5 labs).
    assert first_cells == 19 < all_cells


@pytest.mark.django_db
def test_the_question_is_asked_with_the_scenarios_own_grids_and_shapes(av_on) -> None:
    """``_Static`` asks with the scenario's lecture and lab grids, its blocked slots and
    each budget's credit hours and weekly shape, as it does for the complete list: on
    small grids of its own the two agree for many rule sets, course by course."""
    sc, _board = ots.scenario("has option grids", programs=("AI",))
    sc.slot_config, sc.lab_slot_config = SHORT_LECTURES, SHORT_LABS
    sc.blocked_slots = [
        {"day": "SUN", "start": "08:00", "end": "09:15"},
        {"day": "TUE", "start": "13:00", "end": "14:15"},
        {"day": "WED", "start": "09:00", "end": "10:40"},
    ]
    sc.save()
    for number, (code, credit, shape) in enumerate(COURSES):
        key = ots.requirement("AI", code, f"COURSE {number}", credit=credit)
        course = ots.budget(sc, key, 1, code=code, credit=credit)
        course.meeting_pattern = shape
        course.save()
    static = sta._load_static(sc.id)
    assert len(static.budgets) == len(COURSES)

    rng = random.Random("the scenario's own grids")
    answers = {key: set() for key in static.budgets}
    for _ in range(80):
        rules = _random_rules(rng)
        for key, course in static.budgets.items():
            found = static.has_teacher_option(key, course, TEACHER, rules)
            assert found is bool(static.teacher_options(key, course, TEACHER, rules)), key
            answers[key].add(found)
    # Of the English bundles the morning one meets a blocked slot; the afternoon one stays.
    assert all(seen == {True, False} for seen in answers.values()), answers


def _written_by_listing(static, slot, availability) -> dict:
    """All the rules write into a slot, worked out from the complete lists."""
    budget = static.budgets[slot.course_key]
    every = static.daytime_cells(slot.course_key, budget)
    ruled = helper.rule_ids(availability, (*slot.eligible, slot.fixed))
    legal = {t: static.teacher_options(slot.course_key, budget, t, availability) for t in ruled}
    if not slot.placed:
        return {
            "options": static.options(slot.course_key, budget),
            "teacher_options": tuple((t, legal[t]) for t in ruled if legal[t] != every),
            "blocked_teachers": (),
        }
    return {
        "options": (),
        "teacher_options": tuple((t, ()) for t in ruled if not legal[t]),
        "blocked_teachers": tuple(
            t for t in ruled if helper.meetings_blocked(availability, (t,), slot.meetings)
        ),
    }


@pytest.mark.django_db
def test_the_slots_are_those_the_complete_lists_give(av_on) -> None:
    """Placed and missing sections of a 3-credit, a 4-credit and a meeting-policy
    course, with four teachers: no rule, a rule that leaves a week, one that leaves
    only one day, and one that closes no period of the grid."""
    sc, board = ots.scenario("has option slots", programs=("AI",))
    people = [ots.instructor(f"Dr {letter}") for letter in "ABCD"]
    for code, credit in (("CS101", 3), ("CS104", 4), ("ENG101", 0)):
        key = ots.requirement("AI", code, f"COURSE {code}", credit=credit)
        ots.budget(sc, key, 2, credit=credit)
        for index, person in enumerate(people):
            ots.link("AI", code, person, role="co" if index else "primary")
        ts = ots.section(sc, key, "S1")
        if code == "ENG101":
            ots.place(board, ts, [(d, "09:00", "12:00") for d in ("SUN", "MON", "WED", "THU")])
        else:
            days = ("SUN", "TUE", "THU")[: 2 if credit == 3 else 3]
            ots.place(board, ts, [(d, "09:00", "10:40" if d == "THU" else "10:15") for d in days])
    _a, b, c, d = people
    rule(b, KIND_UNAVAILABLE, end="13:00")
    rule(c, KIND_AVAILABLE_ONLY, ("THU",), "09:00", "17:15")
    rule(d, KIND_UNAVAILABLE, start="19:00")

    with sta.assignment_scope(sc.id):
        slots = sta.collect_slots(sc.id)
        availability = helper.availability_for(sc.id)
    static = sta._load_static(sc.id)

    assert {(s.placed, bool(s.teacher_options)) for s in slots} == {(True, True), (False, True)}
    for slot in slots:
        expected = _written_by_listing(static, slot, availability)
        assert {name: getattr(slot, name) for name in expected} == expected
    placed = next(s for s in slots if s.placed and s.display_code == "CS101")
    # Dr C's one day leaves no week of two meetings; Dr B is only blocked where it sits.
    assert placed.teacher_options == ((c.pk, ()),)
    assert placed.blocked_teachers == tuple(sorted((b.pk, c.pk)))
    assert not placed.has_legal_week(c.pk) and placed.has_legal_week(b.pk)


@pytest.mark.django_db
@pytest.mark.parametrize("binds", [True, False], ids=["binds", "control"])
def test_a_missing_section_gets_its_weeks_though_no_other_guard_asks(av_on, binds) -> None:
    """With the clash guard and the daily cap off a missing section keeps no list of
    weeks, unless a rule binds one of its teachers: then the placer's own list."""
    av_on.TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED = False
    av_on.TIMETABLE_INSTRUCTOR_DAILY_CAP_ENABLED = False
    sc, _board, key, _ts, (a, _b) = _ruled_board(placed=False)
    rule(a, KIND_UNAVAILABLE, end="13:00" if binds else "07:00")  # 07:00: no class yet

    with sta.assignment_scope(sc.id):
        (slot,) = sta.collect_slots(sc.id)
    static = sta._load_static(sc.id)

    if binds:
        assert slot.options == static.options(key, static.budgets[key]) != ()
        assert [teacher for teacher, _weeks in slot.teacher_options] == [a.pk]
    else:
        assert slot.options == slot.teacher_options == ()


@pytest.fixture
def listings(monkeypatch) -> list[str]:
    """The course of every complete list asked for (``availability_complete_options``)."""
    asked: list[str] = []
    real = autoplace.availability_complete_options

    def spy(*args, **kwargs):
        asked.append(kwargs["course_key"])
        return real(*args, **kwargs)

    monkeypatch.setattr(autoplace, "availability_complete_options", spy)
    return asked


@pytest.fixture
def searches(monkeypatch) -> list[int]:
    """How many weeks each search of every legal week gave (the generator's ``complete``)."""
    found: list[int] = []
    real = autoplace._generate_meeting_options

    def spy(*args, **kwargs):
        weeks = real(*args, **kwargs)
        if kwargs.get("complete"):
            found.append(len(weeks))
        return weeks

    monkeypatch.setattr(autoplace, "_generate_meeting_options", spy)
    return found


@pytest.mark.django_db
@pytest.mark.parametrize("placed", [True, False], ids=["placed", "missing-control"])
def test_a_display_read_of_a_placed_board_lists_no_week(av_on, listings, searches, placed) -> None:
    sc, _board, key, _ts, (a, b) = _ruled_board(placed=placed)
    rule(a, KIND_UNAVAILABLE, end="13:00")

    shown = sta.load_assignment(sc.id, incomplete="collect")

    # The rule still binds: Dr A may not teach the section's mornings.
    if placed:
        assert shown.teacher[f"{key}_S1"] == b.pk
        assert shown.slot(f"{key}_S1").blocked_teachers == (a.pk,)
        assert listings == []
        assert searches == [1]  # one ruled teacher, one search, stopped at its first week
    else:
        assert listings and set(listings) == {key}  # a missing section needs them all
        assert searches and min(searches) > 1


@pytest.mark.django_db
def test_the_answer_follows_the_rules_it_is_asked_with(av_on, listings) -> None:
    """One ``_Static`` serves a whole request; its answers belong to one rule set."""
    sc, _board, key, _ts, (a, _b) = _ruled_board()
    static = sta._load_static(sc.id)
    course = static.budgets[key]
    closed = _av((a.pk, KIND_UNAVAILABLE, ALL_DAYS, 0, 1440))
    mornings_off = _av((a.pk, KIND_UNAVAILABLE, ALL_DAYS, 0, 780))

    for rules, expected in ((closed, False), (mornings_off, True), (closed, False)):
        assert static.has_teacher_option(key, course, a.pk, rules) is expected
    assert listings == []
    # The complete lists of the same request forget the other rule set too.
    for rules, expected in ((mornings_off, True), (closed, False)):
        assert bool(static.teacher_options(key, course, a.pk, rules)) is expected
        assert static.has_teacher_option(key, course, a.pk, rules) is expected
