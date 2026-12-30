"""Regular-first re-seating (owner, 2026-12-15; core/services/timetable_regular_first.py).

Once everyone is seated, seated students change sections within the courses they
hold so that REGULAR students wait least between classes, then everyone else.

* RF1 — a regular student who got the leftover section trades with a student
  seated first; the other student keeps every seat, with no clash;
* RF2 — regular students come first even when that costs someone else more;
* RF3 — never a reserve seat, never a raised grouping cost, never a student
  whose week already clashes, never past the listing budget; a reserve seat it
  frees is handed to ``reserve_shift``, so every section reads as without it;
* RF4 — on every board (random synthetic and perturbed real ones, marks and
  regular flags at random) every student keeps the same courses and unresolved
  reasons, nobody gains a clash, no regular student waits longer, no grouping
  cost rises, no section takes more than today or its regular limit, every
  course keeps its enrolment, every objective position but the gap is EQUAL
  (reserve included), every section's reserve reads as without the pass, the
  reserve-heavy list is the same, and the same board gives the same seating twice;
* RF5 — the guard restores the seating exactly, and an error leaves it as it was;
* RF6 — off (the default), nothing changes: the regular flag alone moves nobody,
  the profiles carry no flag, the reads carry no report, and Optimise's trial
  evaluations never ask for the pass;
* RF7 — who is regular (``timetable_regular_students``);
* RF8 — a large timetable is solved from the weeks that can help only: the same
  totals as the whole model, every rule kept, equal answers move nobody, a stage
  without an answer keeps the one before it, and the search is counted work.
"""

from __future__ import annotations

import random
import re
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from ortools.math_opt.python import mathopt

from core.services import timetable_regular_first as rf
from core.services import timetable_student_assignment as ssa
from core.services.timetable_assignment_models import (
    RiskTier,
    SectionMeeting,
    SectionState,
    StudentAssignmentState,
    StudentProfile,
)
from core.services.timetable_candidate_eval import extract_reserve_heavy_sections
from tests.test_section_programme_grouping import _marked_case
from tests.test_student_assignment_parity import (
    FLAG_COMBOS,
    _perturbed_real_case,
    _states_sig,
    _synthetic_case,
)

ROOT = Path(__file__).resolve().parents[1]


# ── helpers ──────────────────────────────────────────────────────────────


def _section(sid, course, meetings, cap, reserve=0, mark="", enrolled=0):
    return SectionState(
        section_id=sid,
        course_code=course,
        meetings=[SectionMeeting(day=d, start_min=s, end_min=e) for d, s, e in meetings],
        max_capacity=cap,
        reserve_capacity=reserve,
        current_enrollment=enrolled,
        enrolled_student_ids={f"pre{sid}{i}" for i in range(enrolled)},
        preferred_programme=mark,
    )


def _student(sid, courses, *, tier=1, regular=False, programme=""):
    return StudentProfile(
        student_id=sid,
        department=programme,
        recommended_courses=list(courses),
        risk_tier=RiskTier(tier),
        intra_tier_score=0.0,
        is_regular=regular,
    )


def _seat(sections, profiles, *, regular_first=True, tiers=None):
    """The seating of a copy of ``sections``: (states, sections by id, report, shift)."""
    sections = deepcopy(sections)
    by_id = ssa.build_sections_by_id(sections)
    by_course = ssa.build_sections_by_course(by_id)
    report: dict = {}
    shift: dict = {}
    states, _unresolved = ssa.assign_students_to_sections(
        profiles,
        by_id,
        by_course,
        {},
        course_tiers=tiers,
        reserve_shift=shift,
        regular_first=regular_first,
        regular_first_report=report,
    )
    return states, by_id, report, shift


# A: A1 08:00-09:00 or A2 13:00-14:00, one seat each; B: B1 09:00-10:00; D: D1 07:00-08:00.
A1 = ("A1", "A", [(0, 480, 540)], 1)
A2 = ("A2", "A", [(0, 780, 840)], 1)
B1 = ("B1", "B", [(0, 540, 600)], 5)
D1 = ("D1", "D", [(0, 420, 480)], 5)


def _board(*rows, **over):
    return [_section(*row, **over.get(row[0], {})) for row in rows]


# ── RF1-RF2: what it is for ─────────────────────────────────────────────


def test_rf1_a_regular_student_trades_the_leftover_section_with_a_student_seated_first():
    sections = _board(A1, A2, B1)
    profiles = {
        "irr": _student("irr", ["A"], tier=3),  # a failed course: seated first, takes A1
        "reg": _student("reg", ["A", "B"], regular=True),  # seated last: B1, then A2
    }
    before, _by_id, _report, _shift = _seat(sections, profiles, regular_first=False)
    assert before["reg"].assigned_sections == {"A": "A2", "B": "B1"}
    assert before["reg"].total_gap_minutes == 180

    states, by_id, report, _shift = _seat(sections, profiles)

    assert states["reg"].assigned_sections == {"A": "A1", "B": "B1"}
    assert list(states["reg"].assigned_sections) == list(before["reg"].assigned_sections)
    assert states["reg"].total_gap_minutes == 0
    assert states["irr"].assigned_sections == {"A": "A2"}  # still seated, no clash
    assert (by_id["A1"].current_enrollment, by_id["A2"].current_enrollment) == (1, 1)
    assert by_id["A1"].enrolled_student_ids == {"reg"}
    assert by_id["A2"].enrolled_student_ids == {"irr"}
    assert report["outcome"] == "moved" and report["proven"] is True
    assert report["students_moved"] == 2
    assert (report["regular_gap_minutes_before"], report["regular_gap_minutes_after"]) == (180, 0)


