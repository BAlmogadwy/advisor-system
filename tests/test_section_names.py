"""A section can carry any name, and nothing is made up beside it.

The engines call the sections they make S1, S2, …. The registrar says M26, an
imported timetable F3. The teacher step took a course's sections for
S1..S<planned>: a course whose sections had other names got one more entry for
each of them, a section that does not exist, some with a teacher charged for it.
The placers named what they place by the same numbers, so a rebuild left the
course's own sections empty and made new ones beside them.

One rule now names the sections that are still to be placed
(``core/services/section_names.py``): for the teacher step, for the placers, for
the budget rows both workspace pages read, and for the refusal of a name in use.
"""

from __future__ import annotations

import ast
import re
from itertools import combinations, pairwise
from pathlib import Path

import pytest
from django.db import transaction

from core.models import (
    DeliveryBoard,
    PlannerJob,
    Room,
    ScenarioSectionBudget,
    SectionInstructor,
    SectionPlacement,
    TermSection,
)
from core.services import section_teacher_assignment as sta
from core.services.course_identity import planner_course_key
from core.services.timetable_autoplace import auto_place_scenario, free_section_labels
from core.services.timetable_workspace import compute_scenario_budget
from tests.one_teacher_support import (
    FLAG_ON,
    budget,
    engine_rows,
    instructor,
    link,
    place,
    requirement,
    scenario,
    section,
    unplace,
)
from tests.test_one_teacher_flag_parity import build_corpus

SLOTS = (
    ("08:00", "09:15"),
    ("09:30", "10:45"),
    ("11:00", "12:15"),
    ("12:30", "13:45"),
    ("14:00", "15:15"),
)
DAY_PAIRS = (("SUN", "TUE"), ("MON", "WED"))
RUN = {"max_iterations": 3, "run_chain": False, "run_cpsat": False, "max_chain_iterations": 2}


@pytest.fixture
def flags(settings):
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    settings.TIMETABLE_SECONDARY_RECOVERY_ENABLED = False
    settings.TIMETABLE_INSTRUCTOR_COMPACTION_TIME_BUDGET_SECONDS = 5
    return settings


def _weeks():
    """Weekly patterns that never overlap, one for each section."""
    for start, end in SLOTS:
        for days in DAY_PAIRS:
            yield [(day, start, end) for day in days]


def _timetable(placed=(), *, off=(), planned, locked=(), other_term=()):
    """One course of a men's timetable: ``placed`` on the board of its own term,
    ``other_term`` on another term's board, ``off`` on no board."""
    key = requirement("AI", "AI201", "ML")
    sc, board = scenario()
    sc.slot_config = [{"start": s, "end": e} for s, e in SLOTS]
    sc.lab_slot_config = []
    sc.save()
    later = DeliveryBoard.objects.create(
        scenario=sc, label="Term 4", nominal_term=4, program="AI", display_order=2
    )
    for code in ("R1", "R2", "R3"):
        Room.objects.create(room_code=code, capacity=60, room_type="lecture", department="AI")
    for name in ("Dr A", "Dr B"):
        link("AI", "AI201", instructor(name), role="primary" if name == "Dr A" else "co")
    budget(sc, key, planned)
    weeks = _weeks()
    for name in placed:
        place(board, section(sc, key, name), next(weeks), locked=name in locked)
    for name in other_term:
        place(later, section(sc, key, name), next(weeks), locked=name in locked)
    for name in off:
        section(sc, key, name)
    return sc, board, key


def _listed(sc) -> list[str]:
    """The sections the teacher step sees, in its own order."""
    return [slot.label for slot in sta.load_assignment(sc.id).slots]


def _row(sc, key) -> dict:
    return next(row for row in compute_scenario_budget(sc.id) if row["course_key"] == key)


def _names(sc, key=None) -> set[str]:
    rows = TermSection.objects.filter(scenario=sc)
    if key is not None:
        rows = rows.filter(course_key=key)
    return set(rows.values_list("section", flat=True))


