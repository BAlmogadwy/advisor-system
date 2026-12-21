"""Repair step 2: whole-section day patterns and the publish check's H15 rule.

A repair of two or more meetings is offered every set of days (consecutive ones
included; owner, 2026-12-20), never a new three-consecutive-day run, and its
overlaps are judged as the publish check judges them (H15): critical only once
no clash-free pair of the two courses' sections is left, an untouched overlap
included.
"""

from __future__ import annotations

import pytest

from core.models import DeliveryBoard, SectionPlacement, TermSection, TimetableScenario
from core.services import timetable_overlap, timetable_repair_h15
from core.services import timetable_repair as repair_service
from core.services.student_helpers import normalize_code
from core.services.timetable_constraints import days_form_day_run
from core.services.timetable_repair_h15 import H15_EFFECT_CODE

pytestmark = pytest.mark.django_db

SLOTS = [
    {"label": "A", "start": "09:00", "end": "10:15"},
    {"label": "B", "start": "11:00", "end": "12:15"},
]
LAB_SLOTS = [{"label": "L1", "start": "13:00", "end": "14:40"}]
DAYS = ["SUN", "MON", "TUE", "WED", "THU"]
SHARED = set(range(1, 26))  # 25 students need both courses: over HARD_OVERLAP_THRESHOLD


def _minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _scenario() -> tuple[TimetableScenario, DeliveryBoard]:
    scenario = TimetableScenario.objects.create(
        academic_year="1448",
        term="1",
        name="Day patterns",
        status="draft",
        slot_config=SLOTS,
        lab_slot_config=LAB_SLOTS,
    )
    return scenario, _board(scenario, "AI M T1")


def _board(scenario: TimetableScenario, label: str) -> DeliveryBoard:
    return DeliveryBoard.objects.create(
        scenario=scenario, label=label, nominal_term=1, program="AI", target_size=30
    )


def _section(scenario: TimetableScenario, code: str, section: str = "S1") -> TermSection:
    return TermSection.objects.create(
        scenario=scenario,
        course_code=code,
        course_number=code,
        course_key=code,
        course_name=code,
        section=section,
        available_capacity=30,
        registered_count=0,
        source_tag="test",
    )


def _place(
    board: DeliveryBoard, section: TermSection, day: str, start: str, end: str, room: str = ""
) -> SectionPlacement:
    return SectionPlacement.objects.create(
        board=board, term_section=section, day=day, start_time=start, end_time=end, room=room
    )


