"""The workspace never refuses for English access and always shows it.

docs/ENGLISH-ACCESS-DOR.md H.37 (R4): a manual move of a co-course into the
English hours is saved (the move, switch and create views, validate_placement
and H15 are unchanged); the quality payload carries the evaluator's English
access band (V); the publish check warns ``english_access_blocked`` per pair
whose shared students cannot all take both, never a blocker; and the bulk
safe-move fixer, the one workspace writer that picks moves on its own, holds
back in its preview (``held``) and skips in its apply a student-clash move that
raises V ("english_access"), an English switch included, and applies the
others; a move for an instructor clash is made whatever it does to V (a hard
rule beats V, design A.8) and its rise is recorded. A failure of the measure
stops nothing: the check warns nothing and the fixer runs as the rule off, and
neither leaves a PostgreSQL transaction aborted (each measures in a
savepoint). With ``TIMETABLE_ENGLISH_ACCESS_RULE`` off none of it runs.

The incident (production scenario 63): both English sections in the afternoon
bundle (SUN/MON/WED/THU 13:00-16:00), STAT103 S1 MON/WED 16:00-17:15 and S2
moved into MON/WED 14:45-16:00, 77 students need both: V = 27. Every test runs
for ENG101 and ENG102 with identical expectations, and names the code it pins
(the mutation that must turn it red). The jsdom suites for the classic page's
words and Issues row and the split page's Auto-fix run at the end of this file.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client, override_settings

from core.models import (
    DeliveryBoard,
    ScenarioSectionBudget,
    ScenarioStudentCourseRequest,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services import timetable_scenario_quality as quality_module
from core.services import timetable_workspace as tws
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.timetable_scenario_quality import build_scenario_quality
from core.services.timetable_section_policy import create_policy_section_bundle
from core.services.timetable_workspace import apply_bulk_safe_time_moves, check_publish_readiness

english = pytest.mark.parametrize("code", ("ENG101", "ENG102"))
RULE_OFF = override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False)

STAT = "STAT103::STATISTICS"
CS = "CS101::PROGRAMMING"
AM = ("09:00", "12:00")
PM = ("13:00", "16:00")
# The quality payload's keys before this work: the rule off adds none.
QUALITY_KEYS = {
    "scenario_id",
    "instructor",
    "soft_seats",
    "rooms",
    "seats",
    "assigned_student_clashes",
}


def _eng(code: str) -> str:
    return f"{code}::ENGLISH_LANGUAGE_SKILLS"


def _other(code: str) -> str:
    return "ENG101" if code == "ENG102" else "ENG102"


class Board(NamedTuple):
    scenario: TimetableScenario
    english_board: DeliveryBoard
    board: DeliveryBoard
    english: dict[str, list[SectionPlacement]]  # section label -> its bundle
    stat: dict[str, dict[str, SectionPlacement]]  # section label -> day -> placement
    cs: SectionPlacement


def _budget(scenario: TimetableScenario, key: str, sections: int) -> None:
    ScenarioSectionBudget.objects.create(
        scenario=scenario,
        course_key=key,
        course_code=key.split("::", 1)[0],
        department="AI",
        credit_hours=3,
        planned_sections=sections,
        max_per_section=50,
        total_demand=50,
        programme_term=2,
    )


def _section(scenario: TimetableScenario, key: str, label: str) -> TermSection:
    code = key.split("::", 1)[0]
    return TermSection.objects.create(
        scenario=scenario, course_key=key, course_code=code, course_number=code, section=label
    )


def _place(board, ts, day, start, end, room) -> SectionPlacement:
    TermSectionMeeting.objects.create(
        term_section=ts, day=day, start_time=start, end_time=end, room=room
    )
    return SectionPlacement.objects.create(
        board=board, term_section=ts, day=day, start_time=start, end_time=end, room=room
    )


def _need(scenario: TimetableScenario, keys: tuple[str, ...], students: int) -> None:
    ScenarioStudentCourseRequest.objects.bulk_create(
        ScenarioStudentCourseRequest(
            scenario=scenario,
            student_id=sid,
            course_key=key,
            course_code=key.split("::", 1)[0],
            primary_term=2,
        )
        for sid in range(1, students + 1)
        for key in keys
    )


def _board(
    code: str,
    *,
    students: int = 77,
    bundles: dict[str, tuple[str, str]] | None = None,
    stat: dict[str, tuple[str, str]] | None = None,
    other_english: tuple[str, str] | None = None,
    same_board: bool = False,
) -> Board:
    """English on a board of its own (or on Term 2), STAT103 and CS101 on Term 2.

    ``students`` need both the English course and STAT103; nobody needs CS101
    or the other English course (``other_english``: one section, its bundle).
    """
    scenario = TimetableScenario.objects.create(
        academic_year="1448",
        term="2",
        name=f"English access {code} #{TimetableScenario.objects.count() + 1}",
        programs=["AI"],
    )
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="Term 2", nominal_term=2, program="AI", display_order=1
    )
    english_board = (
        board
        if same_board
        else DeliveryBoard.objects.create(
            scenario=scenario, label="English", nominal_term=1, program="AI", display_order=0
        )
    )
    bundles = bundles if bundles is not None else {"S1": PM, "S2": PM}
    _budget(scenario, _eng(code), len(bundles))
    placed = {}
    for label, (start, end) in bundles.items():
        ts = _section(scenario, _eng(code), label)
        placed[label] = create_policy_section_bundle(
            english_board, ts, day="SUN", start_time=start, end_time=end
        )
    if other_english is not None:
        _budget(scenario, _eng(_other(code)), 1)
        ts = _section(scenario, _eng(_other(code)), "S1")
        placed["other"] = create_policy_section_bundle(
            english_board, ts, day="SUN", start_time=other_english[0], end_time=other_english[1]
        )
    stat = stat if stat is not None else {"S1": ("16:00", "17:15"), "S2": ("09:00", "10:15")}
    _budget(scenario, STAT, len(stat))
    stat_rows = {}
    for index, (label, (start, end)) in enumerate(stat.items(), 1):
        ts = _section(scenario, STAT, label)
        stat_rows[label] = {
            day: _place(board, ts, day, start, end, f"R{index}") for day in ("MON", "WED")
        }
    _budget(scenario, CS, 1)
    cs = _place(board, _section(scenario, CS, "S1"), "SUN", "09:00", "10:15", "R9")
    _need(scenario, (_eng(code), STAT), students)
    return Board(scenario, english_board, board, placed, stat_rows, cs)


@pytest.fixture
def http():
    ensure_role_groups()
    user = User.objects.create_user(username="english-access-admin")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client()
    client.force_login(user)
    return client


def _post(http, path, data):
    return http.post(path, json.dumps(data), content_type="application/json")


def _english_items(readiness: dict) -> list[dict]:
    return [item for item in readiness["warning_items"] if item["code"] == "english_access_blocked"]


def _without_english(readiness: dict) -> dict:
    keep = [
        i
        for i, item in enumerate(readiness["warning_items"])
        if item["code"] != "english_access_blocked"
    ]
    return {
        **readiness,
        "warnings": [readiness["warnings"][i] for i in keep],
        "warning_items": [readiness["warning_items"][i] for i in keep],
    }


# ── A manual move is saved and shown ──────────────────────────────────────


@pytest.mark.django_db
@english
def test_a_manual_move_into_the_english_hours_is_saved_and_shown(code: str, http) -> None:
    """The incident, by hand: STAT103 S2's two meetings moved into 14:45-16:00 on
    the board the English sections are drawn on. Each move is saved (200); the
    quality payload says V = 27 with the pair and its binding section; the
    publish check warns english_access_blocked once, and is NOT blocked.

    Pins: the quality copy (drop it: no ``english_access``); the warning (drop
    it, or make it a blocker: ``ready`` turns false); the item's params.
    """
    b = _board(code, same_board=True)
    assert check_publish_readiness(b.scenario.id)["ready"] is True
    assert _english_items(check_publish_readiness(b.scenario.id)) == []
    for day in ("MON", "WED"):
        moved = b.stat["S2"][day]
        response = _post(
            http,
            f"/ops/tw/placements/{moved.id}/move/",
            {"day": day, "start_time": "14:45", "end_time": "16:00"},
        )
        assert response.status_code == 200, response.content
        moved.refresh_from_db()
        assert (moved.day, moved.start_time, moved.end_time) == (day, "14:45", "16:00")

    response = http.get(f"/ops/tw/scenarios/{b.scenario.id}/quality/")
    assert response.status_code == 200
    band = response.json()["english_access"]
    assert (band["violations"], band["blocked_students"]) == (27, 0)
    [pair] = band["pairs"]
    assert (pair["english"], pair["course"], pair["shared"], pair["shortfall"]) == (
        _eng(code),
        STAT,
        77,
        27,
    )
    assert pair["binding_sections"] == [f"{STAT}_S2"]

    response = http.get(f"/ops/tw/scenarios/{b.scenario.id}/readiness/")
    assert response.status_code == 200
    readiness = response.json()["readiness"]
    assert readiness["ready"] is True
    assert readiness["blockers"] == [] and readiness["blocker_items"] == []
    [item] = _english_items(readiness)
    assert item == {
        "code": "english_access_blocked",
        "board_id": None,
        "board_label": None,
        "count": 27,
        "params": {
            "english_code": code,
            "english_key": _eng(code),
            "course_code": "STAT103",
            "course_key": STAT,
            "shared": 77,
            "blocking_sections": ["STAT103 S2"],
        },
    }
    text = readiness["warnings"][readiness["warning_items"].index(item)]
    assert text == f"English access: {code} × STAT103: 27 students who need both cannot take both"
    # Right after the cross-board item (none here), before the later stages.
    codes = [row["code"] for row in readiness["warning_items"]]
    assert codes == ["board_warnings", "english_access_blocked"]


@pytest.mark.django_db
@english
def test_an_english_switch_is_never_refused(code: str, http) -> None:
    """The English section switched from AM to PM while STAT103 S1 sits in the
    afternoon: saved (200, all four meetings at 13:00), V rises from 0 to 60
    (30 blocked students: T = 30 and the pair's 30), and the publish check
    warns with the pair's 30 and stays ready.

    Pins: the switch view untouched by the rule (a refusal is a 4xx); the
    warning's count is the pair's shortfall, not V.
    """
    b = _board(code, students=30, bundles={"S1": AM}, stat={"S1": ("14:45", "16:00")})
    assert build_scenario_quality(b.scenario.id)["english_access"]["violations"] == 0
    anchor = b.english["S1"][0]
    response = _post(
        http,
        f"/ops/tw/placements/{anchor.id}/switch-pattern/",
        {"pattern_id": "ENG_INTENSIVE_V1_PM"},
    )
    assert response.status_code == 200, response.content
    assert set(
        SectionPlacement.objects.filter(term_section_id=anchor.term_section_id).values_list(
            "start_time", flat=True
        )
    ) == {"13:00"}
    band = build_scenario_quality(b.scenario.id)["english_access"]
    assert (band["violations"], band["blocked_students"]) == (60, 30)
    readiness = check_publish_readiness(b.scenario.id)
    assert readiness["ready"] is True
    assert [item["count"] for item in _english_items(readiness)] == [30]


# ── The quality payload and the publish check ─────────────────────────────


@pytest.mark.django_db
@english
def test_the_quality_payload_copies_the_band_from_its_one_evaluation(
    code: str, monkeypatch
) -> None:
    """``english_access`` is the evaluator's own band object: one evaluation.

    Pins: no second evaluation (a recomputed band is another object, and a
    second call counts 2).
    """
    b = _board(code, stat={"S1": ("16:00", "17:15"), "S2": ("14:45", "16:00")})
    calls = []
    evaluate = quality_module.evaluate_generated_timetable_candidate

    def spy(**kwargs):
        calls.append(evaluate(**kwargs))
        return calls[-1]

    monkeypatch.setattr(quality_module, "evaluate_generated_timetable_candidate", spy)
    payload = build_scenario_quality(b.scenario.id)
    assert len(calls) == 1
    assert payload["english_access"] is calls[0].quality_score["english_access"]
    assert payload["english_access"]["violations"] == 27
    assert set(payload) == QUALITY_KEYS | {"english_access"}


@pytest.mark.django_db
@english
def test_a_broken_english_section_is_left_out_and_the_rest_still_warns(code: str) -> None:
    """collect mode: S2's THU meeting deleted breaks its bundle. The publish check
    blocks it (its own items) and still measures the rest: S1 alone (50 seats,
    PM) beside STAT103 wholly in the afternoon leaves the pair 50 short.

    Pins: ``incomplete="collect"`` (raise mode fails the measure, and the
    warning is gone).
    """
    b = _board(code, stat={"S1": ("14:45", "16:00"), "S2": ("13:00", "14:15")})
    before = _english_items(check_publish_readiness(b.scenario.id))
    assert [item["count"] for item in before] == [77]
    thursday = next(row for row in b.english["S2"] if row.day == "THU")
    thursday.delete()

    readiness = check_publish_readiness(b.scenario.id)
    assert readiness["ready"] is False
    assert {"invalid_section_pattern", "incomplete_section_pattern"} <= {
        item["code"] for item in readiness["blocker_items"]
    }
    assert [item["count"] for item in _english_items(readiness)] == [50]


@pytest.mark.django_db
@english
def test_rule_off_the_publish_check_and_the_payload_are_as_before(code: str, monkeypatch) -> None:
    """Flag off: no warning, no payload key, and the English measure is never
    entered (a call is recorded, since the warning swallows a failure); every
    other item is the rule-on answer's.

    Pins: the flag check before the warning (drop it: the measure is entered).
    """
    b = _board(code, stat={"S1": ("16:00", "17:15"), "S2": ("14:45", "16:00")})
    on = check_publish_readiness(b.scenario.id)
    assert len(_english_items(on)) == 1

    entered = []
    measure = tws._english_access_board
    monkeypatch.setattr(
        tws, "_english_access_board", lambda *a, **k: entered.append(a) or measure(*a, **k)
    )
    with RULE_OFF:
        off = check_publish_readiness(b.scenario.id)
        payload = build_scenario_quality(b.scenario.id)
    assert entered == []
    assert _english_items(off) == []
    assert off == _without_english(on)
    assert set(payload) == QUALITY_KEYS


# ── The bulk safe-move fixer ──────────────────────────────────────────────


def _move(placement: SectionPlacement, day: str, start: str, end: str) -> dict:
    ts = placement.term_section
    return {
        "placement_id": placement.id,
        "board_id": placement.board_id,
        "board_label": placement.board.label,
        "label": f"{ts.course_code}-{ts.section}",
        "course_code": ts.course_code,
        "section": ts.section,
        "old_day": placement.day,
        "old_start": placement.start_time,
        "old_end": placement.end_time,
        "old_room": placement.room or "",
        "new_day": day,
        "new_start": start,
        "new_end": end,
        "new_room": placement.room or "",
    }


def _feed(monkeypatch, moves: list[dict]) -> None:
    """The fixer's preview and each fresh re-check, stubbed to these clean moves;
    validate_placement and every other check are real."""
    by_id = {
        move["placement_id"]: {
            "tone": "clean",
            "day": move["new_day"],
            "start": move["new_start"],
            "end": move["new_end"],
            "critical_count": 0,
            "warning_count": 0,
            "impact_improvement": 1,
        }
        for move in moves
    }
    monkeypatch.setattr(
        tws, "preview_bulk_safe_time_moves", lambda *_a, **_k: {"moves": moves, "skipped": []}
    )
    monkeypatch.setattr(
        tws, "preview_placement_slot_candidates", lambda pid: {"candidates": [by_id[pid]]}
    )


def _times(placement: SectionPlacement) -> tuple[str, str, str]:
    placement.refresh_from_db()
    return placement.day, placement.start_time, placement.end_time


def _reasons(result: dict) -> list[tuple[int, str]]:
    return [(row["placement_id"], row["reason"]) for row in result["skipped"]]


@pytest.mark.django_db
@english
def test_the_bulk_fixer_skips_a_move_that_raises_v_and_applies_the_others(
    code: str, monkeypatch
) -> None:
    """The incident's move (STAT103 S2 MON into 14:45-16:00, V 0 -> 27) is skipped
    "english_access" with its delta; the CS101 move beside it is applied.

    Pins: the skip (drop it: STAT103 S2 moves).
    """
    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _feed(monkeypatch, [_move(s2, "MON", "14:45", "16:00"), _move(b.cs, "TUE", "11:00", "12:15")])

    result = apply_bulk_safe_time_moves(b.scenario.id)

    assert _times(s2) == ("MON", "09:00", "10:15")
    assert _times(b.cs) == ("TUE", "11:00", "12:15")
    assert [row["placement_id"] for row in result["applied"]] == [b.cs.id]
    assert _reasons(result) == [(s2.id, "english_access")]
    assert result["skipped"][0]["english_access_delta"] == 27
    assert result["english_access"] == {"violations_before": 0, "violations_after": 0}


@pytest.mark.django_db
@english
def test_the_bulk_fixer_prices_each_move_on_the_board_as_it_now_stands(
    code: str, monkeypatch
) -> None:
    """50 students. STAT103 S1 into 14:45 is free (S2 still holds the mornings);
    S2 into 13:00 alone would be free too, but after S1 it blocks all 50
    (V 0 -> 100): applied, then skipped.

    Pins: committing an applied move (drop it: S2 is priced on the old board,
    at 0, and moves).
    """
    b = _board(code, students=50)
    s1, s2 = b.stat["S1"]["MON"], b.stat["S2"]["MON"]
    _feed(monkeypatch, [_move(s1, "MON", "14:45", "16:00"), _move(s2, "MON", "13:00", "14:15")])

    result = apply_bulk_safe_time_moves(b.scenario.id)

    assert _times(s1) == ("MON", "14:45", "16:00")
    assert _times(s2) == ("MON", "09:00", "10:15")
    assert [row["placement_id"] for row in result["applied"]] == [s1.id]
    assert _reasons(result) == [(s2.id, "english_access")]
    assert result["skipped"][0]["english_access_delta"] == 100
    assert result["english_access"] == {"violations_before": 0, "violations_after": 0}


@pytest.mark.django_db
@english
def test_the_bulk_fixer_prices_an_english_switch_by_its_whole_bundle(
    code: str, monkeypatch
) -> None:
    """The English section's switch to PM (STAT103 holds the afternoons: V 0 ->
    60) is skipped; the other English course's switch, which nobody's access
    depends on, is applied (all four meetings at 13:00).

    Pins: an English switch priced as its whole bundle (price it as one moved
    meeting, or not at all, and it is applied).
    """
    b = _board(
        code, students=30, bundles={"S1": AM}, stat={"S1": ("14:45", "16:00")}, other_english=AM
    )
    mine, other = b.english["S1"][0], b.english["other"][0]
    assert (mine.day, other.day) == ("SUN", "SUN")
    _feed(monkeypatch, [_move(mine, "SUN", *PM), _move(other, "SUN", *PM)])

    result = apply_bulk_safe_time_moves(b.scenario.id)

    starts = lambda rows: {SectionPlacement.objects.get(id=row.id).start_time for row in rows}  # noqa: E731
    assert starts(b.english["S1"]) == {"09:00"}
    assert starts(b.english["other"]) == {"13:00"}
    assert [row["placement_id"] for row in result["applied"]] == [other.id]
    assert _reasons(result) == [(mine.id, "english_access")]
    assert result["skipped"][0]["english_access_delta"] == 60


@pytest.mark.django_db
@english
def test_rule_off_the_bulk_fixer_chooses_as_before(code: str, monkeypatch) -> None:
    """Flag off: the English measure is never entered (a call is recorded), the
    result has no ``english_access`` key, and the choices are the fixer's own:
    the incident move and CS101 both applied; of the two English switches the
    first is applied and the second finds its target taken.

    Pins: the flag check before the build (drop it: the measure is entered).
    """

    entered = []
    monkeypatch.setattr(
        tws._BulkEnglishAccess, "build", classmethod(lambda cls, *a: entered.append(a))
    )
    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _feed(monkeypatch, [_move(s2, "MON", "14:45", "16:00"), _move(b.cs, "TUE", "11:00", "12:15")])
    with RULE_OFF:
        result = apply_bulk_safe_time_moves(b.scenario.id)
    assert "english_access" not in result
    assert [row["placement_id"] for row in result["applied"]] == [s2.id, b.cs.id]
    assert result["skipped"] == []
    assert _times(s2) == ("MON", "14:45", "16:00")

    e = _board(
        code, students=30, bundles={"S1": AM}, stat={"S1": ("14:45", "16:00")}, other_english=AM
    )
    mine, other = e.english["S1"][0], e.english["other"][0]
    _feed(monkeypatch, [_move(mine, "SUN", *PM), _move(other, "SUN", *PM)])
    with RULE_OFF:
        result = apply_bulk_safe_time_moves(e.scenario.id)
    assert "english_access" not in result
    assert [row["placement_id"] for row in result["applied"]] == [mine.id]
    assert _reasons(result) == [(other.id, "target_no_longer_empty")]
    assert entered == []


def _set(placement: SectionPlacement, start: str, end: str) -> None:
    SectionPlacement.objects.filter(id=placement.id).update(start_time=start, end_time=end)
    placement.refresh_from_db()


@pytest.mark.django_db
@english
def test_the_bulk_fixer_swaps_one_copy_of_the_moved_meeting(code: str, monkeypatch) -> None:
    """English AM + PM. STAT103 S1 MON 09:00 / WED 16:00 (it holds AM), S2 PM.
    Moving S1's MON meeting to 14:45 leaves S1 in PM only: V stays 0, applied.

    Pins: the old meeting removed from the moved state (keep it as well and the
    move is priced as X, +27, and skipped).
    """
    b = _board(
        code,
        bundles={"S1": AM, "S2": PM},
        stat={"S1": ("09:00", "10:15"), "S2": ("16:00", "17:15")},
    )
    _set(b.stat["S1"]["WED"], "16:00", "17:15")
    s1 = b.stat["S1"]["MON"]
    _feed(monkeypatch, [_move(s1, "MON", "14:45", "16:00")])
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert _times(s1) == ("MON", "14:45", "16:00")
    assert result["skipped"] == []
    assert result["english_access"] == {"violations_before": 0, "violations_after": 0}


@pytest.mark.django_db
@english
def test_the_bulk_fixer_reports_a_run_that_lowers_v(code: str, monkeypatch) -> None:
    """The incident (V = 27): S2's two meetings moved back to 09:00, one after the
    other. Both are applied; the report says 27 -> 0, and no warning is left.

    Pins: an applied move counted in ``violations`` (drop it: 27 -> 27).
    """
    b = _board(code, stat={"S1": ("16:00", "17:15"), "S2": ("14:45", "16:00")})
    mon, wed = b.stat["S2"]["MON"], b.stat["S2"]["WED"]
    _feed(monkeypatch, [_move(mon, "MON", "09:00", "10:15"), _move(wed, "WED", "09:00", "10:15")])
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert [row["placement_id"] for row in result["applied"]] == [mon.id, wed.id]
    assert result["english_access"] == {"violations_before": 27, "violations_after": 0}
    assert _english_items(check_publish_readiness(b.scenario.id)) == []


@pytest.mark.django_db
@english
def test_the_bulk_fixer_skips_a_delta_of_one(code: str, monkeypatch) -> None:
    """English AM + PM, 51 students. STAT103 S1 N (16:00), S2 MON 09:00 / WED
    17:30 (P). S2's WED meeting into 13:00 makes S2 X: N+A+P = 50 < 51, so V
    0 -> 1 (T stays 0): skipped.

    Pins: the skip threshold (``delta > 1`` applies it).
    """
    b = _board(
        code,
        students=51,
        bundles={"S1": AM, "S2": PM},
        stat={"S1": ("16:00", "17:15"), "S2": ("09:00", "10:15")},
    )
    _set(b.stat["S2"]["WED"], "17:30", "18:45")
    wed = b.stat["S2"]["WED"]
    _feed(monkeypatch, [_move(wed, "WED", "13:00", "14:15")])
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert _times(wed) == ("WED", "17:30", "18:45")
    assert _reasons(result) == [(wed.id, "english_access")]
    assert result["skipped"][0]["english_access_delta"] == 1


@pytest.mark.django_db
@english
def test_the_bulk_fixer_prices_a_move_after_an_english_switch_on_the_switched_board(
    code: str, monkeypatch
) -> None:
    """30 students; English S1 AM; STAT103 S1 MON/WED 16:00. The English switch to
    PM is free (applied); STAT103 S1 MON into 14:45 then blocks all 30 against
    the switched English (skipped), though on the unswitched board it is free.

    Pins: the commit after an applied English switch (drop it: the STAT103
    move is priced on the old board and applied).
    """
    b = _board(code, students=30, bundles={"S1": AM}, stat={"S1": ("16:00", "17:15")})
    anchor = b.english["S1"][0]
    mon = b.stat["S1"]["MON"]
    _feed(monkeypatch, [_move(anchor, "SUN", *PM), _move(mon, "MON", "14:45", "16:00")])
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert [row["placement_id"] for row in result["applied"]] == [anchor.id]
    assert _reasons(result) == [(mon.id, "english_access")]
    assert _times(mon) == ("MON", "16:00", "17:15")


# ── A hard rule beats V; the preview holds a V-raising student-clash move ─


@pytest.mark.django_db
@english
def test_the_bulk_fixer_applies_an_instructor_clash_move_and_records_its_rise(
    code: str, monkeypatch
) -> None:
    """D3 (design A.8): the incident's move, proposed for an instructor clash
    (alone, or with a student clash), is applied though it raises V 0 -> 27;
    its row records ``english_access_delta`` 27 and the report counts it. The
    same move proposed for a student clash only is skipped.

    Pins: the hard-rule exemption (drop it: skipped); the recorded rise (drop
    it: no delta on the applied row); the commit of an exempt move (drop it:
    the report says 0 -> 0).
    """
    for kinds in (["instructor_clash"], ["instructor_clash", "student_time_clash"]):
        b = _board(code)
        s2 = b.stat["S2"]["MON"]
        _feed(monkeypatch, [{**_move(s2, "MON", "14:45", "16:00"), "proposed_for": kinds}])
        result = apply_bulk_safe_time_moves(b.scenario.id)
        assert _times(s2) == ("MON", "14:45", "16:00")
        [row] = result["applied"]
        assert (row["placement_id"], row["english_access_delta"]) == (s2.id, 27)
        assert result["skipped"] == []
        assert result["english_access"] == {"violations_before": 0, "violations_after": 27}
        assert [
            item["count"] for item in _english_items(check_publish_readiness(b.scenario.id))
        ] == [27]

    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _feed(
        monkeypatch,
        [{**_move(s2, "MON", "14:45", "16:00"), "proposed_for": ["student_time_clash"]}],
    )
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert _times(s2) == ("MON", "09:00", "10:15")
    assert _reasons(result) == [(s2.id, "english_access")]


@pytest.mark.django_db
@english
def test_the_apply_records_its_own_price_never_the_preview_s(code: str, monkeypatch) -> None:
    """A preview row's ``english_access_delta`` is that preview's price; the apply
    prices again on the board as it stands. CS101, offered for an instructor
    clash with a stale delta of 99, costs nothing now: its applied row has no
    delta, and a row skipped for another reason keeps none either.

    Pins: dropping the preview's delta from each requested row (keep it: the
    applied row says 99).
    """
    b = _board(code)
    s1 = b.stat["S1"]["MON"]
    stale = {"proposed_for": ["instructor_clash"], "english_access_delta": 99}
    _feed(
        monkeypatch,
        [
            {**_move(b.cs, "TUE", "11:00", "12:15"), **stale},
            {**_move(s1, "MON", "09:00", "10:15"), **stale},
        ],
    )
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert [row["placement_id"] for row in result["applied"]] == [b.cs.id]
    assert "english_access_delta" not in result["applied"][0]
    assert [(row["placement_id"], row["reason"]) for row in result["skipped"]] == [
        (s1.id, "target_no_longer_empty")
    ]
    assert "english_access_delta" not in result["skipped"][0]


def _clean(day: str, start: str, end: str) -> dict:
    return {
        "tone": "clean",
        "day": day,
        "start": start,
        "end": end,
        "critical_count": 0,
        "warning_count": 0,
        "impact_improvement": 1,
    }


def _actions(monkeypatch, board: DeliveryBoard, actions: list[tuple[str, list]]) -> None:
    """The builder's actions, stubbed: ``(kind, placements)`` on ``board``."""
    rows = [
        {"kind": kind, "board_id": board.id, "placement_ids": [p.id for p in placements]}
        for kind, placements in actions
    ]
    monkeypatch.setattr(tws, "build_scenario_builder_actions", lambda *_a, **_k: {"actions": rows})


