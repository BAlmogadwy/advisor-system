"""Two sections of one course at one time when different people teach them
(``TIMETABLE_SAME_TIME_TEACHERS``, owner 2026-12-30): the switch, who holds each
section of a timetable, the pick of the teachers, and each stage of the planner.

The rule itself, without a timetable: tests/test_section_holders.py. Whole runs:
tests/test_same_time_teachers_runs.py. The pages: tests/test_same_time_teachers_pages.py.
"""

from __future__ import annotations

import itertools
import random
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.test import override_settings

from core.models import (
    Instructor,
    Room,
    ScenarioSectionBudget,
    SectionInstructor,
    SectionPlacement,
)
from core.services import section_teacher_assignment as sta
from core.services import timetable_section_holders as th
from core.services.timetable_assignment_models import (
    SectionMeeting,
    SectionState,
    TimetableEvaluationResult,
)
from core.services.timetable_flags import is_same_time_teachers_active
from tests import one_teacher_support as ots
from tests.one_teacher_support import FLAG_ON, course
from tests.test_section_holders import WINDOWS, facts

ROOT = Path(__file__).resolve().parents[1]
RULE_ON = {**FLAG_ON, "TIMETABLE_SAME_TIME_TEACHERS": True}
NINE, TEN, ONE = (540, 615), (650, 725), (780, 855)


@pytest.fixture
def rule_on(settings):
    for name, value in RULE_ON.items():
        setattr(settings, name, value)
    return settings


def holders(*who, key: str = "X", **kwargs) -> th.SectionHolders:
    """Course ``key`` with sections S1, S2, ... held by ``who`` (None: nobody)."""
    return th.build_holders(facts(key, [(name,) for name in who], **kwargs), windows=WINDOWS)


# ── The switch ───────────────────────────────────────────────────────────


def test_the_switch_is_off_unless_asked_for_and_no_deploy_file_asks(settings) -> None:
    """The owner says when: nothing in the repository turns it on."""
    source = (ROOT / "config/settings.py").read_text(encoding="utf-8")
    assert re.search(
        r'TIMETABLE_SAME_TIME_TEACHERS = os\.getenv\("TIMETABLE_SAME_TIME_TEACHERS", "false"\)',
        source,
    )
    for name in ("render.yaml", ".env.example"):
        assert "TIMETABLE_SAME_TIME_TEACHERS" not in (ROOT / name).read_text(encoding="utf-8")
    assert not is_same_time_teachers_active()


@pytest.mark.parametrize(
    "missing",
    [
        "TIMETABLE_SAME_TIME_TEACHERS",
        "TIMETABLE_ONE_TEACHER_PER_SECTION",
        "TIMETABLE_INSTRUCTOR_LINKS_ENABLED",
        "TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED",
    ],
)
def test_the_rule_needs_one_teacher_per_section_and_the_clash_check(rule_on, missing) -> None:
    """Without them nothing keeps the two sections of one person apart."""
    assert is_same_time_teachers_active()
    setattr(rule_on, missing, False)
    assert not is_same_time_teachers_active()


# ── Who holds each section of a timetable ────────────────────────────────


def _five_sections(sc_name: str = "holders"):
    """CS163 with five sections: S1 and S2 for Dr Amal, S3 to S5 for nobody. S3 and
    S5 stand back to back, S4 at the time of S1."""
    sc, board = ots.scenario(sc_name)
    key = ots.requirement("AI", "CS163", "DISCRETE")
    ots.budget(sc, key, 5)
    amal = ots.instructor("Dr Amal")
    ots.link("AI", "CS163", amal)
    times = {
        "S1": (("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15")),
        "S2": (("SUN", "10:30", "11:45"), ("TUE", "10:30", "11:45")),
        "S3": (("MON", "09:00", "10:15"), ("WED", "09:00", "10:15")),
        "S4": (("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15")),
        "S5": (("MON", "10:30", "11:45"), ("WED", "10:30", "11:45")),
    }
    sections = {}
    for label, meetings in times.items():
        sections[label] = ots.section(sc, key, label)
        ots.place(board, sections[label], meetings)
    return sc, board, key, sections


@pytest.mark.django_db
def test_the_holders_of_a_timetable_and_what_the_drawer_shows(rule_on) -> None:
    sc, _board, key, sections = _five_sections()
    sc.slot_config = [{"label": "L1", "start": "09:00", "end": "10:15"}]
    sc.lab_slot_config = [{"label": "Lab 1", "start": "09:00", "end": "10:40"}]
    sc.save()
    held = sta.holders_of(sc.id, sta.load_assignment(sc.id))
    assert held.windows == ((540, 615), (540, 640))
    assert held.mates == {f"{key}_S3": (f"{key}_S5",), f"{key}_S5": (f"{key}_S3",)}
    assert held.may_meet(f"{key}_S1", f"{key}_S4")
    assert not held.may_meet(f"{key}_S1", f"{key}_S2")
    assert not held.may_meet(f"{key}_S3", f"{key}_S5")
    rows = sta.section_teacher_view(sc.id)[0]
    assert {label: rows[ts.pk].get("with") for label, ts in sections.items()} == {
        "S1": None,
        "S2": None,
        "S3": ["S5"],
        "S4": None,
        "S5": ["S3"],
    }


@pytest.mark.django_db
def test_a_person_who_helps_in_a_section_teaches_no_other_at_its_time(rule_on) -> None:
    """A person gave Dr Amal S1 and the lab of S4, both on Sunday at nine."""
    sc, _board, key, _sections = _five_sections()
    amal = Instructor.objects.get(full_name="Dr Amal")
    for label, role in (("S1", "primary"), ("S4", "lab")):
        SectionInstructor.objects.create(
            scenario=sc,
            course_key=key,
            section=label,
            instructor=amal,
            role=role,
            source="department",
        )
    held = sta.holders_of(sc.id, sta.load_assignment(sc.id))
    assert not held.may_meet(f"{key}_S1", f"{key}_S4")
    assert held.why_not(f"{key}_S1", f"{key}_S4") == "one_teacher"


@pytest.mark.django_db
def test_two_shared_sections_go_by_the_names_in_their_classes(rule_on) -> None:
    """Sections of no timetable of ours: nobody told us who teaches them, but their
    classes carry a name. Dr Amal, who may teach the course, is not asked."""
    sc, board = ots.scenario("shared")
    key = ots.requirement("AI", "CS163", "DISCRETE")
    ots.link("AI", "CS163", ots.instructor("Dr Amal"))
    for label, name in (("G1", "Dana"), ("G2", "Eman"), ("G3", "Dana"), ("G4", "")):
        ots.place(
            board, ots.section(None, key, label), [("SUN", "09:00", "10:15")], instructor_name=name
        )
    assignment = sta.load_assignment(sc.id)
    assert set(assignment.status.values()) == {sta.STATUS_FROZEN_UNKNOWN}
    held = sta.holders_of(sc.id, assignment)
    assert held.may_meet(f"{key}_G1", f"{key}_G2")
    assert not held.may_meet(f"{key}_G1", f"{key}_G3")
    assert not held.may_meet(f"{key}_G1", f"{key}_G4")


@pytest.mark.django_db
@pytest.mark.parametrize("told_by", ["its own timetable", "the registrar", "its classes"])
def test_everybody_busy_with_a_shared_section_counts(rule_on, told_by) -> None:
    """M1 is shared with this timetable. Dana teaches it and Eman is busy with it too:
    as its co-teacher in the timetable it belongs to, in its lab at the registrar, or
    by name in its second class. S1, at the time of that class, is Eman's. Mutations:
    read those rows for this timetable's own sections only; keep the first name only."""
    from core.services.timetable_workspace import detect_board_conflicts

    sc, board = ots.scenario("ours")
    key = ots.requirement("AI", "CS163", "DISCRETE")
    ots.budget(sc, key, 2)
    dana, eman, fadi = (ots.instructor(name) for name in ("Dana", "Eman", "Fadi"))
    for person, role in ((dana, "primary"), (eman, "co"), (fadi, "co")):
        ots.link("AI", "CS163", person, role=role)
    owner = ots.scenario("theirs")[0] if told_by == "its own timetable" else None
    shared = ots.section(owner, key, "M1")
    by_name = told_by == "its classes"
    for day, name in (("SUN", "Dana"), ("TUE", "Eman")):
        ots.place(board, shared, [(day, "09:00", "10:15")], instructor_name=name * by_name)
    if not by_name:
        when = {} if owner else {"academic_year": shared.academic_year, "term": shared.term}
        for person, role in ((dana, "primary"), (eman, "co" if owner else "lab")):
            SectionInstructor.objects.create(
                scenario=owner, course_key=key, section="M1", instructor=person, role=role, **when
            )
    for label, person in (("S1", eman), ("S2", fadi)):
        own = ots.section(sc, key, label)
        ots.place(board, own, [("TUE", "09:00", "10:15")], room=label)
        _typed(sc, own, person)

    assignment = sta.load_assignment(sc.id)
    assert assignment.teacher[f"{key}_M1"] == dana.pk
    held = sta.holders_of(sc.id, assignment)
    assert held.of[f"{key}_M1"] == {dana.pk, eman.pk}
    assert held.why_not(f"{key}_M1", f"{key}_S1") == "one_teacher"
    assert held.may_meet(f"{key}_M1", f"{key}_S2")
    (row,) = detect_board_conflicts(board.id)["overlaps"]
    assert {name.rpartition("-")[2] for name in row["sections"]} == {"M1", "S1"}