@pytest.fixture
def quiet_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every meeting passes its own checks: these tests look at which times are offered."""
    monkeypatch.setattr(
        repair_service, "preview_placement_slot_candidates", lambda _id: {"candidates": []}
    )
    monkeypatch.setattr(
        repair_service,
        "_select_room_for_candidate",
        lambda *_args, **_kwargs: ("", [], {"selected_room": "", "policy_clean": True}),
    )
    monkeypatch.setattr(repair_service, "hard_feasibility_rejections", lambda *_a, **_k: [])


def _offered(placement: SectionPlacement, move_scope: str) -> list[dict[int, tuple]]:
    prepared = repair_service._prepare_repair_candidate_rows(
        placement, limits={"max_candidates": 80}, move_scope=move_scope
    )
    return [
        {
            int(move["placement_id"]): (move["day"], move["start"], move["end"])
            for move in row["move_scope_payload"]["moves"]
        }
        for row in prepared
    ]


def _days(targets: dict[int, tuple]) -> list[str]:
    return [cell[0] for cell in targets.values()]


def test_two_lectures_are_offered_every_day_pair_consecutive_days_included(
    quiet_checks: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario, board = _scenario()
    section = _section(scenario, "AI352")
    first = _place(board, section, "TUE", "09:00", "10:15")
    second = _place(board, section, "THU", "09:00", "10:15")
    reads = []
    real_map = timetable_repair_h15.build_course_students_map
    monkeypatch.setattr(
        timetable_repair_h15,
        "build_course_students_map",
        lambda *args: reads.append(args) or real_map(*args),
    )

    offered = _offered(first, "lectures_only")

    pairs = {tuple(sorted(set(_days(targets)), key=DAYS.index)) for targets in offered}
    assert len(pairs) == 10  # every pair of the five days...
    assert ("SUN", "MON") in pairs  # ...consecutive ones too
    assert len(offered) == 10 * len(SLOTS) - 1  # each pair at each time, less where it is now
    assert {first.id: ("TUE", "09:00", "10:15"), second.id: ("THU", "09:00", "10:15")} not in (
        offered
    )
    for targets in offered:
        assert set(targets) == {first.id, second.id}
        assert {_minutes(end) - _minutes(start) for _day, start, end in targets.values()} == {75}
        assert len({start for _day, start, _end in targets.values()}) == 1  # one time column
    assert len(reads) == 1  # one H15 judge for the whole analysis


@pytest.mark.parametrize(
    ("days", "a_run_may_stay"),
    [(("SUN", "TUE", "THU"), False), (("MON", "TUE", "WED"), True)],
)
def test_three_lectures_are_never_newly_put_on_three_consecutive_days(
    quiet_checks: None, days: tuple[str, ...], a_run_may_stay: bool
) -> None:
    scenario, board = _scenario()
    section = _section(scenario, "AI310")
    meetings = [_place(board, section, day, "09:00", "10:15") for day in days]

    offered = _offered(meetings[0], "lectures_only")

    runs = [targets for targets in offered if days_form_day_run(_days(targets))]
    if a_run_may_stay:
        assert runs  # the rule forbids a NEW run only
        assert len(offered) == 10 * len(SLOTS) - 1
    else:
        assert runs == []
        assert len(offered) == 7 * len(SLOTS) - 1  # the seven day triples that are no run


def test_lectures_only_leaves_the_lab_and_its_day_alone(quiet_checks: None) -> None:
    scenario, board = _scenario()
    section = _section(scenario, "AI201")
    first = _place(board, section, "SUN", "09:00", "10:15")
    second = _place(board, section, "TUE", "09:00", "10:15")
    _place(board, section, "WED", "13:00", "14:40")  # the lab stays

    offered = _offered(first, "lectures_only")

    # SUN, MON, TUE, THU are free of the lab: six pairs, less MON+TUE and TUE+THU
    # (a run with the lab's WED), at two times, less where they are now.
    assert len(offered) == 4 * len(SLOTS) - 1
    for targets in offered:
        assert set(targets) == {first.id, second.id}
        assert "WED" not in _days(targets)
        assert not days_form_day_run([*_days(targets), "WED"])


def test_all_sessions_patterns_keep_each_meeting_on_its_own_grid(quiet_checks: None) -> None:
    scenario, board = _scenario()
    section = _section(scenario, "AI202")
    lecture = _place(board, section, "MON", "09:00", "10:15")
    lab = _place(board, section, "WED", "13:00", "14:40")

    offered = _offered(lecture, "all_sessions")

    assert offered
    for targets in offered:
        assert set(targets) == {lecture.id, lab.id}
        lab_day, lab_start, lab_end = targets[lab.id]
        assert (lab_start, lab_end) == ("13:00", "14:40")  # the lab grid's column
        lecture_day, lecture_start, lecture_end = targets[lecture.id]
        assert lecture_day != lab_day
        assert _minutes(lecture_end) - _minutes(lecture_start) == 75


def test_shift_rows_that_are_no_pattern_are_still_offered(
    quiet_checks: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario, board = _scenario()
    section = _section(scenario, "AI204")
    first = _place(board, section, "SUN", "09:00", "10:15")
    second = _place(board, section, "TUE", "11:00", "12:15")  # another time column
    rows = [
        {"rank": 1, "kind": "lect", "day": "MON", "start": "09:00", "end": "10:15"},
        {"rank": 2, "kind": "lect", "day": "WED", "start": "09:00", "end": "10:15"},
    ]
    monkeypatch.setattr(
        repair_service, "preview_placement_slot_candidates", lambda _id: {"candidates": rows}
    )

    prepared = repair_service._prepare_repair_candidate_rows(
        first, limits={"max_candidates": 80}, move_scope="lectures_only"
    )

    shifts = [row for row in prepared if row["generation"]["candidate_source"] == "shift"]
    # MON keeps the section's shape (WED 11:00); WED would take TUE's lecture to FRI.
    [shift] = shifts
    moves = {move["placement_id"]: move for move in shift["move_scope_payload"]["moves"]}
    assert (moves[first.id]["day"], moves[second.id]["day"]) == ("MON", "WED")
    assert moves[second.id]["start"] == "11:00"
    assert len(prepared) == 1 + 10 * len(SLOTS)  # the shift and every one-column pattern


def test_a_one_meeting_move_keeps_the_slot_preview_rows(
    quiet_checks: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario, board = _scenario()
    section = _section(scenario, "AI203")
    first = _place(board, section, "SUN", "09:00", "10:15")
    _place(board, section, "TUE", "09:00", "10:15")
    rows = [{"rank": 1, "kind": "lect", "day": "MON", "start": "11:00", "end": "12:15"}]
    monkeypatch.setattr(
        repair_service, "preview_placement_slot_candidates", lambda _id: {"candidates": rows}
    )

    prepared = repair_service._prepare_repair_candidate_rows(
        first, limits={"max_candidates": 80}, move_scope="single_session"
    )

    assert [(row["day"], row["start"]) for row in prepared] == [("MON", "11:00")]
    assert prepared[0]["generation"]["candidate_source"] == "slot_preview"


def test_two_patterns_with_one_first_meeting_keep_their_own_outcome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def row(second_day: str, delta: int) -> dict:
        return {
            "day": "MON",
            "start": "09:00",
            "moves": [
                {"placement_id": 1, "day": "MON", "start": "09:00", "end": "10:15"},
                {"placement_id": 2, "day": second_day, "start": "09:00", "end": "10:15"},
            ],
            "student_outcome": {"blocked_students_delta": delta},
        }

    rows = [row("TUE", -1), row("WED", -3)]
    monkeypatch.setattr(
        repair_service,
        "preview_placement_student_outcome_candidates",
        lambda _placement_id, candidate_moves: {"candidates": rows},
    )

    outcomes = repair_service._student_outcome_rows(1, rows)

    assert len(outcomes) == 2
    key = repair_service._repair_outcome_key(rows[1])
    assert outcomes[key]["student_outcome"]["blocked_students_delta"] == -3


# -- H15 ---------------------------------------------------------------------


def _demand(monkeypatch: pytest.MonkeyPatch, demand: dict[str, set[int]]) -> None:
    """One course demand for both readers: validate_placement's overlap matrix
    and the judge's course map."""

    def course_students(_scenario_id: int, course_keys) -> dict[str, set[int]]:
        wanted = {normalize_code(key) for key in course_keys}
        return {
            normalize_code(course): set(students)
            for course, students in demand.items()
            if normalize_code(course) in wanted
        }

    monkeypatch.setattr(timetable_overlap, "compute_course_students_map", course_students)