def _candidates(monkeypatch, by_placement: dict[int, list[dict]]) -> None:
    monkeypatch.setattr(
        tws,
        "preview_placement_slot_candidates",
        lambda pid: {"candidates": [dict(row) for row in by_placement.get(pid, [])]},
    )


def _targets(rows: list[dict]) -> list[tuple[int, str, str]]:
    return [(row["placement_id"], row["new_day"], row["new_start"]) for row in rows]


@pytest.mark.django_db
@english
def test_the_preview_holds_a_student_clash_move_that_raises_v(code: str, monkeypatch) -> None:
    """The real preview, its builder actions and slot candidates stubbed. STAT103
    S2 MON, proposed for a student clash, has one clean slot: 14:45, which
    raises V by 27. It is not offered; it is listed under ``held`` with its
    reason and delta, and the CS101 move beside it is offered. With a second
    clean slot (10:30, V unchanged) the preview takes that one instead.

    Pins: the preview's price (drop it: S2 is offered at 14:45); the fallback
    to the next clean slot (stop at the first V-raising one: S2 is held).
    """
    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _actions(monkeypatch, b.board, [("student_time_clash", [s2, b.cs])])
    _candidates(
        monkeypatch,
        {s2.id: [_clean("MON", "14:45", "16:00")], b.cs.id: [_clean("TUE", "11:00", "12:15")]},
    )
    preview = tws.preview_bulk_safe_time_moves(b.scenario.id)
    assert _targets(preview["moves"]) == [(b.cs.id, "TUE", "11:00")]
    assert preview["moves"][0]["proposed_for"] == ["student_time_clash"]
    assert "english_access_delta" not in preview["moves"][0]
    [held] = preview["held"]
    assert (held["placement_id"], held["label"], held["new_day"], held["new_start"]) == (
        s2.id,
        "STAT103-S2",
        "MON",
        "14:45",
    )
    assert (held["reason"], held["english_access_delta"]) == ("english_access", 27)
    assert preview["skipped"] == []
    # The apply makes the offered move only, and hands the held row on.
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert [row["placement_id"] for row in result["applied"]] == [b.cs.id]
    assert result["skipped"] == []
    assert [(row["placement_id"], row["reason"]) for row in result["held"]] == [
        (s2.id, "english_access")
    ]
    assert _times(s2) == ("MON", "09:00", "10:15")
    SectionPlacement.objects.filter(id=b.cs.id).update(
        day="SUN", start_time="09:00", end_time="10:15"
    )

    _candidates(
        monkeypatch,
        {
            s2.id: [_clean("MON", "14:45", "16:00"), _clean("MON", "10:30", "11:45")],
            b.cs.id: [_clean("TUE", "11:00", "12:15")],
        },
    )
    preview = tws.preview_bulk_safe_time_moves(b.scenario.id)
    assert _targets(preview["moves"]) == [(s2.id, "MON", "10:30"), (b.cs.id, "TUE", "11:00")]
    assert preview["held"] == []


