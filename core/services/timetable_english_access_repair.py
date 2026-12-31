"""The closing English access repair pass (EAR): ``docs/ENGLISH-ACCESS-DOR.md`` G.27-G.32.

The rule's measure ``V`` (``timetable_english_access``) counts students who need an English
course and a co-course but cannot hold both: the co-course's seats that fit beside the English
bundles are too few. The searches already rank ``V`` while they run; this pass runs ONCE on the
board they leave, after the mandatory instructor repairs, and lowers what is left.

* Phase A switches English sections between their AM and PM bundles (``meeting_options_for_policy``,
  blocked slots respected), one section at a time and then two together.
* Phase B, only while ``V > 0``, relocates the co-course sections that bind a residual pair (same
  meeting pattern, another slot), and, when a single move fails ONLY on an instructor clash, the
  target together with a same-teacher section (a joint move, at most 5 x 5).

Every full evaluation is vetoed by the lead decisions:

* D1 never unplace a section: a candidate with fewer placed sections is never kept.
* D2 a kept move needs ``lexicographic_score[:4]`` elementwise no worse than the pass's own start.
* D3 hard rules beat ``V``: no instructor clash, overload, teaching-time violation, fifth working
  day or day-off breach is added; the pass is week-neutral in both modes (``mode`` is reported).
* D4 with ``TIMETABLE_ENGLISH_ACCESS_RULE`` off nothing runs.

The choice among the admitted candidates is ``min (V, E_time, evaluation_order_key)``. The result
is persisted inside one ``transaction.atomic`` and re-measured on the persisted board; a failed
re-check rolls the write back (reason ``persist`` or ``rooms``). Bounded by
``TIMETABLE_ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS`` full evaluations and
``TIMETABLE_ENGLISH_ACCESS_REPAIR_SECONDS`` wall seconds; it never fails the run.
"""

from __future__ import annotations

import itertools
import logging
import time
from collections import Counter
from typing import Any

from django.db import transaction

from core.services.timetable_assignment_models import (
    SectionMeeting,
    SectionState,
    TimetableEvaluationResult,
    TimetableMove,
)
from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
from core.services.timetable_constraints import (
    count_instructor_clashes,
    count_instructor_daily_overloads,
    move_adds_availability_violation,
    move_breaks_structural_rule,
)
from core.services.timetable_course_policy import (
    ENGLISH_INTENSIVE_POLICY,
    meeting_options_for_policy,
)
from core.services.timetable_english_access import (
    EnglishDemand,
    english_access_report,
    english_access_violations,
    is_english_course,
)
from core.services.timetable_five_day_repair import _apply, _rollback
from core.services.timetable_flags import (
    get_english_access_repair_max_evaluations,
    get_english_access_repair_seconds,
    is_english_access_rule_enabled,
    is_section_day_spread_enabled,
    is_tiered_objective_enabled,
)
from core.services.timetable_local_search_chains import _find_instructor_partners
from core.services.timetable_local_search_v2 import (
    generate_all_repattern_moves,
    generate_swap_moves,
)
from core.services.timetable_optimisation_policy import (
    availability_violation_count,
    current_day_off_policy,
    english_access_rule_count,
    evaluation_order_key,
    instructor_schedule_metrics,
    instructor_schedule_regressions,
    schedule_metrics_of,
)
from core.services.timetable_pr4_instructor import get_instructor_daily_cap
from core.services.timetable_room_repair import PatternNotInCatalog
from core.services.timetable_work_budget import (
    COMPLETED,
    WALL_CEILING,
    WORK_LIMIT,
    record_search_stop,
)

logger = logging.getLogger(__name__)

MODES = ("full", "current")
#: Full evaluations Phase A may spend per round (design G.28).
PHASE_A_EVALUATIONS = 4
#: Full evaluations Phase B may spend per round (design G.29).
PHASE_B_EVALUATIONS = 5
#: Joint moves: target alternatives x partner alternatives (design G.29).
JOINT_WIDTH = 5
#: Survivors the room evaluator may look at per round (one small CP-SAT solve each).
MAX_ROOM_CHECKS = 30
#: Candidates Phase A may enumerate per round (pairs grow quadratically).
MAX_PHASE_A_CANDIDATES = 5000
MAX_PHASE_B_ROUNDS = 12
#: The reasons a residual pair can carry (design G.32).
REASONS = (
    "locked",
    "instructor_rule",
    "teacher_week",
    "rooms",
    "english_time",
    "budget",
    "no_legal_move",
)

_DAYS = ("SUN", "MON", "TUE", "WED", "THU")
Moves = list[TimetableMove]


def _meetings_of(option: list[dict]) -> list[SectionMeeting]:
    return [
        SectionMeeting(
            _DAYS.index(m["day"]),
            int(m["start"][:2]) * 60 + int(m["start"][3:]),
            int(m["end"][:2]) * 60 + int(m["end"][3:]),
        )
        for m in option
    ]