@pytest.mark.django_db
@pytest.mark.parametrize("ours_stands", [True, False])
def test_two_sections_with_one_name_meet_nobody(rule_on, ours_stands) -> None:
    """A section M1 of this timetable, Dana's, and the registrar's M1, Eman's: the map
    has one place for the two and writes Dana there. S2, at the time of the
    registrar's M1, is Eman's as well, so the two may not meet. Ours may have been
    taken off the board: its row stays. Mutation: believe the one place."""
    sc, board = ots.scenario("twice")
    key = ots.requirement("AI", "CS163", "DISCRETE")
    ots.budget(sc, key, 3)
    dana, eman = ots.instructor("Dana"), ots.instructor("Eman")
    ots.link("AI", "CS163", dana)
    ots.link("AI", "CS163", eman, role="co")
    ours, theirs = ots.section(sc, key, "M1"), ots.section(None, key, "M1")
    _typed(sc, ours, dana)
    if ours_stands:
        ots.place(board, ours, [("WED", "09:00", "10:15")], room="A")
    ots.place(board, theirs, [("TUE", "09:00", "10:15")], instructor_name="Eman", room="B")
    for label, person in (("S2", eman), ("S3", dana)):
        own = ots.section(sc, key, label)
        ots.place(board, own, [("TUE", "09:00", "10:15")], room=label)
        _typed(sc, own, person)
    held = sta.holders_of(sc.id, sta.load_assignment(sc.id))
    assert [held.why_not(f"{key}_M1", f"{key}_{label}") for label in ("S2", "S3")] == [
        "teacher_not_known"
    ] * 2
    assert not held.may_meet(f"{key}_M1", f"{key}_S2")
    assert held.may_meet(f"{key}_S2", f"{key}_S3")


@pytest.mark.django_db
def test_a_person_who_left_is_still_one_person(rule_on) -> None:
    """S1 is typed as Dana's, S2 carries her name in its class, and she teaches here no
    more. Mutation: look a name up among the active people only."""
    sc, board = ots.scenario("left")
    key = ots.requirement("AI", "CS163", "DISCRETE")
    ots.budget(sc, key, 2)
    dana = ots.instructor("Dana", active=False)
    for label, name in (("S1", ""), ("S2", "Dana")):
        own = ots.section(sc, key, label)
        ots.place(board, own, [("TUE", "09:00", "10:15")], room=label, instructor_name=name)
        if not name:
            _typed(sc, own, dana)
    held = sta.holders_of(sc.id, sta.load_assignment(sc.id))
    assert held.of == {f"{key}_S1": {dana.pk}, f"{key}_S2": {dana.pk}}


def test_a_section_the_rule_does_not_know_and_the_sections_own_class_are_refused() -> None:
    answer = sta.SameTimeAnswer(
        key="X_S1", known=frozenset({"X_S1", "X_S2", "X_S3"}), mine={"X_S3": "one_teacher"}
    )
    assert [answer.refuses(f"X_S{n}") for n in (1, 2, 3, 9)] == [True, False, True, True]
    assert (answer.why("X_S3"), answer.why("X_S9")) == ("one_teacher", "teacher_not_known")


@pytest.mark.django_db
def test_switched_off_nobody_holds_anything(settings) -> None:
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    sc, _board, key, sections = _five_sections()
    assignment = sta.load_assignment(sc.id)
    assert sta.holders_of(sc.id, assignment) is None
    assert sta.course_week(sc.id, key) is None
    assert sta.teachers_still_to_find(sc.id) == {}
    assert "same_time" not in sta.violations(assignment)
    assert "same_time" not in sta.coverage_of(assignment)["tbd_reasons"]
    assert not any("with" in row for row in sta.section_teacher_view(sc.id)[0].values())
    with sta.board_holders_scope(sc.id), sta.map_holders_scope(sc.id, assignment):
        assert th.holders_in_force() is None


@pytest.mark.django_db
def test_switched_off_not_one_row_is_read_for_it(settings, django_assert_num_queries) -> None:
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    sc, *_ = _five_sections()
    with django_assert_num_queries(0):
        with sta.board_holders_scope(sc.id):
            assert sta.teachers_still_to_find(sc.id) == {}
        assert sta.course_week(sc.id, "CS163::DISCRETE") is None


def test_what_the_rule_is_told_about_a_section_of_every_kind(rule_on) -> None:
    """Who has it, whether a person gave the teacher, and whether somebody has it whose
    name is not known. An English course is left out: its sections meet as they are."""
    kinds = {
        "typed": ({"fixed": 7}, {7}, False, True),
        "picked": ({"eligible": (3,), "helpers": (5,)}, {3}, False, False),
        "nobody": ({"eligible": ()}, set(), False, False),
        "a free name": ({"eligible": (), "named": ("dana",)}, {"dana"}, False, True),
        "shared": ({"kind": "frozen", "fixed": 8}, {8}, False, True),
        "shared, a name": ({"kind": "frozen_unknown", "named": ("eman",)}, {"eman"}, False, True),
        "shared, not said": ({"kind": "frozen_unknown"}, set(), True, False),
        "half a week": ({"kind": "unknown", "fixed": 9}, set(), True, False),
    }
    rows = [
        {"label": label, "meetings": [(0, *NINE)], **row} for label, (row, *_told) in kinds.items()
    ]
    slots = course("X", rows) + course("ENG101", [{"meetings": [(0, *NINE)]}] * 2)
    told = {fact.key: fact for fact in sta.section_facts(sta.greedy_assign(slots))}
    assert {
        key.removeprefix("X_"): (set(fact.people), fact.unknown, fact.typed)
        for key, fact in told.items()
    } == {
        label: (people, unknown, typed) for label, (_row, people, unknown, typed) in kinds.items()
    }
    assert told["X_picked"].helpers == {5}
    held = th.build_holders(told.values())
    assert held.may_meet("X_shared, a name", "X_typed")
    assert not held.may_meet("X_shared, not said", "X_typed")


@pytest.mark.django_db
@override_settings(TIMETABLE_ENFORCE_LOCKS=True)
def test_a_rebuild_forgets_the_names_of_the_classes_it_takes_away(rule_on) -> None:
    """A build starts on the locked classes alone: the names of the others go with their
    rows, so those sections are nobody's while it runs. Mutation: keep the names."""
    sc, board = ots.scenario("rebuild")
    key = ots.requirement("AI", "CS163", "DISCRETE")
    ots.budget(sc, key, 2)
    for label, name in (("S1", "Dana"), ("S2", "Eman")):
        ots.place(
            board,
            ots.section(sc, key, label),
            [("SUN", "09:00", "10:15")],
            instructor_name=name,
            locked=label == "S2",
        )

    def named(assignment) -> dict:
        return {slot.label: slot.named for slot in assignment.slots}

    now = named(sta.load_assignment(sc.id))
    assert all(now.values())
    seed = sta.prepare_section_teachers(sc.id, phase="rebuild")["assignment"]
    assert named(seed) == {"S1": (), "S2": now["S2"]}


@pytest.mark.django_db
def test_a_section_released_in_a_run_meets_nobody_until_the_release_is_undone(rule_on) -> None:
    """The placer takes a section from a teacher who has no time for it: nobody is
    known to hold it from then on. A failed attempt puts both back."""
    from core.services.timetable_instructor_availability import (
        availability_scope,
        released_sections,
    )

    sc, _board, key, _sections = _five_sections()
    one, two, other = (f"{key}_{label}" for label in ("S1", "S2", "S4"))
    with availability_scope(sc.id), sta.pinned_assignment(sc.id, sta.load_assignment(sc.id)):
        before = released_sections(sc.id)
        assert th.may_meet(one, other)
        sta.release_in_run(sc.id, one, [1])
        assert not th.may_meet(one, other) and not th.may_meet(one, two)
        assert th.may_meet(two, other)
        sta.restore_releases(sc.id, before)
        assert th.may_meet(one, other)


@pytest.mark.django_db
def test_a_map_pinned_again_knows_what_is_released_now(rule_on) -> None:
    from core.services.timetable_instructor_availability import availability_scope

    sc, _board, key, _sections = _five_sections()
    assignment = sta.load_assignment(sc.id)
    one, other = f"{key}_S1", f"{key}_S4"
    with availability_scope(sc.id):
        with sta.pinned_assignment(sc.id, assignment):
            sta.release_in_run(sc.id, one, [1])
            assert not th.may_meet(one, other)
        sta.restore_releases(sc.id, {})
        with sta.pinned_assignment(sc.id, assignment):
            assert th.may_meet(one, other)