@pytest.mark.django_db
@english
def test_the_preview_offers_an_instructor_clash_move_and_the_apply_makes_it(
    code: str, monkeypatch
) -> None:
    """D3 through the real preview and apply: STAT103 S2 MON, proposed for an
    instructor clash, is offered at 14:45 with its rise (27) and applied. S2
    WED, proposed for a student clash only and priced after it, then costs
    nothing (S2 is in the English hours already): offered and applied too.
    Nothing is held or skipped for English access; the report says 0 -> 27.

    Pins: the preview's exemption of a hard-rule move (drop it: S2 MON is
    held); the preview's commit (drop it: S2 WED is priced on the saved board,
    where it would cost 27, and is held).
    """
    b = _board(code)
    mon, wed = b.stat["S2"]["MON"], b.stat["S2"]["WED"]
    _actions(monkeypatch, b.board, [("instructor_clash", [mon]), ("student_time_clash", [wed])])
    _candidates(
        monkeypatch,
        {mon.id: [_clean("MON", "14:45", "16:00")], wed.id: [_clean("WED", "14:45", "16:00")]},
    )
    preview = tws.preview_bulk_safe_time_moves(b.scenario.id)
    assert _targets(preview["moves"]) == [(mon.id, "MON", "14:45"), (wed.id, "WED", "14:45")]
    first, second = preview["moves"]
    assert (first["proposed_for"], first["english_access_delta"]) == (["instructor_clash"], 27)
    assert second["proposed_for"] == ["student_time_clash"]
    assert "english_access_delta" not in second
    assert preview["held"] == []

    result = apply_bulk_safe_time_moves(b.scenario.id)
    rises = [(row["placement_id"], row.get("english_access_delta")) for row in result["applied"]]
    assert rises == [(mon.id, 27), (wed.id, None)]
    assert result["skipped"] == [] and result["held"] == []
    assert result["english_access"] == {"violations_before": 0, "violations_after": 27}
    assert _times(mon) == ("MON", "14:45", "16:00")
    assert _times(wed) == ("WED", "14:45", "16:00")