def _band(evaluation: TimetableEvaluationResult) -> dict:
    band = (evaluation.quality_score or {}).get("english_access")
    return band if isinstance(band, dict) else {}


def _e_time(evaluation: TimetableEvaluationResult) -> int:
    return int(_band(evaluation).get("time_unseated") or 0)


def _placed(evaluation: TimetableEvaluationResult) -> int:
    return int(_band(evaluation).get("placed_sections") or 0)


def _is_campus(section: SectionState) -> bool:
    return not (section.is_online or section.delivery_is_online)


def _move_key(moves: Moves) -> tuple:
    return tuple(
        (m.section_id_a, m.to_pattern_id_a, m.section_id_b or "", m.to_pattern_id_b or "")
        for m in moves
    )


def _moved_ids(moves: Moves) -> set[str]:
    ids = {m.section_id_a for m in moves}
    ids |= {m.section_id_b for m in moves if m.section_id_b}
    return ids


class _Run:
    """One pass over one board. The sections are mutated in place by kept moves."""

    def __init__(
        self,
        scenario_id: int,
        mode: str,
        states: list[SectionState],
        profiles: dict,
        rigidity: dict,
        teachers: dict | None,
        tiers: dict | None,
    ) -> None:
        from core.models import TimetableScenario
        from core.services.timetable_instructor_availability import availability_for
        from core.services.timetable_optimizer_v2 import build_locked_section_ids_for_scenario

        self.scenario_id = scenario_id
        self.mode = mode
        self.scenario = TimetableScenario.objects.get(pk=scenario_id)
        self.states = states
        self.sections = {s.section_id: s for s in states}
        self.profiles = profiles
        self.rigidity = rigidity
        self.teachers: dict = teachers or {}
        self.tiers = tiers
        self.demand = EnglishDemand.from_profiles(profiles)
        self.availability = availability_for(scenario_id)
        self.locked = build_locked_section_ids_for_scenario(scenario_id)
        self.max_evaluations = get_english_access_repair_max_evaluations()
        self.max_seconds = get_english_access_repair_seconds()
        self.started = time.perf_counter()
        self.evaluations = 0
        self.stop = COMPLETED
        self.moves: list[dict] = []
        self.refused: Counter[str] = Counter()
        self.tallies: dict[str, Counter[str]] = {}
        self.catalog: dict | None = None
        self.room_eval: Any = None
        self.room_eval_failed = False
        self.start: TimetableEvaluationResult | None = None
        self.incumbent: TimetableEvaluationResult | None = None
        self.week_start: dict = {}
        self.week_now: dict = {}
        self.phase_b_moved = False
        self.phase_a_moved = False
        self.persisted: list[SectionState] = states

    def persisted_states(self) -> list[SectionState]:
        return self.persisted

    # ── Budget and evaluation ────────────────────────────────────────────

    def seconds(self) -> float:
        return time.perf_counter() - self.started

    def exhausted(self) -> bool:
        if self.evaluations >= self.max_evaluations:
            self.stop = WORK_LIMIT
            return True
        if self.seconds() > self.max_seconds:
            self.stop = WALL_CEILING
            return True
        return False

    def evaluate(
        self, states: list[SectionState] | None = None, tag: str = "english_access_repair"
    ) -> TimetableEvaluationResult:
        self.evaluations += 1
        return evaluate_generated_timetable_candidate(
            candidate_id=tag,
            generated_sections=list(self.sections.values()) if states is None else states,
            student_profiles=self.profiles,
            course_rigidity=self.rigidity,
            section_instructor_ids=self.teachers or None,
            course_tiers=self.tiers,
        )

    def movable(self, section_id: str) -> bool:
        section = self.sections.get(section_id)
        return section is not None and section_id not in self.locked and _is_campus(section)

    def violations(self) -> int:
        return english_access_violations(self.sections, self.demand)

    # ── The full-evaluation vetoes (D1-D3) ───────────────────────────────

    def veto(self, candidate: TimetableEvaluationResult) -> str | None:
        """Why the candidate may not be kept, or None. Compared with the board in hand,
        and D1/D2 with the pass's own start."""
        assert self.start is not None and self.incumbent is not None
        start, board = self.start, self.incumbent
        if _placed(candidate) < _placed(start):
            return "unplaced"  # D1
        if any(
            n > o
            for n, o in zip(
                candidate.lexicographic_score[:4], start.lexicographic_score[:4], strict=False
            )
        ):
            return "score"  # D2
        if candidate.instructor_overload_count > board.instructor_overload_count:
            return "instructor_rule"
        if availability_violation_count(candidate) > availability_violation_count(board):
            return "instructor_rule"
        if english_access_rule_count(candidate) >= english_access_rule_count(board):
            return "not_lower"
        if _e_time(candidate) > _e_time(board):
            return "english_time"
        if instructor_schedule_regressions(
            self.week_now, instructor_schedule_metrics(self.sections.values(), self.teachers)
        ) or instructor_schedule_regressions(
            schedule_metrics_of(board), schedule_metrics_of(candidate)
        ):
            return "teacher_week"
        day_off = current_day_off_policy()
        if day_off is not None and not day_off.keeps_breaches(candidate, board):
            return "teacher_week"
        return None

    def adopt(self, evaluation: TimetableEvaluationResult) -> None:
        self.incumbent = evaluation
        self.week_now = instructor_schedule_metrics(self.sections.values(), self.teachers)

    def best_of(
        self, finalists: list[tuple[Moves, str]], tally_for: Any = None
    ) -> tuple[Moves, TimetableEvaluationResult] | None:
        """Fully evaluate each finalist (apply, evaluate, vet, roll back); the best of the
        admitted ones by ``(V, E_time, evaluation_order_key)``."""
        best: tuple[tuple, Moves, TimetableEvaluationResult] | None = None
        for moves, _label in finalists:
            if self.exhausted():
                break
            try:
                snapshots = _apply(moves, self.sections, self.catalog or {})
            except (PatternNotInCatalog, KeyError):
                continue
            try:
                evaluation = self.evaluate()
                why = self.veto(evaluation)
                if why is not None:
                    self.refused[why] += 1
                    if tally_for is not None:
                        tally_for(moves, why)
                    continue
                key = (
                    english_access_rule_count(evaluation),
                    _e_time(evaluation),
                    evaluation_order_key(evaluation),
                    _move_key(moves),
                )
                if best is None or key < best[0]:
                    best = (key, moves, evaluation)
            finally:
                _rollback(snapshots, self.sections)
        return None if best is None else (best[1], best[2])

    def record(self, phase: str, moves: Moves, before_v: int, evaluation: Any) -> None:
        self.moves.append(
            {
                "phase": phase,
                "sections": [
                    {
                        "section_id": m.section_id_a,
                        "to_pattern_id": m.to_pattern_id_a,
                    }
                    for m in moves
                ]
                + [
                    {"section_id": m.section_id_b, "to_pattern_id": m.to_pattern_id_b}
                    for m in moves
                    if m.section_id_b
                ],
                "v_before": before_v,
                "v_after": english_access_rule_count(evaluation),
                "score_before": list(self.start.lexicographic_score) if self.start else [],
                "score_after": list(evaluation.lexicographic_score),
            }
        )

    # ── Phase A: English bundles ─────────────────────────────────────────

    def english_sections(self) -> list[SectionState]:
        return [
            self.sections[sid]
            for sid in sorted(self.sections)
            if self.movable(sid) and is_english_course(self.sections[sid].course_code)
        ]

    def bundle_options(self) -> list[tuple[list[SectionMeeting], str]]:
        options = meeting_options_for_policy(
            ENGLISH_INTENSIVE_POLICY,
            blocked_slots=self.scenario.blocked_slots or [],
            slots=(self.scenario.slot_config or []) + (self.scenario.lab_slot_config or []),
        )
        out = []
        for option in options:
            meetings = _meetings_of(option)
            pattern = ENGLISH_INTENSIVE_POLICY.pattern_for(meetings)
            if pattern is not None:
                out.append((meetings, pattern.pattern_id))
        return out

    def phase_a(self) -> bool:
        """One round: the best admitted switch of one or two English sections, kept.
        Returns True when a switch was kept."""
        assert self.incumbent is not None
        english = self.english_sections()
        options = self.bundle_options()
        if not english or len(options) < 2:
            return False
        v_now = english_access_rule_count(self.incumbent)
        cap = get_instructor_daily_cap()
        old_clashes = count_instructor_clashes(self.sections, self.teachers)
        old_overloads = count_instructor_daily_overloads(self.sections, self.teachers, cap)
        singles: list[tuple] = []
        for sec in english:
            current = ENGLISH_INTENSIVE_POLICY.pattern_for(sec.meetings)
            if current is None:
                continue  # off-pattern: never touched
            singles += [
                (sec, meetings, pid) for meetings, pid in options if pid != current.pattern_id
            ]
        combos: list[tuple] = [(item,) for item in singles]
        for first, second in itertools.combinations(singles, 2):
            if first[0] is not second[0]:
                combos.append((first, second))
            if len(combos) >= MAX_PHASE_A_CANDIDATES:
                break
        survivors: list[tuple[int, int, tuple, Moves]] = []
        for combo in combos:
            saved = [(sec, sec.meetings, sec.pattern_id) for sec, _m, _p in combo]
            before = {sec.section_id: sec.meetings for sec, _m, _p in combo}
            for sec, meetings, pid in combo:
                sec.meetings, sec.pattern_id = list(meetings), pid
            try:
                if (
                    count_instructor_clashes(self.sections, self.teachers) > old_clashes
                    or count_instructor_daily_overloads(self.sections, self.teachers, cap)
                    > old_overloads
                    or (
                        self.availability
                        and move_adds_availability_violation(
                            self.sections, self.teachers, self.availability, before
                        )
                    )
                ):
                    self.refused["instructor_rule"] += 1
                    continue
                v_after = self.violations()
                if v_after >= v_now:
                    continue
                moves = [
                    TimetableMove("repattern", sec.section_id, old_pid, pid)
                    for (sec, _m, pid), (_s, _om, old_pid) in zip(combo, saved, strict=False)
                ]
                survivors.append((v_after, len(combo), _move_key(moves), moves))
            finally:
                for sec, meetings, pid in saved:
                    sec.meetings, sec.pattern_id = meetings, pid
        survivors.sort(key=lambda s: s[:3])
        finalists = [(moves, "A") for _v, _n, _k, moves in survivors[:PHASE_A_EVALUATIONS]]
        if not finalists:
            return False
        # English patterns are not in the repattern catalogue's ordinary families: apply by hand.
        best = self.best_of_bundles(finalists)
        if best is None:
            return False
        moves, evaluation = best
        self.apply_bundles(moves)
        self.record("A", moves, v_now, evaluation)
        self.adopt(evaluation)
        self.phase_a_moved = True
        return True

    def _bundle_pattern(self, pattern_id: str) -> list[SectionMeeting]:
        pattern = next(p for p in ENGLISH_INTENSIVE_POLICY.patterns if p.pattern_id == pattern_id)
        return [
            SectionMeeting(_DAYS.index(m.day), m.start_min, m.end_min) for m in pattern.meetings
        ]

    def apply_bundles(self, moves: Moves) -> list[tuple[SectionState, list, str]]:
        saved = []
        for move in moves:
            sec = self.sections[move.section_id_a]
            saved.append((sec, sec.meetings, sec.pattern_id))
            sec.meetings = self._bundle_pattern(move.to_pattern_id_a)
            sec.pattern_id = move.to_pattern_id_a
        return saved

    def best_of_bundles(
        self, finalists: list[tuple[Moves, str]]
    ) -> tuple[Moves, TimetableEvaluationResult] | None:
        best: tuple[tuple, Moves, TimetableEvaluationResult] | None = None
        for moves, _label in finalists:
            if self.exhausted():
                break
            saved = self.apply_bundles(moves)
            try:
                evaluation = self.evaluate()
                why = self.veto(evaluation)
                if why is not None:
                    self.refused[why] += 1
                    continue
                key = (
                    english_access_rule_count(evaluation),
                    _e_time(evaluation),
                    evaluation_order_key(evaluation),
                    _move_key(moves),
                )
                if best is None or key < best[0]:
                    best = (key, moves, evaluation)
            finally:
                for sec, meetings, pid in reversed(saved):
                    sec.meetings, sec.pattern_id = meetings, pid
        return None if best is None else (best[1], best[2])

    # ── Phase B: the co-course sections that bind a residual pair ────────

    def pairs(self) -> list[dict]:
        return english_access_report(self.sections, self.demand)["pairs"]

    def pair_targets(self, pair: dict) -> list[str]:
        return [sid for sid in pair.get("binding_sections", ()) if self.movable(sid)]

    def ensure_catalog(self) -> bool:
        if self.catalog is not None:
            return True
        from core.services.timetable_optimizer_v2 import (
            _build_pattern_catalog_for_scenario,
            _catalog_rules,
        )

        self.catalog = _build_pattern_catalog_for_scenario(
            self.scenario_id, **_catalog_rules(self.availability, self.teachers or None)
        )
        return True

    def ensure_rooms(self) -> bool:
        if self.room_eval is not None:
            return True
        if self.room_eval_failed:
            return False
        from core.services.timetable_exact_rooming import ExactRoomingError
        from core.services.timetable_recovery_rooming import build_recovery_room_evaluator

        try:
            self.room_eval = build_recovery_room_evaluator(self.scenario_id, sections=self.states)
        except ExactRoomingError:
            self.room_eval_failed = True
            return False
        return True

    def rooms_unassigned(self) -> int | None:
        from core.services.timetable_exact_rooming import ExactRoomingError

        try:
            return int(self.room_eval(list(self.sections.values()))["unassigned_count"])
        except ExactRoomingError:
            return None

    def tally(self, keys: list[str], reason: str) -> None:
        # D1 / D2 / "no lower V" vetoes are the English ranking holding the line.
        reason = reason if reason in REASONS else "english_time"
        for key in keys:
            self.tallies.setdefault(key, Counter())[reason] += 1

    def structural(self, snapshots: list, moves: Moves, **kw: Any) -> bool:
        return move_breaks_structural_rule(
            snapshots,
            _moved_ids(moves),
            self.sections,
            self.teachers,
            self.availability,
            day_spread=is_section_day_spread_enabled(),
            **kw,
        )

    def try_candidates(
        self, candidates: list[Moves], keys_of: Any, v_now: int
    ) -> tuple[list[tuple[int, int, tuple, Moves]], list[tuple[Moves, list[str]]]]:
        """Apply each candidate, run the structural filters and ``V``; returns the survivors
        ``(V', moves, key, moves)`` and the single moves that fail ONLY on an instructor clash."""
        survivors: list[tuple[int, int, tuple, Moves]] = []
        clash_only: list[tuple[Moves, list[str]]] = []
        for moves in candidates:
            keys = keys_of(moves)
            try:
                snapshots = _apply(moves, self.sections, self.catalog or {})
            except (PatternNotInCatalog, KeyError):
                continue
            try:
                if self.structural(snapshots, moves):
                    self.refused["instructor_rule"] += 1
                    self.tally(keys, "instructor_rule")
                    if len(moves) == 1 and not self.structural(
                        snapshots, moves, check_instructor_clash=False
                    ):
                        clash_only.append((moves, keys))
                    continue
                v_after = self.violations()
                if v_after >= v_now:
                    continue
                survivors.append((v_after, len(moves), _move_key(moves), moves))
            finally:
                _rollback(snapshots, self.sections)
        return survivors, clash_only

    def joint_candidates(
        self, clash_only: list[tuple[Moves, list[str]]], v_now: int
    ) -> list[tuple[int, int, tuple, Moves]]:
        """A target and a same-teacher section moved together (at most 5 x 5 per target)."""
        found: list[tuple[int, int, tuple, Moves]] = []
        by_target: dict[str, list[Moves]] = {}
        for moves, _keys in clash_only:
            by_target.setdefault(moves[0].section_id_a, []).append(moves)
        for target_id in sorted(by_target):
            target = self.sections[target_id]
            mine = set(self.teachers.get(target_id, ()))
            if not mine:
                continue
            partner_courses = set(
                _find_instructor_partners(
                    [target.course_code], self.sections, self.teachers, self.locked
                ).get(target.course_code, [])
            )
            partners = [
                pid
                for pid in sorted(self.sections)
                if pid != target_id
                and self.movable(pid)
                and mine & set(self.teachers.get(pid, ()))
                and (
                    self.sections[pid].course_code == target.course_code
                    or self.sections[pid].course_code in partner_courses
                )
            ]
            for first in by_target[target_id][:JOINT_WIDTH]:
                try:
                    first_snaps = _apply(first, self.sections, self.catalog or {})
                except (PatternNotInCatalog, KeyError):
                    continue
                try:
                    # The sections the target's new time now clashes with come first.
                    clashing = [pid for pid in partners if self.clashes_with(target_id, pid)]
                    ordered = clashing + [p for p in partners if p not in clashing]
                    for pid in ordered[:2]:
                        alts = generate_all_repattern_moves(
                            self.sections,
                            self.catalog or {},
                            priority_sections={pid},
                            locked_section_ids=self.locked,
                        )
                        kept = 0
                        for alt in alts:
                            if kept >= JOINT_WIDTH:
                                break
                            moves = [first[0], alt]
                            try:
                                snaps = _apply([alt], self.sections, self.catalog or {})
                            except (PatternNotInCatalog, KeyError):
                                continue
                            try:
                                if move_breaks_structural_rule(
                                    first_snaps + snaps,
                                    _moved_ids(moves),
                                    self.sections,
                                    self.teachers,
                                    self.availability,
                                    day_spread=is_section_day_spread_enabled(),
                                ):
                                    continue
                                kept += 1
                                v_after = self.violations()
                                if v_after < v_now:
                                    found.append((v_after, 2, _move_key(moves), moves))
                            finally:
                                _rollback(snaps, self.sections)
                finally:
                    _rollback(first_snaps, self.sections)
        return found

    def clashes_with(self, one: str, other: str) -> bool:
        from core.services.timetable_constraints import _intervals_overlap

        return any(
            a.day == b.day and _intervals_overlap(a.start_min, a.end_min, b.start_min, b.end_min)
            for a in self.sections[one].meetings
            for b in self.sections[other].meetings
        )

    def phase_b_round(self, pairs: list[dict]) -> bool:
        """One round: the best admitted relocation for the residual pairs, kept."""
        assert self.incumbent is not None
        if not self.ensure_catalog():
            return False
        targets: dict[str, list[str]] = {}
        for pair in pairs:
            key = f"{pair['english']}|{pair['course']}"
            for sid in self.pair_targets(pair):
                targets.setdefault(sid, []).append(key)
        if not targets:
            return False
        v_now = english_access_rule_count(self.incumbent)
        rooms_ok = self.ensure_rooms()
        rooms_now = self.rooms_unassigned() if rooms_ok else None
        wanted = set(targets)
        candidates: list[Moves] = [
            [m]
            for m in generate_all_repattern_moves(
                self.sections, self.catalog or {}, wanted, self.locked
            )
        ]
        courses = sorted({self.sections[t].course_code for t in wanted})
        candidates += [
            [m]
            for m in generate_swap_moves(self.sections, self.catalog or {}, courses, self.locked)
            if m.section_id_a in wanted or m.section_id_b in wanted
        ]

        def keys_of(moves: Moves) -> list[str]:
            out: list[str] = []
            for sid in _moved_ids(moves):
                out += targets.get(sid, [])
            return sorted(set(out))

        survivors, clash_only = self.try_candidates(candidates, keys_of, v_now)
        if clash_only:
            survivors += self.joint_candidates(clash_only, v_now)
        survivors.sort(key=lambda s: s[:3])
        finalists: list[tuple[Moves, str]] = []
        checked = 0
        for _v, _n, _key, moves in survivors:
            if len(finalists) >= PHASE_B_EVALUATIONS or checked >= MAX_ROOM_CHECKS:
                break
            if rooms_now is not None:
                checked += 1
                try:
                    snaps = _apply(moves, self.sections, self.catalog or {})
                except (PatternNotInCatalog, KeyError):
                    continue
                try:
                    rooms_after = self.rooms_unassigned()
                finally:
                    _rollback(snaps, self.sections)
                if rooms_after is None or rooms_after > rooms_now:
                    self.refused["rooms"] += 1
                    self.tally(keys_of(moves), "rooms")
                    continue
            finalists.append((moves, "B"))
        if not finalists:
            return False
        best = self.best_of(finalists, tally_for=lambda m, why: self.tally(keys_of(m), why))
        if best is None:
            return False
        moves, evaluation = best
        _apply(moves, self.sections, self.catalog or {})
        self.record("B", moves, v_now, evaluation)
        self.adopt(evaluation)
        self.phase_b_moved = True
        return True

    # ── The residual pairs and their reasons ─────────────────────────────

    def residual(self) -> list[dict]:
        rows = []
        for pair in self.pairs():
            key = f"{pair['english']}|{pair['course']}"
            targets = self.pair_targets(pair)
            if not targets:
                reason = "locked" if pair.get("binding_sections") else "no_legal_move"
            elif self.stop != COMPLETED:
                reason = "budget"
            else:
                counts = self.tallies.get(key, Counter())
                reason = next(
                    (
                        r
                        for r, _n in sorted(
                            counts.items(), key=lambda kv: (-kv[1], REASONS.index(kv[0]))
                        )
                    ),
                    "no_legal_move",
                )
            rows.append(
                {
                    "english": pair["english"],
                    "course": pair["course"],
                    "co_course": pair["co_course"],
                    "shortfall": pair["shortfall"],
                    "shared": pair["shared"],
                    "need": pair["need"],
                    "flow": pair["flow"],
                    "binding_sections": list(pair.get("binding_sections", ())),
                    "reason": reason,
                }
            )
        return rows


