"""Programme lanes on the timetable boards (display only, owner 2026-12-01).

The rule (``core/services/timetable_board_lanes.py``): a section's "Mainly for"
mark, else the programme with at least 70% of its seated students on the
board (inclusive, the programme Excel's own line), else Shared; with nobody
seated, the one programme asking for the course, else Shared. ``?lanes=1`` adds
the lanes to the lens reads from the same one seating; without it nothing
changes. No optimiser, seating, scheduler, planner or export module imports
the lanes.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    BoardStudentLink,
    DeliveryBoard,
    SectionPlacement,
    Student,
    TermSection,
    TimetableScenario,
)
from core.services import timetable_student_assignment as ssa
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.timetable_assignment_models import StudentAssignmentState, UnresolvedReason
from core.services.timetable_board_lanes import (
    SHARED,
    build_board_lanes,
    lane_for,
    programme_order_key,
)
from core.services.timetable_plan_lens import SeatingEvidence, seating_evidence
from tests._import_guard import load_time_imports
from tests._section_programme_fixture import AI2_IDS, DS_IDS
from tests.tw_scenario_seating_support import (
    apply_flags,
    build_seating_fixture,
    lens_url,
    quality_url,
    read,
)

ROOT = Path(__file__).resolve().parents[1]


# ── the rule ────────────────────────────────────────────────────────────────


def _lane(mix=None, *, mark="", programmes=("AI2", "DS2"), demand=None):
    return lane_for(mark=mark, mix=mix or {}, programmes=programmes, demand=demand or {})


def test_a_mark_wins_over_who_sits_there():
    assert _lane({"DS2": 10}, mark="AI2") == ("AI2", "mark")
    # A mark for a programme the board does not list is still the section's lane.
    assert _lane({"AI2": 10}, mark="CS") == ("CS", "mark")


def test_seventy_percent_is_inclusive_and_drawn_where_the_programme_excel_draws_it():
    assert _lane({"AI2": 7, "DS2": 3}) == ("AI2", "share")
    assert _lane({"AI2": 69, "DS2": 31}) == (SHARED, "mixed")
    # ENG102 S1 on the real Term 2 board: 16 of 23 is 69.6%, not a lane of its own.
    assert _lane({"AI2": 16, "DS2": 7}) == (SHARED, "mixed")
    assert _lane({"AI2": 1}) == ("AI2", "share")
    assert _lane({"AI2": 5, "DS2": 5}) == (SHARED, "mixed")


def test_a_majority_from_a_programme_not_on_the_board_is_shared():
    assert _lane({"IS": 8, "AI2": 2}) == (SHARED, "outside")
    assert _lane({"UNKNOWN": 9, "AI2": 1}) == (SHARED, "outside")


def test_nobody_seated_follows_the_one_programme_asking_for_the_course():
    assert _lane(demand={"DS2": 5}) == ("DS2", "demand")
    assert _lane(demand={"DS2": 5, "AI2": 0}) == ("DS2", "demand")
    assert _lane(demand={"DS2": 5, "AI2": 2}) == (SHARED, "unseated")
    assert _lane(demand={"IS": 4}) == (SHARED, "unseated")
    assert _lane() == (SHARED, "unseated")


def test_lanes_are_ordered_by_family_then_generation():
    codes = ["DS2", "AI", "DS", "AI2", "CYB", "CS2", "CS"]
    assert sorted(codes, key=programme_order_key) == ["AI", "AI2", "CS", "CS2", "CYB", "DS", "DS2"]


# ── the boards (a lens and its evidence made by hand) ────────────────────────


def _student(sid: int, program: str) -> None:
    Student.objects.create(
        student_id=sid,
        registration_no=str(sid),
        name=f"Student {sid}",
        program=program,
        section="M",
        status="active",
    )


def _section(scenario, code: str, label: str = "S1") -> TermSection:
    return TermSection.objects.create(
        scenario=scenario,
        source_tag="tw_auto",
        course_key=code,
        course_code=code,
        course_number=code[-3:],
        course_name=code,
        section=label,
    )


def _place(board, section, day="SUN") -> None:
    SectionPlacement.objects.create(
        board=board, term_section=section, day=day, start_time="09:00", end_time="10:15", room="R1"
    )


@pytest.fixture
def boards():
    """Term 4 (AI2,DS2) with its students linked, a hand-made board with none,
    and sections whose seating each rule reads."""
    scenario = TimetableScenario.objects.create(
        academic_year="1448", term="2", name="Lanes", status="draft", programs=["DS2", "AI2"]
    )
    term4 = DeliveryBoard.objects.create(
        scenario=scenario, label="Term 4", nominal_term=4, program="DS2,AI2", display_order=4
    )
    manual = DeliveryBoard.objects.create(
        scenario=scenario, label="Manual", nominal_term=None, program="", display_order=9
    )
    for sid in range(1, 11):
        _student(sid, "AI2")
    for sid in range(11, 16):
        _student(sid, "DS2")
    for sid in (21, 22, 23):
        _student(sid, "IS")
    # Students 9 and 10 (AI2) are not this board's: they sit in CS114 S2 from elsewhere.
    for sid in [*range(1, 9), *range(11, 16), 21, 22, 23]:
        BoardStudentLink.objects.create(board=term4, student_id=sid, link_type="primary")
    sections = {
        "A": _section(scenario, "CS114", "S1"),
        "B": _section(scenario, "CS114", "S2"),
        "C": _section(scenario, "MATH243"),
        "D": _section(scenario, "GS112"),
        "E": _section(scenario, "IS482"),
    }
    for key, section in sections.items():
        _place(term4, section)
        if key == "B":
            _place(manual, section, day="MON")
    seating = SeatingEvidence(
        assessed=True,
        students=21,
        section_students={
            ("CS114", "S1"): (1, 2, 3, 4, 5, 6, 7, 11),
            ("CS114", "S2"): (9, 10, 12, 13),
            ("MATH243", "S1"): (11, 12, 13, 14, 1),
            ("IS482", "S1"): (21, 22, 23),
        },
    )
    lens = {
        "sections": {str(sections["C"].pk): {"preferred_programme": "AI2"}},
        "courses": {"GS112": {"plans": {"DS2": 5, "AI2": 0}}},
    }
    return scenario, term4, manual, sections, seating, lens


@pytest.mark.django_db
def test_each_rule_on_a_real_board(boards):
    scenario, term4, _manual, sections, seating, lens = boards
    out = build_board_lanes(scenario.pk, seating=seating, lens=lens)
    board = out[str(term4.pk)]
    assert board["programmes"] == ["AI2", "DS2"]
    assert board["board_scoped"] is True
    # The IS visitors are counted in mixes, never a lane of the board.
    assert board["students"] == {"AI2": 8, "DS2": 5}
    rows = board["sections"]
    lane = {
        key: (rows[str(s.pk)]["lane"], rows[str(s.pk)]["reason"]) for key, s in sections.items()
    }
    assert lane == {
        "A": ("AI2", "share"),  # 7 AI2 of 8
        "B": ("DS2", "share"),  # its 2 AI2 students are not this board's
        "C": ("AI2", "mark"),  # marked, though DS2 holds 4 of 5
        "D": ("DS2", "demand"),  # nobody seated; only DS2 asks
        "E": (SHARED, "outside"),  # IS students only
    }
    assert rows[str(sections["A"].pk)]["mix"] == {"AI2": 7, "DS2": 1}
    assert rows[str(sections["A"].pk)]["total"] == 8
    assert rows[str(sections["C"].pk)]["mark"] == "AI2"
    assert rows[str(sections["B"].pk)]["mix"] == {"DS2": 2}


@pytest.mark.django_db
def test_a_board_without_links_counts_every_seated_student_and_takes_the_scenario_programmes(
    boards,
):
    scenario, _term4, manual, sections, seating, lens = boards
    board = build_board_lanes(scenario.pk, seating=seating, lens=lens)[str(manual.pk)]
    assert board["board_scoped"] is False
    assert board["programmes"] == ["AI2", "DS2"]
    assert board["students"] == {}
    row = board["sections"][str(sections["B"].pk)]
    # Every seated student counts: 2 AI2 and 2 DS2 is no programme's 70%.
    assert (row["lane"], row["reason"], row["mix"]) == (SHARED, "mixed", {"AI2": 2, "DS2": 2})


@pytest.mark.django_db
def test_a_seating_that_was_not_assessed_reads_as_nobody_seated(boards):
    scenario, term4, _manual, sections, _seating, lens = boards
    failed = SeatingEvidence(assessed=False, students=0, reason="assessment_failed")
    rows = build_board_lanes(scenario.pk, seating=failed, lens=lens)[str(term4.pk)]["sections"]
    assert rows[str(sections["A"].pk)] == {
        "lane": SHARED,
        "reason": "unseated",
        "mark": "",
        "placed": "",
        "group": None,
        "mix": {},
        "total": 0,
    }
    assert rows[str(sections["C"].pk)]["lane"] == "AI2"  # the mark still stands
    assert rows[str(sections["D"].pk)]["lane"] == "DS2"


@pytest.mark.django_db
def test_without_marks_in_the_lens_a_section_follows_its_students(boards):
    """The lens carries marks only while they are honoured (the flag)."""
    scenario, term4, _manual, sections, seating, lens = boards
    lens = {**lens, "sections": {}}
    row = build_board_lanes(scenario.pk, seating=seating, lens=lens)[str(term4.pk)]["sections"][
        str(sections["C"].pk)
    ]
    assert (row["lane"], row["reason"], row["mix"]) == ("DS2", "share", {"DS2": 4, "AI2": 1})


# ── lane health ("Can't register") ───────────────────────────────────────────


def _health(boards, unresolved, which="term4", seating=None):
    scenario, term4, manual, _sections, base, lens = boards
    evidence = seating or SeatingEvidence(
        assessed=True,
        students=base.students,
        section_students=base.section_students,
        unresolved=unresolved,
    )
    board = term4 if which == "term4" else manual
    return build_board_lanes(scenario.pk, seating=evidence, lens=lens)[str(board.pk)]["health"]


@pytest.mark.django_db
def test_health_counts_students_per_programme_in_this_boards_courses(boards):
    health = _health(
        boards,
        {
            1: {"CS114": "full"},
            2: {"CS114": "reserve_only", "MATH243": "all_clash"},
            11: {"CS114": "mixed_blockers"},
            # Not a course placed on the board: never counted.
            3: {"PHYS999": "full"},
            # A visitor of the IS programme: never a lane.
            21: {"CS114": "full"},
            # Not one of this board's linked students (9 is AI2, but visiting elsewhere).
            9: {"CS114": "full"},
        },
    )
    assert list(health) == ["AI2", "DS2"]
    assert health["AI2"] == {
        "students": 2,
        "courses": [
            {"key": "CS114", "code": "CS114", "students": 2, "reasons": {"full": 2}},
            {"key": "MATH243", "code": "MATH243", "students": 1, "reasons": {"clash": 1}},
        ],
    }
    assert health["DS2"] == {
        "students": 1,
        "courses": [{"key": "CS114", "code": "CS114", "students": 1, "reasons": {"both": 1}}],
    }


@pytest.mark.django_db
def test_health_buckets_order_and_courses_order(boards):
    health = _health(
        boards,
        {
            1: {"CS114": "full", "MATH243": "weird", "GS112": "all_clash"},
            2: {"CS114": "all_clash", "MATH243": "reserve_only"},
            3: {"CS114": "mixed_blockers", "GS112": "no_sections"},
            4: {"CS114": "unknown", "MATH243": "full"},
        },
    )["AI2"]
    assert health["students"] == 4
    rows = {row["key"]: row for row in health["courses"]}
    assert list(rows["CS114"]["reasons"]) == ["full", "clash", "both", "other"]
    assert rows["CS114"]["reasons"] == {"full": 1, "clash": 1, "both": 1, "other": 1}
    assert rows["MATH243"]["reasons"] == {"full": 2, "other": 1}
    assert rows["GS112"]["reasons"] == {"clash": 1, "other": 1}
    # Most students first, then code.
    assert [row["key"] for row in health["courses"]] == ["CS114", "MATH243", "GS112"]


@pytest.mark.django_db
def test_health_on_a_board_without_links_counts_every_unresolved_student(boards):
    health = _health(
        boards,
        {9: {"CS114": "full"}, 12: {"CS114": "all_clash"}, 21: {"CS114": "full"}},
        which="manual",
    )
    # 9 (AI2) and 12 (DS2) count; 21 is IS, never a lane.
    assert health["AI2"]["students"] == 1 and health["DS2"]["students"] == 1
    assert "IS" not in health and SHARED not in health


@pytest.mark.django_db
def test_health_is_empty_when_there_is_nothing_to_report(boards):
    assert _health(boards, {}) == {}
    # A programme with no problem is absent.
    assert list(_health(boards, {11: {"CS114": "full"}})) == ["DS2"]
    failed = SeatingEvidence(assessed=False, students=0, reason="assessment_failed")
    scenario, term4, *_rest, lens = boards
    out = build_board_lanes(scenario.pk, seating=failed, lens=lens)[str(term4.pk)]
    assert out["health"] == {}
    assert build_board_lanes(scenario.pk, seating=None, lens=lens)[str(term4.pk)]["health"] == {}


@pytest.mark.django_db
def test_health_never_matches_a_course_by_bare_code(boards):
    """A course is CODE::NAME: another course with the same code is not this one."""
    scenario, term4, _manual, _sections, seating, lens = boards
    other = TermSection.objects.create(
        scenario=scenario,
        source_tag="tw_auto",
        course_key="CS114::Other",
        course_code="CS114",
        course_number="114",
        course_name="Other",
        section="S1",
    )
    _place(term4, other)
    evidence = SeatingEvidence(
        assessed=True,
        students=seating.students,
        section_students=seating.section_students,
        unresolved={1: {"CS114::Other": "full"}},
    )
    health = build_board_lanes(scenario.pk, seating=evidence, lens=lens)[str(term4.pk)]["health"]
    assert health["AI2"]["courses"] == [
        {"key": "CS114::Other", "code": "CS114", "students": 1, "reasons": {"full": 1}}
    ]


def test_seating_evidence_carries_the_unresolved_courses_of_every_student():
    seated = StudentAssignmentState(student_id="7", section_ids={"CS114_S1"})
    seated.unresolved_courses["MATH243"] = UnresolvedReason("MATH243", "full")
    nowhere = StudentAssignmentState(student_id="8")
    nowhere.unresolved_courses["CS114"] = UnresolvedReason("CS114", "all_clash")
    fine = StudentAssignmentState(student_id="9", section_ids={"CS114_S1"})
    named = StudentAssignmentState(student_id="abc")
    named.unresolved_courses["X"] = UnresolvedReason("X", "full")
    with mock.patch(
        "core.services.timetable_plan_lens._student_program_map", return_value={7: "AI2"}
    ):
        evidence = seating_evidence(
            {"7": seated, "8": nowhere, "9": fine, "abc": named}, grouping={}
        )
    assert evidence.unresolved == {7: {"MATH243": "full"}, 8: {"CS114": "all_clash"}}
    # Only seated students count in ``students``; the payload is unchanged.
    assert evidence.students == 2
    assert evidence.payload() == {"assessed": True, "students": 2}


@pytest.mark.django_db
def test_a_section_too_small_for_its_programme_shows_in_that_lanes_health(settings, http):
    """Through the REAL seating: the course identity of the seating is the board's."""
    from core.models import ScenarioSectionBudget

    apply_flags(settings, "production")
    fx = build_seating_fixture()
    ScenarioSectionBudget.objects.filter(scenario=fx.scenario, course_key="AI236").update(
        max_per_section=4
    )
    body, _ = read(http, lens_url(fx) + "?lanes=1")
    board = body["board_lanes"][str(fx.board.pk)]
    health = board["health"]
    assert list(health) == ["AI2"]
    course = next(row for row in health["AI2"]["courses"] if row["key"] == "AI236")
    assert course["code"] == "AI236"
    assert course["reasons"].get("full", 0) >= 1
    assert health["AI2"]["students"] >= course["students"] >= 1
    # Counts only: no student id reaches the page.
    assert not any(str(sid) in _text(health) for sid in (*AI2_IDS, *DS_IDS))