def _placed(sc, key=None) -> set[str]:
    rows = SectionPlacement.objects.filter(board__scenario=sc)
    if key is not None:
        rows = rows.filter(term_section__course_key=key)
    return set(rows.values_list("term_section__section", flat=True))


def _rename(sc, to) -> None:
    """Every section of ``sc`` from ``S<n>`` to ``to(n)``, with its teacher row."""
    for model in (TermSection, SectionInstructor):
        for row in model.objects.filter(scenario=sc):
            row.section = to(int(row.section[1:]))
            row.save(update_fields=["section"])


# ── The rule ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("count", "in_use", "timetabled", "others", "expected"),
    [
        pytest.param(2, ["S1"], [], [], ["S2", "S3"], id="nothing of its own: new numbers"),
        pytest.param(2, ["M26"], [], ["S4", "M27"], ["M27", "S4"], id="its own before a new one"),
        pytest.param(1, ["M26"], ["M31"], ["M27"], ["M31"], id="in the timetable before taken off"),
        pytest.param(3, ["M26"], [], ["M27"], ["M27", "S1", "S2"], id="its own, then new ones"),
        pytest.param(2, [], [], ["M10", "M2", "M3"], ["M2", "M3"], id="M2 before M10"),
        pytest.param(2, ["S1"], [], ["S1", "S3"], ["S2", "S3"], id="a new number fills the gap"),
        pytest.param(1, [" m26 "], [], ["M26", "M27"], ["M27"], id="names compared trimmed, upper"),
        pytest.param(2, ["S1"], ["S2"], ["S2"], ["S2", "S3"], id="named twice, taken once"),
        pytest.param(1, [], [], ["", "  "], ["S1"], id="a blank name is no name"),
        pytest.param(0, ["S1"], ["S2"], ["S3"], [], id="none wanted"),
        pytest.param(-1, ["S1"], ["S2"], ["S3"], [], id="more placed than planned"),
    ],
)
def test_the_next_names_of_a_course(count, in_use, timetabled, others, expected) -> None:
    from core.services.section_names import next_section_names

    assert (
        next_section_names(count, in_use=in_use, timetabled=timetabled, others=others) == expected
    )


def test_a_course_with_numbered_sections_keeps_the_numbers_it_always_had() -> None:
    """The rule before this one was "the first S-numbers the board does not hold". For a
    course whose sections are S1..Sn it still is, whatever stands on the board."""
    from core.services.section_names import first_free_section_labels, next_section_names

    compared = 0
    for made in range(6):
        own = [f"S{n}" for n in range(1, made + 1)]
        for held in range(made + 1):
            for on_board in combinations(own, held):
                for planned in range(made, made + 3):
                    count = planned - held
                    assert next_section_names(
                        count, in_use=on_board, others=own
                    ) == first_free_section_labels(on_board, count)
                    compared += 1
    assert compared > 150


# ── The teacher step ──────────────────────────────────────────────────────


@pytest.mark.django_db
def test_the_teacher_step_lists_the_sections_there_are(flags) -> None:
    sc, _board, _key = _timetable(["M26", "M27"], planned=2)

    assert _listed(sc) == ["M26", "M27"]


@pytest.mark.django_db
def test_sections_with_numbers_are_listed_as_before(flags) -> None:
    sc, _board, _key = _timetable(["S1", "S3"], off=["S2"], planned=4)

    assert _listed(sc) == ["S1", "S2", "S3", "S4"]


@pytest.mark.django_db
def test_m2_is_listed_before_m10(flags) -> None:
    sc, _board, _key = _timetable(["M10", "M2"], planned=2)

    assert _listed(sc) == ["M2", "M10"]


@pytest.mark.django_db
def test_no_teacher_is_charged_for_a_section_that_does_not_exist(flags) -> None:
    sc, _board, key = _timetable(["M1", "M2", "M3", "M4"], planned=4)
    sta.prepare_section_teachers(sc.id, phase="layout")

    # D10: more than three sections, so each of the two teachers holds two, and
    # every one of the four is theirs. Counted with four more that do not
    # exist, half of the real ones could be left without a teacher.
    assert engine_rows(sc).keys() == {(key, name) for name in ("M1", "M2", "M3", "M4")}
    report = sta.coverage_of(sta.load_assignment(sc.id))
    assert report["tbd_sections"] == []