@pytest.mark.django_db
def test_a_scope_answers_for_its_own_timetable_as_it_stands(rule_on) -> None:
    """Inside another timetable's run, and after a class has moved."""
    from core.services.timetable_instructor_availability import availability_scope

    sc, board, key, sections = _five_sections()
    another, _board = ots.scenario("another")
    maps = {one.id: sta.load_assignment(one.id) for one in (sc, another)}
    with availability_scope(sc.id), sta.pinned_assignment(sc.id, maps[sc.id]):
        with sta.pinned_assignment(another.id, maps[another.id]):
            with sta.board_holders_scope(sc.id):
                assert th.holders_in_force().scenario_id == sc.id
            sta.release_in_run(sc.id, f"{key}_S1", [1])
            assert th.holders_in_force().released == set()
    with sta.board_holders_scope(sc.id):
        assert set(th.holders_in_force().mates) == {f"{key}_S3", f"{key}_S5"}
        ots.unplace(sections["S5"])  # to the time of S3: S4 is the partner now
        ots.place(board, sections["S5"], [(day, "09:00", "10:15") for day in ("MON", "WED")])
        with sta.board_holders_scope(sc.id):
            assert set(th.holders_in_force().mates) == {f"{key}_S3", f"{key}_S4"}


@pytest.mark.django_db
def test_a_map_pinned_after_a_release_has_chosen_anew(rule_on) -> None:
    from core.services.timetable_instructor_availability import availability_scope

    sc, _board, key, _sections = _five_sections()
    first, later = sta.load_assignment(sc.id), sta.load_assignment(sc.id)
    one, other = f"{key}_S1", f"{key}_S4"
    with availability_scope(sc.id), sta.pinned_assignment(sc.id, first):
        sta.release_in_run(sc.id, one, [1])
        with sta.pinned_assignment(sc.id, later):
            assert th.may_meet(one, other)
        assert not th.may_meet(one, other)


# ── The pick of the teachers ─────────────────────────────────────────────


def _wrong(assignment) -> int:
    return sta.violations(assignment)["same_time"]


def test_the_pick_never_makes_two_sections_of_one_person_meet(rule_on) -> None:
    """Five sections, one eligible teacher who may have two. S1 stands beside S3, S2
    beside S4: naming S1 and S2 leaves S3, S4 and S5, of whom two may be one
    person's; naming S1 and S3 is no clash either, but he cannot have both. Any
    pick is right as long as no pair of sections is wrong."""
    rows = [
        {"meetings": [(0, *NINE)]},
        {"meetings": [(0, *TEN)]},
        {"meetings": [(0, *NINE)]},
        {"meetings": [(0, *TEN)]},
        {"meetings": [(1, *NINE)]},
    ]
    solved = sta.solve_layout_aware(course("X", rows, eligible=(1,)))
    assert _wrong(solved) == 0
    assert sum(teacher is not None for teacher in solved.teacher.values()) == 2


def test_the_section_left_without_a_teacher_is_the_one_that_meets_no_other(rule_on) -> None:
    """Three sections and two teachers with one each; S1 and S3 stand at one time.
    Mutation: leave the small courses out of L0 and S3, the last, is left open."""
    rows = [{"meetings": [(day, *NINE)]} for day in (0, 1, 0)]
    solved = sta.solve_layout_aware(course("X", rows, eligible=(1, 2), cap=1))
    assert solved.teacher["X_S2"] is None
    assert _wrong(solved) == 0


def test_the_exact_pick_is_the_best_by_every_way_of_naming(rule_on) -> None:
    """Against all the ways to name the teachers: no pick has fewer sections of one
    person at one time, and among those none is better in today's order. Mutation:
    drop stage L0 of the exact solve and some weeks get a wrong pair."""
    from tests.test_section_teacher_assignment import _feasible, _objective

    rng = random.Random(20261230)
    seen = changed = 0
    while seen < 60:
        slots = _random_weeks(rng)
        choice = [slot for slot in slots if slot.is_choice]
        if not choice or 4 ** len(choice) > 1100:
            continue
        overlap = [
            (a.key, b.key)
            for a, b in itertools.combinations(slots, 2)
            if sta._overlaps(a.meetings, b.meetings)
        ]
        fixed = {slot.key: slot.fixed for slot in slots if slot.fixed is not None}
        best = plain = None
        for combo in itertools.product(*[(None, *slot.eligible) for slot in choice]):
            picks = {**fixed, **{slot.key: t for slot, t in zip(choice, combo, strict=True)}}
            if not _feasible(slots, picks, overlap):
                continue
            built = sta._assemble(slots, picks, {}, bounds=None, kept=frozenset(), report={})
            value = (_wrong(built), *_objective(slots, picks, {}))
            best = value if best is None or value < best else best
            plain = value[1:] if plain is None or value[1:] < plain else plain
        if best is None:
            continue  # the fixed teachers clash with each other
        solved = sta.solve_layout_aware(slots)
        assert (_wrong(solved), *_objective(slots, solved.teacher, {})) == best
        seen += 1
        changed += best[1:] != plain
    assert changed, "the weeks never needed the rule"


def test_a_pick_under_a_map_only_adds_no_clash_and_clears_what_costs_nothing(rule_on) -> None:
    """Against all the ways to name the teachers of one course, with a map in force
    that may have clashes of the rule already (a class was moved by hand): no more
    of them than that map has, then today's order up to the waiting, then the fewest
    of them, then the fewest changes. Mutations: count them all first, as without a
    map; leave out the pairs no pick changes; drop the second look."""
    from tests.test_section_teacher_assignment import _feasible, _objective

    rng = random.Random(20261231)
    seen = clashes = not_first = cleared = fixed_clash = 0
    while seen < 90:
        slots = _random_weeks(rng, courses=1)
        choice = [slot for slot in slots if slot.is_choice]
        if not choice or 4 ** len(choice) > 1100:
            continue
        overlap = [
            (a.key, b.key)
            for a, b in itertools.combinations(slots, 2)
            if sta._overlaps(a.meetings, b.meetings)
        ]
        fixed = {slot.key: slot.fixed for slot in slots if slot.fixed is not None}
        ways = []
        for combo in itertools.product(*[(None, *slot.eligible) for slot in choice]):
            picks = {**fixed, **{slot.key: t for slot, t in zip(choice, combo, strict=True)}}
            if _feasible(slots, picks, overlap):
                built = sta._assemble(slots, picks, {}, bounds=None, kept=frozenset(), report={})
                ways.append((picks, _wrong(built)))
        named = [way for way in ways if any(way[0][slot.key] for slot in choice)]
        if not named:
            continue
        before, most = rng.choice(named)
        current = {slot.key: before[slot.key] for slot in choice if before[slot.key]}

        def value(picks, wrong, most=most, slots=slots, current=current) -> tuple:
            today = _objective(slots, picks, current)
            return (max(0, wrong - most), *today[:5], wrong, *today[5:])

        solved = sta.solve_layout_aware(slots, current=current)
        got = value(solved.teacher, _wrong(solved))
        best = min(value(*way) for way in ways)
        assert got == best
        assert got[0] == 0
        seen += 1
        clashes += most > 0
        not_first += _wrong(solved) > min(wrong for _picks, wrong in ways)
        cleared += _wrong(solved) < most
        fixed_clash += min(wrong for _picks, wrong in ways) > 0 and most > 0
    assert min(clashes, not_first, cleared, fixed_clash) > 0


def _picked(slots, **current: int) -> dict[str, int | None]:
    """Who gets each section, with ``current`` in force; found by the exact pick."""
    solved = sta.solve_layout_aware(slots, current=current)
    assert solved.report["engine"] == "cpsat" and solved.report["fallback_reason"] is None
    return solved.teacher


def test_a_map_that_can_no_longer_stand_gives_the_best_pick_all_the_same(rule_on) -> None:
    """Three sections stand at one time. S3 has nobody, so two pairs are wrong; and now
    a rule on Amal's teaching times takes S1 from him, whom nobody else may follow:
    three pairs are wrong whatever is picked. Mutation: make "no more than before" a
    condition, and there is no exact answer at all."""
    rows = [{"meetings": [(0, *NINE)], "eligible": who} for who in ((1,), (2,), ())]
    first, *others = course("X", rows)
    first = replace(first, blocked_teachers=(1,))
    assert _picked([first, *others], X_S1=1, X_S2=2) == {"X_S1": None, "X_S2": 2, "X_S3": None}