def _persisted_failures(run: _Run, persisted: TimetableEvaluationResult) -> list[str]:
    """What the persisted board may not show (design G.31): the reason ('persist' or 'rooms')
    of every failed check."""
    assert run.start is not None and run.incumbent is not None
    start, final = run.start, run.incumbent
    failures: list[str] = []
    if english_access_rule_count(persisted) != english_access_rule_count(final) or (
        english_access_rule_count(persisted) >= english_access_rule_count(start)
    ):
        failures.append("persist")
    if _e_time(persisted) > _e_time(start) or _placed(persisted) < _placed(start):
        failures.append("persist")
    if any(
        n > o
        for n, o in zip(
            persisted.lexicographic_score[:4], start.lexicographic_score[:4], strict=False
        )
    ):
        failures.append("persist")
    if persisted.instructor_overload_count > start.instructor_overload_count or (
        availability_violation_count(persisted) > availability_violation_count(start)
    ):
        failures.append("persist")
    if instructor_schedule_regressions(
        run.week_start, instructor_schedule_metrics(run.persisted_states(), run.teachers)
    ) or instructor_schedule_regressions(
        schedule_metrics_of(start), schedule_metrics_of(persisted)
    ):
        failures.append("persist")
    day_off = current_day_off_policy()
    if day_off is not None and not day_off.keeps_breaches(persisted, start):
        failures.append("persist")
    return failures