@pytest.mark.django_db
@english
def test_a_hard_rule_move_prefers_a_v_neutral_clean_slot(code: str, monkeypatch) -> None:
    """D3 never ignores V among the legal slots (review P2): STAT103 S2 MON,
    proposed for an instructor clash, has two clean slots, 14:45 (+27) first and
    10:30 (free) second. The preview offers 10:30 with no rise; with only the
    14:45 slot it offers that one with its rise, as before.

    Pins: the V-neutral preference (take the first clean slot: 14:45, +27).
    """
    b = _board(code)
    mon = b.stat["S2"]["MON"]
    _actions(monkeypatch, b.board, [("instructor_clash", [mon])])
    _candidates(
        monkeypatch,
        {mon.id: [_clean("MON", "14:45", "16:00"), _clean("MON", "10:30", "11:45")]},
    )
    preview = tws.preview_bulk_safe_time_moves(b.scenario.id)
    assert _targets(preview["moves"]) == [(mon.id, "MON", "10:30")]
    assert "english_access_delta" not in preview["moves"][0]

    _candidates(monkeypatch, {mon.id: [_clean("MON", "14:45", "16:00")]})
    preview = tws.preview_bulk_safe_time_moves(b.scenario.id)
    assert _targets(preview["moves"]) == [(mon.id, "MON", "14:45")]
    assert preview["moves"][0]["english_access_delta"] == 27