@pytest.mark.django_db
def test_more_sections_than_planned_add_no_entry(flags) -> None:
    # A stale S7 is one of the two that were planned, and M5 one too many.
    sc, _board, _key = _timetable(["M4", "M5", "S7"], planned=2)

    assert _listed(sc) == ["M4", "M5", "S7"]


@pytest.mark.django_db
def test_english_sections_without_a_full_week_are_listed_and_counted(flags) -> None:
    key = requirement("AI", "ENG101", "ENGLISH I")
    sc, board = scenario()
    for name, day in (("M31", "SUN"), ("M32", "MON")):  # one meeting of four
        place(board, section(sc, key, name), [(day, "09:00", "12:00")])

    for planned, new in ((3, ["S1"]), (1, [])):
        ScenarioSectionBudget.objects.filter(scenario=sc).delete()
        budget(sc, key, planned)
        shown = sta.load_assignment(sc.id, incomplete="collect")
        assert [slot.label for slot in shown.slots] == ["M31", "M32", *new]
        assert not any(slot.placed for slot in shown.slots)
        assert shown.status[f"{key}_M32"] == sta.STATUS_UNKNOWN


@pytest.mark.django_db
def test_a_layout_in_memory_is_listed_by_its_own_sections(flags) -> None:
    from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

    # M9 is on the stored boards and not in the layout; M8 is on no board at all.
    sc, _board, key = _timetable(["M4", "M9", "M10"], off=["M8"], planned=3)
    without_m9 = [
        state
        for state in build_section_states_for_scenario(sc.id)
        if state.section_id != f"{key}_M9"
    ]

    slots = sta.collect_slots(sc.id, sections=without_m9)

    assert [(slot.label, slot.placed) for slot in slots] == [
        ("M4", True),
        ("M9", False),
        ("M10", True),
    ]


# ── One name for a section that is still to be placed ─────────────────────


@pytest.mark.django_db
def test_every_reader_names_the_missing_section_the_same_way(flags) -> None:
    """The section taken off the board (S4) comes back under its own name: not as
    an S1 that never existed, which is the first number no placed section holds."""
    from core.services.timetable_workspace import SectionLabelInUse, assert_section_label_free

    sc, board, key = _timetable(["M22", "M23"], off=["S4"], planned=4)

    assert _listed(sc) == ["M22", "M23", "S1", "S4"]
    assert free_section_labels(board, key, 2) == ["S1", "S4"]
    assert _row(sc, key)["next_section_labels"] == ["S1", "S4"]

    TermSection.objects.filter(scenario=sc, section="S4").update(section="M21")

    assert _listed(sc) == ["M21", "M22", "M23", "S1"]
    assert free_section_labels(board, key, 1) == ["M21"]
    assert _row(sc, key)["next_section_labels"] == ["M21", "S1"]
    with pytest.raises(SectionLabelInUse) as refused:
        assert_section_label_free(sc.id, course_key=key, course_code="AI201", label="m22")
    assert refused.value.next_free == "M21"


@pytest.mark.django_db
def test_a_course_placed_in_full_still_names_one_more(flags) -> None:
    sc, _board, key = _timetable(["M1", "M2"], planned=2)

    row = _row(sc, key)

    assert row["remaining_sections"] == 0
    assert row["next_section_labels"] == ["S1"]


@pytest.mark.django_db
def test_a_section_on_another_terms_board_is_named_the_same_way_whatever_its_name(flags) -> None:
    """One section of the course stands on the next term's board. The board of the
    course's own term takes that one and the one on no board, as it always did;
    a new number beside them would be a section too many."""
    sc, board, key = _timetable(["S2"], other_term=["S3"], off=["S1"], planned=3)
    assert free_section_labels(board, key, 2) == ["S1", "S3"]

    for old, new in (("S2", "M4"), ("S3", "M3")):
        TermSection.objects.filter(scenario=sc, section=old).update(section=new)

    assert free_section_labels(board, key, 2) == ["M3", "S1"]