def _persist(run: _Run) -> tuple[bool, str | None]:
    """Write the board the pass ended on and re-measure the persisted one; a failed check
    rolls the write back. Returns ``(applied, rollback reason)``."""
    from core.models import SectionPlacement, TermSectionMeeting
    from core.services.section_teacher_assignment import WeekClosureGuard
    from core.services.timetable_optimizer_v2 import (
        build_section_states_for_scenario,
        persist_section_states_to_scenario,
    )

    scenario_id = run.scenario_id
    week_closure = WeekClosureGuard(scenario_id)
    baseline_safety = None
    if run.phase_b_moved:
        from core.services.timetable_workspace import compute_scenario_safety_summary

        baseline_safety = compute_scenario_safety_summary(scenario_id)
    with transaction.atomic():
        rows = list(
            SectionPlacement.objects.select_for_update()
            .filter(board__scenario_id=scenario_id)
            .order_by("id")
            .values()
        )
        meetings = list(
            TermSectionMeeting.objects.select_for_update()
            .filter(term_section__scenario_id=scenario_id)
            .order_by("id")
            .values()
        )
        rooms_before = None
        if run.phase_b_moved:
            from core.services.timetable_exact_rooming import ExactRoomingError
            from core.services.timetable_secondary_recovery_runner import (
                _persist_exact_room_result,
                _sync_recovered_meetings,
            )

            rooms_before = run.room_eval.original_room_report["original_room_shortages"]
            room_result = run.room_eval(list(run.sections.values()))
            _persist_exact_room_result(scenario_id, room_result, rows)
            try:
                _sync_recovered_meetings(rows, meetings, room_result, scenario_id=scenario_id)
            except ExactRoomingError:
                transaction.set_rollback(True)
                return False, "rooms"
        if run.phase_a_moved:
            persist_section_states_to_scenario(scenario_id, run.sections)
        run.persisted = build_section_states_for_scenario(scenario_id)
        persisted = run.evaluate(run.persisted, tag="english_access_persisted")
        failures = _persisted_failures(run, persisted)
        breach = week_closure.introduced(tuple(persisted.lexicographic_score))
        if breach is not None:
            failures.append("persist")
        if run.phase_b_moved:
            from core.services.timetable_recovery_rooming import build_recovery_room_evaluator
            from core.services.timetable_v2_runner import optimiser_safety_regression
            from core.services.timetable_workspace import compute_scenario_safety_summary

            safety = compute_scenario_safety_summary(scenario_id)
            if optimiser_safety_regression(baseline_safety, safety)["regressions"]:
                failures.append("persist")
            after = build_recovery_room_evaluator(scenario_id).original_room_report
            if after["original_room_shortages"] > (rooms_before or 0):
                failures.append("rooms")
        if failures:
            transaction.set_rollback(True)
            return False, "rooms" if "rooms" in failures else "persist"
    return True, None