@pytest.mark.django_db
@english
def test_the_preview_prices_each_move_after_the_ones_it_offers(code: str, monkeypatch) -> None:
    """50 students (as the apply's own sequence test): STAT103 S1 into 14:45 is
    free and offered; S2 into 13:00 would be free on the saved board, but after
    S1 it blocks all 50 (+100): held, so the confirm dialog never lists it.

    Pins: the preview's commit of an offered move (drop it: S2 is offered and
    the apply then skips it).
    """
    b = _board(code, students=50)
    s1, s2 = b.stat["S1"]["MON"], b.stat["S2"]["MON"]
    _actions(monkeypatch, b.board, [("student_time_clash", [s1, s2])])
    _candidates(
        monkeypatch,
        {s1.id: [_clean("MON", "14:45", "16:00")], s2.id: [_clean("MON", "13:00", "14:15")]},
    )
    preview = tws.preview_bulk_safe_time_moves(b.scenario.id)
    assert _targets(preview["moves"]) == [(s1.id, "MON", "14:45")]
    assert [(row["placement_id"], row["english_access_delta"]) for row in preview["held"]] == [
        (s2.id, 100)
    ]
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert [row["placement_id"] for row in result["applied"]] == [s1.id]
    assert result["skipped"] == []
    assert result["english_access"] == {"violations_before": 0, "violations_after": 0}


