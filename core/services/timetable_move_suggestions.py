"""Suggested single-meeting moves of a scenario, ranked by the best seating.

The classic workspace's "Suggest moves": which one meeting, moved to which
column, lets the most students be seated. Every meeting a manual move could
move is a candidate at every column the Move dialog would offer it
(``offered_move_columns``, Sunday to Thursday). ``timetable_exact_moves`` ranks
the candidates by the proven-best seating of the board after the move: the
counts the quality panel's "best" shows, had the move been made. The Move
dialog's own slot verdict (``preview_placement_slot_candidates``) then decides
which may be shown: none it would call critical, except a room clash on the
board (the room can change with the move), and none that breaks a
teaching-time rule.

Not candidates:

- a section under a course meeting policy (English): it moves by its own
  patterns, never one meeting at a time;
- a section another scenario also places: it is fully frozen here;
- a section placed on more than one board: moving one copy would split it;
- a meeting parked off the week (Friday, Saturday): no student is seated in
  it, as the seating's state builder skips it;
- the slot the meeting is in now, a blocked time, and a slot that overlaps a
  section of the same course on the board (all three critical in the verdict);
  with the same-time rule on, only a section it may not stand beside.

A locked meeting is a candidate, flagged ``locked``: it moves only once it is
unlocked. So each group has two lists, ``best`` (any meeting) and ``unlocked``
(only meetings that are not locked).

Display only: it reads what the quality panel reads, writes nothing and applies
no move, and no engine module loads it (``tests/test_tw_best_seats.py``).
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from itertools import chain
from time import perf_counter
from typing import TYPE_CHECKING, Any

from core.models import SectionPlacement, TimetableScenario
from core.services.board_ownership import external_shared_section_ids
from core.services.section_home_report import department_of_each_section
from core.services.timetable_assignment_models import SectionState
from core.services.timetable_autoplace import WEEKDAYS
from core.services.timetable_flags import is_tiered_objective_enabled
from core.services.timetable_move_outcome import (
    DAY_INDEX,
    _section_id_for_placement,
    apply_candidate_move,
)
from core.services.timetable_optimizer_v2 import (
    build_course_tier_map_for_scenario,
    build_section_states_for_scenario,
    build_student_profiles_for_scenario,
)
from core.services.timetable_own_times import Columns
from core.services.timetable_scenario_quality import BEST_SEATS_MAX_WEEKS
from core.services.timetable_section_policy import section_policy
from core.services.timetable_slot_config import (
    effective_lab_slots,
    effective_lecture_slots,
    offered_move_columns,
)
from core.services.timetable_validation import blocked_slot_keys
from core.services.timetable_workspace import (
    _same_course_code,
    _same_time_at,
    _section_key_of,
    _time_mask,
    _to_minutes,
    course_week_of,
    preview_placement_slot_candidates,
)

if TYPE_CHECKING:
    from core.services.section_teacher_assignment import CourseWeek

logger = logging.getLogger(__name__)

#: The search's budget: the board's own best seating and every move's. The
#: largest real board (scenario 71) needs about 5 s here and 12 s on the server.
SUGGESTIONS_TIME_LIMIT_SECONDS = 30.0
#: Above this many weeks the panel does not try the best seating; nor does this.
SUGGESTIONS_MAX_WEEKS = BEST_SEATS_MAX_WEEKS
#: Rows per list: the best moves of each group, one per section.
SUGGESTIONS_KEEP = 3
#: A meeting longer than this many minutes is a lab (the Move dialog's rule).
LAB_OVER_MINUTES = 80
#: Why a placed meeting is not a candidate (``coverage.excluded``).
EXCLUDED = ("policy", "external", "shared_boards", "parked")


def suggest_moves(
    scenario_id: int,
    *,
    keep: int = SUGGESTIONS_KEEP,
    time_limit: float = SUGGESTIONS_TIME_LIMIT_SECONDS,
) -> dict[str, Any]:
    """The best single-meeting moves of the scenario, group by group.

    ``available`` False with a ``reason`` when there is nothing to rank:
    ``no_placements``, ``no_student_demand``; or when the board's own best
    seating cannot be proven (``too_large``, ``out_of_time``, ``not_proven``;
    ``assessment_failed`` on any other error, logged).

    Otherwise ``layout`` (``tiered`` or ``legacy``), ``before`` (the board's
    best-seating counts, in the panel's ``best_seats`` shape; legacy adds the
    two student goals) and ``goals`` (every goal's proven value), then
    ``groups``: for each group of goals (``high_risk``, ``required``,
    ``flexible``; legacy ``students``, ``total``) its ``best`` and
    ``unlocked`` lists, at most ``keep`` rows best first, one per section.
    A row is a move: the meeting (``placement_id``, its section and board),
    ``from`` and ``to`` (day, start, end), ``locked``, ``after`` (the counts
    after it, as ``before``), ``change`` (after minus before), ``goals`` and
    the slot ``verdict`` the Move dialog shows for it; in a timetable of several
    departments also the section's ``department``.

    ``coverage``: the ``meetings`` that were candidates, the ``moves`` made of
    them, how many ``may_improve`` (left by the bound and dominance), were
    ``checked`` and how many ``verdicts`` were read; ``complete`` (False when
    time ran out: every row is proven, but a better move may exist),
    ``weeks``, ``seconds`` and the meetings ``excluded`` by reason.

    Raises ``IncompletePolicyPattern`` (an English section with no one
    complete weekly pattern), as every read that seats students does.
    """
    from core.services.section_teacher_assignment import assignment_scope

    with assignment_scope(scenario_id):  # one teacher map for every verdict
        return _suggest(scenario_id, keep=keep, time_limit=time_limit)


def _suggest(scenario_id: int, *, keep: int, time_limit: float) -> dict[str, Any]:
    from core.services.timetable_exact_moves import ExactSeatingUnavailable, best_single_moves

    started = perf_counter()
    scenario = TimetableScenario.objects.get(id=scenario_id)
    sections = build_section_states_for_scenario(scenario_id)
    if not sections:
        return _unavailable(scenario_id, "no_placements", keep)
    profiles = build_student_profiles_for_scenario(scenario_id)
    if not profiles:
        return _unavailable(scenario_id, "no_student_demand", keep)
    tiers = (
        build_course_tier_map_for_scenario(scenario_id) if is_tiered_objective_enabled() else None
    )
    candidates = _Candidates(scenario, sections)
    verdicts = _Verdicts()
    coverage: dict[str, Any] = {
        "meetings": candidates.meetings,
        "moves": len(candidates.moves),
        "excluded": dict(candidates.excluded),
    }
    try:
        found = best_single_moves(
            sections,
            profiles,
            tiers,
            candidates.moves,
            admissible=verdicts.admits,
            keep=keep,
            time_limit=time_limit,
            max_weeks=SUGGESTIONS_MAX_WEEKS,
        )
    except ExactSeatingUnavailable as exc:
        return _unavailable(scenario_id, exc.reason, keep, coverage)
    except Exception:
        logger.exception("Could not work out the move suggestions of scenario %s", scenario_id)
        return _unavailable(scenario_id, "assessment_failed", keep, coverage)
    layout = found["layout"]
    before = _counts(layout, found["goals"])
    groups = {
        name: {
            list_name: [
                _row(candidates.placements[row["move"][0]], row, verdicts, layout, before)
                for row in rows
            ]
            for list_name, rows in lists.items()
        }
        for name, lists in found["groups"].items()
    }
    if departments := department_of_each_section(scenario_id):
        for row in chain.from_iterable(chain(*lists.values()) for lists in groups.values()):
            row["department"] = departments.get((row["course_key"], row["section"]))
    coverage.update(
        may_improve=found["may_improve"],
        checked=found["checked"],
        verdicts=len(verdicts.cells),
        complete=found["complete"],
        weeks=found["weeks"],
        seconds=round(perf_counter() - started, 3),
    )
    return {
        "scenario_id": scenario_id,
        "available": True,
        "layout": layout,
        "before": before,
        "goals": found["goals"],
        "groups": groups,
        "coverage": coverage,
        "keep": keep,
    }


def _unavailable(
    scenario_id: int, reason: str, keep: int, coverage: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "scenario_id": scenario_id,
        "available": False,
        "reason": reason,
        "layout": None,
        "before": None,
        "goals": None,
        "groups": None,
        "coverage": coverage,
        "keep": keep,
    }


def _counts(layout: str, goals: dict[str, int]) -> dict[str, int]:
    """Proven goals in the panel's ``best_seats`` shape (``exact_seat_counts``):
    tiered ``required`` is T1 plus T2 over tolerance and ``flexible`` the rest
    of ``total``; legacy shows ``total``, and here the two student goals that
    rank the ``students`` group too."""
    if layout == "tiered":
        required = goals["t1"] + goals["t2_over"]
        return {
            "high_risk": goals["high_risk"],
            "required": required,
            "flexible": goals["total"] - required,
            "total": goals["total"],
        }
    return {
        "tier_a_students": goals["tier_a_students"],
        "students": goals["students"],
        "total": goals["total"],
    }


def _row(
    placement: SectionPlacement,
    row: dict[str, Any],
    verdicts: _Verdicts,
    layout: str,
    before: dict[str, int],
) -> dict[str, Any]:
    _pid, day, start, end = row["move"]
    after = _counts(layout, row["goals"])
    cell = verdicts.cell(placement.id, day, start, end)
    term_section = placement.term_section
    return {
        "placement_id": placement.id,
        "term_section_id": placement.term_section_id,
        "board_id": placement.board_id,
        "board_label": placement.board.label,
        "course_code": term_section.course_code,
        "course_key": term_section.course_key or term_section.course_code,
        "section": term_section.section,
        "from": {"day": placement.day, "start": placement.start_time, "end": placement.end_time},
        "to": {"day": day, "start": start, "end": end},
        "room": placement.room or "",
        "locked": placement.is_locked,
        "after": after,
        "change": {key: after[key] - before[key] for key in after},
        "goals": row["goals"],
        # Every listed move was admitted, so its verdict was read.
        "verdict": cell["verdict"] if cell is not None else None,
    }


class _Candidates:
    """Every placed meeting a manual move could move, at every column the Move
    dialog offers it that the verdict would not refuse outright (see the
    module's docstring), as ``timetable_exact_moves.Move`` rows keyed
    ``(placement_id, day, start, end)``."""

    def __init__(self, scenario: TimetableScenario, sections: list[SectionState]) -> None:
        from core.services.timetable_exact_moves import Move

        rows = list(
            SectionPlacement.objects.filter(board__scenario=scenario)
            .select_related("board", "term_section")
            .order_by("id")
        )
        self.placements = {row.id: row for row in rows}
        self.moves: list[Move] = []
        self.excluded: Counter[str] = Counter()
        self.meetings = 0
        by_section: dict[int, list[SectionPlacement]] = defaultdict(list)
        # Each board's meetings, for the same-course test: (course key, time, id, section).
        on_board: dict[int, list[tuple[str, int, int, str]]] = defaultdict(list)
        for row in rows:
            by_section[row.term_section_id].append(row)
            on_board[row.board_id].append(
                (
                    row.term_section.course_key or row.term_section.course_code,
                    _time_mask(row.day, row.start_time, row.end_time),
                    row.id,
                    _section_key_of(row.term_section),
                )
            )
        external = external_shared_section_ids(scenario.id)
        states = {state.section_id: state for state in sections}
        lectures, labs = effective_lecture_slots(scenario), effective_lab_slots(scenario)
        blocked = blocked_slot_keys(scenario.blocked_slots)
        weeks: dict[str, CourseWeek | None] = {}  # by course: its sections and teachers
        for term_section_id, placed in by_section.items():
            term_section = placed[0].term_section
            if term_section_id in external:
                why = "external"
            elif section_policy(term_section):
                why = "policy"
            elif len({row.board_id for row in placed}) > 1:
                why = "shared_boards"
            else:
                why = None
            if why is not None:
                self.excluded[why] += len(placed)
                continue
            state = states.get(_section_id_for_placement(placed[0]))
            course_key = term_section.course_key or term_section.course_code
            if course_key not in weeks:
                weeks[course_key] = course_week_of(placed[0].board, term_section)
            week = weeks[course_key]
            for placement in placed:
                # The state builder's own test: a meeting parked off the week
                # is not in the state, and a section with no other meeting
                # has no state at all.
                if state is None or str(placement.day).upper() not in DAY_INDEX:
                    self.excluded["parked"] += 1
                    continue
                self.meetings += 1
                minutes = _to_minutes(placement.end_time) - _to_minutes(placement.start_time)
                here = Columns(lectures, labs).times(placement)[0]  # the column it is in now
                columns = offered_move_columns(
                    labs if minutes > LAB_OVER_MINUTES else lectures, here
                )
                same_course = [
                    (mask, section)
                    for key, mask, other, section in on_board[placement.board_id]
                    if other != placement.id and _same_course_code(key, course_key)
                ]
                for day in WEEKDAYS:
                    for column in columns:
                        start, end = str(column.get("start") or ""), str(column.get("end") or "")
                        if not start or not end:
                            continue
                        if (day, start) == (placement.day, here):
                            continue
                        if (day, start) in blocked:
                            continue
                        mask = _time_mask(day, start, end)
                        met = [section for other, section in same_course if mask & other]
                        if met:
                            if week is None:
                                continue
                            answer = _same_time_at(
                                week,
                                term_section.section,
                                [(day, start, end)],
                                [row for row in placed if row.id != placement.id],
                            )
                            if any(answer.refuses(section) for section in met):
                                continue
                        (moved,) = apply_candidate_move(
                            [state], placement, day=day, start=start, end=end
                        )
                        self.moves.append(
                            Move(
                                key=(placement.id, day, start, end),
                                section_id=state.section_id,
                                meetings=tuple(moved.meetings),
                                locked=placement.is_locked,
                            )
                        )


class _Verdicts:
    """The Move dialog's slot verdicts, read once per meeting and only for a
    meeting with a move that could make a list (``best_single_moves`` asks
    ``admits`` only then)."""

    def __init__(self) -> None:
        self.cells: dict[int, dict[tuple[str, str], dict[str, Any]] | None] = {}

    def cell(self, placement_id: int, day: str, start: str, end: str) -> dict[str, Any] | None:
        """The verdict's candidate for this slot; None when the dialog does not
        offer it (or its preview failed, logged)."""
        if placement_id not in self.cells:
            try:
                preview = preview_placement_slot_candidates(
                    placement_id, include_verdict=True, offer_manual=True
                )
            except Exception:
                logger.exception("Could not read the slot verdicts of placement %s", placement_id)
                self.cells[placement_id] = None
            else:
                self.cells[placement_id] = {
                    (str(row["day"]), str(row["start"])): row
                    for row in preview["candidates"]
                    if "verdict" in row
                }
        cells = self.cells[placement_id]
        row = cells.get((day, start)) if cells else None
        return row if row is not None and str(row.get("end")) == end else None

    def admits(self, move: Any) -> bool:
        row = self.cell(*move.key)
        return row is not None and may_suggest(row)


def may_suggest(candidate: dict[str, Any]) -> bool:
    """Whether a slot candidate of the Move dialog may be suggested: the
    section does not already meet there, it breaks no teaching-time rule, and
    its only critical items are room clashes. The verdict lists its critical
    items first (rooms after times and teachers), so counting the room items
    shown is enough: any critical item not shown is counted as not a room."""
    verdict = candidate["verdict"]
    if verdict.get("own_section_meeting") or candidate.get("teacher_rule_blocked"):
        return False
    items = verdict["items"]
    if any(item["issue_kind"] == "teacherRule" for item in items):
        return False
    rooms = sum(
        1 for item in items if item["severity"] == "critical" and item["issue_kind"] == "room"
    )
    return int(verdict["counts"]["critical"]) == rooms
