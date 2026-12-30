"""Whole runs with ``TIMETABLE_SAME_TIME_TEACHERS``: switched off no run ever asks who
holds a section; switched on, every board a run scores is scored with the holders of
its own map of teachers, and the run reports the score of the board it saves.

The rule: tests/test_section_holders.py. Each stage: tests/test_same_time_teachers.py.
"""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest

from core.models import SectionInstructor, SectionPlacement
from core.services import section_teacher_assignment as sta
from core.services import timetable_candidate_eval
from core.services import timetable_section_holders as th
from tests import one_teacher_support as ots
from tests.one_teacher_support import FLAG_ON
from tests.test_one_teacher_flag_parity import build_corpus
from tests.test_one_teacher_pipeline import (
    _current_run,
    _full_run,
    _score_of_saved_board,
    _start_without_a_teacher,
)
from tests.test_same_time_teachers import _five_sections, _narrow_week, _weeks_of
from tests.tw_slot_verdict_support import demand

pytestmark = pytest.mark.django_db


@pytest.fixture
def flags(settings):
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    settings.TIMETABLE_SECONDARY_RECOVERY_ENABLED = False
    settings.TIMETABLE_INSTRUCTOR_COMPACTION_TIME_BUDGET_SECONDS = 5
    return settings


@pytest.fixture
def rule_on(flags):
    flags.TIMETABLE_SAME_TIME_TEACHERS = True
    return flags


@pytest.fixture
def scored(monkeypatch) -> list:
    """The holders in force at each evaluation of a board (None: nobody asked)."""
    seen: list = []
    real = th.holders_in_force

    def asked():
        seen.append(real())
        return seen[-1]

    monkeypatch.setattr(timetable_candidate_eval, "holders_in_force", asked)
    return seen


def test_the_score_says_how_many_classes_of_one_teacher_stand_apart(rule_on) -> None:
    """Beside the score, never in it; and nothing without the holders. The second try of a
    run is judged with those of its own map. Mutations: leave the band out; judge the
    second try without ``map_holders_scope``."""
    from core.services.timetable_v2_runner import _attempt_evaluation

    sc, _board, key, _sections = _five_sections()  # S1 with S2 and S3 with S5: back to back
    demand(sc, key, range(970_001, 970_011))
    tried = _attempt_evaluation(sc.id, SimpleNamespace(final=sta.load_assignment(sc.id)))
    assert tried.quality_score["section_pairs"] == {"wanted": 4, "apart": 0}
    assert "section_pairs" not in _attempt_evaluation(sc.id, None).quality_score


def test_a_section_the_rule_leaves_open_is_put_down_to_the_teaching_times() -> None:
    """Its teacher was moved by the teaching-time repair and may not stand where he is
    now: not a teacher the run lost, so it does not block."""
    from core.services.timetable_v2_runner import _rule_attributed_tbd

    def map_with(status: str, reason: str | None = None):
        return SimpleNamespace(
            slots=[SimpleNamespace(key="X_S1")],
            status={"X_S1": status},
            tbd_reason={"X_S1": reason} if reason else {},
            teacher={"X_S1": 7 if status == "engine" else None},
        )

    left = map_with("tbd", "same_time")
    assert _rule_attributed_tbd(map_with("engine"), left, {"moved_instructors": [7]}) == ["X_S1"]
    assert _rule_attributed_tbd(map_with("engine"), left, {"moved_instructors": [8]}) == []


def test_the_english_repair_after_a_build_knows_who_holds_a_section(rule_on, monkeypatch) -> None:
    """It runs once the build's own scope is closed. Mutation: call it without
    ``board_holders_scope``."""
    from core.services import timetable_english_access_repair as repair

    asked: list = []
    monkeypatch.setattr(
        repair,
        "_repair_english_access",
        lambda *_args, **_kwargs: asked.append(th.holders_in_force()) or {"ran": False},
    )
    rule_on.TIMETABLE_ENGLISH_ACCESS_RULE = True
    sc, *_ = _five_sections()
    repair.enforce_english_access_after_build(sc.id, {})
    assert [held.scenario_id for held in asked] == [sc.id]


def test_a_build_stands_when_the_english_repair_cannot_read_the_teachers(
    rule_on, monkeypatch
) -> None:
    """The pass is optional: it says that it failed, and the build does not fail with it.
    Mutation: open ``board_holders_scope`` outside the pass's own ``try``."""
    from core.services import timetable_english_access_repair as repair

    def broken(*_args, **_kwargs):
        raise RuntimeError("no teachers")

    rule_on.TIMETABLE_ENGLISH_ACCESS_RULE = True
    sc, *_ = _five_sections()
    monkeypatch.setattr(sta, "load_assignment", broken)
    result: dict = {}
    report = repair.enforce_english_access_after_build(sc.id, result)
    assert (report["stop_reason"], report["error"]) == ("error", "RuntimeError: no teachers")
    assert result == {"english_access_repair": report}