@pytest.mark.django_db
@english
def test_rule_off_the_preview_is_as_before(code: str, monkeypatch) -> None:
    """Flag off: the measure is never built, the V-raising move is offered at its
    first clean slot, and the preview has no ``held`` and no ``proposed_for``.

    Pins: the preview's flag check (drop it: the measure is built).
    """
    entered = []
    build = tws._BulkEnglishAccess.build
    monkeypatch.setattr(
        tws._BulkEnglishAccess,
        "build",
        classmethod(lambda cls, *a: entered.append(a) or build(*a)),
    )
    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _actions(monkeypatch, b.board, [("student_time_clash", [s2, b.cs])])
    _candidates(
        monkeypatch,
        {s2.id: [_clean("MON", "14:45", "16:00")], b.cs.id: [_clean("TUE", "11:00", "12:15")]},
    )
    with RULE_OFF:
        preview = tws.preview_bulk_safe_time_moves(b.scenario.id)
    assert entered == []
    assert _targets(preview["moves"]) == [(s2.id, "MON", "14:45"), (b.cs.id, "TUE", "11:00")]
    assert set(preview) == {
        "scenario_id",
        "board_id",
        "limit",
        "ready_count",
        "skipped_count",
        "moves",
        "skipped",
    }
    assert all(
        "proposed_for" not in row and "english_access_delta" not in row for row in preview["moves"]
    )


# ── A failure of the measure stops nothing ────────────────────────────────


def _aborting(*_args, **_kwargs):
    """A database error as PostgreSQL leaves it: the enclosing atomic block is
    marked for rollback (here, by an inner block with no savepoint), so any
    later query in it fails unless a savepoint caught the error."""
    from django.db import DatabaseError, transaction

    with transaction.atomic(savepoint=False):
        raise DatabaseError("canceling statement due to statement timeout")


@pytest.mark.django_db
@english
def test_a_failed_readiness_measure_warns_nothing_and_aborts_nothing(
    code: str, monkeypatch
) -> None:
    """The measure raises a database error that aborts its transaction: the
    readiness check is the rule-off one (no English item, every other item
    unchanged), and the ORM still answers afterwards.

    Pins: the savepoint around the measure (drop it: the next query raises
    TransactionManagementError); the swallow (narrow it: the check raises).
    """
    b = _board(code, stat={"S1": ("16:00", "17:15"), "S2": ("14:45", "16:00")})
    with RULE_OFF:
        off = check_publish_readiness(b.scenario.id)
    assert len(_english_items(check_publish_readiness(b.scenario.id))) == 1
    placed = SectionPlacement.objects.filter(board__scenario=b.scenario).count()
    monkeypatch.setattr(tws, "_english_access_board", _aborting)
    readiness = check_publish_readiness(b.scenario.id)
    assert _english_items(readiness) == []
    assert readiness == off
    assert SectionPlacement.objects.filter(board__scenario=b.scenario).count() == placed


