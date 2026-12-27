"""Repair step 3: a time blocked by one other section alone, offered with that
section moved too (2026-12-21).

On a production board AI371 S1 - its course's only section - blocked 7 of AI352
S1's times: no clash-free pair of the two courses was left there. Such a time is
tried again with the partner section moved to one of its own day patterns. The
pair is hard-checked as one move set (the check approve and apply run), solved
with the partner's own students in the component, and shown for planning only:
a simulation run's candidates alone.
"""

from __future__ import annotations

import pytest

from core.models import (
    DeliveryBoard,
    SectionPlacement,
    Student,
    StudentTermSection,
    TermSection,
    TimetableScenario,
)
from core.services import board_ownership, timetable_overlap
from core.services import timetable_repair as repair_service
from core.services.student_helpers import normalize_code
from core.services.timetable_demand import StudentCourseDemand

pytestmark = pytest.mark.django_db

SLOTS = [
    {"label": "A", "start": "09:00", "end": "10:15"},
    {"label": "B", "start": "11:00", "end": "12:15"},
]
SHARED = set(range(1, 26))  # 25 students need both courses: over HARD_OVERLAP_THRESHOLD
AT_B = ("11:00", "12:15")


def _scenario() -> tuple[TimetableScenario, DeliveryBoard]:
    scenario = TimetableScenario.objects.create(
        academic_year="1448", term="1", name="Partner moves", status="draft", slot_config=SLOTS
    )
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="AI M T1", nominal_term=1, program="AI", target_size=30
    )
    return scenario, board


def _section(scenario: TimetableScenario, code: str) -> TermSection:
    return TermSection.objects.create(
        scenario=scenario,
        course_code=code,
        course_number=code,
        course_key=code,
        course_name=code,
        section="S1",
        available_capacity=30,
        registered_count=0,
        source_tag="test",
    )


def _place(board: DeliveryBoard, section: TermSection, day: str, start: str, end: str):
    return SectionPlacement.objects.create(
        board=board, term_section=section, day=day, start_time=start, end_time=end
    )


def _demand(monkeypatch: pytest.MonkeyPatch, demand: dict[str, set[int]]) -> None:
    def course_students(_scenario_id: int, course_keys) -> dict[str, set[int]]:
        wanted = {normalize_code(key) for key in course_keys}
        return {
            normalize_code(course): set(students)
            for course, students in demand.items()
            if normalize_code(course) in wanted
        }

    monkeypatch.setattr(timetable_overlap, "compute_course_students_map", course_students)


@pytest.fixture
def board(monkeypatch: pytest.MonkeyPatch):
    """AI352 S1 on TUE + THU 09:00; AI371 S1, its course's only section, on MON +
    WED 11:00; 25 students need both. Rooms are free: these tests are about times."""
    monkeypatch.setattr(
        repair_service, "preview_placement_slot_candidates", lambda _id: {"candidates": []}
    )
    monkeypatch.setattr(
        repair_service,
        "_select_room_for_candidate",
        lambda *_args, **_kwargs: ("", [], {"selected_room": "", "policy_clean": True}),
    )
    scenario, board = _scenario()
    ai352 = _section(scenario, "AI352")
    first = _place(board, ai352, "TUE", "09:00", "10:15")
    second = _place(board, ai352, "THU", "09:00", "10:15")
    ai371 = _section(scenario, "AI371")
    _place(board, ai371, "MON", *AT_B)
    _place(board, ai371, "WED", *AT_B)
    _demand(monkeypatch, {"AI352": SHARED, "AI371": SHARED})
    return {"scenario": scenario, "board": board, "first": first, "second": second, "ai371": ai371}


def _prepared(placement: SectionPlacement, partner_moves: bool = True) -> list[dict]:
    return repair_service._prepare_repair_candidate_rows(
        placement,
        limits={"max_candidates": 80},
        move_scope="lectures_only",
        partner_moves=partner_moves,
    )


def _pairs(prepared: list[dict]) -> list[dict]:
    return [row for row in prepared if row["generation"]["candidate_source"] == "partner_move"]


def _targets(row: dict, ids: set[int]) -> dict[int, tuple]:
    return {
        int(move["placement_id"]): (move["day"], move["start"], move["end"])
        for move in row["move_scope_payload"]["moves"]
        if int(move["placement_id"]) in ids
    }