def test_a_clash_made_by_hand_goes_when_no_teacher_pays_for_it(rule_on) -> None:
    """Badr helps in S1 and teaches S2 at its time; one section each is the limit. When
    he and Amal exchange S2 and S3 the pair is clear and the week is as good as before,
    though two sections change hands. Mutations: ask for the fewest changes first, or never look at the pairs
    again."""
    rows = [
        {"meetings": [(0, *NINE)], "fixed": 3, "helpers": (2,)},
        {"meetings": [(0, *NINE)]},
        {"meetings": [(1, *NINE)]},
    ]
    picked = _picked(course("X", rows, cap=1), X_S2=2, X_S3=1)
    assert picked == {"X_S1": 3, "X_S2": 1, "X_S3": 2}


def test_a_pair_that_is_wrong_twice_over_is_one_pair(rule_on) -> None:
    """S2 meets S1 on one day and S3 on another. Whether S1 or S2 has the only teacher,
    two pairs are wrong, so he gets S1, the first. Mutation: count S2 and S3, both
    without a teacher, once for each of them, and he gets S2."""
    weeks = (((0, *NINE), (2, *TEN)), ((0, *NINE), (1, *NINE)), ((1, *NINE), (3, *TEN)))
    slots = course("X", [{"meetings": week} for week in weeks], eligible=(1,), cap=1)
    assert _picked(slots) == {"X_S1": 1, "X_S2": None, "X_S3": None}


def test_a_pair_that_stays_wrong_is_no_room_for_another(rule_on) -> None:
    """The two sections of X stand at one time and one of them can have nobody. Badr's
    week would have a day less with Y's S2 in place of its S3, but then S3 would meet
    S1 without a teacher: one wrong pair more. Mutation: forget the pair no pick
    changes, and there is room for it."""
    slots = course(
        "X", [{"meetings": [(3, *NINE)], "eligible": ()}, {"meetings": [(3, *NINE)]}], eligible=(2,)
    ) + course("Y", [{"meetings": [day]} for day in ((0, *NINE), (3, *TEN), (0, *NINE))], cap=1)
    now = {"X_S2": 2, "Y_S1": 1, "Y_S3": 2}
    assert _picked(slots, **now) == {"X_S1": None, "Y_S2": None, **now}


def _random_weeks(rng: random.Random, *, courses: int = 2) -> list:
    slots = []
    for number in range(rng.randint(1, courses)):
        rows = []
        for _ in range(rng.choice((2, 3, 4, 5, 5, 6, 7)) if number == 0 else rng.randint(1, 2)):
            days = rng.choice(((0,), (0,), (0, 2), (1,)))
            meetings = [(day, *rng.choice((NINE, NINE, TEN, (600, 675)))) for day in days]
            row: dict = {"meetings": meetings if rng.random() < 0.9 else []}
            kind = rng.random()
            if kind < 0.3:
                row["fixed"] = rng.choice((1, 2, 3, 4))
            elif kind < 0.4:
                row["eligible"] = ()
            elif kind < 0.6:  # somebody helps in it, so he does not teach it
                row["helpers"] = (rng.choice((1, 2, 3)),)
            rows.append(row)
        teachers = tuple(sorted(rng.sample((1, 2, 3), rng.randint(1, 3))))
        for row in rows:
            row.setdefault("eligible", tuple(set(teachers) - set(row.get("helpers", ()))))
        slots += course(f"C{number}", rows, nominal=rng.choice((3, 4, 5)))
    return slots


def test_a_name_that_leaves_two_alone_at_one_time_is_not_given(rule_on) -> None:
    """Four sections, S3 and S4 at one time, S1 and S2 at other times. Two people
    are supposed: (S1, S3) and (S2, S4). A teacher found for S1 alone leaves S2, S3
    and S4 with two supposed teachers, which is right; found for S1 and S2 he
    leaves S3 and S4 to one. The second section stays to be decided, and says why.
    Mutation: drop ``_keep_apart`` and both are named."""
    rows = [
        {"meetings": [(0, *NINE)]},
        {"meetings": [(0, *TEN)]},
        {"meetings": [(1, *NINE)], "eligible": ()},
        {"meetings": [(1, *NINE)], "eligible": ()},
    ]
    filled, added = sta._closure(course("X", rows, eligible=(1,)), {})
    assert _wrong(filled) == 0
    assert len(added) == 1
    (left,) = {"X_S1", "X_S2"} - set(added)
    assert filled.teacher[left] is None
    assert filled.tbd_reason[left] == "same_time"
    # Closing again gives the same map.
    again, more = sta._closure(course("X", rows, eligible=(1,)), {added[0]: 1})
    assert (again.teacher, more) == (filled.teacher, [])
    # The exact pick leaves one open too, for the same reason, and also when each has
    # a teacher of its own: the two are one question all the same.
    for second in (1, 2):
        rows[1]["eligible"] = (second,)
        solved = sta.solve_layout_aware(course("X", rows, eligible=(1,)))
        (left,) = {"X_S1", "X_S2"} - {key for key, who in solved.teacher.items() if who}
        assert (_wrong(solved), solved.tbd_reason[left]) == (0, "same_time")
        assert sta.coverage_of(solved)["tbd_reasons"]["same_time"] == 1


def test_a_section_left_open_holds_no_teacher_back(rule_on) -> None:
    """The same week, and the teacher may also take a section of course Y that stands at
    the time of X S2. X S2 stays open, so he is free for it. Mutation: ask the
    sections left open in their old place again."""
    rows = [
        {"meetings": [(0, *NINE)]},
        {"meetings": [(0, *TEN)]},
        {"meetings": [(1, *NINE)], "eligible": ()},
        {"meetings": [(1, *NINE)], "eligible": ()},
    ]
    slots = [
        *course("X", rows, eligible=(1,)),
        *course("Y", [{"meetings": [(0, *TEN)]}], eligible=(1,)),
    ]
    filled, added = sta._closure(slots, {})
    assert sorted(added) == ["X_S1", "Y_S1"]
    assert filled.tbd_reason == {"X_S2": "clash"}
    again, more = sta._closure(slots, dict.fromkeys(added, 1))
    assert (again.teacher, again.tbd_reason, more) == (filled.teacher, filled.tbd_reason, [])


def test_two_names_that_are_right_only_together_are_both_given(rule_on) -> None:
    """S1 and S2 are one supposed teacher's; S3 meets each of them and is alone. A name
    on S1 only leaves S2 and S3 alone at one time, and so does one on S2 only.
    Mutation: try the names one by one from the start."""
    rows = [
        {"meetings": [(0, *NINE)]},
        {"meetings": [(1, *TEN)]},
        {"meetings": [(0, *NINE), (1, *TEN)], "eligible": ()},
        {"meetings": [(2, *NINE)], "eligible": (2,)},
    ]
    filled, added = sta._closure(course("X", rows, eligible=(1,)), {"X_S4": 2})
    assert sorted(added) == ["X_S1", "X_S2"]
    assert _wrong(filled) == 0


def test_a_typed_name_never_makes_a_right_week_wrong(rule_on) -> None:
    """Three supposed teachers, each with a section at nine and one at ten. A person types
    a name on two of the sections at nine: of the four left, three are at ten, so they
    are three teachers' where the rule counts two. That is no fault of the week."""
    rows = [{"meetings": [(0, *time)], "eligible": ()} for time in (NINE, TEN) * 3]
    assert _wrong(sta.solve_layout_aware(course("X", rows))) == 0
    rows[0]["fixed"], rows[2]["fixed"] = 8, 9
    assert _wrong(sta.solve_layout_aware(course("X", rows))) == 0


def test_a_map_with_more_sections_wrongly_at_one_time_is_a_worse_map(rule_on) -> None:
    slots = course("X", [{"meetings": [(0, *NINE)]}] * 2)

    def named(second: int | None):
        picks = {"X_S1": 1, "X_S2": second}
        return sta._assemble(slots, picks, {}, bounds=None, kept=frozenset(), report={})

    assert sta.adds_violations(named(None), named(2))
    assert not sta.adds_violations(named(2), named(None))
    rule_on.TIMETABLE_SAME_TIME_TEACHERS = False
    assert not sta.adds_violations(named(None), named(2))


@pytest.mark.django_db
def test_a_pick_that_would_make_the_week_wrong_gives_way_to_the_map_it_was_made_under(
    rule_on, monkeypatch
) -> None:
    """S1, S3 and S4 stand at one time: right while S1 is Dr Amal's. A solve that ran out
    of time and names S2 and S5 instead would leave the three to two supposed teachers."""
    sc, board, key, sections = _five_sections()
    ots.unplace(sections["S3"])
    ots.place(board, sections["S3"], [(day, "09:00", "10:15") for day in ("SUN", "TUE")])
    now = sta.load_assignment(sc.id)
    amal = now.teacher[f"{key}_S1"]
    assert amal and now.teacher[f"{key}_S2"] == amal and _wrong(now) == 0

    def out_of_time(slots, **_kwargs):
        picks = {f"{key}_S2": amal, f"{key}_S5": amal}
        return sta._assemble(list(slots), picks, {}, bounds=None, kept=frozenset(), report={})

    monkeypatch.setattr(sta, "solve_layout_aware", out_of_time)
    assert _wrong(sta.propose_layout_assignment(sc.id, current=now)) == 1
    for under in ({"built_under": now}, {"keep_violations_of": now}):
        kept = sta.propose_layout_assignment(sc.id, current=now, **under)
        assert (kept.teacher, kept.report["engine"]) == (now.teacher, "same_time_kept")


