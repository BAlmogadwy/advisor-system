"""The Move preview's best seating counts (``with_best``, ``?best=1``).

On the bench's English access incident board (``tests.test_bench_timetable``) the best
seating leaves 27 requests unseated (24 required over the tolerance, 3 flexible), as the
quality panel's ``best_seats`` says. Moving STAT103 S2, both its meetings, out of the
English window (TUE and THU 09:00) seats every request; moving it to another time inside
the window leaves the same 27. Without the flag the preview is exactly what it was.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import SectionPlacement
from core.services import timetable_exact_seating
from core.services import timetable_move_outcome as tmo
from core.services import timetable_scenario_quality as quality_module
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.timetable_scenario_quality import build_scenario_quality
from tests._import_guard import load_time_imports
from tests.test_bench_timetable import STAT103, _incident_board, flags  # noqa: F401 (a fixture)
from tests.test_tw_best_seats import BEST, UNKNOWN

ROOT = Path(__file__).resolve().parents[1]
#: The quality panel's shapes without ``courses``: the preview counts, never splits.
UNKNOWN_COUNTS = {key: value for key, value in UNKNOWN.items() if key != "courses"}
SEATED = {**BEST, "required": 0, "flexible": 0, "total": 0}
#: STAT103 S2's two meetings: out of the English window, and still inside it.
OUT = (("TUE", "THU"), "09:00", "10:15")
INSIDE = (("MON", "WED"), "13:00", "14:15")
ELSEWHERE = (("SUN", "TUE"), "08:00", "09:15")


def _s2(sc: int) -> tuple[SectionPlacement, SectionPlacement]:
    rows = {
        row.day: row
        for row in SectionPlacement.objects.filter(
            board__scenario_id=sc, term_section__course_key=STAT103, term_section__section="S2"
        )
    }
    assert sorted(rows) == ["MON", "WED"]
    return rows["MON"], rows["WED"]


def _move(sc: int, where) -> dict:
    """One candidate that moves both of STAT103 S2's meetings."""
    (first, second), start, end = where
    mon, wed = _s2(sc)
    return {
        "kind": "lect",
        "day": first,
        "start": start,
        "end": end,
        "moves": [
            {"placement_id": mon.id, "day": first, "start": start, "end": end},
            {"placement_id": wed.id, "day": second, "start": start, "end": end},
        ],
    }


def _preview(sc: int, *wheres, **kwargs) -> dict:
    mon, _wed = _s2(sc)
    return tmo.preview_placement_student_outcome_candidates(
        mon.id, candidate_moves=[_move(sc, where) for where in wheres], **kwargs
    )


def _by_day(preview: dict) -> dict[str, dict]:
    return {row["day"]: row for row in preview["candidates"]}


def _without_best(preview: dict) -> dict:
    copy = json.loads(json.dumps(preview, default=str))
    for row in copy["candidates"]:
        row["student_outcome"].pop("best")
    return copy


def _stored_best(sc: int, where) -> dict:
    """The quality panel's best seating with S2 really moved there (then put back)."""
    (first, second), start, end = where
    mon, wed = _s2(sc)
    kept = [(row, row.day, row.start_time, row.end_time) for row in (mon, wed)]
    for row, day in ((mon, first), (wed, second)):
        row.day, row.start_time, row.end_time = day, start, end
        row.save()
    try:
        best = build_scenario_quality(sc, with_best=True)["best_seats"]
    finally:
        for row, day, start_time, end_time in kept:
            row.day, row.start_time, row.end_time = day, start_time, end_time
            row.save()
    return {key: value for key, value in best.items() if key != "courses"}