def test_a_time_blocked_by_one_partner_section_is_offered_with_the_partner_moved(board) -> None:
    first, second, ai371 = board["first"], board["second"], board["ai371"]
    mine_ids = {first.id, second.id}
    partner_ids = set(
        SectionPlacement.objects.filter(term_section=ai371).values_list("id", flat=True)
    )
    before = {
        pid: (p.day, p.start_time, p.end_time)
        for pid, p in ((p.id, p) for p in SectionPlacement.objects.filter(id__in=partner_ids))
    }

    prepared = _prepared(first)

    blocked = [row for row in prepared if row["rejections"]]
    # 11:00 on MON or WED meets AI371 S1 with no clash-free pair left: 7 day pairs.
    assert len(blocked) == 7
    for row in blocked:
        assert any(
            cell[0] in {"MON", "WED"} and cell[1:] == AT_B
            for cell in _targets(row, mine_ids).values()
        )
    blocked_times = [_targets(row, mine_ids) for row in blocked]
    pairs = _pairs(prepared)
    assert len(pairs) == 7 * repair_service.PARTNER_KEPT_PER_TIME
    for row in pairs:
        mine, theirs = _targets(row, mine_ids), _targets(row, partner_ids)
        assert mine in blocked_times  # one of the blocked times...
        assert set(theirs) == partner_ids and theirs != before  # ...with AI371 S1 moved...
        assert not repair_service._targets_overlap(mine, theirs)  # ...out of its way
        assert row["rejections"] == []
        assert row["generation"]["partner"]["label"] == "AI371 S1"
        assert row["generation"]["partner"]["placement_ids"] == sorted(partner_ids)
        labels = {
            int(move["placement_id"]): move["section_label"]
            for move in row["move_scope_payload"]["moves"]
        }
        assert labels == {
            **dict.fromkeys(mine_ids, "AI352 S1"),
            **dict.fromkeys(partner_ids, "AI371 S1"),
        }
    # A run that can approve is never given them (simulation runs only).
    assert _pairs(_prepared(first, partner_moves=False)) == []
    # Two pairs that share AI352's times keep their own outcome rows.
    keys = {repair_service._repair_outcome_key(row["source_row"]) for row in pairs}
    assert len(keys) == len(pairs)


@pytest.mark.parametrize("frozen", ["locked", "external"])
def test_a_locked_or_externally_owned_partner_is_never_moved(
    board, monkeypatch: pytest.MonkeyPatch, frozen: str
) -> None:
    if frozen == "locked":  # a lock freezes a section's times
        SectionPlacement.objects.filter(term_section=board["ai371"], day="MON").update(
            is_locked=True
        )
    else:  # another scenario places it too: frozen, time and room
        monkeypatch.setattr(
            board_ownership, "external_shared_section_ids", lambda _sid: {board["ai371"].id}
        )

    searched = []
    real_targets = repair_service._partner_target_rows
    monkeypatch.setattr(
        repair_service,
        "_partner_target_rows",
        lambda *args: searched.append(args) or real_targets(*args),
    )

    prepared = _prepared(board["first"])

    assert len([row for row in prepared if row["rejections"]]) == 7
    assert _pairs(prepared) == []
    assert searched == []  # not even searched


def test_a_time_blocked_by_two_sections_is_no_one_partner_s_to_solve(
    board, monkeypatch: pytest.MonkeyPatch
) -> None:
    ai380 = _section(board["scenario"], "AI380")
    _place(board["board"], ai380, "MON", *AT_B)
    _demand(monkeypatch, {"AI352": SHARED, "AI371": SHARED, "AI380": SHARED})
    mine_ids = {board["first"].id, board["second"].id}

    pairs = _pairs(_prepared(board["first"]))

    # WED 11:00 is AI371's alone; MON 11:00 is AI371's and AI380's.
    assert pairs
    partner_ids = set(
        SectionPlacement.objects.filter(term_section=board["ai371"]).values_list("id", flat=True)
    )
    for row in pairs:
        assert ("MON", *AT_B) not in _targets(row, mine_ids).values()
        # A pair whose own check fails is dropped: AI371 back on MON 11:00 meets AI380.
        assert row["rejections"] == []
        assert ("MON", *AT_B) not in _targets(row, partner_ids).values()
    # Only the three WED 11:00 times without MON are AI371's alone to free.
    assert pairs[0]["generation"]["partner"]["search"]["blocked_times"] == 3