def test_rf2_regular_students_come_first_even_when_another_student_loses_more():
    sections = _board(A1, A2, B1, D1)
    profiles = {
        "irr": _student("irr", ["A", "D"], tier=3),  # D1 07-08 then A1 08-09: no wait
        "reg": _student("reg", ["A", "B"], regular=True),  # B1 09-10 then A2: 180 min
    }
    states, _by_id, report, _shift = _seat(sections, profiles)

    assert states["reg"].assigned_sections["A"] == "A1"
    assert states["reg"].total_gap_minutes == 0
    # The other student waits 300 minutes now (more than the 180 saved), but keeps
    # both courses with no clash: they can still register.
    assert states["irr"].assigned_sections == {"A": "A2", "D": "D1"}
    assert states["irr"].total_gap_minutes == 300
    assert report["other_students_worse"] == 1
    assert report["regular_students_worse"] == 0


def test_rf2b_without_regular_students_everyone_else_is_still_made_to_wait_less():
    sections = _board(A1, A2, B1)
    profiles = {
        "first": _student("first", ["A"], tier=3),
        "second": _student("second", ["A", "B"]),
    }
    states, _by_id, report, _shift = _seat(sections, profiles)
    assert states["second"].assigned_sections["A"] == "A1"
    assert report["regular_students"] == 0
    assert (report["other_gap_minutes_before"], report["other_gap_minutes_after"]) == (180, 0)