def _move_rejections(moving: SectionPlacement, day: str, start: str, end: str) -> list[dict]:
    move = {"placement_id": moving.id, "day": day, "start": start, "end": end, "room": moving.room}
    return repair_service._hard_feasibility_rejections_for_move_set(
        placements_by_id={moving.id: moving}, moves=[move], planning_scope={}
    )


def _codes(rejections: list[dict]) -> list[str]:
    return [reason["code"] for reason in rejections]


def test_an_overlap_passes_while_a_clash_free_pair_of_sections_is_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario, board = _scenario()
    moving = _place(board, _section(scenario, "AI352"), "SUN", "09:00", "10:15", "R1")
    _place(board, _section(scenario, "AI342", "S1"), "MON", "09:00", "10:15", "R2")
    _place(board, _section(scenario, "AI342", "S2"), "WED", "11:00", "12:15", "R3")
    _demand(monkeypatch, {"AI352": SHARED, "AI342": SHARED})

    # The 25 students can take AI342 S2: the publish check lets this through.
    assert _move_rejections(moving, "MON", "09:00", "10:15") == []

    # The older rule (any overlap with 20 shared students) threw this time away.
    monkeypatch.setattr(repair_service, "_move_set_h15_judge", lambda *_args: None)
    assert _codes(_move_rejections(moving, "MON", "09:00", "10:15")) == [
        "TIME_OR_INSTRUCTOR_CONFLICT"
    ]