# ── The checks and prices every stage shares ─────────────────────────────


def _section(label: str, *meetings: tuple[int, int], key: str = "X") -> SectionState:
    return SectionState(
        section_id=f"{key}_{label}",
        course_code=key,
        meetings=[SectionMeeting(day=d, start_min=s, end_min=s + 75) for d, s in meetings],
        max_capacity=30,
        reserve_capacity=0,
        pattern_family="ONCAMPUS_LEC_75",
        pattern_id=f"p_{label}",
    )


def _board(*sections: SectionState) -> dict[str, SectionState]:
    return {section.section_id: section for section in sections}


def test_an_overlap_of_two_teachers_is_no_overlap_and_of_one_it_is() -> None:
    from core.services.timetable_constraints import (
        has_same_course_overlap,
        move_introduces_same_course_overlap,
    )

    board = _board(_section("S1", (0, 540)), _section("S2", (0, 570)), _section("S3", (1, 540)))
    for held, wrong in ((None, True), (holders("ann", "ann", "bob"), True)):
        with th.holders_scope(held):
            assert has_same_course_overlap(board) is wrong
            assert move_introduces_same_course_overlap(board, {"X_S2"}) is wrong
    with th.holders_scope(holders("ann", "bob", "ann")):
        assert not has_same_course_overlap(board)
        assert not move_introduces_same_course_overlap(board, {"X_S2"})


def _spread(held, *sections: SectionState) -> int:
    from core.services.timetable_same_course import same_course_section_spread_penalty
    from core.services.timetable_student_assignment import same_course_windows

    with th.holders_scope(held):
        return same_course_section_spread_penalty(same_course_windows(sections))


def test_only_the_sections_of_one_person_want_to_stand_together() -> None:
    """S1 and S2 back to back, S3 and S4 back to back on other days."""
    week = [
        _section("S1", (0, 540)),
        _section("S2", (0, 650)),
        _section("S3", (2, 540)),
        _section("S4", (2, 650)),
    ]
    assert _spread(holders("ann", "ann", "bob", "bob"), *week) == 0
    assert _spread(holders(None, None, None, None), *week) == 0  # two supposed teachers
    # The same week, but each teacher's two are on different days.
    assert _spread(holders("ann", "bob", "ann", "bob"), *week) == 2 * 1000
    # Over the noon break: the second choice, a little dearer than back to back.
    over_noon = [_section("S1", (0, 650)), _section("S2", (0, 780))]
    assert 0 < _spread(holders("ann", "ann"), *over_noon) < 1000


def test_the_pairs_of_a_board_count_what_stands_apart() -> None:
    from core.services.timetable_same_course import SectionPairs, section_pairs
    from core.services.timetable_student_assignment import same_course_windows

    week = [_section("S1", (0, 540), (2, 540)), _section("S2", (0, 650), (3, 540))]
    held = holders("ann", "ann")
    assert section_pairs(same_course_windows(week), held) == SectionPairs(2, 1, 1000)
    assert section_pairs(same_course_windows(week), holders("ann", "bob")) == SectionPairs()
    # One class beside a section of two: the second class has no partner to want.
    uneven = [week[0], _section("S2", (0, 650))]
    assert section_pairs(same_course_windows(uneven), held) == SectionPairs(1, 0, 0)


def test_a_new_section_wants_to_stand_beside_those_of_its_teacher() -> None:
    from core.services import timetable_same_course as same
    from core.services.timetable_student_assignment import same_course_windows

    def price(held, new: SectionState, *there: SectionState) -> int:
        windows = [window for section in there for window in same_course_windows([section])["X"][0]]
        with th.holders_scope(held):
            return same.same_course_candidate_penalty(same_course_windows([new])["X"][0], windows)

    first, second = _section("S1", (0, 540)), _section("S2", (0, 650))
    another_day = same.SAME_COURSE_DIFFERENT_DAY_PENALTY
    alone = same.SAME_COURSE_MISSING_ADJACENT_PAIR_PENALTY
    assert price(holders("ann", "ann"), second, first) == 0
    assert price(holders("ann", "ann"), _section("S2", (1, 540)), first) == another_day + alone
    assert price(holders("ann", "bob"), _section("S2", (1, 540)), first) == 0
    # Two of hers stand back to back already: a third asks for less.
    third = _section("S3", (1, 540))
    assert price(holders("ann", "ann", "ann"), third, first, second) == another_day


def test_a_placers_option_beside_another_teacher_is_allowed_but_never_free() -> None:
    from core.services import timetable_autoplace as ap

    placed = [("SUN", "09:00", "10:15", "X", "X_S1")]
    beside = [{"day": "SUN", "start": "09:00", "end": "10:15", "slot_idx": 0}]
    after = [{"day": "SUN", "start": "10:50", "end": "12:05", "slot_idx": 1}]
    monday = [{"day": "MON", "start": "09:00", "end": "10:15", "slot_idx": 0}]
    masks = [("X", ap._time_mask("SUN", "09:00", "10:15"))]
    args = dict(my_code="X", placed_schedule=placed, other_sections_masks=masks, my_section="X_S2")

    def score(option):
        return ap._score_option(option, [], {}, set(), **args)

    with th.holders_scope(holders("ann", "bob")):
        assert ap._same_course_overlap_context(beside, placed, "X", "X_S2") is None
        assert score(beside) > score(after)
        # Another teacher's section does not pull this one onto its days.
        assert ap._same_course_back_to_back_penalty(beside, placed, "X", "X_S2") == 0
        assert score(monday)[1] == 0
    with th.holders_scope(holders("ann", "ann")):
        assert score(monday)[1] == 1000
        assert ap._same_course_overlap_context(beside, placed, "X", "X_S2")
        assert ap._same_course_back_to_back_penalty(after, placed, "X", "X_S2") == 0
        far = [{"day": "WED", "start": "09:00", "end": "10:15"}]
        assert ap._same_course_back_to_back_penalty(far, placed, "X", "X_S2") > 0
    assert ap._same_course_overlap_context(beside, placed, "X", "X_S2")


def test_the_older_searches_ask_who_holds_the_sections() -> None:
    from core.services.timetable_load_balanced import _compute_balance_score
    from core.services.timetable_local_search import _compute_cost
    from core.services.timetable_same_course import SAME_COURSE_OVERLAP_PENALTY

    sections = [{"code": "X", "label": "S1"}, {"code": "X", "label": "S2"}]
    week = {i: [{"day": "SUN", "start": "09:00", "end": "10:15", "mask": 1}] for i in (0, 1)}
    for cost in (_compute_cost, _compute_balance_score):
        with th.holders_scope(holders("ann", "bob")):
            allowed = cost(week, sections, set())
        with th.holders_scope(holders("ann", "ann")):
            forbidden = cost(week, sections, set())
        assert forbidden - allowed >= SAME_COURSE_OVERLAP_PENALTY


def _placement(label: str, day: str, start: str, end: str, *, board: int = 1, people=()):
    return SimpleNamespace(
        term_section=SimpleNamespace(
            course_key="X", course_code="X", course_number="", section=label
        ),
        board_id=board,
        day=day,
        start_time=start,
        end_time=end,
        people=frozenset(people),
    )


def test_a_repair_may_use_the_time_of_another_teachers_section() -> None:
    from core.services.timetable_instructor_cap_repair import (
        _course_cell_taken,
        _creates_board_interval_overlap,
    )

    moving = _placement("S1", "MON", "13:00", "14:15")
    sibling = _placement("S2", "MON", "09:00", "10:15")
    elsewhere = _placement("S3", "MON", "09:00", "10:15", board=2)
    every = [moving, sibling, elsewhere]
    taken = {"X": {("MON", "09:00")}}

    def refused(*placements) -> tuple[bool, bool]:
        return (
            _course_cell_taken(moving, "MON", "09:00", "10:15", taken, placements),
            _creates_board_interval_overlap(
                moving, "MON", 540, 615, frozenset(), placements, lambda p: p.people
            ),
        )

    assert refused(*every) == (True, True)  # as today
    with th.holders_scope(holders("ann", "bob", "cat")):
        assert refused(*every) == (False, False)
    with th.holders_scope(holders("ann", "bob", "ann")):  # S3 is Ann's, on the other board
        assert refused(*every)[0] is True
        assert refused(moving, sibling) == (False, False)
    with th.holders_scope(holders("ann", "ann", "bob")):
        assert refused(*every) == (True, True)