@pytest.mark.django_db
def test_without_the_flag_the_preview_is_unchanged_and_counts_nothing(flags, monkeypatch):  # noqa: F811
    """Mutations: always add ``best``; count the boards without the flag; change a candidate's
    order, tone or badge by it."""
    sc = _incident_board()
    calls = []
    real = timetable_exact_seating.exact_seat_counts

    def spied(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(timetable_exact_seating, "exact_seat_counts", spied)
    plain = _preview(sc, OUT, INSIDE, ELSEWHERE)
    assert calls == []
    assert all("best" not in row["student_outcome"] for row in plain["candidates"])
    asked = _preview(sc, OUT, INSIDE, ELSEWHERE, with_best=True)
    assert len(calls) == 1 + 3  # the board now, then each candidate's
    assert json.dumps(_without_best(asked), sort_keys=True) == json.dumps(
        json.loads(json.dumps(plain, default=str)), sort_keys=True
    )
    # The evaluator sees the move out as the better one, and so does the best seating.
    assert _by_day(plain)["TUE"]["student_outcome_tone"] == "improves"


@pytest.mark.django_db
def test_before_is_the_panels_best_and_after_is_the_moved_boards(flags):  # noqa: F811
    """Each candidate's ``best``: ``before`` the panel's best seating of the board as it
    is, ``after`` the panel's best seating of the board with the move stored. Mutations:
    count the board before for ``after``; seat the candidate on the stored sections."""
    sc = _incident_board()
    panel = {
        key: value
        for key, value in build_scenario_quality(sc, with_best=True)["best_seats"].items()
        if key != "courses"
    }
    assert panel == BEST
    rows = _by_day(_preview(sc, OUT, INSIDE, ELSEWHERE, with_best=True))
    assert sorted(rows) == ["MON", "SUN", "TUE"]
    for row in rows.values():
        assert row["student_outcome"]["best"]["before"] == panel
    assert rows["TUE"]["student_outcome"]["best"]["after"] == SEATED
    assert rows["MON"]["student_outcome"]["best"]["after"] == BEST
    for day, where in (("TUE", OUT), ("MON", INSIDE), ("SUN", ELSEWHERE)):
        assert rows[day]["student_outcome"]["best"]["after"] == _stored_best(sc, where), day


@pytest.mark.django_db
def test_under_the_legacy_objective_only_the_total(flags):  # noqa: F811
    flags.TIMETABLE_TIERED_OBJECTIVE_ENABLED = False
    sc = _incident_board()
    rows = _by_day(_preview(sc, OUT, INSIDE, with_best=True))
    legacy = {"assessed": True, "layout": "legacy", "total": 27}
    assert rows["TUE"]["student_outcome"]["best"] == {
        "before": legacy,
        "after": {**legacy, "total": 0},
    }
    assert rows["MON"]["student_outcome"]["best"] == {"before": legacy, "after": legacy}


@pytest.mark.django_db
def test_one_budget_for_the_whole_preview_each_board_from_its_own_seating(
    flags,  # noqa: F811
    monkeypatch,
):
    """The board now, then each candidate in the order asked, share
    ``BEST_OUTCOME_TIME_LIMIT_SECONDS``: only the time their counts take is charged, and
    with none left (0 s included) a board's counts are unknown (``out_of_time``) without
    a count. Each count starts from that board's own evaluated seating. Mutations: a
    fresh budget per board; charge nothing; count with 0 s left; the board now's
    seating as every count's start."""
    sc = _incident_board()
    clock = [100.0]
    monkeypatch.setattr(tmo, "perf_counter", lambda: clock[0])
    evaluations, calls = [], []
    real_evaluate = tmo.evaluate_generated_timetable_candidate
    real_exact = timetable_exact_seating.exact_seat_counts

    def evaluated(*args, **kwargs):
        evaluations.append(real_evaluate(*args, **kwargs))
        return evaluations[-1]

    def slow(*args, **kwargs):
        calls.append(kwargs)
        clock[0] += 1.5  # each count takes half the budget: none is left after two
        return real_exact(*args, **kwargs)

    monkeypatch.setattr(tmo, "evaluate_generated_timetable_candidate", evaluated)
    monkeypatch.setattr(timetable_exact_seating, "exact_seat_counts", slow)
    rows = _by_day(_preview(sc, OUT, INSIDE, ELSEWHERE, with_best=True))
    assert tmo.BEST_OUTCOME_TIME_LIMIT_SECONDS == 3.0
    assert [call["time_limit"] for call in calls] == [3.0, 1.5]
    assert {call["max_weeks"] for call in calls} == {quality_module.BEST_SEATS_MAX_WEEKS}
    # The board now (the first evaluation), then the first candidate asked.
    assert len(evaluations) == 4
    assert calls[0]["hint"] is evaluations[0].assignment_states
    assert calls[1]["hint"] is evaluations[1].assignment_states
    late = {**UNKNOWN_COUNTS, "reason": "out_of_time"}
    assert rows["TUE"]["student_outcome"]["best"] == {"before": BEST, "after": SEATED}
    assert rows["MON"]["student_outcome"]["best"] == {"before": BEST, "after": late}
    assert rows["SUN"]["student_outcome"]["best"] == {"before": BEST, "after": late}


@pytest.mark.django_db
def test_a_count_that_overruns_leaves_no_budget_for_any_other(flags, monkeypatch):  # noqa: F811
    """A count can take longer than its limit (the solver stops between steps), so the
    budget goes below 0 s: every later board's counts are then unknown (``out_of_time``)
    without a count. Mutation: refuse to count only at exactly 0 s left."""
    sc = _incident_board()
    clock = [100.0]
    monkeypatch.setattr(tmo, "perf_counter", lambda: clock[0])
    calls = []
    real_exact = timetable_exact_seating.exact_seat_counts

    def overrun(*args, **kwargs):
        calls.append(kwargs)
        clock[0] += 4.0  # past the whole budget
        return real_exact(*args, **kwargs)

    monkeypatch.setattr(timetable_exact_seating, "exact_seat_counts", overrun)
    rows = _by_day(_preview(sc, OUT, INSIDE, with_best=True))
    assert [call["time_limit"] for call in calls] == [3.0]
    late = {**UNKNOWN_COUNTS, "reason": "out_of_time"}
    assert rows["TUE"]["student_outcome"]["best"] == {"before": BEST, "after": late}
    assert rows["MON"]["student_outcome"]["best"] == {"before": BEST, "after": late}


@pytest.mark.django_db
def test_a_preview_with_no_candidate_counts_nothing(flags, monkeypatch):  # noqa: F811
    """The board now is counted with the first candidate, so a preview with none (no
    free slot, nothing asked) spends nothing on it. Mutation: count the board up front."""
    sc = _incident_board()
    calls = []
    monkeypatch.setattr(
        timetable_exact_seating, "exact_seat_counts", lambda *args, **kwargs: calls.append(kwargs)
    )
    real_quick = tmo.preview_placement_slot_candidates
    monkeypatch.setattr(
        tmo,
        "preview_placement_slot_candidates",
        lambda placement_id: {**real_quick(placement_id), "candidates": []},
    )
    mon, _wed = _s2(sc)
    asked = tmo.preview_placement_student_outcome_candidates(mon.id, with_best=True)
    assert asked["student_outcome_available"] is True
    assert asked["candidates"] == []
    assert calls == []


@pytest.mark.django_db
@pytest.mark.parametrize("reason", ["too_large", "out_of_time", "not_proven"])
def test_counts_that_cannot_be_proven_say_why_and_change_nothing_else(
    flags,  # noqa: F811
    monkeypatch,
    reason,
):
    sc = _incident_board()
    plain = _preview(sc, OUT, INSIDE)

    def refuse(*args, **kwargs):
        raise timetable_exact_seating.ExactSeatingUnavailable("refused", reason=reason)

    monkeypatch.setattr(timetable_exact_seating, "exact_seat_counts", refuse)
    asked = _preview(sc, OUT, INSIDE, with_best=True)
    unknown = {**UNKNOWN_COUNTS, "reason": reason}
    for row in asked["candidates"]:
        assert row["student_outcome"]["best"] == {"before": unknown, "after": unknown}
    assert json.dumps(_without_best(asked), sort_keys=True) == json.dumps(
        json.loads(json.dumps(plain, default=str)), sort_keys=True
    )


@pytest.mark.django_db
def test_an_error_is_logged_and_never_costs_the_preview(flags, monkeypatch, caplog):  # noqa: F811
    sc = _incident_board()

    def boom(*args, **kwargs):
        raise RuntimeError("solver missing")

    monkeypatch.setattr(timetable_exact_seating, "exact_seat_counts", boom)
    with caplog.at_level(logging.ERROR, logger="core.services.timetable_scenario_quality"):
        asked = _preview(sc, OUT, with_best=True)
    failed = {**UNKNOWN_COUNTS, "reason": "assessment_failed"}
    (row,) = asked["candidates"]
    assert row["student_outcome"]["best"] == {"before": failed, "after": failed}
    assert row["student_outcome_tone"] == "improves"
    assert any("best seating" in record.getMessage() for record in caplog.records)


@pytest.fixture
def http():
    user = User.objects.create_user(username="move-best-admin")
    user.groups.add(Group.objects.get_or_create(name=ROLE_SUPER_ADMIN)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.django_db
def test_the_endpoint_adds_it_only_for_exactly_best_1(flags, http):  # noqa: F811
    sc = _incident_board()
    mon, _wed = _s2(sc)
    url = f"/ops/tw/placements/{mon.id}/student-outcome-candidates/"
    body = json.dumps({"candidates": [_move(sc, OUT)]})

    def read(query: str) -> dict:
        response = http.post(url + query, body, content_type="application/json")
        assert response.status_code == 200, response.content
        return response.json()

    for query in ("", "?best=0", "?best=true", "?best="):
        (row,) = read(query)["candidates"]
        assert "best" not in row["student_outcome"], query
    (row,) = read("?best=1")["candidates"]
    assert row["student_outcome"]["best"] == {"before": BEST, "after": SEATED}


def test_only_the_move_preview_endpoint_asks_and_the_module_loads_no_count():
    """The preview's other callers (the repair analysis) never ask for the best seating,
    and loading the move preview loads neither the quality read nor the exact count.
    Mutations: import ``best_seat_counts`` at the top; pass ``with_best`` in the repair."""
    module = ROOT / "core/services/timetable_move_outcome.py"
    imports = load_time_imports(module.read_text(encoding="utf-8"))
    assert not [
        name
        for name in imports
        if "timetable_scenario_quality" in name or "timetable_exact_seating" in name
    ]
    callers = set()
    for folder in ("core", "scheduler"):
        for path in (ROOT / folder).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            if path != module and "preview_placement_student_outcome_candidates" in source:
                callers.add(path.relative_to(ROOT).as_posix())
    assert "core/timetable_workspace_views.py" in callers
    assert "core/services/timetable_repair.py" in callers
    for name in sorted(callers - {"core/timetable_workspace_views.py"}):
        assert "with_best" not in (ROOT / name).read_text(encoding="utf-8"), name