def test_an_overlap_is_rejected_once_no_clash_free_pair_is_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario, board = _scenario()
    moving = _place(board, _section(scenario, "AI352"), "SUN", "09:00", "10:15", "R1")
    _place(board, _section(scenario, "AI371"), "MON", "09:00", "10:15", "R2")  # its only section
    _place(board, _section(scenario, "AI342", "S1"), "MON", "09:00", "10:15", "R3")
    _place(board, _section(scenario, "AI342", "S2"), "WED", "11:00", "12:15", "R4")
    _demand(monkeypatch, {"AI352": SHARED, "AI371": SHARED, "AI342": SHARED})

    rejections = _move_rejections(moving, "MON", "09:00", "10:15")

    [reason] = rejections
    assert reason["code"] == "TIME_OR_INSTRUCTOR_CONFLICT"
    assert reason["message"] == "1 critical timetable issue(s)"  # AI371; AI342 keeps S2
    severity = {
        row["section"]: (row["severity"], row["blocked_students"])
        for row in reason["details"]["overlaps"]
    }
    assert severity == {"AI371-S1": ("critical", 25), "AI342-S1": ("warning", 0)}


def test_an_overlap_critical_before_the_move_is_not_its_effect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario, board = _scenario()
    other_board = _board(scenario, "AI M T2")
    only = _section(scenario, "AI371")  # meets MON and TUE at 09:00
    _place(board, only, "MON", "09:00", "10:15", "R1")
    _place(board, only, "TUE", "09:00", "10:15", "R1")
    moving = _place(other_board, _section(scenario, "AI352", "S1"), "MON", "09:00", "10:15", "R2")
    _place(board, _section(scenario, "AI352", "S2"), "TUE", "09:00", "10:15", "R3")
    _demand(monkeypatch, {"AI352": SHARED, "AI371": SHARED})
    # No clash-free pair before the move (S1 meets AI371 on MON, S2 on TUE), nor
    # after it: the publish check blocks the board already, not because of it.

    assert _move_rejections(moving, "TUE", "09:00", "10:15") == []


def test_a_move_that_takes_away_the_last_clash_free_pair_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario, board = _scenario()
    other_board = _board(scenario, "AI M T2")
    moving = _place(other_board, _section(scenario, "AI352", "S1"), "SUN", "09:00", "10:15", "R1")
    staying = _place(board, _section(scenario, "AI352", "S2"), "MON", "09:00", "10:15", "R2")
    only = _place(board, _section(scenario, "AI371"), "MON", "09:00", "10:15", "R3")
    _demand(monkeypatch, {"AI352": SHARED, "AI371": SHARED})
    # Today the 25 take AI352 S1 (SUN) with AI371: the MON overlap is a warning.

    rejections = _move_rejections(moving, "MON", "09:00", "10:15")

    # Nothing meets S1 on its own board, but no pair is left and the untouched
    # S2/AI371 overlap turns critical: the publish check would block it.
    assert _codes(rejections) == [H15_EFFECT_CODE]
    details = rejections[0]["details"]
    assert details["overlaps"][0]["ids"] == [staying.id, only.id]
    assert (details["shared_students"], details["overlap_count"]) == (25, 1)

    # A move that keeps a pair (S1 to TUE) has no effect.
    assert _move_rejections(moving, "TUE", "09:00", "10:15") == []


def test_an_effect_needs_the_two_courses_to_overlap_on_one_board(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario, board = _scenario()
    only = _place(board, _section(scenario, "AI371"), "MON", "09:00", "10:15", "R1")
    staying = _place(
        _board(scenario, "AI M T2"),
        _section(scenario, "AI352", "S2"),
        "MON",
        "09:00",
        "10:15",
        "R2",
    )
    moving = _place(
        _board(scenario, "AI M T3"),
        _section(scenario, "AI352", "S1"),
        "SUN",
        "09:00",
        "10:15",
        "R3",
    )
    _demand(monkeypatch, {"AI352": SHARED, "AI371": SHARED})
    assert only.board_id != staying.board_id

    # No pair is left after the move, but AI352 and AI371 meet on no board
    # together: the publish check, board by board, has no overlap to call critical.
    assert _move_rejections(moving, "MON", "09:00", "10:15") == []