# ── the reads ────────────────────────────────────────────────────────────────


@pytest.fixture
def http():
    user = User.objects.create_user(username="lanes-admin")
    user.groups.add(Group.objects.get_or_create(name=ROLE_SUPER_ADMIN)[0])
    client = Client()
    client.force_login(user)
    return client


def _text(value) -> str:
    return json.dumps(value, ensure_ascii=False)


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["local", "production"])
def test_lanes_ride_the_lens_read_on_its_one_seating(settings, http, mode):
    apply_flags(settings, mode)
    fx = build_seating_fixture()
    lensed, _ = read(http, quality_url(fx, "?blockers=1&lens=1"))
    real = ssa.assign_students_to_sections
    with mock.patch.object(ssa, "assign_students_to_sections", wraps=real) as seat:
        both, _ = read(http, quality_url(fx, "?blockers=1&lens=1&lanes=1"))
    assert seat.call_count == 1
    assert list(both)[-2:] == ["plan_lens", "board_lanes"]
    lanes = both.pop("board_lanes")
    # Everything else is exactly the read without lanes: the seating is untouched.
    assert _text(both) == _text(lensed)
    board = lanes[str(fx.board.pk)]
    rows = board["sections"]
    assert set(rows) == {str(p.term_section_id) for p in fx.placements.values()}
    assert all(row["lane"] in {*board["programmes"], SHARED} for row in rows.values())
    marked = rows[str(fx.placements[("AI236", "S2")].term_section_id)]
    if mode == "production":
        assert (marked["lane"], marked["reason"], marked["mark"]) == ("AI2", "mark", "AI2")
    else:
        assert marked["mark"] == "" and marked["reason"] != "mark"
    # Counts only: no student id reaches the page.
    text = _text(lanes)
    assert not any(str(sid) in text for sid in (*AI2_IDS, *DS_IDS))
    # DS students alone want AI240: a programme the AI2 board does not list.
    ai240 = rows[str(fx.placements[("AI240", "S1")].term_section_id)]
    assert (ai240["lane"], ai240["reason"]) == (SHARED, "outside")