@pytest.mark.parametrize("lectures_block_too", [False, True])
def test_the_lab_of_a_partner_stays_and_goes_on_blocking(board, lectures_block_too: bool) -> None:
    """Lectures only: AI371 S1's lab blocks SUN 11:00, and no move of its lectures frees that."""
    ai371 = board["ai371"]
    SectionPlacement.objects.filter(term_section=ai371).delete()
    # The lab first: its id is the lowest of the meetings in the way.
    lab = _place(board["board"], ai371, "SUN", "11:00", "12:40")
    at = AT_B if lectures_block_too else ("16:00", "17:15")  # 16:00: out of AI352's way
    lecture_ids = {_place(board["board"], ai371, day, *at).id for day in ("MON", "WED")}
    mine_ids = {board["first"].id, board["second"].id}

    prepared = _prepared(board["first"])

    at_the_lab = [row for row in prepared if ("SUN", *AT_B) in _targets(row, mine_ids).values()]
    assert at_the_lab and all(row["rejections"] for row in at_the_lab)
    pairs = _pairs(prepared)
    assert bool(pairs) is lectures_block_too
    for row in pairs:
        assert set(_targets(row, lecture_ids | {lab.id})) == lecture_ids


def test_a_pair_whose_own_check_fails_is_dropped(board, monkeypatch: pytest.MonkeyPatch) -> None:
    """AI380, its course's only section, shares 25 students with AI371 alone: AI371
    may not move onto SUN 09:00, so those pairs fail their own check."""
    ai380 = _section(board["scenario"], "AI380")
    _place(board["board"], ai380, "SUN", "09:00", "10:15")
    other = set(range(26, 51))
    _demand(monkeypatch, {"AI352": SHARED, "AI371": SHARED | other, "AI380": other})
    partner_ids = set(
        SectionPlacement.objects.filter(term_section=board["ai371"]).values_list("id", flat=True)
    )

    pairs = _pairs(_prepared(board["first"]))

    assert pairs
    for row in pairs:
        assert row["rejections"] == []
        assert ("SUN", "09:00", "10:15") not in _targets(row, partner_ids).values()
    search = pairs[0]["generation"]["partner"]["search"]
    assert search["checked"] > search["kept"]  # checked, failed, dropped


def test_only_a_time_rejected_by_critical_overlaps_alone_is_a_partner_s() -> None:
    def conflict(*overlaps, **details) -> dict:
        rows = [{"id": pid, "severity": severity} for pid, severity in overlaps]
        return {"code": "TIME_OR_INSTRUCTOR_CONFLICT", "details": {"overlaps": rows, **details}}

    blocking = repair_service._blocking_placement_ids
    assert blocking([conflict((7, "critical"), (8, "warning"))]) == {7}
    assert blocking([conflict((7, "critical"), instructor_clashes=[{"id": 9}])]) == set()
    assert blocking([conflict((7, "critical")), {"code": "INSTRUCTOR_UNAVAILABLE"}]) == set()
    assert blocking([]) == set()


@pytest.mark.parametrize(
    ("max_checks", "kept_per_time", "kept", "cap_reached"),
    [(4, 3, 4, True), (30, 1, 7, False)],
)
def test_the_partner_search_is_bounded_and_says_so(
    board,
    monkeypatch: pytest.MonkeyPatch,
    max_checks: int,
    kept_per_time: int,
    kept: int,
    cap_reached: bool,
) -> None:
    monkeypatch.setattr(repair_service, "PARTNER_MAX_CHECKS", max_checks)
    monkeypatch.setattr(repair_service, "PARTNER_KEPT_PER_TIME", kept_per_time)

    pairs = _pairs(_prepared(board["first"]))

    assert len(pairs) == kept
    search = pairs[0]["generation"]["partner"]["search"]
    assert search == {
        "blocked_times": 7,
        "partner_sections": 1,
        "checked": kept,
        "kept": kept,
        "cap": max_checks,
        "cap_reached": cap_reached,
    }