def _no_run(mode: str, reason: str, **extra: Any) -> dict[str, Any]:
    report: dict[str, Any] = {
        "ran": False,
        "mode": mode,
        "applied": False,
        "stop_reason": reason,
        "moves": [],
        "evaluations": 0,
        "seconds": 0.0,
        "residual_pairs": [],
    }
    report.update(extra)
    return report


def repair_english_access(
    scenario_id: int,
    *,
    mode: str,
    profiles: dict | None = None,
    rigidity: dict | None = None,
    teachers: dict | None = None,
    tiers: dict | None = None,
) -> dict[str, Any]:
    """The closing pass, fail-safe: it is optional polish, so it can never fail the run that
    calls it (a scheduler or full-rebuild build that already persisted its board, Generate,
    Optimise Current). The whole pass runs inside one savepoint; any exception rolls back
    whatever it wrote, is logged, and is reported as ``stop_reason = "error"`` with ``error``.
    An unknown ``mode`` is a programming error and still raises.
    """
    from core.services.section_teacher_assignment import board_holders_scope

    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    try:
        # Who holds each section, for the same-course rule: a run's own answer, or read
        # here after a build that has none any more. Reading it may fail too.
        with transaction.atomic(), board_holders_scope(scenario_id):
            return _repair_english_access(
                scenario_id,
                mode=mode,
                profiles=profiles,
                rigidity=rigidity,
                teachers=teachers,
                tiers=tiers,
            )
    except Exception as exc:  # optional polish: never fail the caller
        logger.exception("English access repair failed for scenario %s", scenario_id)
        return _no_run(mode, "error", error=f"{type(exc).__name__}: {exc}")