@pytest.mark.django_db
def test_without_the_lens_or_without_lanes_the_quality_read_is_unchanged(settings, http):
    apply_flags(settings, "production")
    fx = build_seating_fixture()
    plain, plain_queries = read(http, quality_url(fx, "?blockers=1"))
    asked, asked_queries = read(http, quality_url(fx, "?blockers=1&lanes=1"))
    assert _text(asked) == _text(plain)
    assert len(asked_queries) == len(plain_queries)
    lensed, _ = read(http, quality_url(fx, "?lens=1"))
    assert "board_lanes" not in lensed


@pytest.mark.django_db
def test_plan_lens_with_lanes_seats_once_and_matches_the_quality_read(settings, http):
    apply_flags(settings, "production")
    fx = build_seating_fixture()
    alone, _ = read(http, lens_url(fx))
    real = ssa.assign_students_to_sections
    with mock.patch.object(ssa, "assign_students_to_sections", wraps=real) as seat:
        both, _ = read(http, lens_url(fx) + "?lanes=1")
    assert seat.call_count == 1
    assert list(both) == ["ok", "plan_lens", "board_lanes"]
    assert _text(both["plan_lens"]) == _text(alone["plan_lens"])
    from_quality, _ = read(http, quality_url(fx, "?lens=1&lanes=1"))
    assert both["board_lanes"] == from_quality["board_lanes"]