# ── The placers and the solvers ──────────────────────────────────────────


def _narrow_week(name: str, sections: int = 4):
    """One course of ``sections`` sections of two classes, with room in the week for
    two sections at two different times and no more."""
    from core.services.timetable_autoplace import DEFAULT_SLOTS, WEEKDAYS

    free = {(day, start) for day in ("SUN", "TUE") for start in ("09:00", "10:30")}
    sc, board = ots.scenario(name)
    sc.blocked_slots = [
        {"day": day, "start": slot["start"]}
        for day in WEEKDAYS
        for slot in DEFAULT_SLOTS
        if (day, slot["start"]) not in free
    ]
    sc.save()
    key = ots.requirement("AI", "CS163", "DISCRETE")
    ots.budget(sc, key, sections)
    return sc, board, key


def _weeks_of(sc) -> dict[str, set[tuple[str, str]]]:
    out: dict[str, set[tuple[str, str]]] = {}
    for row in SectionPlacement.objects.filter(board__scenario=sc).select_related("term_section"):
        out.setdefault(row.term_section.section, set()).add((row.day, str(row.start_time)[:5]))
    return out


@pytest.mark.django_db
@pytest.mark.parametrize("rule", [False, True], ids=["off", "on"])
def test_the_placer_seats_four_sections_where_two_had_a_time(settings, rule) -> None:
    """Off: two sections and no more. On: the four are two supposed teachers', so
    each pair takes the two times and the pairs stand beside each other."""
    from core.services.timetable_autoplace import auto_place_scenario

    for name, value in {**RULE_ON, "TIMETABLE_SAME_TIME_TEACHERS": rule}.items():
        setattr(settings, name, value)
    sc, _board, _key = _narrow_week(f"placer {rule}")
    sta.run_placer(sc.id, lambda: auto_place_scenario(sc.id), rebuild=True)
    weeks = _weeks_of(sc)
    assert len(weeks) == (4 if rule else 2)
    if rule:
        assert _wrong(sta.load_assignment(sc.id)) == 0
        assert max(map(list(itertools.chain(*weeks.values())).count, weeks["S1"])) == 2


@pytest.mark.django_db
@pytest.mark.parametrize("solver", ["plain", "hinted"])
def test_the_solver_seats_the_sections_of_two_people_beside_each_other(rule_on, solver) -> None:
    from core.services.timetable_solver import solve_board, solve_board_with_hints

    sc, board, key = _narrow_week(f"solver {solver}")

    def solve():
        if solver == "plain":
            return solve_board(board.id, time_limit_seconds=5)
        return solve_board_with_hints(board.id, {}, time_limit_seconds=5)

    before = solve()
    assert not before or before["placed"] < 4
    held = sta.holders_of(sc.id, sta.load_assignment(sc.id))
    with th.holders_scope(held):
        result = solve()
    assert result["placed"] == 4
    weeks = {
        row["section"]: {(m["day"], m["start"]) for m in row["meetings"]} for row in _rows(result)
    }
    for a, b in itertools.combinations(sorted(weeks), 2):
        if weeks[a] & weeks[b]:
            assert held.may_meet(f"{key}_{a}", f"{key}_{b}")
    assert not weeks["S1"] & weeks["S2"] and not weeks["S3"] & weeks["S4"]


def _rows(result) -> list[dict]:
    return [{**row, "section": row.get("section") or row["label"]} for row in result["placements"]]


@pytest.mark.django_db
@override_settings(TIMETABLE_ENFORCE_LOCKS=True)
def test_the_solver_may_stand_beside_a_locked_section_of_somebody_else(rule_on) -> None:
    from core.services.timetable_solver import solve_board

    sc, board, key = _narrow_week("locked", sections=2)
    amal, badr = ots.instructor("Dr Amal"), ots.instructor("Dr Badr")
    locked = ots.section(sc, key, "S1")
    ots.place(board, locked, [("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15")], locked=True)
    sc.blocked_slots += [{"day": day, "start": "10:30"} for day in ("SUN", "TUE")]
    sc.save()
    assert ScenarioSectionBudget.objects.get(scenario=sc).planned_sections == 2
    assert solve_board(board.id, time_limit_seconds=5)["placed"] == 0
    for people, placed in (((amal.pk, badr.pk), 1), ((amal.pk, amal.pk), 0)):
        with th.holders_scope(holders(*people, key=key)):
            assert solve_board(board.id, time_limit_seconds=5)["placed"] == placed


@pytest.mark.django_db
@override_settings(TIMETABLE_ENFORCE_LOCKS=True)
@pytest.mark.parametrize(("name", "placed"), [("Dr Badr", True), ("Dr Amal", False)])
def test_the_placer_may_stand_beside_a_locked_section_of_somebody_else(
    rule_on, name, placed
) -> None:
    """S1 of Dr Amal is locked at the only time the week has left. Mutation: give the
    placer the locked class without its section."""
    from core.services.timetable_autoplace import auto_place_scenario

    sc, board, key = _narrow_week(f"locked {name}", sections=2)
    sc.blocked_slots += [{"day": day, "start": "10:30"} for day in ("SUN", "TUE")]
    sc.save()
    people = {who: ots.instructor(who) for who in ("Dr Amal", "Dr Badr")}
    first, second = ots.section(sc, key, "S1"), ots.section(sc, key, "S2")
    ots.place(board, first, [("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15")], locked=True)
    _typed(sc, first, people["Dr Amal"])
    _typed(sc, second, people[name])
    sta.run_placer(sc.id, lambda: auto_place_scenario(sc.id), rebuild=False)
    assert ("S2" in _weeks_of(sc)) is placed


def _solved(sc, board, key: str, *who: str) -> dict[str, set[tuple[str, str]]]:
    from core.services.timetable_solver import solve_board

    with th.holders_scope(holders(*who, key=key)):
        result = solve_board(board.id, time_limit_seconds=5)
    return {
        row["section"]: {(m["day"], m["start"]) for m in row["meetings"]} for row in _rows(result)
    }


@pytest.mark.django_db
def test_the_solver_puts_the_two_sections_of_one_teacher_back_to_back(rule_on) -> None:
    """In a week with room for each on days of its own. Mutation: drop
    ``_add_same_person_adjacency_penalties``."""
    sc, board, key = _narrow_week("back to back", sections=2)
    sc.blocked_slots = [
        cell
        for cell in sc.blocked_slots
        if cell["day"] not in ("MON", "WED") or cell["start"] not in ("09:00", "10:30")
    ]
    sc.save()
    one, two = _solved(sc, board, key, "ann", "ann").values()
    assert {day for day, _start in one} == {day for day, _start in two}
    assert {start for _day, start in one | two} == {"09:00", "10:30"}


@pytest.mark.django_db
def test_two_teachers_meet_when_the_week_needs_it_and_not_by_accident(rule_on) -> None:
    """The later time is a little dearer than nine, and there is room for both. Mutation:
    ``SAME_TIME_PRICE = 0``."""
    sc, board, key = _narrow_week("no accident", sections=2)
    one, two = _solved(sc, board, key, "ann", "bob").values()
    assert not one & two


@pytest.mark.django_db
def test_two_teachers_sections_do_not_pull_each_other(rule_on) -> None:
    """With four free days each has the best time, nine, on days of its own. Mutation: the
    old closeness, which wants every two sections of a course back to back."""
    sc, board, key = _narrow_week("apart", sections=2)
    sc.blocked_slots = [cell for cell in sc.blocked_slots if cell["day"] not in ("MON", "WED")]
    sc.save()
    one, two = _solved(sc, board, key, "ann", "bob").values()
    assert {start for _day, start in one | two} == {"09:00"}
    assert not one & two


def _polished(monkeypatch, *who, locked: bool) -> dict[str, list[tuple[int, int]]] | None:
    """Course X of two sections of one class, one seat each, and two students who also
    need course B, locked at the time of X S1. Two times are free besides: that of
    X S2, and one that costs the search a little more (course C stands there)."""
    from core.services import timetable_cpsat_polisher as polisher
    from core.services.timetable_assignment_models import RiskTier, StudentProfile
    from core.services.timetable_autoplace import (
        DEFAULT_LAB_SLOTS,
        DEFAULT_SLOTS,
        WEEKDAYS,
        placeable_slots,
    )
    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate

    shared = {("B", "X"): 2, ("C", "X"): 1}
    monkeypatch.setattr(polisher, "build_cross_board_overlap_matrix", lambda _id: shared)
    sc, _board = ots.scenario("polish")
    sc.blocked_slots = [
        {"day": day, "start": slot["start"]}
        for day in WEEKDAYS
        for slot in placeable_slots(DEFAULT_SLOTS) + placeable_slots(DEFAULT_LAB_SLOTS)
        if day != "SUN" or slot["start"] not in ("09:00", "10:30", "13:00")
    ]
    sc.save(update_fields=["blocked_slots"])
    early, late, noon = (SectionMeeting(0, start, start + 75) for start in (540, 630, 780))
    sections = [
        SectionState("X_S1", "X", [early], 1, 0),
        SectionState("X_S2", "X", [late], 1, 0),
        SectionState("B_S1", "B", [early], 30, 0),
        SectionState("C_S1", "C", [noon], 30, 0),
    ]
    profiles = {s: StudentProfile(s, "AI", ["X", "B"], RiskTier.C, 0) for s in ("s1", "s2")}
    with th.holders_scope(holders(*who) if who else None):
        found = polisher.polish_scenario_with_cpsat(
            sc.id,
            sections,
            profiles,
            {},
            evaluate_generated_timetable_candidate("current", sections, profiles, {}),
            time_limit_seconds=5,
            locked_section_ids={"B_S1", "C_S1", *(["X_S2"] if locked else [])},
        )
    if found is None:
        return None
    return {
        section.section_id: [(m.day, m.start_min) for m in section.meetings]
        for section in (*sections, *found["improved_sections"])  # a locked one stays
    }