def _repair_english_access(
    scenario_id: int,
    *,
    mode: str,
    profiles: dict | None = None,
    rigidity: dict | None = None,
    teachers: dict | None = None,
    tiers: dict | None = None,
) -> dict[str, Any]:
    """The closing pass on the board stored for ``scenario_id`` (see the module docstring).

    ``mode`` is ``"full"`` (after Generate or Optimise) or ``"current"`` (Optimise Current,
    and the builds of the planner jobs); the pass is week-neutral in both. The arguments the
    caller already holds are used as they are, the others are built here. Returns a JSON-ready
    report; with the rule off or ``V = 0`` it evaluates and writes nothing.
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if not is_english_access_rule_enabled():
        return _no_run(mode, "rule_off")
    from core.services.timetable_optimizer_v2 import (
        build_course_rigidity_for_scenario,
        build_course_tier_map_for_scenario,
        build_section_instructor_map_for_scenario,
        build_section_states_for_scenario,
        build_student_profiles_for_scenario,
    )

    states = build_section_states_for_scenario(scenario_id)
    if not any(is_english_course(s.course_code) for s in states):
        return _no_run(mode, "no_english")
    profiles = (
        profiles if profiles is not None else build_student_profiles_for_scenario(scenario_id)
    )
    demand = EnglishDemand.from_profiles(profiles)
    before_report = english_access_report(states, demand)
    before = {
        "violations": int(before_report["violations"]),
        "blocked_students": int(before_report["blocked_students"]),
        "time_unseated": None,
    }
    if before["violations"] == 0:
        return _no_run(mode, COMPLETED, before=before, after=before)
    rigidity = rigidity if rigidity is not None else build_course_rigidity_for_scenario(scenario_id)
    teachers = (
        teachers if teachers is not None else build_section_instructor_map_for_scenario(scenario_id)
    )
    if tiers is None and is_tiered_objective_enabled():
        tiers = build_course_tier_map_for_scenario(scenario_id)

    run = _Run(scenario_id, mode, states, profiles, rigidity, teachers, tiers)
    if run.exhausted():
        return _no_run(mode, run.stop, before=before, after=before)
    run.start = run.evaluate()
    run.incumbent = run.start
    run.week_start = instructor_schedule_metrics(run.sections.values(), run.teachers)
    run.week_now = run.week_start
    before["time_unseated"] = _e_time(run.start)

    # Phase A, Phase B while V > 0, then Phase A once more when B moved something.
    while english_access_rule_count(run.incumbent) > 0 and run.phase_a():
        pass
    rounds = 0
    while (
        english_access_rule_count(run.incumbent) > 0
        and rounds < MAX_PHASE_B_ROUNDS
        and run.stop == COMPLETED
    ):
        rounds += 1
        if not run.phase_b_round(run.pairs()):
            break
    if run.phase_b_moved and english_access_rule_count(run.incumbent) > 0:
        run.phase_a()
    changed = bool(run.moves)
    applied, rollback = (False, None)
    if changed:
        applied, rollback = _persist(run)
    final_report = english_access_report(
        run.sections if applied else build_section_states_for_scenario(scenario_id), demand
    )
    after = {
        "violations": int(final_report["violations"]),
        "blocked_students": int(final_report["blocked_students"]),
        "time_unseated": _e_time(run.incumbent) if applied else before["time_unseated"],
    }
    discarded = len(run.moves) if changed and not applied else 0
    if discarded:
        run.moves = []
    if run.stop == COMPLETED and run.evaluations >= run.max_evaluations:
        run.stop = WORK_LIMIT
    residual = run.residual() if after["violations"] > 0 else []
    if rollback is not None:
        # The write is gone: what is left is what the pass started with.
        residual = [{**row, "reason": rollback} for row in residual]
    seconds = run.seconds()
    record_search_stop(
        "english_access_repair",
        run.stop,
        work=run.evaluations,
        work_limit=run.max_evaluations,
        seconds=seconds,
        ceiling_seconds=run.max_seconds,
        detail={"mode": mode},
    )
    return {
        "ran": True,
        "mode": mode,
        "applied": applied,
        "rolled_back": rollback,
        "stop_reason": run.stop,
        "before": before,
        "after": after,
        "moves": run.moves,
        "discarded_moves": discarded,
        "evaluations": run.evaluations,
        "seconds": round(seconds, 3),
        "refused": dict(run.refused),
        "residual_pairs": residual,
    }


def enforce_english_access_after_build(scenario_id: int, result: dict) -> dict[str, Any] | None:
    """The writers outside V2 (the planner jobs' builds): run the pass in ``current`` mode
    (week-neutral) on the stored board and attach its report as
    ``result['english_access_repair']``. With the rule off nothing runs and ``result`` is
    not touched."""
    if not is_english_access_rule_enabled():
        return None
    report = repair_english_access(scenario_id, mode="current")
    if report.get("ran") or report.get("stop_reason") == "error":
        # Attached only when the pass did something (or failed), so a build with
        # nothing English to repair keeps its result exactly as before.
        result["english_access_repair"] = report
    return report


__all__ = ["enforce_english_access_after_build", "repair_english_access"]