@pytest.mark.django_db
def test_a_new_number_is_never_the_name_of_a_section_another_owner_placed(flags) -> None:
    """A college section (it belongs to no timetable) stands on the other board as
    S1. This timetable cannot place it by its name, and must not call another S1."""
    sc, board, key = _timetable(["M4"], planned=3)
    later = DeliveryBoard.objects.get(scenario=sc, label="Term 4")
    college = TermSection.objects.create(
        scenario=None,
        academic_year="1448",
        term="2",
        course_key=key,
        course_code="AI201",
        course_number="AI201",
        course_name="ML",
        section="S1",
        source_tag="registrar",
    )
    place(later, college, [("THU", "08:00", "09:15")])

    assert free_section_labels(board, key, 2) == ["S2", "S3"]


# ── The placers ───────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_the_placer_puts_the_courses_own_section_back(flags) -> None:
    sc, _board, key = _timetable(["M22", "M23"], off=["M21"], planned=3)

    auto_place_scenario(sc.id, strategy="compact")

    assert _placed(sc, key) == {"M21", "M22", "M23"}
    assert _names(sc, key) == {"M21", "M22", "M23"}


@pytest.mark.django_db
def test_the_board_solver_places_sections_with_any_name(flags) -> None:
    from core.services.timetable_solver import persist_solver_result, solve_board

    sc, board, key = _timetable(["M27"], off=["M2A", "GROUP B"], planned=3)

    result = solve_board(board.id, time_limit_seconds=5)
    assert [row["section"] for row in result["placements"]] == ["GROUP B", "M2A"]
    persist_solver_result(board.id, result)

    assert _names(sc, key) == {"M27", "M2A", "GROUP B"}


@pytest.mark.django_db
def test_the_board_solver_starts_from_the_same_sections_first_placement(flags, monkeypatch) -> None:
    from ortools.sat.python import cp_model

    from core.services.timetable_solver import solve_board_with_hints

    _sc, board, key = _timetable([], off=["M2", "M10"], planned=2)
    hints = []
    monkeypatch.setattr(
        cp_model.CpModel, "add_hint", lambda _self, var, value: hints.append((str(var), value))
    )
    first = [
        {
            "course_code": key,
            "section": "M10",
            "meetings": [{"day": "MON", "start": "11:00"}, {"day": "WED", "start": "11:00"}],
        }
    ]

    result = solve_board_with_hints(board.id, first, time_limit_seconds=5)

    assert [row["section"] for row in result["placements"]] == ["M2", "M10"]
    # Both meetings of M10, the second of the two sections, and nothing of M2.
    assert len(hints) == 2


@pytest.mark.django_db
def test_names_change_nothing_but_the_names(flags) -> None:
    """The same timetable twice, once with S1.. and once with M21..: the same
    teachers, and the same times for the sections that are placed again."""

    class Undo(Exception):
        pass

    def teachers_and_times(sc) -> tuple[dict, set]:
        assignment = sta.load_assignment(sc.id)
        teachers = {slot.key: assignment.teacher[slot.key] for slot in assignment.slots}
        times = set(
            SectionPlacement.objects.filter(board__scenario=sc).values_list(
                "board__label",
                "term_section__course_key",
                "term_section__section",
                "day",
                "start_time",
                "room",
            )
        )
        return teachers, times

    sc = build_corpus()
    auto_place_scenario(sc.id, strategy="compact")
    sta.prepare_section_teachers(sc.id, phase="layout")
    # Two sections go: the placer has to put them back.
    for ts in TermSection.objects.filter(scenario=sc, section="S2").order_by("pk")[:2]:
        unplace(ts)
    outcomes = []
    for to in (lambda n: f"S{n}", lambda n: f"M{n + 20}"):
        with pytest.raises(Undo), transaction.atomic():
            _rename(sc, to)
            before = teachers_and_times(sc)
            auto_place_scenario(sc.id, strategy="compact")
            sta.prepare_section_teachers(sc.id, phase="layout")
            outcomes.append((before, teachers_and_times(sc)))
            raise Undo

    def renamed(state):
        teachers, times = state

        def new(name):
            return f"M{int(name[1:]) + 20}"

        return (
            {f"{k.rpartition('_')[0]}_{new(k.rpartition('_')[2])}": t for k, t in teachers.items()},
            {(b, course, new(name), *rest) for b, course, name, *rest in times},
        )

    numbered, registrar = outcomes
    assert len(numbered[1][1]) > len(numbered[0][1])  # the two came back
    assert [renamed(state) for state in numbered] == list(registrar)


