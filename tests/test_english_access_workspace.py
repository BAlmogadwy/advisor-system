"""The workspace never refuses for English access and always shows it.

docs/ENGLISH-ACCESS-DOR.md H.37 (R4): a manual move of a co-course into the
English hours is saved (the move, switch and create views, validate_placement
and H15 are unchanged); the quality payload carries the evaluator's English
access band (V); the publish check warns ``english_access_blocked`` per pair
whose shared students cannot all take both, never a blocker; and the bulk
safe-move fixer, the one workspace writer that picks moves on its own, skips a
move that raises V ("english_access"), an English switch included, and applies
the others. With ``TIMETABLE_ENGLISH_ACCESS_RULE`` off none of it runs.

The incident (production scenario 63): both English sections in the afternoon
bundle (SUN/MON/WED/THU 13:00-16:00), STAT103 S1 MON/WED 16:00-17:15 and S2
moved into MON/WED 14:45-16:00, 77 students need both: V = 27. Every test runs
for ENG101 and ENG102 with identical expectations, and names the code it pins
(the mutation that must turn it red). The jsdom suite for the page's words and
Issues row runs at the end of this file.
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


# ── The page's words and Issues row (jsdom) ───────────────────────────────


def test_the_page_words_english_access_and_lists_its_pairs() -> None:
    """READINESS_ITEM_TEXT.english_access_blocked in English and Arabic, and the
    Issues row built from quality.english_access.pairs."""
    node = shutil.which("node")
    if not node:
        pytest.skip("The workspace frontend suite requires Node.js")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "--test", "tests/frontend/timetable-english-access.test.cjs"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=240,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