@pytest.mark.django_db
@english
def test_a_failed_bulk_measure_runs_the_auto_fix_as_the_rule_off(code: str, monkeypatch) -> None:
    """The fixer's measure raises a database error: logged, the run is the rule
    off one (the incident move and CS101 both applied, nothing skipped for V)
    and the result says ``english_access: {"error": "measure_failed"}``.

    Pins: the savepoint around the build (drop it: the apply raises
    TransactionManagementError); the error report.
    """
    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _feed(monkeypatch, [_move(s2, "MON", "14:45", "16:00"), _move(b.cs, "TUE", "11:00", "12:15")])
    monkeypatch.setattr(tws, "_english_access_board", _aborting)
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert [row["placement_id"] for row in result["applied"]] == [s2.id, b.cs.id]
    assert result["skipped"] == []
    assert result["english_access"] == {"error": "measure_failed"}
    assert _times(s2) == ("MON", "14:45", "16:00")


@pytest.mark.django_db
@english
def test_a_price_that_fails_mid_run_redoes_the_run_as_the_rule_off(code: str, monkeypatch) -> None:
    """CS101 is priced and applied, then the incident move's price raises: the
    run is rolled back to its savepoint and redone as the rule off, so both
    moves are applied once each, from their saved times, and the incident move
    is not skipped for V.

    Pins: the redo (without it the incident move stays skipped, or the apply
    fails); the savepoint (without it CS101 is applied twice, the second time
    from TUE 11:00).
    """
    from core.services import timetable_english_access as english_access

    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _feed(monkeypatch, [_move(b.cs, "TUE", "11:00", "12:15"), _move(s2, "MON", "14:45", "16:00")])
    delta = english_access.english_access_delta

    def flaky(board, demand, before):
        if f"{STAT}_S2" in before:
            raise KeyError("flaky")
        return delta(board, demand, before)

    monkeypatch.setattr(english_access, "english_access_delta", flaky)
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert [
        (row["placement_id"], row["old_day"], row["old_start"]) for row in result["applied"]
    ] == [
        (b.cs.id, "SUN", "09:00"),
        (s2.id, "MON", "09:00"),
    ]
    assert result["skipped"] == []
    assert result["english_access"] == {"error": "measure_failed"}
    assert _times(b.cs) == ("TUE", "11:00", "12:15")
    assert _times(s2) == ("MON", "14:45", "16:00")


@pytest.mark.django_db
@english
def test_a_failure_in_the_apply_redoes_its_preview_so_nothing_stays_held(
    code: str, monkeypatch
) -> None:
    """The real preview (actions and slots stubbed) holds the incident move back
    and offers CS101; the apply's own price of CS101 then fails. The call is
    redone as the rule off from a rule-off preview: both moves are applied, no
    row is held, and the result says ``english_access: {"error"}``.

    Pins: the redo's fresh preview (reuse the first: the incident move stays
    held, unapplied).
    """
    from core.services import timetable_english_access as english_access

    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _actions(monkeypatch, b.board, [("student_time_clash", [b.cs, s2])])
    _candidates(
        monkeypatch,
        {b.cs.id: [_clean("TUE", "11:00", "12:15")], s2.id: [_clean("MON", "14:45", "16:00")]},
    )
    assert [
        row["placement_id"] for row in tws.preview_bulk_safe_time_moves(b.scenario.id)["held"]
    ] == [s2.id]
    in_apply = []
    requested = tws._apply_bulk_requested
    monkeypatch.setattr(
        tws, "_apply_bulk_requested", lambda *a, **k: in_apply.append(1) or requested(*a, **k)
    )
    delta = english_access.english_access_delta

    def flaky(board, demand, before):
        if in_apply:
            raise KeyError("flaky")
        return delta(board, demand, before)

    monkeypatch.setattr(english_access, "english_access_delta", flaky)
    result = apply_bulk_safe_time_moves(b.scenario.id)
    assert [row["placement_id"] for row in result["applied"]] == [b.cs.id, s2.id]
    assert result["skipped"] == []
    assert "held" not in result
    assert result["english_access"] == {"error": "measure_failed"}
    assert _times(s2) == ("MON", "14:45", "16:00")


@pytest.mark.django_db
@english
def test_a_price_that_fails_in_the_preview_gives_the_rule_off_preview(
    code: str, monkeypatch
) -> None:
    """The preview's price raises: it is the rule-off preview (the incident move
    offered at 14:45, no ``held``) and says ``english_access: {"error"}``.

    Pins: the preview's redo without the measure.
    """
    from core.services import timetable_english_access as english_access

    b = _board(code)
    s2 = b.stat["S2"]["MON"]
    _actions(monkeypatch, b.board, [("student_time_clash", [s2, b.cs])])
    _candidates(
        monkeypatch,
        {s2.id: [_clean("MON", "14:45", "16:00")], b.cs.id: [_clean("TUE", "11:00", "12:15")]},
    )
    with RULE_OFF:
        off = tws.preview_bulk_safe_time_moves(b.scenario.id)

    def broken(*_a, **_k):
        raise KeyError("broken")

    monkeypatch.setattr(english_access, "english_access_delta", broken)
    preview = tws.preview_bulk_safe_time_moves(b.scenario.id)
    assert preview == {**off, "english_access": {"error": "measure_failed"}}


# ── The publish check: every pair, its words, its place ───────────────────


@pytest.mark.django_db
@english
def test_every_pair_warns_and_shared_is_not_need(code: str) -> None:
    """Two co-courses short at once: two warnings, largest first; STAT103's
    shared is 80 where its need is 50 (one English section of 50 seats).

    Pins: every pair warns (only the first: one warning); ``shared`` read from
    the pair's ``shared`` (from ``need``: 50).
    """
    b = _board(code, students=80, bundles={"S1": PM}, stat={"S1": ("14:45", "16:00")})
    math = "MATH101::CALCULUS"
    _budget(b.scenario, math, 1)
    ts = _section(b.scenario, math, "S1")
    for day in ("SUN", "THU"):
        _place(b.board, ts, day, "13:00", "14:15", "R7")
    _need(b.scenario, (math,), 20)
    items = _english_items(check_publish_readiness(b.scenario.id))
    assert [(i["params"]["course_code"], i["count"], i["params"]["shared"]) for i in items] == [
        ("STAT103", 50, 80),
        ("MATH101", 20, 20),
    ]