# ── A rebuild keeps every section's name ──────────────────────────────────


def _named_corpus(*, lowered=True):
    """The two-board corpus, built, with the registrar's names; two sections were
    taken off on purpose, and the plan of their course ``lowered`` with them."""
    sc = build_corpus()
    auto_place_scenario(sc.id, strategy="compact")
    _rename(sc, lambda n: f"M{n + 20}")
    course = planner_course_key("CS114", "ALGORITHMS & DATA STRUCTURES")
    # Before the kept ones in every order of names.
    for name in ("M21", "M22"):
        unplace(TermSection.objects.get(scenario=sc, course_key=course, section=name))
    if lowered:
        rows = ScenarioSectionBudget.objects.filter(scenario=sc, course_key=course)
        rows.update(planned_sections=3)
    return sc, course


@pytest.mark.django_db
def test_optimise_puts_the_missing_sections_back_under_their_names(flags) -> None:
    """What the Optimise button runs. It first fills up a course that has fewer
    sections on the boards than planned: with the course's own ones."""
    from core.services.timetable_v2_runner import run_v2_optimisation_guarded

    sc, course = _named_corpus(lowered=False)
    sections = _names(sc)
    assert _placed(sc, course) == {"M23", "M24", "M25"}

    result = run_v2_optimisation_guarded(sc.id, mode="current", **RUN)

    assert not result.get("error") and not result.get("safety_blocked"), result
    assert _placed(sc, course) == {"M21", "M22", "M23", "M24", "M25"}
    assert _names(sc) == sections
    assert all(name.startswith("M") for _course, name in engine_rows(sc))


@pytest.mark.django_db
def test_a_full_optimise_keeps_the_names(flags) -> None:
    from core.services.timetable_v2_runner import run_v2_optimisation_guarded

    sc, course = _named_corpus()
    sections, on_boards = _names(sc), _placed(sc, course)
    assert on_boards == {"M23", "M24", "M25"}

    result = run_v2_optimisation_guarded(sc.id, mode="full", strategies=["compact"], **RUN)

    assert not result.get("error") and not result.get("safety_blocked"), result
    assert _names(sc) == sections  # nothing new, nothing under another name
    assert _placed(sc, course) == on_boards  # nor one of the two that were taken off
    assert all(name.startswith("M") for _course, name in engine_rows(sc))


@pytest.mark.django_db(transaction=True)
def test_a_rebuild_job_keeps_the_names(flags) -> None:
    from core.services.planner_job_runner import run_planner_job, submit_planner_job

    flags.TIMETABLE_PR7_ASYNC_PLANNER_ENABLED = True
    sc, course = _named_corpus()
    sections, on_boards = _names(sc), _placed(sc, course)

    job_id = submit_planner_job(scenario_id=sc.id, mode=PlannerJob.MODE_FULL_REBUILD, user=None)
    run_planner_job(job_id)

    job = PlannerJob.objects.get(id=job_id)
    assert job.status == PlannerJob.STATUS_SUCCEEDED, job.error_message
    assert _names(sc) == sections
    assert _placed(sc, course) == on_boards
    assert all(name.startswith("M") for _course, name in engine_rows(sc))