@pytest.mark.django_db
def test_lanes_that_cannot_be_built_never_cost_the_lens(settings, http, caplog):
    apply_flags(settings, "production")
    fx = build_seating_fixture()
    with mock.patch(
        "core.services.timetable_board_lanes.build_board_lanes", side_effect=ValueError("boom")
    ):
        both, _ = read(http, quality_url(fx, "?lens=1&lanes=1"))
    assert both["board_lanes"] is None
    assert both["plan_lens"] is not None
    assert any("board lanes" in r.getMessage() for r in caplog.records)


# ── display only ─────────────────────────────────────────────────────────────


def test_nothing_but_the_lens_reads_imports_the_lanes():
    """Owner 2026-12-01: "never change the optimiser or the planner, it's only
    display". Only the module itself, the quality module that serves both
    lens reads, and the lanes-by-hand writer (PR 2, imported only by its
    endpoint) may name it; the optimiser, seating, scheduler, planner and
    exports never do."""
    allowed = {
        "core/services/timetable_board_lanes.py",
        "core/services/timetable_scenario_quality.py",
        "core/services/timetable_board_arrangement.py",
    }
    found = set()
    for folder in ("core", "scheduler"):
        for path in (ROOT / folder).rglob("*.py"):
            if "timetable_board_lanes" in path.read_text(encoding="utf-8"):
                found.add(path.relative_to(ROOT).as_posix())
    assert found == allowed
    # The quality module imports it lazily, so loading the optimiser's modules
    # never loads the lanes.
    source = (ROOT / "core/services/timetable_scenario_quality.py").read_text(encoding="utf-8")
    assert not [name for name in load_time_imports(source) if "timetable_board_lanes" in name]