def _rows(sc) -> list[tuple]:
    return sorted(
        SectionPlacement.objects.filter(board__scenario=sc).values_list(
            "term_section__course_key", "term_section__section", "day", "start_time", "end_time"
        )
    )


def _saved_score(sc) -> list[int]:
    with sta.board_holders_scope(sc.id):
        return _score_of_saved_board(sc)


def _one_person_in_two_places(sc) -> list[tuple[str, str]]:
    """Pairs of sections at one time that one teacher has (any course), read from the
    saved rows alone."""
    assignment = sta.load_assignment(sc.id)
    return [
        (a.key, b.key)
        for a, b in itertools.combinations(assignment.slots, 2)
        if assignment.teacher[a.key] is not None
        and assignment.teacher[a.key] == assignment.teacher[b.key]
        and sta._overlaps(a.meetings, b.meetings)
    ]


def test_switched_off_no_run_and_no_page_ever_asks_who_holds_a_section(
    flags, monkeypatch, scored
) -> None:
    """Nothing builds a :class:`SectionHolders`, so no check can answer differently
    from today's. Mutation: let ``holders_of`` forget to ask the switch."""
    from core.services import timetable_workspace as tw
    from core.services.timetable_autoplace import auto_place_scenario

    def never(*_args, **_kwargs):
        raise AssertionError("the holders were asked for with the rule off")

    monkeypatch.setattr(th.SectionHolders, "__init__", never)
    sc = build_corpus()
    assert _full_run(sc)["safety_blocked"] is False
    assert _current_run(sc)["safety_blocked"] is False
    sta.run_placer(sc.id, lambda: auto_place_scenario(sc.id), rebuild=False)
    sta.section_teacher_view(sc.id)
    tw.check_publish_readiness(sc.id)
    tw.detect_cross_board_conflicts(sc.id)
    # The pages: a board's alarms, a class's times and check, a new section's times.
    boards = {}
    for row in SectionPlacement.objects.filter(board__scenario=sc).select_related("term_section"):
        boards.setdefault(row.board_id, row)
    assert boards
    for board_id, row in boards.items():
        tw.detect_board_conflicts(board_id)
        tw.preview_placement_slot_candidates(row.pk, include_verdict=True)
        tw.validate_placement(
            board_id,
            row.day,
            row.start_time,
            row.end_time,
            row.room,
            row.term_section_id,
            exclude_placement_id=row.pk,
        )
        tw.preview_placement_student_evidence(row.pk)
        course = row.term_section
        new = tw.preview_planned_section_slot_candidates(
            board_id,
            course_code=course.course_code,
            course_key=course.course_key,
            include_verdict=True,
        )
        assert new["candidates"]
    assert scored and set(scored) == {None}


def test_every_board_a_run_scores_has_its_holders(rule_on, scored) -> None:
    """A score worked out without them is today's: it would charge two teachers for
    standing beside each other, and the run would judge two boards by two measures.
    Mutation: take ``holders_scope`` out of ``pinned_assignment``, or
    ``map_holders_scope`` out of a score the runner works out by itself."""
    rule_on.TIMETABLE_INSTRUCTOR_GAP_PENALTY_ENABLED = True
    sc = build_corpus()
    assert _full_run(sc)["safety_blocked"] is False
    built = len(scored)
    assert _current_run(sc)["safety_blocked"] is False
    assert built and len(scored) > built
    assert [at for at, held in enumerate(scored) if held is None] == []
    assert {held.scenario_id for held in scored} == {sc.id}


def test_a_run_reports_the_score_of_the_board_it_saves(rule_on) -> None:
    rule_on.TIMETABLE_INSTRUCTOR_GAP_PENALTY_ENABLED = True
    sc = build_corpus()
    for run in (_full_run, _current_run):
        result = run(sc)
        assert result["safety_blocked"] is False
        assert result["final_score"] == _saved_score(sc)
        assert _one_person_in_two_places(sc) == []
        assert sta.violations(sta.load_assignment(sc.id))["same_time"] == 0