def test_a_pair_is_solved_with_its_partner_s_section_course_and_students(
    board, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def build(*_args, **kwargs):
        calls.append(kwargs)
        return {
            "students": [],
            "truncated": True,
            "courses": list(kwargs["keep_course_keys"]),
            "sections": [{"id": 5}, {"id": 7}],
        }

    monkeypatch.setattr(repair_service, "_section_student_ids", lambda *_args: ({1, 2, 3}, False))
    monkeypatch.setattr(repair_service, "_blocked_student_ids_for_run", lambda *_args: [1])
    monkeypatch.setattr(repair_service, "build_affected_component", build)
    component = {
        "scenario_id": 1,
        "students": [{"student_id": 1}],
        "courses": ["AI371", "AI380"],
        "sections": [{"id": 6}],
        "blocked_demand": {"seen": 1},
    }
    plain = {"generation": {"candidate_source": "day_pattern"}}
    pair_a = {"generation": {"partner": {"term_section_id": 5, "course_key": "AI371"}}}
    pair_b = {"generation": {"partner": {"term_section_id": 5, "course_key": "AI371"}}}

    rows = repair_service._attach_partner_solver_components(
        None, board["first"], component, [plain, pair_a, pair_b], {"max_students": 300}
    )

    assert rows == [plain, pair_a, pair_b]
    assert "_solver_component" not in plain
    assert pair_a["_solver_component"] is pair_b["_solver_component"]  # one build per partner
    assert [call["extra_student_ids"] for call in calls] == [[2, 3]]
    assert calls[0]["keep_course_keys"] == ["AI371"]
    assert calls[0]["blocked_student_ids"] == [1]
    assert pair_a["_solver_component"]["blocked_demand"] == {"seen": 1}
    assert pair_a["generation"]["partner"]["solver_component"] == {
        "partner_students": 3,
        "requesters_capped": False,
        "added_students": 2,
        "extended": True,
        "covered": True,
        "truncated": True,
    }

    # The partner's section, course and students all in the run's component: as it is.
    monkeypatch.setattr(repair_service, "_section_student_ids", lambda *_args: ({1}, True))
    pair_c = {"generation": {"partner": {"term_section_id": 6, "course_key": "AI371"}}}
    repair_service._attach_partner_solver_components(None, board["first"], component, [pair_c], {})
    assert pair_c["_solver_component"] is component and len(calls) == 1
    assert pair_c["generation"]["partner"]["solver_component"]["requesters_capped"] is True

    # Every student there, but the partner's section cut from the component: built
    # again, its course kept whole.
    pair_d = {"generation": {"partner": {"term_section_id": 7, "course_key": "AI380"}}}
    repair_service._attach_partner_solver_components(None, board["first"], component, [pair_d], {})
    assert pair_d["_solver_component"] is not component
    assert calls[-1]["extra_student_ids"] == [] and calls[-1]["keep_course_keys"] == ["AI380"]


def test_a_pair_the_solver_could_not_see_is_dropped_and_logged(
    board, monkeypatch: pytest.MonkeyPatch
) -> None:
    logged = []

    def log(_run, level, message, payload=None, **_kwargs):
        logged.append((level, message, payload))

    monkeypatch.setattr(repair_service, "_log", log)
    monkeypatch.setattr(repair_service, "_section_student_ids", lambda *_args: ({1}, False))
    monkeypatch.setattr(repair_service, "_blocked_student_ids_for_run", lambda *_args: [])
    monkeypatch.setattr(
        repair_service,
        "build_affected_component",
        lambda *_args, **_kwargs: {"students": [], "courses": [], "sections": []},
    )
    plain = {"generation": {"candidate_source": "day_pattern"}}
    pair = {"generation": {"partner": {"term_section_id": 5, "course_key": "AI371"}}}
    component = {"scenario_id": 1, "students": [{"student_id": 1}], "courses": [], "sections": []}

    rows = repair_service._attach_partner_solver_components(
        None, board["first"], component, [plain, pair], {}
    )

    assert rows == [plain]
    assert "_solver_component" not in pair
    assert pair["generation"]["partner"]["solver_component"]["covered"] is False
    assert logged == [
        ("warning", "repair_partner_moves_dropped", {"partner_sections": [5], "candidates": 1})
    ]


def test_the_drafts_solve_a_pair_against_its_own_component(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []
    monkeypatch.setattr(
        repair_service,
        "_evaluate_repair_candidate_draft",
        lambda **kwargs: seen.append(kwargs["component"])
        or {"_candidate_index": kwargs["candidate_index"]},
    )
    run_component, pair_component = {"run": 1}, {"pair": 1}
    rows = [
        {"source_row": {"day": "SUN", "start": "09:00"}},
        {"source_row": {"day": "MON", "start": "09:00"}, "_solver_component": pair_component},
    ]

    repair_service._evaluate_repair_candidate_drafts(
        run=None,
        placement=None,
        component=run_component,
        limits={},
        prepared_rows=rows,
        prepared_candidate_count=2,
        selected_candidate_count=2,
        preparation_runtime_ms=0,
        outcome_runtime_ms=0,
        outcome_rows={},
        budget_started=0.0,
        worker_plan={"enabled": False},
    )

    assert seen == [run_component, pair_component]
    assert "_solver_component" not in rows[1]  # never persisted with the candidate


def test_the_component_takes_the_partner_students_it_is_seeded_with() -> None:
    scenario, board = _scenario()
    section = _section(scenario, "AI352")
    _place(board, section, "SUN", "09:00", "10:15")
    Student.objects.create(student_id=4242, name="Partner", program="AI", section="M")

    def students(**kwargs) -> set[int]:
        component = repair_service.build_affected_component(
            scenario.id, section, blocked_student_ids=[], **kwargs
        )
        return {int(row["student_id"]) for row in component["students"]}

    assert 4242 not in students()
    assert 4242 in students(extra_student_ids=[4242])


def test_the_partner_s_students_are_its_registered_ones_and_its_course_s_requesters(
    board, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Production has no section registrations: the solver seats students from
    demand there, so the partner's requesters count, as the target's do."""
    asked = []
    monkeypatch.setattr(
        repair_service,
        "_students_requesting_course",
        lambda scenario_id, course_key, limit: asked.append((scenario_id, course_key, limit))
        or [7, 8],
    )
    Student.objects.create(student_id=4243, name="Registered", program="AI", section="M")
    StudentTermSection.objects.create(
        student_id=4243,
        academic_year="1448",
        term="1",
        term_section=board["ai371"],
        source="test",
    )
    partner = {"term_section_id": board["ai371"].id, "course_key": "AI371"}

    students, capped = repair_service._section_student_ids(board["scenario"].id, partner, 300)

    assert students == {4243, 7, 8} and capped is False
    assert asked == [(board["scenario"].id, "AI371", 301)]  # one over: does the cap cut?
    # More requesters than the cap: the cap holds, and says so.
    assert repair_service._section_student_ids(board["scenario"].id, partner, 1) == (
        {4243, 7},
        True,
    )


def test_a_kept_course_and_its_sections_survive_the_course_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The neighbourhood is cut to ``max_courses`` alphabetically: a pair's partner
    course must stay, with its sections, or the solver never sees the partner move."""
    scenario, board = _scenario()
    target = _section(scenario, "AI352")
    _place(board, target, "SUN", "09:00", "10:15")
    partner = _section(scenario, "AI371")
    _place(board, partner, "MON", *AT_B)
    demand = [
        StudentCourseDemand(scenario_id=scenario.id, student_id=1, course_key=key, course_code=key)
        for key in ("AI352", "AI371")
    ]
    monkeypatch.setattr(repair_service, "load_scenario_course_demands", lambda *_a, **_k: demand)

    def built(**kwargs) -> tuple[list[str], set[int]]:
        component = repair_service.build_affected_component(
            scenario.id, target, blocked_student_ids=[], limits={"max_courses": 1}, **kwargs
        )
        return component["courses"], {int(row["id"]) for row in component["sections"]}

    courses, sections = built()
    assert "AI371" not in courses and partner.id not in sections  # the cut is real
    courses, sections = built(keep_course_keys=["AI371"])
    assert "AI371" in courses and partner.id in sections


def test_a_partner_on_another_board_too_is_never_moved(board) -> None:
    """A move takes one board's meetings along: a partner also placed on another
    board of the scenario would be left at two times, so it is no partner."""
    other = DeliveryBoard.objects.create(
        scenario=board["scenario"], label="AI F T1", nominal_term=1, program="AI", target_size=30
    )
    _place(other, board["ai371"], "SUN", *AT_B)

    assert _pairs(_prepared(board["first"])) == []