@pytest.mark.django_db
def test_the_names_a_rebuild_keeps_are_those_it_began_with(flags) -> None:
    """The boards are emptied and filled several times in one rebuild. What counts
    is what stood on them when it began, and only until it ends."""
    from core.services.section_names import keeping_section_names, kept_section_names

    sc, board, key = _timetable(["M30", "M31"], off=["M29"], planned=2)
    other, _other_board = scenario("another one")
    # A college section on the board is not one of the timetable's own.
    college = section(None, key, "M28")
    place(board, college, [("THU", "08:00", "09:15")])

    with keeping_section_names(sc.id):
        SectionPlacement.objects.filter(board=board).delete()
        assert free_section_labels(board, key, 2) == ["M30", "M31"]
        with keeping_section_names(sc.id):  # a step inside opens it again: still the first
            assert free_section_labels(board, key, 2) == ["M30", "M31"]
        assert _listed(sc) == ["M30", "M31"]
        assert not kept_section_names(other.id, key)
    assert not kept_section_names(sc.id, key)
    assert free_section_labels(board, key, 2) == ["M29", "M30"]


# ── Nobody else makes up numbers ──────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]
#: Who may make an S-number, by file and function, and why.
NUMBERS = {
    ("core/services/section_names.py", "first_free_section_labels"): "the rule",
    ("scheduler/domain/entities.py", "label"): "a timetable made from nothing",
    ("scheduler/intake.py", "build_snapshot"): "a timetable made from nothing",
}
_NUMBER_NEXT = re.compile(r"(?:^|[^A-Za-z0-9])S$")
_NUMBER_INSIDE = re.compile(r"(?:^|[^A-Za-z0-9])S(?:%[ds]|\{\w*\})")


def _numbers_in(source: str) -> set[str]:
    """The functions of ``source`` that make an S-number, or read a number out of a name."""

    def text(node, pattern) -> bool:
        return (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and bool(pattern.search(node.value))
        )

    found = set()

    def look(node, where) -> None:
        made = False
        match node:
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                where = node.name
            case ast.JoinedStr():  # f"S{n}"
                made = any(
                    text(part, _NUMBER_NEXT) and isinstance(following, ast.FormattedValue)
                    for part, following in pairwise(node.values)
                )
            case ast.BinOp(op=ast.Add()):  # "S" + str(n)
                made = text(node.left, _NUMBER_NEXT)
            case ast.BinOp(op=ast.Mod()):  # "S%d" % n
                made = text(node.left, _NUMBER_INSIDE)
            case ast.Attribute(attr="format"):  # "S{}".format(n)
                made = text(node.value, _NUMBER_INSIDE)
            case ast.Call(
                func=ast.Name(id="int"),
                args=[ast.Subscript(slice=ast.Slice(lower=ast.Constant(value=1)))],
            ):  # int(name[1:])
                made = True
        if made:
            found.add(where)
        for child in ast.iter_child_nodes(node):
            look(child, where)

    look(ast.parse(source), "")
    return found


@pytest.mark.parametrize(
    "line",
    [
        'name = f"S{n}"',
        'key = f"{course}_S{n}"',
        'name = "S" + str(n)',
        'name = "S%d" % n',
        'name = "S{}".format(n)',
        "number = int(name[1:])",
    ],
)
def test_the_guard_sees_a_made_up_number(line) -> None:
    assert _numbers_in(f"def f(n, name, course):\n    {line}\n") == {"f"}
    fine = """f"M{n}", f"PS{n}", f"{n} S", "S1", "AS%d" % n, int(n[:1])"""
    assert not _numbers_in(f'def f(n):\n    """S{{n}} is a number."""\n    return {fine}\n')


def test_section_numbers_are_made_in_one_place() -> None:
    """A course's sections are the ones it has. Who needs the name of one that is still to be
    placed asks ``core.services.section_names``: a count of S-numbers of its own is how sections
    that do not exist came into the lists."""
    found = {
        (path.relative_to(ROOT).as_posix(), where)
        for folder in ("core", "scheduler", "scripts", "ops")
        for path in sorted((ROOT / folder).rglob("*.py"))
        if "migrations" not in path.parts
        for where in _numbers_in(path.read_text(encoding="utf-8"))
    }

    assert found == set(NUMBERS)