@pytest.mark.django_db
@pytest.mark.parametrize("locked", [False, True], ids=["free", "locked"])
def test_the_polish_uses_the_time_of_another_teachers_section(monkeypatch, locked) -> None:
    """Both students get a seat when both sections stand beside each other: with two
    teachers that is a week, with one, or outside the rule, it is not. Mutation: leave
    out either ``may_meet`` of ``timetable_cpsat_polisher``."""
    week = _polished(monkeypatch, "ann", "bob", locked=locked)
    assert week is not None and week["X_S1"] == week["X_S2"] == [(0, 630)]


@pytest.mark.django_db
@pytest.mark.parametrize("who", [("ann", "ann"), (None, None), ()], ids=["one", "none", "off"])
@pytest.mark.parametrize("locked", [False, True], ids=["free", "locked"])
def test_the_polish_keeps_the_sections_of_one_teacher_apart(monkeypatch, locked, who) -> None:
    """It finds them two times, and does not lose the gain to a week that is refused
    afterwards. Mutation: ``if True`` in place of either ``may_meet``."""
    week = _polished(monkeypatch, *who, locked=locked)
    assert week is not None
    assert sorted(week["X_S1"] + week["X_S2"]) == [(0, 630), (0, 780)]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("rule", "named", "closes"),
    [(True, True, True), (True, False, False), (False, True, False)],
    ids=["two teachers", "one without a teacher", "switched off"],
)
def test_a_teachers_gap_closes_beside_another_teachers_section(
    settings, rule, named, closes
) -> None:
    """Dr Amal teaches at 09:00 and at 13:00 on Monday. The one time between holds the
    other section of both courses, so her gap closes only where hers may stand beside
    it. Mutation: let ``_course_busy`` ask the times of the course, as without the rule."""
    from core.services.timetable_autoplace import (
        DEFAULT_LAB_SLOTS,
        DEFAULT_SLOTS,
        WEEKDAYS,
        placeable_slots,
    )
    from core.services.timetable_instructor_compaction import compact_instructor_schedules

    values = {
        **RULE_ON,
        "TIMETABLE_SAME_TIME_TEACHERS": rule,
        "TIMETABLE_INSTRUCTOR_COMPACTION_ENABLED": True,
        "TIMETABLE_INSTRUCTOR_COMPACTION_TIME_BUDGET_SECONDS": 0,
        "TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED": True,
    }
    for name, value in values.items():
        setattr(settings, name, value)
    sc, board = ots.scenario(f"gap {rule} {named}")
    sc.blocked_slots = [
        {"day": day, "start": slot["start"]}
        for day in WEEKDAYS
        for slot in placeable_slots(DEFAULT_SLOTS) + placeable_slots(DEFAULT_LAB_SLOTS)
        if day != "MON" or slot["start"] not in ("09:00", "10:30", "13:00")
    ]
    sc.slot_config, sc.lab_slot_config = DEFAULT_SLOTS, DEFAULT_LAB_SLOTS
    sc.save()
    for n in (1, 2, 3):
        Room.objects.create(
            room_code=f"R{n}", department="AI", capacity=50, room_type="lecture", section="M"
        )
    amal = ots.instructor("Dr Amal")
    first = {}
    for code, start, end, other in (
        ("CS163", "09:00", "10:15", "Dr Badr"),
        ("MATH243", "13:00", "14:15", "Dr Careem"),
    ):
        key = ots.requirement("AI", code, code)
        ots.budget(sc, key, 2)
        first[code] = ots.section(sc, key, "S1")
        ots.place(board, first[code], [("MON", start, end)])
        _typed(sc, first[code], amal)
        second = ots.section(sc, key, "S2")
        ots.place(board, second, [("MON", "10:30", "11:45")], locked=True)
        if named:
            _typed(sc, second, ots.instructor(other))
    with sta.board_holders_scope(sc.id):
        report = compact_instructor_schedules(sc.id)
    assert report["enabled"] and "note" not in report, report.get("note")
    week = _weeks_of_course(sc)
    beside = {code: week[code]["S1"] == week[code]["S2"] for code in week}
    assert (sum(beside.values()) == 1) is closes, week
    if not closes:
        assert week["CS163"]["S1"] == {("MON", "09:00")}
        assert week["MATH243"]["S1"] == {("MON", "13:00")}


def _typed(sc, ts, person) -> None:
    """The name a person typed for a section, as the page saves it."""
    SectionInstructor.objects.create(
        scenario=sc,
        course_key=ts.course_key,
        section=ts.section,
        instructor=person,
        source="manual",
    )


def _weeks_of_course(sc) -> dict[str, dict[str, set[tuple[str, str]]]]:
    out: dict[str, dict[str, set[tuple[str, str]]]] = {}
    for row in SectionPlacement.objects.filter(board__scenario=sc).select_related("term_section"):
        times = out.setdefault(row.term_section.course_code, {})
        times.setdefault(row.term_section.section, set()).add((row.day, str(row.start_time)[:5]))
    return out


# ── Back to back in the ranking: a price, and a brake on optional steps ──


def _evaluation(apart: int | None, score=(0,) * 9, *, days: int = 4, english: int | None = None):
    quality: dict = {
        "instructor_schedule": {
            "working_days": days,
            "idle_minutes": 0,
            "working_days_by_instructor": {"7": days},
            "idle_minutes_by_instructor": {"7": 0},
            "affected_instructors": 1,
        }
    }
    if apart is not None:
        quality["section_pairs"] = {"wanted": 10, "apart": apart}
    if english is not None:
        quality["english_access"] = {
            "violations": english,
            "blocked_students": 0,
            "time_unseated": 0,
            "by_course": {},
            "pairs": [],
            "capacity_short": {},
            "placed_sections": 10,
        }
    return TimetableEvaluationResult("x", tuple(score), {}, [], [], [], [], quality_score=quality)


HAND = (0, 0, 0, 0, 5000, 2, 0, 0, 0)
LESS_WAITING = (0, 0, 0, 0, 4000, 2, 0, 0, 0)


def _policy_from(board):
    """The day-off policy of a run that starts from ``board``."""
    from core.services.timetable_optimisation_policy import DayOffAnchor, DayOffPolicy

    anchor = DayOffAnchor.from_metrics(board.quality_score["instructor_schedule"], padded=True)
    assert anchor is not None
    return DayOffPolicy(anchor, tuple(board.lexicographic_score), "test")


def _better(way: str, settings, candidate, hand) -> bool:
    """Whether ``candidate`` beats the board in ``hand`` by one of the rankings."""
    from core.services import timetable_optimisation_policy as policy

    if way == "students only":
        settings.TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED = False
    if way == "a list":
        return policy.evaluation_order_key(candidate) < policy.evaluation_order_key(hand)
    if way.startswith("finished"):
        settings.TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY = "days off" in way
        assert policy.is_day_off_policy_active() is ("days off" in way)
        return policy.finished_timetable_is_better(candidate, hand)
    compare = policy.stage_is_better if "stage" in way else policy.evaluation_is_better
    with policy.day_off_scope(_policy_from(hand) if "days off" in way else None):
        return compare(candidate, hand)


