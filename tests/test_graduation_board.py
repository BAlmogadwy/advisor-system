"""What the staff's graduation page shows of a forecast (core/services/graduation_board.py).

The forecasts are made up: five courses in three terms, where C6 needs B5 and D7 needs C6, E6 is free,
and P1 was passed long ago.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from core.models import ProgrammeRequirement
from core.services import graduation_board

NOW = (1448, 1)


def _course(code: str, credits: int = 3, **more: object) -> dict:
    return {"code": code, "name": f"Course {code}", "credits": credits, **more}


def _term(year: int, term: int, *courses: dict) -> dict:
    return {
        "academic_year": year,
        "term": term,
        "waiting_term": not courses,
        "credits": sum(one["credits"] for one in courses),
        "courses": list(courses),
    }


def _needs(*pairs: str) -> dict:
    """ "C6<B5": the course C6 needs B5."""
    items = []
    for pair in pairs:
        course, need = pair.split("<")
        items.append({"course_code": course, "prerequisite_course_code": need})
    return {"items": items}


def _report(**changes: object) -> dict:
    return {
        "program": "GBP",
        "remaining_courses": 5,
        "remaining_credits": 15,
        "passed_credits_in_plan": 9,
        "simulation_completed": True,
        "estimated_terms_including_planning_baseline": 3,
        "lower_bound_terms_including_planning_baseline": 2,
        "planning_baseline_academic_year": 1448,
        "planning_baseline_term": 1,
        "planning_baseline_credits": 6,
        "planning_baseline_courses_assumed_passed": [_course("A5"), _course("B5")],
        "term_plan": [_term(1448, 2, _course("C6"), _course("E6")), _term(1449, 1, _course("D7"))],
        "scenario_graph": _needs("B5<P1", "C6<B5", "D7<C6"),
        "hour_gates": [],
        "unresolved_requirements": [],
        **changes,
    }


def _board(now: tuple[int, int] = NOW, arabic: bool = False, **changes: object) -> dict:
    return graduation_board.board(_report(**changes), None, now=now, arabic=arabic)


def _terms(board: dict, *keys: str) -> list[tuple]:
    return [tuple(one.get(key) for key in keys) for one in board["terms"]]


def _line(**changes: object) -> list[tuple]:
    return [
        (one["code"], one["when"]["academic_year"], one["when"]["term"], one["gate"])
        for one in _board(**changes)["line"]
    ]


# ── the figures ──────────────────────────────────────────────────


def test_the_figures_of_a_complete_forecast() -> None:
    sums = graduation_board.sums(_report())

    assert (sums["complete"], sums["terms"], sums["most"]) == (True, 3, 6)
    assert (sums["last"]["academic_year"], sums["last"]["term"]) == (1449, 1)
    assert (sums["start"]["academic_year"], sums["start"]["term"]) == (1448, 1)
    assert sums["start"]["credits"] == 6
    assert _board()["hours"] == {"left": 15, "all": 24}
    assert not _board()["finished"]


def test_a_forecast_that_is_not_complete_has_no_date_and_at_least_so_many_terms() -> None:
    sums = graduation_board.sums(
        _report(simulation_completed=False, estimated_terms_including_planning_baseline=None)
    )
    assert (sums["complete"], sums["last"], sums["terms"]) == (False, None, 2)


def test_the_term_it_starts_in_can_be_the_last_one() -> None:
    last = graduation_board.sums(_report(term_plan=[]))["last"]
    assert (last["academic_year"], last["term"]) == (1448, 1)
    # Nothing is left and nothing is taken: there is no term to wait for.
    done = _report(
        term_plan=[],
        planning_baseline_courses_assumed_passed=[],
        remaining_courses=0,
        remaining_credits=0,
        scenario_graph=_needs(),
    )
    assert graduation_board.sums(done)["last"] is None
    board = graduation_board.board(done, None, now=NOW, arabic=False)
    assert (board["finished"], board["terms"], board["line"]) == (True, [], [])


# ── the terms ────────────────────────────────────────────────────


def test_each_term_says_what_is_done_by_its_end() -> None:
    board = _board()
    assert board["columns"] == 3
    assert _terms(board, "academic_year", "term", "hours", "done", "now") == [
        (1448, 1, 6, 15, True),
        (1448, 2, 6, 21, False),
        (1449, 1, 3, 24, False),
    ]
    assert [one["now"] for one in _board(now=(1448, 2))["terms"]] == [False, True, False]


def test_what_found_no_term_is_not_done_at_the_end() -> None:
    board = _board(
        remaining_credits=19,
        simulation_completed=False,
        unresolved_requirements=[_course("X7", 4)],
    )
    assert _terms(board, "done") == [(15,), (21,), (24,)]
    assert board["hours"] == {"left": 19, "all": 28}


def test_a_registered_course_that_is_not_of_the_plan_counts_for_nothing() -> None:
    extra = [_course("A5"), _course("B5"), _course("Z9", 2)]
    board = _board(
        planning_baseline_courses_assumed_passed=extra,
        planning_baseline_credits=8,
    )
    assert _terms(board, "hours", "done")[0] == (8, 15)


def test_without_the_hours_that_are_passed_no_term_says_how_much_is_done() -> None:
    report = _report()
    del report["passed_credits_in_plan"]
    board = graduation_board.board(report, None, now=NOW, arabic=False)
    assert board["hours"] == {"left": 15}
    assert not any("done" in one for one in board["terms"])


def test_what_is_studied_now_stands_before_the_term_it_starts_in() -> None:
    board = _board(
        studied_before_planning_baseline={
            "academic_year": "1448",
            "term": "1",
            "courses": [_course("S4", 2)],
        },
        planning_baseline_term=2,
        term_plan=[_term(1449, 1, _course("C6")), _term(1449, 2, _course("D7"))],
        remaining_credits=14,
        passed_credits_in_plan=10,
    )
    assert _terms(board, "academic_year", "term", "now", "start", "hours", "done") == [
        ("1448", "1", True, None, 2, 12),
        (1448, 2, False, True, 6, 18),
        (1449, 1, False, None, 3, 21),
        (1449, 2, False, None, 3, 24),
    ]


def test_a_term_without_courses_is_one_of_them() -> None:
    board = _board(
        planning_baseline_courses_assumed_passed=[],
        planning_baseline_credits=0,
        term_plan=[_term(1448, 2), _term(1449, 1, _course("D7"))],
    )
    assert _terms(board, "start", "waiting", "hours") == [
        (True, False, 0),
        (None, True, 0),
        (None, False, 3),
    ]


def test_the_empty_terms_in_which_a_forecast_gives_up_are_no_terms() -> None:
    empty = [_term(1449, 2), _term(1450, 1)]
    later = [_term(1448, 2), _term(1449, 1, _course("D7"))]
    board = _board(simulation_completed=False, term_plan=[*later, *empty])
    assert _terms(board, "academic_year", "term", "waiting") == [
        (1448, 1, False),
        (1448, 2, True),
        (1449, 1, False),
    ]
    # The one it starts in is shown, also where nothing is taken and nothing opens.
    nothing = _board(
        simulation_completed=False,
        planning_baseline_courses_assumed_passed=[],
        planning_baseline_credits=0,
        term_plan=empty,
    )
    assert _terms(nothing, "academic_year", "term", "start") == [(1448, 1, True)]


@pytest.mark.django_db
def test_a_registered_course_has_its_english_name_on_the_english_page() -> None:
    ProgrammeRequirement.objects.create(
        program="GBP", course_code="A5", course_name="DATA MINING", programme_term=5, credit_hours=3
    )
    registered = [_course("A5", name="تنقيب البيانات"), _course("Z9", name="علوم الأطعمة")]
    for arabic, name in ((False, "DATA MINING"), (True, "تنقيب البيانات")):
        board = _board(arabic=arabic, planning_baseline_courses_assumed_passed=registered)
        courses = board["terms"][0]["courses"]
        # One that no plan has keeps the only name there is.
        assert [one["name"] for one in courses] == [name, "علوم الأطعمة"]


# ── what decides the date ────────────────────────────────────────


def test_the_longest_line_to_the_last_term_decides_the_date() -> None:
    assert _line() == [("B5", 1448, 1, None), ("C6", 1448, 2, None), ("D7", 1449, 1, None)]
    decides = {
        course["code"]: course["decides"] for one in _board()["terms"] for course in one["courses"]
    }
    assert decides == {"A5": False, "B5": True, "C6": True, "E6": False, "D7": True}


def test_of_two_lines_as_long_the_one_with_the_least_waiting_decides() -> None:
    # A5 is two terms before D7, and E6 is the one before it.
    assert _line(scenario_graph=_needs("D7<A5", "D7<E6")) == [
        ("E6", 1448, 2, None),
        ("D7", 1449, 1, None),
    ]


def test_a_line_that_ends_before_the_last_term_decides_nothing() -> None:
    assert _line(scenario_graph=_needs("C6<B5")) == []


def test_a_course_beside_what_it_needs_does_not_wait_for_it() -> None:
    assert _line(scenario_graph=_needs("D7<C6", "C6<E6")) == [
        ("C6", 1448, 2, None),
        ("D7", 1449, 1, None),
    ]


def test_hours_alone_can_decide_it() -> None:
    gates = [{"code": "D7", "required": 20}, {"code": "A5", "required": 0}]
    assert _line(scenario_graph=_needs(), hour_gates=gates) == [("D7", 1449, 1, 20)]
    assert [one[3] for one in _line(hour_gates=gates)] == [None, None, 20]
    # Without hours or a line there is nothing to say of a course that is the last one.
    assert _line(scenario_graph=_needs()) == []


def test_without_a_date_nothing_decides_it() -> None:
    board = _board(simulation_completed=False)
    assert board["line"] == []
    assert not any(course["decides"] for one in board["terms"] for course in one["courses"])


# ── the map ──────────────────────────────────────────────────────


def _presentation() -> dict:
    codes = ("P1", "P2", "A5", "B5", "C6", "D7")
    return {
        "band_labels": {
            "1": "Passed evidence",
            "2": "Registered timetable 1448/1",
            "3": "Projected 1448/2",
            "4": "Projected 1449/1",
        },
        "graph": {
            "items": _needs("B5<P1", "P1<P2", "C6<B5", "D7<C6")["items"],
            "extraNodes": list(codes),
            "termOf": dict(zip(codes, (1, 1, 2, 2, 3, 3), strict=True)),
            "nameOf": {code: f"Course {code}" for code in codes},
            "labelOf": {"D7": "D71 +2"},
            "statusOf": {**dict.fromkeys(codes, "open"), "P1": "passed", "P2": "passed"},
        },
    }


def test_the_map_has_what_is_left_and_the_passed_courses_it_asks_for() -> None:
    gates = [{"code": "D7", "required": 20}, {"code": "P2", "required": 10}]
    found = graduation_board.board(
        _report(hour_gates=gates), _presentation(), now=NOW, arabic=False
    )["map"]

    assert found["extraNodes"] == ["A5", "B5", "C6", "D7", "P1"]
    assert found["items"] == _needs("B5<P1", "C6<B5", "D7<C6")["items"]
    assert set(found["termOf"]) == set(found["nameOf"]) == {"A5", "B5", "C6", "D7", "P1"}
    assert (found["labelOf"], found["gateOf"]) == ({"D7": "D71 +2"}, {"D7": 20})
    assert found["statusOf"]["P1"] == "passed"


@pytest.mark.parametrize(
    ("arabic", "bands"),
    [
        (False, {"1": "Passed before", "2": "Term 1, 1448", "3": "Term 2, 1448"}),
        (True, {"1": "مجتازة من قبل", "2": "الفصل 1، 1448", "3": "الفصل 2، 1448"}),
    ],
)
def test_the_columns_of_the_map_are_named_as_the_terms(arabic: bool, bands: dict) -> None:
    board = graduation_board.board(_report(), _presentation(), now=NOW, arabic=arabic)
    assert board["map"]["bands"] == bands


def test_without_a_picture_there_is_an_empty_map() -> None:
    assert _board()["map"]["extraNodes"] == []


# ── the words, and what stays as it is ───────────────────────────


def test_why_there_is_no_forecast_is_said_in_the_language_of_the_page() -> None:
    error = {"code": "SECTION_SNAPSHOT_BUSY", "error": "The snapshot is being replaced."}
    assert graduation_board.problem(error, arabic=False).startswith("The sections are being")
    assert graduation_board.problem(error, arabic=True).startswith("يجري تحديث الشعب")
    assert graduation_board.problem({"code": "ELSE", "error": "Its words."}, arabic=True) == (
        "Its words."
    )
    assert graduation_board.problem(None, arabic=False) == ""


def test_the_forecast_itself_is_not_changed() -> None:
    report, drawn = _report(), _presentation()
    before = deepcopy((report, drawn))
    graduation_board.board(report, drawn, now=NOW, arabic=False)
    assert (report, drawn) == before