def test_a_run_rolled_back_reports_the_saved_board_with_the_saved_holders(
    rule_on, monkeypatch, scored
) -> None:
    from core.services import timetable_v2_runner

    rule_on.TIMETABLE_INSTRUCTOR_GAP_PENALTY_ENABLED = True
    sc = build_corpus()
    assert _full_run(sc)["safety_blocked"] is False
    before, rows = _saved_score(sc), _rows(sc)
    _start_without_a_teacher(monkeypatch, sc, {})
    monkeypatch.setattr(
        timetable_v2_runner,
        "optimiser_safety_regression",
        lambda _before, _after: {"blocked": True, "regressions": [{"metric": "forced"}]},
    )
    result = _current_run(sc)
    assert result["safety_blocked"] is True
    assert result["final_score"] == before == _saved_score(sc)
    assert _rows(sc) == rows
    assert None not in scored


@pytest.mark.parametrize("day_off", [True, False], ids=["day off", "no day off"])
@pytest.mark.parametrize("busy", [False, True], ids=["free", "busy"])
def test_optimise_repairs_a_clash_made_by_hand_and_takes_no_teacher_away(
    rule_on, busy, day_off
) -> None:
    """Dr Amal has S1 and S2, nobody has S3 and S4, and somebody moved S4 to the time of
    S3: one supposed teacher, so a red alarm. The page allows it, and Optimise is there
    to repair it by moving a class. ``busy``: Dr Amal has a class of another course at
    that time, which is locked. Mutation: let the pick at the start of the run count the
    alarm before the sections without a teacher. Then it gives her S3, she loses S2 (or
    that other class), and the run is thrown away."""
    from tests.test_tw_move_suggestions import PRODUCTION

    for name, value in {**PRODUCTION, **FLAG_ON}.items():
        setattr(rule_on, name, value)
    rule_on.TIMETABLE_SECONDARY_RECOVERY_ENABLED = False
    rule_on.TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED = True
    rule_on.TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY = day_off
    sc, board = ots.scenario("moved by hand")
    key = ots.requirement("AI", "CS163", "DISCRETE")
    ots.budget(sc, key, 4)
    amal = ots.instructor("Dr Amal")
    ots.link("AI", "CS163", amal)
    nine, ten = ("09:00", "10:15"), ("10:30", "11:45")
    rows = [(key, "S1", ("SUN", "TUE"), nine), (key, "S2", ("SUN", "TUE"), ten)]
    if busy:
        other = ots.requirement("AI", "CS200", "OTHER")
        ots.budget(sc, other, 1)
        ots.link("AI", "CS200", amal)
        rows.append((other, "S1", ("MON", "WED"), nine))
        demand(sc, other, range(970_101, 970_131))
    hers = []
    for number, (course_key, label, days, time) in enumerate(rows):
        section = ots.section(sc, course_key, label)
        week = [(day, *time) for day in days]
        ots.place(board, section, week, room=f"R{number}", locked=course_key != key)
        SectionInstructor.objects.create(
            scenario=sc, course_key=course_key, section=label, instructor=amal, source="engine"
        )
        hers.append(f"{course_key}_{label}")
    for label in ("S3", "S4"):
        week = [(day, *nine) for day in ("MON", "WED")]
        ots.place(board, ots.section(sc, key, label), week, room=label)
    demand(sc, key, range(970_001, 970_041))

    before = sta.load_assignment(sc.id)
    assert sta.violations(before)["same_time"] == 1
    result = _current_run(sc)
    assert result["safety_blocked"] is False, result["safety_regression"]
    after = sta.load_assignment(sc.id)
    assert sta.violations(after)["same_time"] == 0
    assert after.teacher == before.teacher
    assert [section for section, teacher in after.teacher.items() if teacher] == sorted(hers)


@pytest.mark.parametrize("rule", [False, True], ids=["off", "on"])
def test_generate_gives_four_sections_a_time_where_two_had_one(flags, rule) -> None:
    """The whole Generate, not the placer alone: its checks and its repairs accept the
    week, and Optimise after it leaves every section its time."""
    flags.TIMETABLE_SAME_TIME_TEACHERS = rule
    sc, _board, key = _narrow_week(f"generate {rule}")
    demand(sc, key, range(970_001, 970_081))
    assert _full_run(sc)["safety_blocked"] is False
    assert len(_weeks_of(sc)) == (4 if rule else 2)
    assert _current_run(sc)["safety_blocked"] is False
    weeks = _weeks_of(sc)
    assert len(weeks) == (4 if rule else 2)
    held = sta.holders_of(sc.id, sta.load_assignment(sc.id))
    for a, b in itertools.combinations(sorted(weeks), 2):
        if weeks[a] & weeks[b]:
            assert held is not None and held.may_meet(f"{key}_{a}", f"{key}_{b}")