def test_rf2c_of_two_students_alike_the_first_id_keeps_its_section():
    # i1 and i2 (same courses, same sections, same programme) are interchangeable:
    # both take D1 07:00-08:00, so both want A1 (two seats). The regular student
    # needs one of those seats: the later id moves.
    sections = _board(("A1", "A", [(0, 480, 540)], 2), ("A2", "A", [(0, 780, 840)], 2), B1, D1)
    profiles = {
        "i1": _student("i1", ["A", "D"], tier=3),
        "i2": _student("i2", ["A", "D"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    before, _by_id, _report, _shift = _seat(sections, profiles, regular_first=False)
    assert [before[s].assigned_sections["A"] for s in ("i1", "i2", "reg")] == ["A1", "A1", "A2"]

    states, _by_id, _report, _shift = _seat(sections, profiles)
    assert [states[s].assigned_sections["A"] for s in ("i1", "i2", "reg")] == ["A1", "A2", "A1"]


# ── RF3: what it never does ──────────────────────────────────────────────


def test_rf3_a_reserve_seat_is_never_taken():
    # A1 has two seats, one of them reserve. The first student also takes E1, which
    # clashes with A2, so they cannot leave A1: the regular student could only
    # reach A1 through its reserve seat, and stays in A2.
    e1 = ("E1", "E", [(0, 780, 840)], 5)
    sections = _board(("A1", "A", [(0, 480, 540)], 2), A2, B1, e1, A1={"reserve": 1})
    profiles = {
        "irr": _student("irr", ["A", "E"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    before, _by_id, _report, _shift = _seat(sections, profiles, regular_first=False)
    assert before["reg"].assigned_sections["A"] == "A2"

    states, by_id, report, _shift = _seat(sections, profiles)
    assert states["reg"].assigned_sections["A"] == "A2"
    assert by_id["A1"].current_enrollment == 1
    assert by_id["A1"].reserve_used() == 0
    assert report["students_moved"] == 0


def _seated_by_hand(sections, placement):
    """A seating built seat by seat (no greedy): ``placement`` is sid -> section ids."""
    by_id = ssa.build_sections_by_id(deepcopy(sections))
    infos = ssa._InfoMap(by_id)
    pairs = ssa._CoursePairs(ssa.build_sections_by_course(by_id), infos)
    states, seats = {}, {}
    for sid, section_ids in placement.items():
        states[sid], seats[sid] = StudentAssignmentState(student_id=sid), ssa._Seat()
        for section_id in section_ids:
            ssa._apply(states[sid], seats[sid], by_id[section_id], infos.seated(section_id))
    return states, seats, pairs, by_id


@pytest.mark.parametrize("shift_before", [{}, {"A1": 1}])
def test_rf3f_a_reserve_seat_it_frees_reads_as_before(shift_before):
    # A1 has one regular seat and one reserve seat, both taken: w, then x. x waits
    # 6 hours between A1 and E1; A2 + E2 is a week with no wait, so x moves and
    # A1's reserve seat empties. {"A1": 1} is the grouping pass having filled it.
    sections = [
        _section("A1", "A", [(0, 480, 540)], 2, reserve=1),
        _section("A2", "A", [(0, 780, 840)], 2),
        _section("E1", "E", [(0, 900, 960)], 5),
        _section("E2", "E", [(0, 840, 900)], 5),
    ]
    profiles = {"w": _student("w", ["A"]), "x": _student("x", ["A", "E"])}
    states, seats, pairs, by_id = _seated_by_hand(sections, {"w": ["A1"], "x": ["A1", "E1"]})
    assert (by_id["A1"].reserve_used(), states["x"].total_gap_minutes) == (1, 360)
    shift = dict(shift_before)
    reads_before = {k: s.reserve_used() - shift.get(k, 0) for k, s in by_id.items()}
    score_before = ssa.evaluate_assignability_lexicographic(
        states, profiles, by_id, {}, None, reserve_shift=shift
    )
    heavy_before = extract_reserve_heavy_sections(by_id, reserve_shift=shift)

    report: dict = {}
    rf.reseat_regular_first(states, profiles, pairs, seats, report, shift)

    assert report["outcome"] == "moved"
    assert states["x"].assigned_sections == {"A": "A2", "E": "E2"}
    assert states["w"].assigned_sections == {"A": "A1"}
    assert by_id["A1"].reserve_used() == 0  # the seat is really free
    assert {k: s.reserve_used() - shift.get(k, 0) for k, s in by_id.items()} == reads_before
    score = ssa.evaluate_assignability_lexicographic(
        states, profiles, by_id, {}, None, reserve_shift=shift
    )
    assert ssa.reserve_used_of(score) == ssa.reserve_used_of(score_before) >= 0
    assert extract_reserve_heavy_sections(by_id, reserve_shift=shift) == heavy_before
    assert all(shift.values())  # no zero entry left behind


def test_rf3b_a_students_grouping_cost_never_rises():
    # A2 is marked for DS: the DS regular student sits there (grouping cost 0)
    # although A1 would spare them 180 minutes, since A1 costs 1.
    sections = _board(A1, A2, B1, A2={"mark": "DS"})
    profiles = {"reg": _student("reg", ["A", "B"], regular=True, programme="DS")}
    states, _by_id, report, _shift = _seat(sections, profiles)
    assert states["reg"].assigned_sections["A"] == "A2"
    assert report["students_moved"] == 0


def test_rf3c_a_student_whose_week_already_clashes_stays_where_they_are():
    # X1's two meetings overlap each other: whoever sits there has a clash, and
    # the pass leaves them there (the panel's clash count never changes).
    sections = [
        _section("X1", "X", [(0, 480, 540), (0, 500, 560)], 5),
        _section("X2", "X", [(1, 480, 540)], 5),
    ]
    profiles = {"reg": _student("reg", ["X"], regular=True)}
    before, _by_id, _report, _shift = _seat(sections, profiles, regular_first=False)
    assert before["reg"].assigned_sections == {"X": "X1"}

    states, _by_id, report, _shift = _seat(sections, profiles)
    assert states["reg"].assigned_sections == {"X": "X1"}
    assert report["students_kept_in_place"] == 1


def test_rf3d_past_the_listing_budget_students_stay_where_they_are(monkeypatch):
    monkeypatch.setattr(rf, "MAX_WEEK_STEPS", 1)
    sections = _board(A1, A2, B1)
    profiles = {
        "irr": _student("irr", ["A"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    states, _by_id, report, _shift = _seat(sections, profiles)
    assert states["reg"].assigned_sections["A"] == "A2"
    assert report["students_kept_in_place"] == 2
    assert report["outcome"] == "unchanged"


def test_rf3e_the_weeks_listed_are_exactly_the_clash_free_ones():
    sections = [
        _section("P1", "P", [(0, 480, 540)], 5),
        _section("P2", "P", [(0, 600, 660)], 5),
        _section("Q1", "Q", [(0, 510, 570)], 5),  # clashes with P1
        _section("Q2", "Q", [(0, 660, 720)], 5),
        _section("Q3", "Q", [(1, 480, 540), (1, 500, 520)], 5),  # clashes with itself
    ]
    by_id = ssa.build_sections_by_id(sections)
    pairs = ssa._CoursePairs(ssa.build_sections_by_course(by_id), ssa._InfoMap(by_id))
    weeks = dict(rf._clash_free_weeks(("P", "Q"), pairs))
    assert weeks == {("P1", "Q2"): 120, ("P2", "Q1"): 30, ("P2", "Q2"): 0}


# ── RF4: the rules hold on every board ───────────────────────────────────


def _cost(states, by_id, profiles, sid):
    board_marks = {k: str(s.preferred_programme or "").strip().upper() for k, s in by_id.items()}
    own: dict[str, set[str]] = {}
    for k, s in by_id.items():
        if board_marks[k]:
            own.setdefault(s.course_code, set()).add(board_marks[k])
    programme = str(profiles[sid].department or "").strip().upper()
    return sum(
        ssa.programme_grouping_cost(
            programme,
            board_marks[section_id],
            bool(programme) and programme in own.get(course, ()),
        )
        for course, section_id in states[sid].assigned_sections.items()
    )


def _pairs(states, by_id, sid):
    return ssa._meeting_pairs(
        [tuple((m.day, m.mask) for m in by_id[k].meetings) for k in states[sid].section_ids]
    )


def _all_but_gap(score):
    # Position 4 is the students' waiting time in both layouts (the tiered one
    # adds the soft-seat budget, whose count the pass never changes).
    return score[:4] + score[5:]


def _assert_rules_hold(sections, profiles, tiers, instructors):
    off_states, off_by_id, _r, off_shift = _seat(
        sections, profiles, regular_first=False, tiers=tiers
    )
    states, by_id, report, shift = _seat(sections, profiles, tiers=tiers)
    assert report["outcome"] in {"moved", "unchanged"}, report

    for sid, before in off_states.items():
        after = states[sid]
        assert set(after.assigned_sections) == set(before.assigned_sections), sid
        assert after.unresolved_courses == before.unresolved_courses, sid
        assert _pairs(states, by_id, sid) <= _pairs(off_states, off_by_id, sid), sid
        if profiles[sid].is_regular:
            assert after.total_gap_minutes <= before.total_gap_minutes, sid
        assert _cost(states, by_id, profiles, sid) <= _cost(off_states, off_by_id, profiles, sid)
        if after.assigned_sections != before.assigned_sections:
            assert _pairs(states, by_id, sid) == 0, sid
    enrolment: dict[str, list[int]] = {}
    for k, section in by_id.items():
        before = off_by_id[k].current_enrollment
        assert section.current_enrollment <= max(before, section.regular_limit()), k
        assert section.reserve_used() <= off_by_id[k].reserve_used(), k
        assert section.reserve_used() - shift.get(k, 0) == (
            off_by_id[k].reserve_used() - off_shift.get(k, 0)
        ), k
        assert section.current_enrollment - len(section.enrolled_student_ids) == (
            off_by_id[k].current_enrollment - len(off_by_id[k].enrolled_student_ids)
        ), k
        pair = enrolment.setdefault(section.course_code, [0, 0])
        pair[0] += before
        pair[1] += section.current_enrollment
    assert all(a == b for a, b in enrolment.values())

    score_off = ssa.evaluate_assignability_lexicographic(
        off_states, profiles, off_by_id, instructors, tiers, reserve_shift=off_shift
    )
    score_on = ssa.evaluate_assignability_lexicographic(
        states, profiles, by_id, instructors, tiers, reserve_shift=shift
    )
    assert _all_but_gap(score_on) == _all_but_gap(score_off)
    assert extract_reserve_heavy_sections(by_id, reserve_shift=shift) == (
        extract_reserve_heavy_sections(off_by_id, reserve_shift=off_shift)
    )

    regular_before = sum(
        st.total_gap_minutes for k, st in off_states.items() if profiles[k].is_regular
    )
    regular_after = sum(st.total_gap_minutes for k, st in states.items() if profiles[k].is_regular)
    assert regular_after <= regular_before
    if report["outcome"] == "moved":
        assert report["regular_gap_minutes_after"] == regular_after

    again, _by_id, _report, _shift = _seat(sections, profiles, tiers=tiers)
    assert _states_sig(again) == _states_sig(states)


def _with_regular_flags(profiles, seed):
    rng = random.Random(seed)
    return {sid: replace(p, is_regular=rng.random() < 0.6) for sid, p in profiles.items()}


@pytest.mark.parametrize("seed", range(120))
def test_rf4_every_rule_holds_on_random_synthetic_boards(seed, settings):
    for name, value in FLAG_COMBOS[seed % len(FLAG_COMBOS)].items():
        setattr(settings, name, value)
    case = _synthetic_case(seed)
    sections, profiles = _marked_case(case, seed) if seed % 2 else (case.sections, case.profiles)
    tiers = case.tiers if settings.TIMETABLE_TIERED_OBJECTIVE_ENABLED else None
    _assert_rules_hold(sections, _with_regular_flags(profiles, seed), tiers, case.instructors)


@pytest.mark.parametrize("key", ["663", "666"])
@pytest.mark.parametrize("seed", range(10))
def test_rf4b_every_rule_holds_on_perturbed_real_boards(key, seed, settings):
    for name, value in FLAG_COMBOS[0].items():
        setattr(settings, name, value)
    case = _perturbed_real_case(key, seed)
    sections, profiles = _marked_case(case, seed) if seed % 2 else (case.sections, case.profiles)
    _assert_rules_hold(sections, _with_regular_flags(profiles, seed), case.tiers, case.instructors)


def test_rf4c_the_real_boards_seat_regular_students_with_less_waiting(settings):
    for name, value in FLAG_COMBOS[0].items():
        setattr(settings, name, value)
    case = _perturbed_real_case("666", 0)
    profiles = _with_regular_flags(case.profiles, 0)
    _states, _by_id, report, _shift = _seat(case.sections, profiles, tiers=case.tiers)
    assert report["outcome"] == "moved"
    assert report["regular_gap_minutes_after"] < report["regular_gap_minutes_before"]


# ── RF8: a large timetable ───────────────────────────────────────────────


def _totals(report):
    return report["regular_gap_minutes_after"], report["other_gap_minutes_after"]


def _assert_the_large_way_agrees(sections, profiles, tiers, instructors, monkeypatch):
    _states, _by_id, whole, _shift = _seat(sections, profiles, tiers=tiers)
    monkeypatch.setattr(rf, "MAX_MODEL_WEEKS", -1)
    _assert_rules_hold(sections, profiles, tiers, instructors)
    _states, _by_id, large, _shift = _seat(sections, profiles, tiers=tiers)
    assert whole["proven"] and large["proven"]
    assert _totals(large) == _totals(whole)
    # Among equal answers both keep the most students where they are.
    assert large["students_moved"] == whole["students_moved"]


@pytest.mark.parametrize("seed", range(60))
def test_rf8_the_large_way_agrees_with_the_whole_model(seed, settings, monkeypatch):
    for name, value in FLAG_COMBOS[seed % len(FLAG_COMBOS)].items():
        setattr(settings, name, value)
    case = _synthetic_case(seed)
    sections, profiles = _marked_case(case, seed) if seed % 2 else (case.sections, case.profiles)
    tiers = case.tiers if settings.TIMETABLE_TIERED_OBJECTIVE_ENABLED else None
    profiles = _with_regular_flags(profiles, seed)
    _assert_the_large_way_agrees(sections, profiles, tiers, case.instructors, monkeypatch)


@pytest.mark.parametrize("key", ["663", "666"])
@pytest.mark.parametrize("seed", range(4))
def test_rf8a_the_large_way_agrees_on_real_boards(key, seed, settings, monkeypatch):
    for name, value in FLAG_COMBOS[0].items():
        setattr(settings, name, value)
    case = _perturbed_real_case(key, seed)
    profiles = _with_regular_flags(case.profiles, seed)
    _assert_the_large_way_agrees(case.sections, profiles, case.tiers, case.instructors, monkeypatch)


def _many_weeks():
    """Six courses of five sections for 90 students: far too many weeks for one model."""
    rng = random.Random(7)
    sections = [
        _section(
            f"{course}{n}",
            course,
            [(day, 480 + 75 * slot, 540 + 75 * slot) for day in rng.sample(range(5), 2)],
            20,
        )
        for course in "ABCDEF"
        for n in range(5)
        for slot in [rng.randrange(8)]
    ]
    profiles = {
        f"s{i:03d}": _student(f"s{i:03d}", rng.sample("ABCDEF", 5), regular=i % 3 > 0)
        for i in range(90)
    }
    return sections, profiles


def test_rf8b_past_the_limit_the_large_way_is_taken(monkeypatch):
    sections, profiles = _many_weeks()
    seen = []
    real_whole, real_large = rf._solve_whole, rf._solve_large

    def weeks_in(movable):
        return sum(len(allowed) for _key, allowed in movable)

    def whole(board, groups, movable):
        seen.append(("whole", weeks_in(movable)))
        return real_whole(board, groups, movable)

    def large(board, groups, movable):
        seen.append(("large", weeks_in(movable)))
        return real_large(board, groups, movable)

    monkeypatch.setattr(rf, "_solve_whole", whole)
    monkeypatch.setattr(rf, "_solve_large", large)
    _states, _by_id, report, _shift = _seat(sections, profiles)
    ((way, weeks),) = seen
    assert way == "large" and weeks > rf.MAX_MODEL_WEEKS == 10_000
    assert report["outcome"] == "moved" and report["proven"] is True
    assert report["regular_gap_minutes_after"] < report["regular_gap_minutes_before"]

    seen.clear()
    for most in (2, 1):  # a student with two weeks: at the limit, and past it
        monkeypatch.setattr(rf, "MAX_MODEL_WEEKS", most)
        _seat(_board(A1, A2, B1), {"x": _student("x", ["A", "B"])})
    assert seen == [("whole", 2), ("large", 2)]


def test_rf8g_only_the_weeks_that_can_help_join(monkeypatch):
    sections, profiles = _many_weeks()
    real, joined = rf._linear_answer, []

    def counted(table, stage, rows):
        answer = real(table, stage, rows)
        joined.append((len(rows), len(table.index)))
        return answer

    monkeypatch.setattr(rf, "_linear_answer", counted)
    _seat(sections, profiles)
    assert len(joined) == 2
    assert all(few * 10 < every for few, every in joined), joined


def test_rf8c_equal_answers_move_nobody(monkeypatch):
    # A meets on Sunday and B on Monday: no week has any waiting, so any other seating
    # is as good as this one.
    monkeypatch.setattr(rf, "MAX_MODEL_WEEKS", -1)
    sections = [
        _section("A0", "A", [(0, 480, 540)], 1),
        _section("A1", "A", [(0, 540, 600)], 1),
        _section("B0", "B", [(1, 780, 840)], 2),
        _section("B1", "B", [(1, 540, 600)], 2),
    ]
    profiles = {
        "both": _student("both", ["A", "B"], tier=3, regular=True),
        "one": _student("one", ["A"]),
        "other": _student("other", ["B"]),
    }
    states, _by_id, report, _shift = _seat(sections, profiles)
    before, _by_id, _report, _shift = _seat(sections, profiles, regular_first=False)
    assert report["students_moved"] == 0 and report["proven"] is True
    assert _states_sig(states) == _states_sig(before)


def _regular_and_other(report, when):
    return report[f"regular_gap_minutes_{when}"], report[f"other_gap_minutes_{when}"]


@pytest.mark.parametrize("stage", [1, 2])
def test_rf8d_a_stage_without_prices_keeps_the_answer_before_it(stage, monkeypatch):
    monkeypatch.setattr(rf, "MAX_MODEL_WEEKS", -1)
    sections, profiles = _many_weeks()
    before, _by_id, _report, _shift = _seat(sections, profiles, regular_first=False)
    _states, _by_id, full, _shift = _seat(sections, profiles)
    real, calls = rf._linear_answer, []

    def none_at_this_stage(*args):
        calls.append(args)
        return None if len(calls) == stage else real(*args)

    monkeypatch.setattr(rf, "_linear_answer", none_at_this_stage)
    states, _by_id, report, _shift = _seat(sections, profiles)
    assert len(calls) == stage and report["proven"] is False
    if stage == 1:  # the weeks the students have now
        assert report["outcome"] == "unchanged"
        assert _states_sig(states) == _states_sig(before)
    else:  # what the first stage won for the regular students
        regular, others = _regular_and_other(report, "after")
        assert regular == full["regular_gap_minutes_after"] < full["regular_gap_minutes_before"]
        assert others > full["other_gap_minutes_after"]


class _NoAnswer:
    """What the solver says when the clock stops it before it has a whole answer."""

    termination = SimpleNamespace(limit=mathopt.Limit.TIME)

    def has_primal_feasible_solution(self):
        return False


class _WorseAnswer:
    """The solver's best answer, when that is worse than the one it started from."""

    termination = SimpleNamespace(limit=mathopt.Limit.NODE)

    def has_primal_feasible_solution(self):
        return True

    def objective_value(self):
        return 1e9


@pytest.mark.parametrize("poor", [_NoAnswer, _WorseAnswer])
@pytest.mark.parametrize("stage", [1, 2])
def test_rf8e_a_search_that_finds_nothing_better_keeps_the_answer_before_it(
    stage, poor, monkeypatch, caplog
):
    monkeypatch.setattr(rf, "MAX_MODEL_WEEKS", -1)
    sections, profiles = _many_weeks()
    _states, _by_id, full, _shift = _seat(sections, profiles)
    real, calls = mathopt.solve, []

    def solve(*args, **kwargs):
        calls.append(args)
        return poor() if len(calls) == stage else real(*args, **kwargs)

    monkeypatch.setattr(mathopt, "solve", solve)
    _states, _by_id, report, _shift = _seat(sections, profiles)
    assert len(calls) == 2
    assert (report["outcome"], report["proven"]) == ("moved", False)
    assert ("stopped by the clock" in caplog.text) is (poor is _NoAnswer)
    regular_before, others_before = _regular_and_other(report, "before")
    regular, others = _regular_and_other(report, "after")
    if stage == 1:  # the others still win what they can without a loss to the regular
        assert full["regular_gap_minutes_after"] < regular <= regular_before
        assert others < others_before
    else:
        assert regular == full["regular_gap_minutes_after"]
        assert others > full["other_gap_minutes_after"]


def test_rf8i_the_weeks_that_matter_most_are_searched_first(monkeypatch):
    import numpy as np

    # Group 0 is whole in the linear answer, group 1 is split, group 2 is whole.
    table = SimpleNamespace(index=range(9), group=np.array([0, 0, 0, 0, 1, 1, 1, 2, 2]))
    linear = rf._Linear(
        total=0.0,
        used={0: 2.0, 4: 0.5, 5: 0.5, 7: 1.0},
        above=np.array([0.0, 3.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 4.0]),
    )
    joined, before = {0, 1, 3, 4, 5, 7}, {0: 2, 5: 1, 8: 1}

    def searched(most):
        monkeypatch.setattr(rf, "WEEKS_SEARCHED", most)
        return rf._weeks_to_search(table, linear, joined, before)

    # The linear answer's weeks, the split group's joined ones, those students have now.
    assert sorted(searched(1)) == [0, 4, 5, 7, 8]
    joined.add(6)
    assert sorted(searched(1)) == [0, 4, 5, 6, 7, 8]
    # Then what an answer pays the least for; at one price, what has joined already.
    assert searched(7)[6:] == [3]
    assert searched(8)[6:] == [3, 2]
    assert searched(50)[6:] == [3, 2, 1]


def test_rf8j_a_board_past_the_search_keeps_every_rule(monkeypatch):
    # The search sees a part of the weeks only: no more than ten beside the linear
    # answer's. The regular students still get the best total.
    sections, profiles = _many_weeks()
    monkeypatch.setattr(rf, "MAX_MODEL_WEEKS", -1)
    _states, _by_id, full, _shift = _seat(sections, profiles)
    real, asked = rf._whole_answer, []

    def whole(table, stage, rows, before):
        asked.append((len(rows), len(table.index)))
        return real(table, stage, rows, before)

    monkeypatch.setattr(rf, "_whole_answer", whole)
    monkeypatch.setattr(rf, "WEEKS_SEARCHED", 1)
    _assert_rules_hold(sections, profiles, None, {})
    assert asked and all(few * 10 < every for few, every in asked), asked
    _states, _by_id, report, _shift = _seat(sections, profiles)
    assert report["regular_gap_minutes_after"] == full["regular_gap_minutes_after"]


def test_rf8h_the_search_is_counted_and_starts_from_the_answer_before(monkeypatch):
    # Two totals differ by one step at least; in the last stage, by one student who
    # stays in place. An allowed gap as wide as that would end the search too early.
    sections, profiles = _many_weeks()
    tables, asked = [], []
    real_table, real_solve = rf._WeekTable, mathopt.solve

    def table_of(*args):
        tables.append(real_table(*args))
        return tables[-1]

    def solve(model, solver, *, params, model_params):
        (start,) = model_params.solution_hints
        objective = model.objective.as_linear_expression()
        asked.append((params, start.variable_values, objective.evaluate(start.variable_values)))
        return real_solve(model, solver, params=params, model_params=model_params)

    monkeypatch.setattr(rf, "_WeekTable", table_of)
    monkeypatch.setattr(mathopt, "solve", solve)
    _states, _by_id, report, _shift = _seat(sections, profiles)
    (table,) = tables
    (first, now, waiting), (last, won, _waiting) = asked
    assert first.node_limit == last.node_limit == rf.SEARCH_BRANCHES == 40
    assert first.relative_gap_tolerance == last.relative_gap_tolerance == 0.0
    assert 0 < first.absolute_gap_tolerance < table.step
    assert 0 < last.absolute_gap_tolerance < table.stay < table.step / len(profiles)
    # Every student who may move starts where they are, then where stage one put them.
    assert sum(now.values()) == sum(won.values()) == sum(table.sizes)
    kept = report["regular_students"] and waiting
    assert kept == sum(table.stages[0][table.current] * table.sizes)


def test_rf8f_an_answer_above_the_bound_is_not_called_proven(monkeypatch):
    sections, profiles = _many_weeks()
    real = rf._linear_answer

    def lower(table, *args):
        linear = real(table, *args)  # as if an answer one step better might exist
        return replace(linear, total=linear.total - table.step)

    monkeypatch.setattr(rf, "_linear_answer", lower)
    _states, _by_id, report, _shift = _seat(sections, profiles)
    assert (report["outcome"], report["proven"]) == ("moved", False)


# ── RF5: the safety nets ─────────────────────────────────────────────────


def test_rf5_the_guard_restores_the_seating_exactly(monkeypatch, caplog):
    sections = _board(A1, A2, B1)
    profiles = {
        "irr": _student("irr", ["A"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    off_states, off_by_id, _r, _s = _seat(sections, profiles, regular_first=False)
    # A broken solution: the first student joins the regular one in A2 (one seat).
    monkeypatch.setattr(rf, "_moves", lambda groups, movable, solution: [("irr", ("A",), ("A2",))])

    states, by_id, report, _shift = _seat(sections, profiles)

    assert report["outcome"] == "reverted"
    assert "regular-first re-seating reverted" in caplog.text
    assert _states_sig(states) == _states_sig(off_states)
    for k, section in by_id.items():
        assert section.current_enrollment == off_by_id[k].current_enrollment
        assert section.enrolled_student_ids == off_by_id[k].enrolled_student_ids
    assert states["irr"].total_gap_minutes == off_states["irr"].total_gap_minutes


@pytest.mark.parametrize(
    "broken",
    [
        ("reg", ("A", "B"), ("A1", "B1")),  # A1 has one seat and keeps its student
        ("reg", ("A", "B"), ("A4", "B1")),  # A4 meets with B1: a clash
        ("reg", ("A", "B"), ("A3", "B1")),  # a regular student waiting longer
    ],
)
def test_rf5b_the_guard_catches_every_broken_move(monkeypatch, broken):
    a3 = ("A3", "A", [(0, 960, 1020)], 1)
    a4 = ("A4", "A", [(0, 540, 600)], 1)
    sections = _board(A1, A2, B1, a3, a4)
    profiles = {
        "irr": _student("irr", ["A"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    off_states, _by_id, _r, _s = _seat(sections, profiles, regular_first=False)
    assert off_states["reg"].assigned_sections == {"A": "A2", "B": "B1"}
    monkeypatch.setattr(rf, "_moves", lambda groups, movable, solution: [broken])
    states, _by_id, report, _shift = _seat(sections, profiles)
    assert report["outcome"] == "reverted"
    assert _states_sig(states) == _states_sig(off_states)


def test_rf5c_an_error_while_moving_restores_the_seating(monkeypatch):
    sections = _board(A1, A2, B1)
    profiles = {
        "irr": _student("irr", ["A"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    off_states, off_by_id, _r, _s = _seat(sections, profiles, regular_first=False)
    real_apply_moves = rf._apply_moves
    real_apply = ssa._apply

    def apply_moves_failing_half_way(*args):
        # The second seat taken by the pass fails: one student has moved, the
        # other has left their section and not yet taken the new one.
        calls = []

        def apply_then_fail(*seat_args):
            calls.append(seat_args)
            if len(calls) == 2:
                raise RuntimeError("half-way")
            return real_apply(*seat_args)

        with monkeypatch.context() as inner:
            inner.setattr(ssa, "_apply", apply_then_fail)
            return real_apply_moves(*args)

    monkeypatch.setattr(rf, "_apply_moves", apply_moves_failing_half_way)
    states, by_id, report, _shift = _seat(sections, profiles)
    assert report["outcome"] == "failed"
    assert _states_sig(states) == _states_sig(off_states)
    for k, section in by_id.items():
        assert section.current_enrollment == off_by_id[k].current_enrollment
        assert section.enrolled_student_ids == off_by_id[k].enrolled_student_ids


def test_rf5d_an_error_leaves_the_seating_as_it_was(monkeypatch, caplog):
    sections = _board(A1, A2, B1)
    profiles = {
        "irr": _student("irr", ["A"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    off_states, _by_id, _r, _s = _seat(sections, profiles, regular_first=False)

    def boom(*args):
        raise RuntimeError("solver down")

    monkeypatch.setattr(rf, "_solve", boom)
    states, _by_id, report, _shift = _seat(sections, profiles)
    assert report["outcome"] == "failed"
    assert "regular-first re-seating failed" in caplog.text
    assert _states_sig(states) == _states_sig(off_states)


# ── RF6: off means off ───────────────────────────────────────────────────


def test_rf6_the_regular_flag_alone_moves_nobody():
    sections = _board(A1, A2, B1)
    flagged = {
        "irr": _student("irr", ["A"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    plain = {sid: replace(p, is_regular=False) for sid, p in flagged.items()}
    states, _by_id, report, _shift = _seat(sections, flagged, regular_first=False)
    reference, _by_id, _r, _s = _seat(sections, plain, regular_first=False)
    assert _states_sig(states) == _states_sig(reference)
    assert report == {}


def test_rf6a_an_evaluation_runs_the_pass_only_when_asked():
    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate

    sections = _board(A1, A2, B1)
    profiles = {
        "irr": _student("irr", ["A"], tier=3),
        "reg": _student("reg", ["A", "B"], regular=True),
    }
    plain = evaluate_generated_timetable_candidate(
        candidate_id="plain",
        generated_sections=sections,
        student_profiles=profiles,
        course_rigidity={},
    )
    assert plain.assignment_states["reg"].assigned_sections["A"] == "A2"
    assert "regular_first_seating" not in plain.quality_score

    asked = evaluate_generated_timetable_candidate(
        candidate_id="asked",
        generated_sections=sections,
        student_profiles=profiles,
        course_rigidity={},
        regular_first=True,
    )
    assert asked.assignment_states["reg"].assigned_sections["A"] == "A1"
    assert asked.quality_score["regular_first_seating"]["outcome"] == "moved"
    # Who is seated, every clash and the reserve figure are the same: only the
    # waiting time differs.
    assert _all_but_gap(asked.lexicographic_score) == _all_but_gap(plain.lexicographic_score)


def test_rf6b_the_switch_is_off_unless_asked_for_and_no_deploy_file_asks():
    """The owner's decision: nothing in the repository turns it on."""
    source = (ROOT / "config/settings.py").read_text(encoding="utf-8")
    assert re.search(
        r'TIMETABLE_REGULAR_FIRST_SEATING = os\.getenv\("TIMETABLE_REGULAR_FIRST_SEATING", "false"\)',
        source,
    )
    for name in ("render.yaml", ".env.example"):
        assert "TIMETABLE_REGULAR_FIRST_SEATING" not in (ROOT / name).read_text(encoding="utf-8")
    from django.conf import settings

    assert settings.TIMETABLE_REGULAR_FIRST_SEATING is False


def test_rf6c_only_the_reads_that_show_the_seating_ask_for_the_pass():
    """Optimise's trial evaluations must never pay for it: a new caller is a decision."""
    callers = set()
    for path in sorted((ROOT / "core").rglob("*.py")):
        if re.search(r"\bregular_first\s*=", path.read_text(encoding="utf-8")):
            callers.add(path.relative_to(ROOT).as_posix())
    assert callers == {
        "core/services/timetable_candidate_eval.py",
        "core/services/timetable_plan_lens.py",
        "core/services/timetable_scenario_quality.py",
    }