@pytest.mark.django_db
@english
def test_the_english_pair_warns_once_under_the_smaller_code(code: str) -> None:
    """Both English courses in PM, 30 students need both of them and STAT103:
    one ENG101 x ENG102 warning, and one per English course with STAT103; the
    same numbers whichever course is the incident's."""
    b = _board(
        code,
        students=30,
        bundles={"S1": PM},
        stat={"S1": ("16:00", "17:15")},
        other_english=PM,
    )
    _need(b.scenario, (_eng(_other(code)),), 30)
    items = _english_items(check_publish_readiness(b.scenario.id))
    got = [
        (
            i["params"]["english_code"],
            i["params"]["course_code"],
            i["count"],
            i["params"]["shared"],
            i["params"]["blocking_sections"],
        )
        for i in items
    ]
    assert got == [
        ("ENG101", "ENG102", 30, 30, []),
        ("ENG101", "STAT103", 30, 30, []),
        ("ENG102", "STAT103", 30, 30, []),
    ]


@pytest.mark.django_db
@english
def test_one_student_is_worded_singular_right_after_the_cross_board_item(code: str) -> None:
    """English AM + PM on its own board, 51 students; STAT103 S2 MON 09:00 / WED
    13:00 (X) beside S1 at 16:00: one student cannot take both. The warning
    says "1 student who needs both", and it comes right after the cross-board
    item (the English sections overlap STAT103 for all 51).

    Pins: the singular text; the place after ``cross_board_conflicts`` (move
    the English warnings earlier: the order changes).
    """
    b = _board(
        code,
        students=51,
        bundles={"S1": AM, "S2": PM},
        stat={"S1": ("16:00", "17:15"), "S2": ("09:00", "10:15")},
    )
    _set(b.stat["S2"]["WED"], "13:00", "14:15")
    readiness = check_publish_readiness(b.scenario.id)
    [item] = _english_items(readiness)
    assert (item["count"], item["params"]["blocking_sections"]) == (1, ["STAT103 S2"])
    text = readiness["warnings"][readiness["warning_items"].index(item)]
    assert text == f"English access: {code} × STAT103: 1 student who needs both cannot take both"
    codes = [row["code"] for row in readiness["warning_items"]]
    assert codes[codes.index("cross_board_conflicts") :][:2] == [
        "cross_board_conflicts",
        "english_access_blocked",
    ]
    assert codes.index("cross_board_conflicts") == len(codes) - 2


def _report_with(monkeypatch, pairs: list[dict], unmeasured: dict | None = None) -> None:
    """``english_access_report`` stubbed to these pairs (and ``unmeasured``)."""
    from core.services import timetable_english_access as english_access

    monkeypatch.setattr(
        english_access,
        "english_access_report",
        lambda *_a, **_k: {"pairs": pairs, "unmeasured": unmeasured or {}},
    )


def _pair(english: str, course: str, co_course: str, shortfall: int, binding: list[str]) -> dict:
    return {
        "english": english,
        "course": course,
        "co_course": co_course,
        "shared": shortfall,
        "need": shortfall,
        "flow": 0,
        "shortfall": shortfall,
        "binding_sections": binding,
    }


@pytest.mark.django_db
@english
def test_an_unmeasured_english_course_warns_nothing(code: str, monkeypatch) -> None:
    """A pair that names an unmeasured English course (an off-pattern section,
    the base's ``unmeasured``) warns nothing; the measured pair beside it
    still warns. Design A.7: V makes no claim about an unmeasured course.

    Pins: the unmeasured filter (drop it: the ENG101 x ENG102 pair warns).
    """
    b = _board(code)
    e1, e2 = _eng("ENG101"), _eng("ENG102")
    _report_with(
        monkeypatch,
        [_pair(e1, e2, e2, 30, [f"{e2}_S1"]), _pair(e1, STAT, STAT, 10, [f"{STAT}_S2"])],
        {e2: {"reason": "off_pattern", "sections": [f"{e2}_S1"], "seats": 50}},
    )
    items = _english_items(check_publish_readiness(b.scenario.id))
    assert [(i["params"]["course_code"], i["count"]) for i in items] == [("STAT103", 10)]


@pytest.mark.django_db
@english
def test_binding_sections_are_labelled_by_the_pair_co_course(code: str, monkeypatch) -> None:
    """The English pair's numbers may come from its reverse orientation, whose
    ``co_course`` is the row's ``english``: its binding sections are that
    course's, and are labelled by it.

    Pins: the label read from ``co_course`` (read it from ``course``: the raw
    section id is shown).
    """
    b = _board(code)
    e1, e2 = _eng("ENG101"), _eng("ENG102")
    _report_with(monkeypatch, [_pair(e1, e2, e1, 30, [f"{e1}_S1", f"{e1}_S2"])])
    [item] = _english_items(check_publish_readiness(b.scenario.id))
    assert item["params"]["blocking_sections"] == ["ENG101 S1", "ENG101 S2"]


@pytest.mark.django_db
def test_a_scenario_with_no_english_section_builds_no_section_state(monkeypatch) -> None:
    """The cheap check: with no English section on any board, the readiness
    check and the fixer's measure answer from one query and never build the
    section states; with one, they do.

    Pins: the cheap check (drop it: the states are built).
    """
    from core.services import timetable_optimizer_v2 as v2

    built = []
    states = v2.build_section_states_for_scenario
    monkeypatch.setattr(
        v2,
        "build_section_states_for_scenario",
        lambda *a, **k: built.append(a) or states(*a, **k),
    )
    b = _board("ENG102")
    SectionPlacement.objects.filter(term_section__course_code="ENG102").delete()
    assert tws._english_access_board(b.scenario.id) is None
    assert tws._BulkEnglishAccess.build(b.scenario.id) is None
    assert _english_items(check_publish_readiness(b.scenario.id)) == []
    assert built == []

    e = _board("ENG101")
    assert tws._english_access_board(e.scenario.id) is not None
    assert built == [(e.scenario.id,)]


# ── The page's words and Issues row (jsdom) ───────────────────────────────


@pytest.mark.parametrize(
    "suite",
    (
        # The classic page: READINESS_ITEM_TEXT.english_access_blocked in English
        # and Arabic, and the Issues row built from quality.english_access.pairs.
        "tests/frontend/timetable-english-access.test.cjs",
        # The split page: Auto-fix lists its held, skipped and forced moves.
        "tests/frontend/timetable-english-access-split.test.cjs",
    ),
)
def test_the_page_words_english_access_and_lists_its_pairs(suite: str) -> None:
    """The workspace pages' English access words, run under pytest so CI runs them."""
    node = shutil.which("node")
    if not node:
        pytest.skip("The workspace frontend suite requires Node.js")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "--test", suite],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=240,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