@pytest.mark.parametrize(
    "way",
    [
        "a step",
        "a stage",
        "a step, days off",
        "a stage, days off",
        "students only",
        "a list",
        "finished",
        "finished, days off",
    ],
)
@pytest.mark.parametrize("layout", ["tiers", "older"])
def test_a_class_apart_costs_the_same_in_every_ranking(rule_on, way, layout) -> None:
    """One class fewer apart is worth ``CLASS_APART_MINUTES`` of waiting, not one minute
    more, whichever way two boards are compared; without the band only the waiting
    counts. Mutation: compare one of them by the score itself."""
    from core.services.timetable_optimisation_policy import CLASS_APART_MINUTES

    def board(apart, waiting):
        tiers = (0, 0, 0, 0, waiting, 2, 0, 0, 0)
        return _evaluation(apart, tiers if layout == "tiers" else tiers[:4] + (waiting, 2))

    hand = board(3, 5000)
    worth, too_much = 5000 + CLASS_APART_MINUTES - 1, 5000 + CLASS_APART_MINUTES + 1
    assert _better(way, rule_on, board(2, worth), hand)
    assert not _better(way, rule_on, board(2, too_much), hand)
    assert _better(way, rule_on, board(2, too_much + CLASS_APART_MINUTES), board(4, 5000)) is False
    assert _better(way, rule_on, board(1, worth + CLASS_APART_MINUTES), hand)
    assert not _better(way, rule_on, board(None, 5001), board(None, 5000))
    assert _better(way, rule_on, board(None, 4999), board(None, 5000))


def test_the_price_ranks_and_nothing_else(rule_on) -> None:
    """The score that is gated and saved does not carry the price: a spare day off is
    given up for the students alone, not for a class back to back. Mutation: measure
    the board with the priced score."""
    from core.services.timetable_optimisation_policy import ranked_score

    board = _evaluation(3, HAND)
    assert ranked_score(board) == (0, 0, 0, 0, 6200, 2, 0, 0, 0)
    assert board.lexicographic_score == HAND
    assert ranked_score(_evaluation(None, HAND)) == HAND
    hand, together = _evaluation(3, HAND, days=3), _evaluation(1, HAND, days=4)
    policy = _policy_from(hand)
    assert not policy.core(together, hand) and not policy.step(together, hand, base=hand)
    for_students = _evaluation(3, LESS_WAITING, days=4)
    assert policy.core(for_students, hand) and policy.step(for_students, hand, base=hand)


def _last_polish(held, start: tuple[int, int], **how) -> tuple[int, int]:
    """Where the last stage of a run leaves S2 of course X, which starts at ``start``.
    S1 is at nine and full; the only student has a class at one o'clock besides, and
    waits less when S2 comes after it than when it comes before."""
    from core.services.timetable_assignment_models import (
        CanonicalPattern,
        RiskTier,
        StudentProfile,
    )
    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
    from core.services.timetable_secondary_recovery import recover_secondary_quality

    def at(times: tuple[int, int]) -> CanonicalPattern:
        meeting = SectionMeeting(0, *times)
        return CanonicalPattern(
            f"p{times[0]}", "", [meeting], "lecture", "75", False, 1, frozenset({0}), ""
        )

    def section(sid: str, times: tuple[int, int], seats: int) -> SectionState:
        meetings = [SectionMeeting(0, *times)]
        return SectionState(
            sid,
            sid[0],
            meetings,
            seats,
            0,
            pattern_id=f"p{times[0]}",
            pattern_family="lecture",
        )

    sections = {
        "X_S1": section("X_S1", NINE, 0),
        "X_S2": section("X_S2", start, 1),
        "C_S1": section("C_S1", ONE, 1),
    }
    students = {"s": StudentProfile("s", "AI", ["C", "X"], RiskTier.C, 0)}
    with th.holders_scope(held):
        before = evaluate_generated_timetable_candidate(
            "before", list(sections.values()), students, {}, None, {"C": "T1", "X": "T1"}
        )
        after = recover_secondary_quality(
            current_eval=before,
            sections_by_id=sections,
            pattern_catalog={"lecture": [at(times) for times in (TEN, (885, 960))]},
            student_profiles=students,
            course_rigidity={},
            room_evaluator=lambda _sections: {"unassigned_count": 0, "unassigned_section_ids": []},
            course_tiers={"C": "T1", "X": "T1"},
            locked_section_ids={"X_S1", "C_S1"},
            **how,
        )
    (moved,) = [s for s in after["improved_sections"] if s.section_id == "X_S2"]
    return moved.meetings[0].start_min, moved.meetings[0].end_min


def test_the_last_polish_weighs_a_pair_against_the_waiting_too(rule_on) -> None:
    """Twenty-five minutes less waiting move S2 away from its teacher's other section
    when somebody else teaches it, and bring it back when it is the same teacher.
    Mutation: let the last stage read the waiting alone."""
    after_one = (885, 960)
    assert _last_polish(holders("ann", "bob"), TEN) == after_one
    assert _last_polish(None, TEN) == after_one
    assert _last_polish(holders("ann", "ann"), TEN) == TEN
    assert _last_polish(holders("ann", "ann"), after_one) == TEN
    # And when it looks at every move before it takes the best one.
    late, best = (990, 1065), {"first_improvement": False, "max_polish_iterations": 1}
    assert _last_polish(holders("ann", "bob"), late, **best) == after_one
    assert _last_polish(holders("ann", "ann"), late, **best) == TEN


def test_less_waiting_never_takes_a_teachers_two_sections_apart(rule_on) -> None:
    """Back to back comes before waiting (the owner's order). Mutation: drop
    ``section_pairs_refuse`` from ``evaluation_is_better``."""
    from core.services.timetable_optimisation_policy import evaluation_is_better

    assert evaluation_is_better(_evaluation(3, LESS_WAITING), _evaluation(3, HAND))
    assert not evaluation_is_better(_evaluation(4, LESS_WAITING), _evaluation(3, HAND))
    # Without the band (the rule off) nothing is asked.
    assert evaluation_is_better(_evaluation(None, LESS_WAITING), _evaluation(None, HAND))
    # The board it may not fall behind is the one in hand, not the trial before.
    assert evaluation_is_better(
        _evaluation(4, LESS_WAITING),
        _evaluation(2, HAND),
        feasibility_ceilings=_evaluation(4, HAND),
    )


@pytest.mark.parametrize("days_off", [False, True])
def test_a_whole_stage_weighs_a_pair_and_is_not_refused_for_it(rule_on, days_off) -> None:
    """A stage may take a class apart for a waiting worth more than its price: only the
    single steps are refused. Mutation: ask ``section_pairs_refuse`` in
    ``_stage_relation``."""
    from core.services import timetable_optimisation_policy as policy

    hand = _evaluation(3, HAND)
    worth_it, not_worth_it = _evaluation(4, LESS_WAITING), _evaluation(6, LESS_WAITING)
    with policy.day_off_scope(_policy_from(hand) if days_off else None):
        assert policy.stage_is_better(worth_it, hand) and policy.stage_vetoes(worth_it, hand)
        assert not policy.stage_is_better(not_worth_it, hand)
        assert policy.stage_vetoes(not_worth_it, hand)
        assert not policy.evaluation_is_better(worth_it, hand)


def test_a_seat_a_free_day_and_english_come_before_a_pair(rule_on) -> None:
    from core.services.timetable_optimisation_policy import evaluation_is_better

    core_seat = (0, 0, 0, 0, 5000, 2, 0, 0, 0)
    assert evaluation_is_better(_evaluation(4, core_seat), _evaluation(3, (0, 0, 1, *HAND[3:])))
    # As many courses without a seat, but one student at high risk fewer; or, where the
    # teachers do not come first, a shared course in place of a main one.
    for hard, in_hand, teachers_first in (
        ((1, 0, 1, 0), (2, 0, 1, 0), True),
        ((0, 0, 0, 1), (0, 0, 1, 0), False),
    ):
        rule_on.TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED = teachers_first
        assert evaluation_is_better(
            _evaluation(4, (*hard, *HAND[4:])), _evaluation(3, (*in_hand, *HAND[4:]))
        )
        assert not evaluation_is_better(
            _evaluation(4, (*in_hand, *LESS_WAITING[4:])), _evaluation(3, (*in_hand, *HAND[4:]))
        )
    rule_on.TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED = True
    # A seat in a course of the last tier has its own price: here it is worth the class.
    seat = (0, 0, 0, 0, 4500, 1, 0, 0, 0)
    assert evaluation_is_better(_evaluation(4, seat), _evaluation(3, HAND))
    assert not evaluation_is_better(_evaluation(4, (*seat[:5], 2, 0, 0, 0)), _evaluation(3, HAND))
    # The older score has one count of the courses without a seat, then the waiting.
    old_hand = _evaluation(3, (0, 0, 2, 0, 900, 0))
    assert evaluation_is_better(_evaluation(4, (0, 0, 1, 0, 900, 1)), old_hand)
    assert not evaluation_is_better(_evaluation(4, (0, 0, 2, 0, 100, 0)), old_hand)
    first_free_day = _evaluation(4, LESS_WAITING, days=4)
    assert evaluation_is_better(first_free_day, _evaluation(3, HAND, days=5))
    another_day = _evaluation(4, LESS_WAITING, days=3)
    assert not evaluation_is_better(another_day, _evaluation(3, HAND, days=4))
    rule_on.TIMETABLE_ENGLISH_ACCESS_RULE = True
    assert evaluation_is_better(
        _evaluation(4, LESS_WAITING, english=0), _evaluation(3, HAND, english=5)
    )
