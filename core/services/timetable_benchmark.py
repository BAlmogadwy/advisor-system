"""A repeatable measurement of the timetable builder (Generate) and optimiser (Optimise Current).

Measurement only: nothing here changes what an engine does. One *run* is one call of the
production entry point, ``run_v2_optimisation_guarded`` (``mode="full"`` is Generate,
``mode="current"`` is Optimise Current), inside a database transaction that is ROLLED BACK
afterwards, so every repeat starts from the same stored board and the database is left as it
was found. Each run becomes one flat row (:func:`run_once`); :func:`summarise` reports the
spread over repeats, because the engines are not deterministic.

The numbers come from the project's own evaluators, not a score of this module's own:

* students: ``evaluate_generated_timetable_candidate`` (unresolved students, real gap minutes
  and assigned clashes decoded with ``decode_score``);
* teachers: its ``instructor_schedule`` side band, i.e. ``instructor_schedule_metrics``;
* hard clashes and cross-board conflicts: ``compute_scenario_safety_summary``;
* required sections missing: ``find_missing_required_sections``;
* English access (``docs/ENGLISH-ACCESS-DOR.md``): V, B, E_time, capacity short from the
  evaluator's ``english_access`` side band, or, when it carries none (rule off, no English
  section placed), the same measure over the stored board and the scenario's demand rows, so
  both arms of a rule-on/rule-off comparison are measured alike;
* teacher overloads: the evaluator's ``instructor_overload_count``; teaching-time rule
  violations: ``scenario_instructor_availability_report`` (the persisted-board count);
* the proven-best seat counts the stored board allows: ``exact_seat_counts``
  (``timetable_exact_seating``), beside the greedy seating every other student number reads,
  with the goals of the exact key the step-3 bar ranks by (``docs/EXACT-OPTIMISE-DOR.md`` §7);
* rooms: the panel's own room audit (``timetable_scenario_quality``): meetings with no room,
  and meetings with any room shortage;
* outcome, rollback reasons, dropped stages, second try: the keys of the run result dict;
* the sections the optimiser may not move (locked, external, online), and which of them a run
  moved anyway (``frozen``).

Per-stage wall time and "did this stage change the board" come from :class:`StageRecorder`,
which wraps the stage functions for the duration of one run (the engine calls them through
lazy imports, so patching the defining module reaches every call). A stage nested inside
another one (rooming inside the placer) is not counted twice. With ``stage_exact`` the
recorder also proves the exact counts of each judged stage's input and output board, so a run
shows which stage kept a board the exact count calls worse (the step-3 DoR's PR-A).
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import importlib
import importlib.util
import statistics
import sys
import time
import types
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from django.db import transaction

ACTIONS = ("generate", "optimise_current")
# The newer engine (``scheduler/``), run through the bridge Generate uses when the user picks it.
# A comparison row only: its stages are not instrumented, and it withholds courses fewer than
# ``min_demand`` students want, which the board measure then counts as unresolved students.
COMPARISON_ACTIONS = ("scheduler_generate",)
ALL_ACTIONS = (*ACTIONS, *COMPARISON_ACTIONS)
# Generate is the engine's "full" mode, Optimise Current its "current" mode.
_MODE = {"generate": "full", "optimise_current": "current"}

# The values the job runner and the workspace views send when the user gives no tuning.
DEFAULT_TUNING = {
    "max_iterations": 50,
    "run_chain": True,
    "run_cpsat": True,
    "cpsat_limit": 60.0,
    "max_chain_iterations": 10,
}
# The scheduler bridge's own tuning (the values the workspace sends by default).
SCHEDULER_TUNING = {"scheduler_seconds": 120.0, "scheduler_runs": 3, "scheduler_confirmation": 20.0}

# ── flags ──────────────────────────────────────────────────────────────────

RENDER_YAML = Path(__file__).resolve().parents[2] / "render.yaml"


def _coerce(value: str) -> bool | int | float | str:
    text = str(value).strip()
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            continue
    return text


def production_flags(path: Path | None = None) -> dict[str, Any]:
    """The ``TIMETABLE_*`` settings the production web service sets (``render.yaml``)."""
    import yaml

    document = yaml.safe_load((path or RENDER_YAML).read_text(encoding="utf-8"))
    web = next(s for s in document["services"] if s.get("type") == "web")
    return {
        item["key"]: _coerce(item["value"])
        for item in web.get("envVars", [])
        if str(item.get("key", "")).startswith("TIMETABLE_") and "value" in item
    }


def parse_overrides(items: list[str] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"--set expects KEY=VALUE, not {item!r}")
        out[key.strip()] = _coerce(value)
    return out


def effective_settings() -> dict[str, Any]:
    """Every ``TIMETABLE_*`` setting in force, so a run can be reproduced: the engine also reads
    ones this machine's environment (or ``.env``) set that ``render.yaml`` does not."""
    from django.conf import settings

    return {
        name: getattr(settings, name)
        for name in sorted(dir(settings))
        if name.startswith("TIMETABLE_")
    }


def effective_flags() -> dict[str, bool]:
    """What the engine will actually read, through the project's own helpers."""
    from core.services.timetable_flags import is_one_teacher_active, is_tiered_objective_enabled
    from core.services.timetable_optimisation_policy import (
        is_day_off_policy_active,
        is_instructor_priority_enabled,
    )

    # The teaching-time rules flag is deliberately not read here: only the flags module and the
    # engine's own helper may ask for it (tests/test_instructor_availability_engine.py). Its
    # TIMETABLE_* setting is in ``effective_settings()``, which every JSON result records.
    return {
        "one_teacher_per_section": is_one_teacher_active(),
        "day_off_policy": is_day_off_policy_active(),
        "instructor_priority": is_instructor_priority_enabled(),
        "tiered_objective": is_tiered_objective_enabled(),
    }


def build_state() -> dict[str, Any]:
    """The code a run measured: this checkout's commit, and whether a tracked file differed
    from it (``--compare`` needs both arms from one clean build, docs/EXACT-OPTIMISE-DOR.md
    §7). ``{"commit": None, "dirty": None}`` where git cannot say."""
    import subprocess

    from django.conf import settings

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=Path(settings.BASE_DIR),
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        ).stdout

    try:
        commit = git("rev-parse", "HEAD").strip()
        status = git("status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}
    return {"commit": commit or None, "dirty": bool(status.strip())}


# ── do the production flags match the server? ──────────────────────────────

#: A setting one side of :func:`flag_mismatches` does not have.
ABSENT = "<absent>"


def read_settings_dump(text: str) -> dict[str, Any]:
    """A server's ``TIMETABLE_*`` settings: a JSON object (Django's effective settings) or
    ``KEY=VALUE`` lines (``printenv``); other keys are ignored."""
    import json

    stripped = text.strip()
    if stripped.startswith("{"):
        data = json.loads(stripped)
        return {str(k): v for k, v in data.items() if str(k).startswith("TIMETABLE_")}
    out: dict[str, Any] = {}
    for line in stripped.splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.startswith("TIMETABLE_"):
            out[key] = _coerce(value)
    return out


def bench_production_settings(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Every ``TIMETABLE_*`` setting a ``--flags production`` run reads: render.yaml's values
    over this machine's settings, which give every setting render.yaml does not name, and the
    run's ``--set`` overrides over both."""
    with flag_scope({**production_flags(), **(overrides or {})}):
        return effective_settings()


def _comparable(value: Any) -> Any:
    import json

    plain = json.loads(json.dumps(value, default=str))  # tuples as lists, the rest as text
    return _coerce(plain) if isinstance(plain, str) else plain


def _same(theirs: Any, ours: Any) -> bool:
    """Equal, where a bool never equals a number, at any depth (``[True]`` is not ``[1]``)."""
    if isinstance(theirs, bool) or isinstance(ours, bool):
        return isinstance(theirs, bool) and isinstance(ours, bool) and theirs == ours
    if isinstance(theirs, list) and isinstance(ours, list):
        return len(theirs) == len(ours) and all(map(_same, theirs, ours))
    if isinstance(theirs, dict) and isinstance(ours, dict):
        return theirs.keys() == ours.keys() and all(_same(theirs[k], ours[k]) for k in theirs)
    return theirs == ours


def flag_mismatches(server: dict[str, Any], bench: dict[str, Any]) -> list[dict[str, Any]]:
    """``[{"key", "server", "bench"}]``: every ``TIMETABLE_*`` setting the server reads
    differently from a ``--flags production`` bench run (:data:`ABSENT` for a side without it).

    The server side is its effective settings (or its environment); the bench side
    :func:`bench_production_settings`. A setting the server's dump lacks while the bench has
    it is listed as well: the bench cannot show it is the server's default. A ``True`` never
    equals a ``1``, at any depth.
    """
    out = []
    for key in sorted(set(server) | set(bench)):
        theirs = _comparable(server[key]) if key in server else ABSENT
        ours = _comparable(bench[key]) if key in bench else ABSENT
        if not _same(theirs, ours):
            out.append({"key": key, "server": theirs, "bench": ours})
    return out


# ── the board ──────────────────────────────────────────────────────────────


def board_slots(scenario_id: int) -> frozenset[tuple]:
    """Every placed meeting as (board, section, day, start, room)."""
    from core.models import SectionPlacement

    return frozenset(
        SectionPlacement.objects.filter(board__scenario_id=scenario_id).values_list(
            "board_id", "term_section_id", "day", "start_time", "room"
        )
    )


def digest_of(value: object) -> str:
    """A short stable fingerprint of a board (a set of slots) or a score tuple.

    Two runs ended on the same board exactly when their digests are equal; the digest is what
    "repeatable" is judged on, so it covers every column of a slot, room included.
    """
    if isinstance(value, set | frozenset):
        value = sorted(value, key=repr)
    return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()[:12]


def _stable(value: object) -> object:
    """A value with every set and mapping put in sorted order, so equal maps digest equally
    whatever the hash order of their members."""
    if isinstance(value, dict):
        return tuple(sorted((repr(k), _stable(v)) for k, v in value.items()))
    if isinstance(value, set | frozenset):
        return tuple(sorted(repr(_stable(v)) for v in value))
    if isinstance(value, list | tuple):
        return tuple(_stable(v) for v in value)
    return repr(value)


def _times(slots: frozenset[tuple]) -> frozenset[tuple]:
    return frozenset(slot[:4] for slot in slots)


def measure_board(scenario_id: int) -> dict[str, Any]:
    """Measure the stored board with the project's own evaluators (None where unreadable)."""
    from core.services.section_teacher_assignment import board_holders_scope

    with board_holders_scope(scenario_id):  # scored as a run scores it
        return _measure_board(scenario_id)


def _measure_board(scenario_id: int) -> dict[str, Any]:
    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
    from core.services.timetable_flags import is_tiered_objective_enabled
    from core.services.timetable_optimizer_v2 import (
        INCOMPLETE_COLLECT,
        build_course_rigidity_for_scenario,
        build_course_tier_map_for_scenario,
        build_section_instructor_map_for_scenario,
        build_section_states_for_scenario,
        build_student_profiles_for_scenario,
    )
    from core.services.timetable_required_sections import (
        find_missing_required_sections,
        sections_short_by_course,
    )
    from core.services.timetable_student_assignment import decode_score
    from core.services.timetable_workspace import compute_scenario_safety_summary

    measured: dict[str, Any] = {"measurable": False, "errors": []}
    profiles = build_student_profiles_for_scenario(scenario_id)
    sections = build_section_states_for_scenario(scenario_id)
    slots = board_slots(scenario_id)
    measured.update(placed_meetings=len(slots), sections=len(sections), students=len(profiles))
    if not profiles or not sections:
        return measured
    try:
        teachers = build_section_instructor_map_for_scenario(
            scenario_id, incomplete=INCOMPLETE_COLLECT, release_unteachable=False
        )
    except Exception as exc:  # a board whose teacher map cannot be read still has students
        teachers = None
        measured["errors"].append(f"teacher map: {type(exc).__name__}: {exc}")
    tiers = (
        build_course_tier_map_for_scenario(scenario_id) if is_tiered_objective_enabled() else None
    )
    evaluation = evaluate_generated_timetable_candidate(
        candidate_id="bench",
        generated_sections=sections,
        student_profiles=profiles,
        course_rigidity=build_course_rigidity_for_scenario(scenario_id),
        section_instructor_ids=teachers,
        course_tiers=tiers,
    )
    score = tuple(int(v) for v in evaluation.lexicographic_score)
    decoded = decode_score(score)
    schedule = (evaluation.quality_score or {}).get("instructor_schedule") or {}
    by_days = schedule.get("working_days_by_instructor") or {}
    safety = compute_scenario_safety_summary(scenario_id)
    same_board = safety.get("same_board_conflicts") or {}
    missing = sections_short_by_course(find_missing_required_sections(scenario_id))
    measured.update(
        measurable=True,
        score=list(score),
        unresolved_students=len(evaluation.unresolved_student_ids),
        student_gap_minutes=decoded.get("gap_minutes"),
        student_assigned_clashes=decoded.get("actual_assigned_clashes"),
        cross_board_conflicts=safety.get("cross_board_conflicts"),
        # The scenario-wide instructor count already includes every same-board instructor
        # clash (the runner gates the two separately); counting both would double them.
        hard_clashes=(
            int(same_board.get("same_course_overlaps", 0))
            + int(same_board.get("rooms", 0))
            + max(
                int(same_board.get("instructors", 0)),
                int(safety.get("instructor_clashes_scenario") or 0),
            )
        ),
        hard_clash_parts={
            "same_course_overlaps": same_board.get("same_course_overlaps", 0),
            "instructor_clashes": same_board.get("instructors", 0),
            "room_clashes": same_board.get("rooms", 0),
            "instructor_clashes_scenario": safety.get("instructor_clashes_scenario", 0),
        },
        required_sections_missing=sum(missing.values()),
        teachers=len(schedule.get("working_days_by_instructor") or {}),
        teacher_working_days=schedule.get("working_days"),
        teacher_idle_minutes=schedule.get("idle_minutes"),
        teachers_on_five_days=sum(1 for days in by_days.values() if days >= 5),
    )
    # Added after every key above, which none of this reads or rewrites: a field that
    # cannot be read is None with its reason in ``errors``, never a lost board.
    measured.update(_rule_fields(scenario_id, sections, profiles, evaluation, teachers, measured))
    measured.update(_exact_fields(sections, profiles, tiers, evaluation, measured))
    measured.update(_room_fields(scenario_id, measured))
    return measured


#: The fields :func:`_rule_fields` adds to a measured board.
ENGLISH_ACCESS_FIELDS = (
    "english_access_violations",
    "english_blocked_students",
    "english_time_unseated",
    "english_unresolved_by_course",
    "english_capacity_short",
)
RULE_FIELDS = (*ENGLISH_ACCESS_FIELDS, "instructor_overloads", "availability_violations")
#: The fields :func:`_exact_fields` adds after them: high-risk students, required and all
#: unseated requests in the best seating the board allows (high-risk and required only under
#: the tiered objective; None otherwise).
EXACT_FIELDS = ("exact_high_risk", "exact_required", "exact_total")
#: Added after them by the same proof: the two goals ``exact_required`` adds up (T1 requests,
#: T2 requests over tolerance) and the rest of ``exact_total`` (T3 and T2 within tolerance).
#: With ``exact_high_risk`` the first two are the exact key the step-3 bar ranks boards by
#: (``docs/EXACT-OPTIMISE-DOR.md`` §7). Tiered objective only; None otherwise.
EXACT_SPLIT_FIELDS = ("exact_t1", "exact_t2_over", "exact_flexible")
#: The panel's room audit of the stored board, after them: physical meetings with no room
#: (the panel's "No room"), and with any room shortage (its headline: no room, too small,
#: wrong type or double-booked).
ROOM_FIELDS = ("room_missing", "room_shortages")


def _exact_fields(
    sections: list, profiles: dict, tiers: dict | None, evaluation: Any, measured: dict[str, Any]
) -> dict[str, Any]:
    """The proven-best seat counts of the stored board (``exact_seat_counts``).

    The other student numbers come from the greedy seating, one seating of the board; these are
    the best any seating of it reaches under the same rules, so a change is judged on what the
    board allows. The evaluator seats a copy of ``sections``, so they are still unseated here;
    its seating only seeds the search. None, with the reason in ``errors``, when the counts
    cannot be proven (a board too large, or not within the module's 20 s budget, which a run's
    before and after measures can each spend; real boards take under a second), never a lost
    board.
    """
    out: dict[str, Any] = dict.fromkeys((*EXACT_FIELDS, *EXACT_SPLIT_FIELDS))
    try:
        from core.services.timetable_exact_seating import exact_seat_counts

        counts = exact_seat_counts(sections, profiles, tiers, hint=evaluation.assignment_states)
    except Exception as exc:
        measured["errors"].append(f"exact seating: {type(exc).__name__}: {exc}")
        return out
    out["exact_total"] = counts["total"]
    if counts["layout"] == "tiered":
        out["exact_high_risk"] = counts["high_risk"]
        out["exact_required"] = counts["required"]
        out["exact_t1"] = counts["goals"]["t1"]
        out["exact_t2_over"] = counts["goals"]["t2_over"]
        out["exact_flexible"] = counts["flexible"]
    return out


def _room_fields(scenario_id: int, measured: dict[str, Any]) -> dict[str, Any]:
    """The panel's own room audit (the ``rooms`` block of ``build_scenario_quality``), so the
    bench and the panel never count unroomed meetings two ways. None, with the reason in
    ``errors``, when the audit fails, as the panel then says ``assessment_failed``."""
    out: dict[str, Any] = dict.fromkeys(ROOM_FIELDS)
    try:
        from core.services.timetable_scenario_quality import _rooms

        rooms = _rooms(scenario_id)
    except Exception as exc:
        measured["errors"].append(f"rooms: {type(exc).__name__}: {exc}")
        return out
    out["room_missing"] = rooms["missing"]
    out["room_shortages"] = rooms["shortages"]
    return out


def _rule_fields(
    scenario_id: int,
    sections: list,
    profiles: dict,
    evaluation: Any,
    teachers: dict | None,
    measured: dict[str, Any],
) -> dict[str, Any]:
    out: dict[str, Any] = dict.fromkeys(RULE_FIELDS)
    try:
        out.update(english_access_fields(scenario_id, sections, profiles, evaluation))
    except Exception as exc:
        measured["errors"].append(f"english access: {type(exc).__name__}: {exc}")
    # The evaluator counts overloads over every section of the board; with no teacher map
    # (unreadable) it counts none, which is not a clean board.
    if teachers is not None:
        out["instructor_overloads"] = int(evaluation.instructor_overload_count)
    try:
        out["availability_violations"], unread = availability_reading(scenario_id)
    except Exception as exc:
        measured["errors"].append(f"availability: {type(exc).__name__}: {exc}")
    else:
        if unread is not None:
            measured["errors"].append(f"availability: {unread}")
    return out


def english_access_fields(
    scenario_id: int, sections: list, profiles: dict, evaluation: Any
) -> dict[str, Any]:
    """V, B, E_time, capacity short and the English students the seating left without a seat.

    The evaluator's side band when the evaluation carries one (``TIMETABLE_ENGLISH_ACCESS_RULE``
    on and an English section placed). Otherwise the same measure is taken here, read only:
    ``english_access_report`` over the stored board's section states and the scenario's demand
    rows (``load_scenario_course_demands``, the rows the profiles are built from), and
    ``english_time_unseated`` over the evaluation's own seating. So a rule-off run is measured
    exactly like a rule-on one, and nothing the engine reads is changed.

    ``english_unresolved_by_course``: every English course some student needs, with how many of
    its students the seating left unresolved (for any reason).
    """
    from core.services.timetable_demand import load_scenario_course_demands
    from core.services.timetable_english_access import (
        EnglishDemand,
        english_access_report,
        english_time_unseated,
        is_english_course,
    )

    band = (evaluation.quality_score or {}).get("english_access")
    if band is None:
        demand = EnglishDemand.from_demand_rows(load_scenario_course_demands(scenario_id))
        band = english_access_report(sections, demand)
        time_unseated = english_time_unseated(evaluation.assignment_states, sections)
    else:
        time_unseated = band.get("time_unseated")
    english = sorted(
        {c for p in profiles.values() for c in p.recommended_courses if is_english_course(c)}
    )
    unresolved = dict.fromkeys(english, 0)
    for state in evaluation.assignment_states.values():
        for course in state.unresolved_courses:
            if course in unresolved:
                unresolved[course] += 1
    return {
        "english_access_violations": band.get("violations"),
        "english_blocked_students": band.get("blocked_students"),
        "english_time_unseated": time_unseated,
        "english_unresolved_by_course": unresolved,
        "english_capacity_short": dict(sorted((band.get("capacity_short") or {}).items())),
    }


def availability_reading(scenario_id: int) -> tuple[int | None, str | None]:
    """``(count, None)``: meetings of the stored board that break a teaching-time rule of
    their teacher, or ``(None, reason)`` when the board could not be checked.

    The persisted-board report the runner gates on. No rule binding any teacher of the
    scenario (or the rules switched off) is ``(0, None)``: nothing can break a rule not in
    force. Any other unchecked report (the report never raises: a failed read is its
    ``report_error``) is None with the report's reason, never 0.
    """
    from core.services.timetable_instructor_availability_report import (
        scenario_instructor_availability_report,
    )

    report = scenario_instructor_availability_report(scenario_id)
    if report.get("checked"):
        return int(report.get("count") or 0), None
    reason = str(report.get("reason") or "unchecked")
    return (0, None) if reason == "no_rules" else (None, reason)


def availability_violations(scenario_id: int) -> int | None:
    """The count of :func:`availability_reading` (None when the board was not checked)."""
    return availability_reading(scenario_id)[0]


def safe_measure(scenario_id: int) -> dict[str, Any]:
    """:func:`measure_board`, but a board the evaluators cannot read (for example a scenario that
    raises ``IncompletePolicyPattern``) is a row saying so, not a missing row: the engine is
    still run and its own outcome reported."""
    try:
        return measure_board(scenario_id)
    except Exception as exc:
        return {"measurable": False, "errors": [f"{type(exc).__name__}: {exc}"]}


def _meeting_times(section: Any) -> tuple:
    return tuple(sorted((m.day, m.start_min, m.end_min) for m in section.meetings))


def frozen_reading(scenario_id: int) -> tuple[list[str], dict[str, tuple]]:
    """``(frozen, times)``: the ids of the sections Optimise Current may not move, and every
    section's meeting times.

    Frozen is the local search's own exclusion set: ``build_locked_section_ids_for_scenario``
    (a section with any locked placement, and every external shared section) plus the online
    sections (``is_online`` or ``delivery_is_online``). Ids are the engine's section ids, the
    ones a stage report names.
    """
    from core.services.timetable_optimizer_v2 import (
        build_locked_section_ids_for_scenario,
        build_section_states_for_scenario,
    )

    states = build_section_states_for_scenario(scenario_id)
    frozen = set(build_locked_section_ids_for_scenario(scenario_id)) | {
        s.section_id for s in states if s.is_online or getattr(s, "delivery_is_online", False)
    }
    return sorted(frozen), {s.section_id: _meeting_times(s) for s in states}


def _frozen_moved(scenario_id: int, frozen: list[str], times_before: dict) -> dict[str, Any]:
    """The run's ``frozen`` record: the frozen sections, and those whose times it changed."""
    try:
        _frozen, times_after = frozen_reading(scenario_id)
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}
    moved = [sid for sid in frozen if times_before.get(sid) != times_after.get(sid)]
    return {"sections": frozen, "moved": moved}


# ── the exact counts of a stage's board (stage_exact) ──────────────────────

#: The goals of the exact key, in rank order (``docs/EXACT-OPTIMISE-DOR.md`` §2): at-risk
#: students, then T1 requests, then T2 requests over tolerance.
EXACT_KEY_GOALS = ("high_risk", "t1", "t2_over")
#: A judged stage call's exact verdict: its output board's key against its input board's.
EXACT_VERDICTS = ("better", "same", "worse", "unknown")
#: The probes whose stages get exact counts: the in-memory searches and the board writers.
#: A "time" stage is not judged at all, and a teacher-map stage changes no meeting time.
EXACT_PROBES = ("score", "cpsat", "board")
#: The verdicts that make a greedy-judged change a phantom: proven not better. An unknown
#: verdict proves nothing either way, so it is never a phantom.
PHANTOM = ("same", "worse")


def seat_digest(sections: list) -> str:
    """A fingerprint of everything the exact seating reads of a board: each section's id,
    course, capacity, enrolment and weekly meeting cells. Equal digests, equal exact counts."""
    return digest_of(
        tuple(
            sorted(
                (
                    s.section_id,
                    s.course_code,
                    s.max_capacity,
                    s.current_enrollment,
                    tuple(sorted((m.day, m.mask) for m in s.meetings)),
                )
                for s in sections
            )
        )
    )


def exact_summary(counts: dict[str, Any]) -> dict[str, int]:
    """The compact form a stage trace keeps: the tiered goals and their sums, or the total."""
    if counts.get("layout") == "tiered":
        goals = counts["goals"]
        return {
            "high_risk": goals["high_risk"],
            "t1": goals["t1"],
            "t2_over": goals["t2_over"],
            "required": counts["required"],
            "flexible": counts["flexible"],
            "total": counts["total"],
        }
    return {"total": counts["total"]}


def exact_key(summary: dict[str, Any] | None) -> tuple[int, ...] | None:
    """``(high_risk, t1, t2_over)`` of an exact summary; None when it is not a proven tiered one."""
    if not isinstance(summary, dict) or any(summary.get(g) is None for g in EXACT_KEY_GOALS):
        return None
    return tuple(summary[g] for g in EXACT_KEY_GOALS)


def exact_verdict(before: dict[str, Any] | None, after: dict[str, Any] | None) -> str:
    """One of :data:`EXACT_VERDICTS`: lower is better, compared goal by goal in rank order."""
    old, new = exact_key(before), exact_key(after)
    if old is None or new is None:
        return "unknown"
    return "better" if new < old else "worse" if new > old else "same"


def _argument(args: tuple, kwargs: dict, name: str, index: int) -> Any:
    return kwargs[name] if name in kwargs else args[index]


# ── stages ─────────────────────────────────────────────────────────────────

# (module, attribute, stage, probe). A probe says how to tell whether the stage changed
# something: "score" compares the lexicographic score of its input and output candidate (the
# in-memory search stages; the engine adopts a candidate only if ``stage_is_better`` says so, see
# ``stage_applied`` in the row), "cpsat" does the same for the polisher's result dict, "board"
# compares the stored placements, "returns"/"truthy" read a teacher-map stage's return value
# (the TEACHER map changed, not the board), "time" does not judge (the stage is only timed).
STAGE_FUNCTIONS: tuple[tuple[str, str, str, str], ...] = (
    ("core.services.timetable_autoplace", "auto_place_scenario", "place", "time"),
    (
        "core.services.timetable_local_search_v2",
        "diagnostic_driven_local_search",
        "search",
        "score",
    ),
    ("core.services.timetable_local_search_chains", "chain_local_search", "chain", "score"),
    ("core.services.timetable_cpsat_polisher", "polish_scenario_with_cpsat", "cpsat", "cpsat"),
    # Optimise Current's exact seat stage (switch-guarded): in memory, it proves its own boards
    # and reports them in ``exact_stage``, so it is only timed here.
    ("core.services.timetable_exact_optimise", "run_exact_seat_stage", "exact_seats", "time"),
    (
        "core.services.timetable_optimizer_v2",
        "persist_section_states_to_scenario",
        "persist",
        "board",
    ),
    ("core.services.timetable_rooming", "assign_rooms_to_board", "rooming", "board"),
    (
        "core.services.timetable_required_sections",
        "reinstate_missing_required_sections",
        "reinstate_required",
        "board",
    ),
    (
        "core.services.timetable_required_sections",
        "maybe_reinstate_missing_required_sections",
        "reinstate_required",
        "board",
    ),
    (
        "core.services.timetable_instructor_cap_repair",
        "repair_instructor_daily_overloads",
        "cap_repair",
        "board",
    ),
    (
        "core.services.timetable_instructor_cap_repair",
        "repair_instructor_clashes",
        "clash_repair",
        "board",
    ),
    (
        "core.services.timetable_instructor_cap_repair",
        "repair_instructor_availability",
        "availability_repair",
        "board",
    ),
    (
        "core.services.timetable_instructor_compaction",
        "compact_instructor_schedules",
        "compaction",
        "board",
    ),
    (
        "core.services.timetable_secondary_recovery_runner",
        "run_secondary_recovery_for_scenario",
        "recovery",
        "board",
    ),
)
# Methods of the runner's teacher state: who teaches what, re-picked mid-run and at the end.
TEACHER_STAGES: tuple[tuple[str, str, str], ...] = (
    ("swap", "teacher_swap", "returns"),  # None = kept the map in force
    ("finish", "teacher_final", "truthy"),
)

# ── PHASE-3 HOOKS (docs/ENGLISH-ACCESS-DOR.md G and H.36) ──────────────────
# The English access repair pass, ``repair_english_access``, and the post-build pass for the
# writers outside the V2 optimiser, ``enforce_english_access_after_build``, are built in phase 3
# in the module named below, which does not exist yet. Until it does, neither hook imports
# anything: the module is looked up (:func:`existing_module`) and a missing one is skipped.
# Once phase 3 lands, the stage entry moves into STAGE_FUNCTIONS above (test_c5 then pins
# it) and PENDING_STAGE_FUNCTIONS goes; the scheduler path's call stays in :func:`_run_engine`.
ENGLISH_ACCESS_REPAIR_MODULE = "core.services.timetable_english_access_repair"
PENDING_STAGE_FUNCTIONS: tuple[tuple[str, str, str, str], ...] = (
    (ENGLISH_ACCESS_REPAIR_MODULE, "repair_english_access", "english_access_repair", "board"),
)


def existing_module(name: str) -> types.ModuleType | None:
    """The module ``name`` when it exists (imported on demand), else None. Never raises for a
    module that is not there, and never imports one that is not."""
    module = sys.modules.get(name)
    if module is not None:
        return module
    try:
        if importlib.util.find_spec(name) is None:
            return None
    except (ImportError, ValueError):
        return None
    return importlib.import_module(name)


_UNJUDGED = object()


class StageRecorder:
    """Time and judge each stage call while active; restore every patched function on exit.

    With ``exact`` each call of a stage whose probe is in :data:`EXACT_PROBES` also records the
    exact counts (:func:`exact_summary`, or ``{"error": ...}``) of the board it reads
    (``exact_before``) and the board it leaves (``exact_after``):

    * ``score`` (the search, the chain): ``sections_by_id``, which they change in place, so it
      is their input before the call and their output after it;
    * ``cpsat`` (the polish): ``current_sections``, after the call with the polisher's rebuilt
      ``improved_sections`` overlaid, as the optimiser overlays them (None: nothing adopted);
    * ``board`` (persist, rooming, the repairs, compaction, recovery): the stored board.

    Every board is proven with the scenario's students and tiers as :func:`measure_board`
    reads them, so a trace and the row's before and after measures count alike. Proofs run
    outside the stage's timed call, are cached by :func:`seat_digest` and the course tiers,
    and never reach the engine: a failed one is recorded, not raised. Their time is
    ``exact_seconds``.
    """

    def __init__(self, scenario_id: int, *, exact: bool = False) -> None:
        self.scenario_id = scenario_id
        self.exact = exact
        self.exact_seconds = 0.0
        self.calls: list[dict[str, Any]] = []
        self._active: str | None = None
        self._undo: list[Callable[[], None]] = []
        self._proven: dict[tuple[str, str | None], dict[str, Any]] = {}
        self._profiles: dict | None = None

    def __enter__(self) -> StageRecorder:
        try:
            for module_name, attribute, stage, probe in STAGE_FUNCTIONS:
                module = importlib.import_module(module_name)
                self._patch(module, attribute, stage, probe)
            for module_name, attribute, stage, probe in PENDING_STAGE_FUNCTIONS:
                pending = existing_module(module_name)  # a phase-3 stage, once it exists
                if pending is not None:
                    self._patch(pending, attribute, stage, probe)
            from core.services import timetable_v2_runner

            for method, stage, mode in TEACHER_STAGES:
                self._patch(timetable_v2_runner._RunTeachers, method, stage, mode)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *exc_info: object) -> None:
        while self._undo:
            self._undo.pop()()

    def _patch(self, owner: object, attribute: str, stage: str, probe: str) -> None:
        original = getattr(owner, attribute, None)
        if original is None:  # a renamed stage must show up as missing, not crash the run
            return
        wrapper = self._wrap(original, stage, probe)
        setattr(owner, attribute, wrapper)
        self._undo.append(lambda: setattr(owner, attribute, original))

    def _wrap(self, original: Callable, stage: str, probe: str) -> Callable:
        recorder = self

        @functools.wraps(original)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if recorder._active is not None:  # nested in a stage already being timed
                return original(*args, **kwargs)
            recorder._active = stage
            changed: bool | None = None
            seconds = 0.0
            digest: str | None = None
            exact: dict[str, Any] = {}
            proves = recorder.exact and probe in EXACT_PROBES
            try:
                before = recorder._probe(recorder._before, probe, args, kwargs)
                if proves:
                    exact["exact_before"] = recorder._prove(probe, args, kwargs, None)
                started = time.perf_counter()
                try:
                    out = original(*args, **kwargs)
                finally:
                    seconds = time.perf_counter() - started  # the stage itself, not the probes
                if before is not _UNJUDGED:
                    changed = recorder._probe(recorder._changed, probe, before, out)
                    changed = None if changed is _UNJUDGED else changed
                digest = recorder._probe(recorder._digest, probe, out)
                digest = None if digest is _UNJUDGED else digest
                if proves:
                    exact["exact_after"] = recorder._prove(probe, args, kwargs, out, after=True)
                return out
            finally:
                recorder._active = None
                recorder.calls.append(
                    {
                        "stage": stage,
                        "seconds": seconds,
                        "changed": changed,
                        "digest": digest,
                        **exact,
                    }
                )

        return wrapper

    def _prove(
        self, probe: str, args: tuple, kwargs: dict, out: Any, *, after: bool = False
    ) -> dict[str, Any]:
        """The exact counts of the board a stage reads, or (``after``) leaves. A proof that
        fails is ``{"error": ...}``; nothing here raises into the engine."""
        started = time.perf_counter()
        try:
            return self._exact_of(self._stage_board(probe, args, kwargs, out, after=after))
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"[:200]}
        finally:
            self.exact_seconds += time.perf_counter() - started

    def _stage_board(self, probe: str, args: tuple, kwargs: dict, out: Any, *, after: bool) -> list:
        if probe == "board":
            from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

            return build_section_states_for_scenario(self.scenario_id)
        if probe == "score":
            return list(_argument(args, kwargs, "sections_by_id", 1).values())
        if probe == "cpsat":
            board = {s.section_id: s for s in _argument(args, kwargs, "current_sections", 1)}
            if after and out is not None:
                board.update({s.section_id: s for s in out["improved_sections"]})
            return list(board.values())
        raise ValueError(f"no exact board for the {probe!r} probe")

    def _exact_of(self, sections: list) -> dict[str, Any]:
        profiles, tiers = self._inputs()
        key = (
            seat_digest(sections),
            None if tiers is None else digest_of(tuple(sorted(tiers.items()))),
        )
        proven = self._proven.get(key)
        if proven is None:
            from core.services.timetable_exact_seating import exact_seat_counts

            try:
                proven = exact_summary(exact_seat_counts(sections, profiles, tiers))
            except Exception as exc:  # cached too: the same board is never proven twice
                proven = {"error": f"{type(exc).__name__}: {exc}"[:200]}
            self._proven[key] = proven
        return dict(proven)

    def _inputs(self) -> tuple[dict, dict | None]:
        """The scenario's students and course tiers, read as :func:`measure_board` reads them.
        The students once per run (no stage changes them); the tiers for every proof, because
        a stage that places a missing section (``reinstate_required``) may add a course the
        map lacked, which would otherwise default to T1."""
        from core.services.timetable_flags import is_tiered_objective_enabled
        from core.services.timetable_optimizer_v2 import (
            build_course_tier_map_for_scenario,
            build_student_profiles_for_scenario,
        )

        if self._profiles is None:
            self._profiles = build_student_profiles_for_scenario(self.scenario_id)
        tiers = (
            build_course_tier_map_for_scenario(self.scenario_id)
            if is_tiered_objective_enabled()
            else None
        )
        return self._profiles, tiers

    @staticmethod
    def _probe(function: Callable, *args: Any) -> Any:
        """A probe that fails is "not judged"; it never reaches the engine."""
        try:
            return function(*args)
        except Exception:
            return _UNJUDGED

    def _before(self, probe: str, args: tuple, kwargs: dict) -> Any:
        if probe == "board":
            return board_slots(self.scenario_id)
        if probe == "score":
            candidate = kwargs.get("best_candidate", args[0] if args else None)
            return tuple(candidate.lexicographic_score) if candidate is not None else None
        if probe == "cpsat":
            current = kwargs.get("current_eval")
            return tuple(current.lexicographic_score) if current is not None else None
        return None

    def _digest(self, probe: str, out: Any) -> str | None:
        """What the stage left behind: the stored board, or the score it ended on."""
        if probe in ("board", "time"):
            return digest_of(board_slots(self.scenario_id))
        if probe == "score":
            return digest_of(tuple(out.lexicographic_score))
        if probe == "cpsat":
            return None if out is None else digest_of(tuple(out["eval"].lexicographic_score))
        if probe == "returns":
            return None if out is None else digest_of(_stable(out))
        return None

    def _changed(self, probe: str, before: Any, out: Any) -> bool | None:
        if probe == "board":
            return board_slots(self.scenario_id) != before
        if probe == "score":
            return before is not None and tuple(out.lexicographic_score) != before
        if probe == "cpsat":
            return (
                out is not None
                and before is not None
                and tuple(out["eval"].lexicographic_score) != before
            )
        if probe == "returns":
            return out is not None
        if probe == "truthy":
            return bool(out)
        return None

    def totals(self) -> dict[str, dict[str, Any]]:
        """Per stage: calls, seconds, whether it changed anything; with ``exact`` also its
        calls' exact verdicts (:data:`EXACT_VERDICTS`) and ``phantom``: the calls of a greedy
        judged search (score or cpsat probe) that changed its score while the exact key proves
        its board the same or worse (an unknown verdict is no phantom)."""
        greedy_judged = {s for _m, _a, s, probe in STAGE_FUNCTIONS if probe in ("score", "cpsat")}
        by_stage: dict[str, dict[str, Any]] = {}
        for call in self.calls:
            row = by_stage.setdefault(
                call["stage"], {"calls": 0, "seconds": 0.0, "changed_calls": 0, "judged": 0}
            )
            row["calls"] += 1
            row["seconds"] += call["seconds"]
            if call["changed"] is not None:
                row["judged"] += 1
                row["changed_calls"] += int(call["changed"])
            if "exact_before" in call:
                tally = row.setdefault("exact", {**dict.fromkeys(EXACT_VERDICTS, 0), "phantom": 0})
                verdict = exact_verdict(call["exact_before"], call.get("exact_after"))
                tally[verdict] += 1
                if call["stage"] in greedy_judged and call["changed"] and verdict in PHANTOM:
                    tally["phantom"] += 1
        for row in by_stage.values():
            row["seconds"] = round(row["seconds"], 3)
            # None: the stage is only timed (or never judged), not "changed nothing".
            row["changed"] = bool(row["changed_calls"]) if row["judged"] else None
        return by_stage


# ── one run ────────────────────────────────────────────────────────────────


def _outcome(result: dict) -> str:
    if "error" in result:
        return "error"
    action = (result.get("persist_result") or {}).get("action")
    return "rolled_back" if action == "rolled_back_safety_regression" else "kept"


def _result_fields(result: dict) -> dict[str, Any]:
    """What the run result dict says about the run, under the project's own keys."""
    regressions = (result.get("safety_regression") or {}).get("regressions") or []
    dropped = result.get("week_closure_dropped") or []
    second = result.get("second_try")
    recovery = result.get("secondary_recovery") or {}
    compaction = result.get("instructor_compaction") or {}
    fields = {
        "outcome": _outcome(result),
        "error": str(result["error"])[:300] if "error" in result else None,
        "blocking_reasons": [r.get("metric") for r in regressions],
        "stages_dropped": [d.get("stage") for d in dropped],
        # How each search ended (work budget / completed / wall-clock ceiling): a run a wall-clock
        # ceiling ended is one another run would not reproduce.
        "repeatable": (result.get("repeatability") or {}).get("repeatable"),
        "search_stops": (result.get("repeatability") or {}).get("searches"),
        "second_try": (
            {"kept": second.get("kept"), "second_outcome": second.get("second_outcome")}
            if isinstance(second, dict)
            else None
        ),
        "persist_action": (result.get("persist_result") or {}).get("action"),
        "engine_seconds": result.get("elapsed_seconds"),
        "reported_baseline_score": result.get("baseline_score"),
        "reported_final_score": result.get("final_score"),
        "candidate_final_score": result.get("candidate_final_score"),
        # The engine's own words. ``local_search_ran`` is True whenever the search ran, not when
        # it improved; chain and cpsat are True only when their result was adopted.
        "stage_applied": {
            "local_search_ran": result.get("local_search_applied"),
            "chain_adopted": result.get("chain_search_applied"),
            "cpsat_adopted": result.get("cpsat_polish_applied"),
            "recovery_applied": recovery.get("applied"),
            "compaction_relocations": len(compaction.get("relocations") or []),
            "search_undone_by_week_closure": "search_reverted_by_week_closure" in result,
        },
    }
    # The engine's own English access report and its repair pass's (phase 3), and the exact
    # seat stage's report (step 3, docs/EXACT-OPTIMISE-DOR.md 4.7), copied as they are, only
    # when the run reports them: a run that does not adds no key.
    for key in (*RESULT_ENGLISH_KEYS, *RESULT_EXACT_KEYS):
        if key in result:
            fields[key] = result[key]
    return fields


RESULT_ENGLISH_KEYS = (
    "english_access",
    "english_access_repair",
    "english_bundle_survey",
    "english_bundle_choice",
)
RESULT_EXACT_KEYS = ("exact_stage",)

#: The numbers a row reports as after - before. A mapping (per English course) is a mapping
#: of differences; a course missing on one side has no difference (None).
DELTA_KEYS = (
    "unresolved_students",
    "student_gap_minutes",
    "cross_board_conflicts",
    "hard_clashes",
    "required_sections_missing",
    "teacher_working_days",
    "teacher_idle_minutes",
    "teachers_on_five_days",
    *RULE_FIELDS,
    *EXACT_FIELDS,
    *EXACT_SPLIT_FIELDS,
    *ROOM_FIELDS,
)


def _delta(before: dict, after: dict, key: str) -> int | dict[str, int | None] | None:
    if before.get(key) is None or after.get(key) is None:
        return None
    if isinstance(after[key], dict) and isinstance(before[key], dict):
        return {
            name: (
                after[key][name] - before[key][name]
                if name in after[key] and name in before[key]
                else None
            )
            for name in sorted(set(before[key]) | set(after[key]))
        }
    return after[key] - before[key]


def _start_from_a_new_scaffold(scenario_id: int, action: str, options: dict[str, Any]) -> None:
    """Generate always begins on a freshly scaffolded scenario: budgets, no sections, no board.

    The classic engine starts from the cleared board; the newer engine builds its own sections,
    so the ones a saved scenario carries are removed (and with them their placements), and it
    is handed each course's weekly meetings from the budget, as the workspace hands them.
    """
    if action == "generate":
        from core.services.timetable_board_persistence import reset_scenario

        reset_scenario(scenario_id, keep_locked=False)
    elif action == "scheduler_generate":
        from core.models import TermSection
        from core.services.timetable_workspace import compute_scenario_budget

        options["meeting_patterns"] = {
            str(row["course_key"]): str(row.get("meeting_pattern") or "")
            for row in compute_scenario_budget(scenario_id)
            if row.get("course_key")
        }
        TermSection.objects.filter(scenario_id=scenario_id).delete()


def enforce_english_access_after_build(scenario_id: int, result: dict) -> dict:
    """PHASE-3 HOOK (docs/ENGLISH-ACCESS-DOR.md H.36): after the newer engine's build, the
    post-build English access pass, as ``planner_job_runner._execute_engine`` will run it.

    Until phase 3 adds ``enforce_english_access_after_build`` to
    :data:`ENGLISH_ACCESS_REPAIR_MODULE` this returns ``result`` untouched. With
    ``TIMETABLE_ENGLISH_ACCESS_RULE`` off it never looks: the rule-off path is the one before.
    """
    from core.services.timetable_flags import is_english_access_rule_enabled

    if not is_english_access_rule_enabled():
        return result
    module = existing_module(ENGLISH_ACCESS_REPAIR_MODULE)
    enforce = getattr(module, "enforce_english_access_after_build", None)
    if enforce is None:
        return result
    out = enforce(scenario_id, result)
    return out if isinstance(out, dict) else result  # it may attach its report in place


def _run_engine(scenario_id: int, action: str, seed: int, options: dict[str, Any]) -> dict:
    if action in COMPARISON_ACTIONS:
        from core.models import TimetableScenario
        from scheduler.bridge import build_into_scenario

        scenario = TimetableScenario.objects.get(pk=scenario_id)
        result = build_into_scenario(
            scenario_id,
            academic_year=str(scenario.academic_year),
            term=int(scenario.term),
            programs=list(scenario.programs or []),
            gender=str(scenario.gender),
            seconds=float(options["scheduler_seconds"]),
            runs=int(options["scheduler_runs"]),
            confirmation_seconds=float(options["scheduler_confirmation"]),
            seed=seed,
            meeting_patterns=options.get("meeting_patterns"),
        )
        return enforce_english_access_after_build(scenario_id, result)
    from core.services.timetable_v2_runner import run_v2_optimisation_guarded

    engine_options = {k: v for k, v in options.items() if k in DEFAULT_TUNING}
    return run_v2_optimisation_guarded(scenario_id, mode=_MODE[action], **engine_options)


def run_once(
    scenario_id: int,
    action: str,
    *,
    seed: int,
    tuning: dict[str, Any] | None = None,
    repeat: int = 1,
    stage_exact: bool = False,
) -> dict[str, Any]:
    """Run one action on one scenario, measure it, and roll everything back.

    ``generate`` clears the board first (a Generate always starts from an empty scenario); the
    ``before`` measurement is the board as it was stored. ``stage_exact``: prove each judged
    stage's input and output board too (:class:`StageRecorder`); the proofs run outside every
    stage and the engine never sees them, but ``wall_seconds`` includes their time
    (``stage_exact_seconds``).
    """
    from core.services.timetable_run_seed import seeded_timetable_run

    if action not in ALL_ACTIONS:
        raise ValueError(f"action must be one of {ALL_ACTIONS}, not {action!r}")
    options = {**DEFAULT_TUNING, **SCHEDULER_TUNING, **(tuning or {})}
    row: dict[str, Any] = {
        "scenario_id": scenario_id,
        "action": action,
        "repeat": repeat,
        "seed": seed,
        "flags": effective_flags(),
    }
    slots_before: frozenset[tuple] = frozenset()
    with contextlib.suppress(Exception):
        slots_before = board_slots(scenario_id)
    frozen: dict[str, Any] | None = None
    frozen_ids: list[str] = []
    times_before: dict[str, tuple] = {}
    try:
        with transaction.atomic():
            try:
                before = safe_measure(scenario_id)
                if action == "optimise_current":  # a build starts from an empty board
                    try:
                        frozen_ids, times_before = frozen_reading(scenario_id)
                    except Exception as exc:
                        frozen = {"error": f"{type(exc).__name__}: {exc}"[:300]}
                _start_from_a_new_scaffold(scenario_id, action, options)
                recorder = StageRecorder(scenario_id, exact=stage_exact)
                started = time.perf_counter()
                with recorder, seeded_timetable_run(seed):
                    try:
                        result = _run_engine(scenario_id, action, seed, options)
                    except Exception as exc:  # the runner reports engine errors; this is the rest
                        result = {"error": f"{type(exc).__name__}: {exc}"}
                wall = time.perf_counter() - started
                after = safe_measure(scenario_id)
                slots_after = board_slots(scenario_id)
                if action == "optimise_current" and frozen is None:
                    frozen = _frozen_moved(scenario_id, frozen_ids, times_before)
            finally:
                transaction.set_rollback(True)  # a benchmark never keeps what it did
    except Exception as exc:  # measurement failed outside the engine
        row.update(outcome="error", error=f"benchmark: {type(exc).__name__}: {exc}")
        return row
    totals = recorder.totals()
    staged = sum(t["seconds"] for t in totals.values())
    after_moves = _times(slots_after) - _times(slots_before)
    row.update(_result_fields(result))
    row.update(
        wall_seconds=round(wall, 3),
        stage_seconds={k: v["seconds"] for k, v in totals.items()},
        stage_changed={k: v["changed"] for k, v in totals.items()},
        stage_calls={k: v["calls"] for k, v in totals.items()},
        # Every stage call in order with what it left behind: the first call whose digest differs
        # between two runs is where they diverged. With stage_exact, each judged call's exact
        # counts before and after it too.
        stage_trace=[
            {
                "stage": c["stage"],
                "seconds": round(c["seconds"], 3),
                "digest": c["digest"],
                **{k: c[k] for k in ("exact_before", "exact_after") if k in c},
            }
            for c in recorder.calls
        ],
        board_digest=digest_of(slots_after),
        other_seconds=round(max(0.0, wall - staged - recorder.exact_seconds), 3),
        before=before,
        after=after,
        delta={key: _delta(before, after, key) for key in DELTA_KEYS},
        # Meetings that stand at a time they did not stand at before the run.
        meetings_moved=len(after_moves),
        board_changed=_times(slots_after) != _times(slots_before),
        rolled_back_to_saved_board=(
            None if row.get("error") else slots_before == board_slots(scenario_id)
        ),
        # Optimise Current only: the sections it may not move, and those it moved anyway.
        frozen=frozen,
    )
    if stage_exact:
        row["stage_exact_verdicts"] = {k: v["exact"] for k, v in totals.items() if "exact" in v}
        row["stage_exact_seconds"] = round(recorder.exact_seconds, 3)
    return row


# ── summary ────────────────────────────────────────────────────────────────

_SPREAD_KEYS = (
    "wall_seconds",
    "unresolved_students",
    "student_gap_minutes",
    "cross_board_conflicts",
    "hard_clashes",
    "required_sections_missing",
    "teacher_working_days",
    "teacher_idle_minutes",
    "teachers_on_five_days",
    "meetings_moved",
    *RULE_FIELDS,
    *EXACT_FIELDS,
    *EXACT_SPLIT_FIELDS,
    *ROOM_FIELDS,
)


def _flat(row: dict) -> dict[str, Any]:
    after = row.get("after") or {}
    return {
        **after,
        "wall_seconds": row.get("wall_seconds"),
        "meetings_moved": row.get("meetings_moved"),
    }


def _spread(values: list[float | int | None]) -> dict[str, Any] | None:
    numbers = [v for v in values if v is not None]
    if not numbers:
        return None
    return {
        "min": min(numbers),
        "median": statistics.median(numbers),
        "max": max(numbers),
        "n": len(numbers),
    }


def _spread_of(values: list[Any]) -> dict[str, Any] | None:
    """:func:`_spread` of numbers; of mappings (per English course), one spread per course."""
    present = [v for v in values if v is not None]
    if present and all(isinstance(v, dict) for v in present):
        names = sorted({name for v in present for name in v})
        return {name: _spread([v.get(name) for v in present]) for name in names}
    return _spread(values)


def summarise(rows: list[dict]) -> list[dict[str, Any]]:
    """One entry per (scenario, action): outcome counts and the min/median/max of each number."""
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        groups.setdefault((row["scenario_id"], row["action"]), []).append(row)

    # An errored run restored the board it started from: its numbers say nothing about the engine.
    def _ok(group: list[dict]) -> list[dict]:
        return [r for r in group if r.get("outcome") != "error"]

    summary = []
    for (scenario_id, action), group in groups.items():
        outcomes: dict[str, int] = {}
        for row in group:
            outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
        stage_names = sorted({s for row in group for s in row.get("stage_seconds", {})})
        stages = {}
        for name in stage_names:
            present = [row for row in group if name in row.get("stage_seconds", {})]
            judged = [
                row["stage_changed"][name]
                for row in present
                if row["stage_changed"].get(name) is not None
            ]
            stages[name] = {
                "seconds": _spread([row["stage_seconds"][name] for row in present]),
                "runs_present": len(present),
                "runs_changed": sum(1 for v in judged if v),
                "runs_judged": len(judged),
            }
            verdicts = [
                row["stage_exact_verdicts"][name]
                for row in group
                if name in (row.get("stage_exact_verdicts") or {})
            ]
            if verdicts:  # --stage-exact: every call's verdict, summed over the runs
                stages[name]["exact_calls"] = {
                    key: sum(tally.get(key, 0) for tally in verdicts)
                    for key in (*EXACT_VERDICTS, "phantom")
                }
        summary.append(
            {
                "scenario_id": scenario_id,
                "action": action,
                "runs": len(group),
                "outcomes": outcomes,
                "runs_with_stage_dropped": sum(1 for r in group if r.get("stages_dropped")),
                "runs_with_second_try": sum(1 for r in group if r.get("second_try")),
                "blocking_reasons": sorted(
                    {reason for r in group for reason in r.get("blocking_reasons") or [] if reason}
                ),
                "spread": {
                    key: _spread_of([_flat(r).get(key) for r in _ok(group)]) for key in _SPREAD_KEYS
                },
                "before": group[0].get("before"),
                "distinct_final_scores": len(
                    {
                        tuple((r.get("after") or {}).get("score") or ())
                        for r in _ok(group)
                        if (r.get("after") or {}).get("score")
                    }
                ),
                "stages": stages,
            }
        )
    return summary


# ── plain table ────────────────────────────────────────────────────────────


def _cell(value: object) -> str:
    return "-" if value is None else str(value)


def _total(value: object) -> object:
    """A per-course mapping as its total; anything else as it is."""
    return sum(v or 0 for v in value.values()) if isinstance(value, dict) else value


def _arrow(row: dict, key: str) -> str:
    before = _total((row.get("before") or {}).get(key))
    after = _total((row.get("after") or {}).get(key))
    return f"{_cell(before)}>{_cell(after)}"


def render_table(rows: list[dict]) -> str:
    """One line per run; ``a>b`` is the stored board before the run > after it.

    The columns up to ``wall_s`` are the ones the table always had, in the same places; the
    rule columns come after them (a reader of the old columns reads the same positions):
    ``overload``/``avail``: teacher daily overloads and teaching-time rule violations;
    ``V``/``B``/``E_time``: English access violations, blocked students and seating losses;
    ``eng_unres``/``eng_short``: English students unseated and English capacity short, summed
    over the English courses (per course in the JSON); ``x_risk``/``x_req``/``x_total``:
    high-risk students, required and all unseated requests in the best seating the board allows;
    ``x_t1``/``x_t2o``/``x_flex``: its T1, T2-over-tolerance and flexible requests;
    ``no_room``/``room_short``: the panel's meetings with no room and with any room shortage.
    """
    header = (
        *TABLE_COLUMNS,
        *TABLE_RULE_COLUMNS,
        *TABLE_EXACT_COLUMNS,
        *TABLE_SPLIT_AND_ROOM_COLUMNS,
    )
    lines = [header]
    for row in rows:
        second = row.get("second_try")
        lines.append(
            (
                str(row["scenario_id"]),
                row["action"],
                str(row["repeat"]),
                row["outcome"]
                + (
                    f" [{','.join(row['blocking_reasons'])}]" if row.get("blocking_reasons") else ""
                ),
                _arrow(row, "unresolved_students"),
                _arrow(row, "student_gap_minutes"),
                _arrow(row, "cross_board_conflicts"),
                _arrow(row, "hard_clashes"),
                _arrow(row, "required_sections_missing"),
                _arrow(row, "teacher_working_days"),
                _arrow(row, "teacher_idle_minutes"),
                _arrow(row, "teachers_on_five_days"),
                _cell(row.get("meetings_moved")),
                ",".join(row.get("stages_dropped") or []) or "-",
                (second["kept"] + "/" + str(second["second_outcome"])) if second else "-",
                _cell(row.get("wall_seconds")),
                *(_arrow(row, key) for key in RULE_FIELD_COLUMNS),
                *(_arrow(row, key) for key in EXACT_FIELD_COLUMNS),
                *(_arrow(row, key) for key in SPLIT_AND_ROOM_COLUMNS),
            )
        )
    return _columns(lines)


#: The table's columns as they always were (``wall_s`` last); the rule columns follow them.
TABLE_COLUMNS = (
    "scn",
    "action",
    "rep",
    "outcome",
    "unres",
    "gap_min",
    "xboard",
    "clash",
    "missing",
    "t_days",
    "t_idle",
    "t_5day",
    "moved",
    "dropped",
    "2nd",
    "wall_s",
)
#: The rule fields' columns, each ``before>after`` of the measured field it names.
RULE_FIELD_COLUMNS = {
    "instructor_overloads": "overload",
    "availability_violations": "avail",
    "english_access_violations": "V",
    "english_blocked_students": "B",
    "english_time_unseated": "E_time",
    "english_unresolved_by_course": "eng_unres",
    "english_capacity_short": "eng_short",
}
TABLE_RULE_COLUMNS = tuple(RULE_FIELD_COLUMNS.values())
#: The proven-best seat counts' columns, after the rule columns.
EXACT_FIELD_COLUMNS = {
    "exact_high_risk": "x_risk",
    "exact_required": "x_req",
    "exact_total": "x_total",
}
TABLE_EXACT_COLUMNS = tuple(EXACT_FIELD_COLUMNS.values())
#: The exact key's split and the panel's room counts, after the exact columns.
SPLIT_AND_ROOM_COLUMNS = {
    "exact_t1": "x_t1",
    "exact_t2_over": "x_t2o",
    "exact_flexible": "x_flex",
    "room_missing": "no_room",
    "room_shortages": "room_short",
}
TABLE_SPLIT_AND_ROOM_COLUMNS = tuple(SPLIT_AND_ROOM_COLUMNS.values())


def render_stage_table(summary: list[dict]) -> str:
    """One line per stage. With ``--stage-exact`` runs, a last column ``exact b/s/w/?/ph``:
    the stage's calls whose output board the exact key calls better, the same, worse or could
    not judge, and its phantoms (a greedy-judged search that changed its score while the exact
    key proves its board the same or worse)."""
    exact = any("exact_calls" in s for entry in summary for s in entry["stages"].values())
    head = ("scn", "action", "stage", "runs", "sec_median", "sec_max", "changed")
    lines = [(*head, "exact b/s/w/?/ph") if exact else head]
    for entry in summary:
        for name, stage in entry["stages"].items():
            seconds = stage["seconds"] or {}
            judged = stage["runs_judged"]
            line = (
                str(entry["scenario_id"]),
                entry["action"],
                name,
                str(stage["runs_present"]),
                _cell(seconds.get("median")),
                _cell(seconds.get("max")),
                f"{stage['runs_changed']}/{judged}" if judged else "(timed only)",
            )
            if exact:
                calls = stage.get("exact_calls")
                line = (
                    *line,
                    "/".join(str(calls[k]) for k in (*EXACT_VERDICTS, "phantom")) if calls else "-",
                )
            lines.append(line)
    return _columns(lines)


def _columns(lines: list[tuple[str, ...]]) -> str:
    widths = [max(len(line[i]) for line in lines) for i in range(len(lines[0]))]
    return "\n".join(
        "  ".join(cell.ljust(w) for cell, w in zip(line, widths, strict=False)).rstrip()
        for line in lines
    )


@contextlib.contextmanager
def flag_scope(flags: dict[str, Any]) -> Iterator[None]:
    """Apply settings for the duration of the benchmark (the engine reads them live)."""
    from django.test.utils import override_settings

    with override_settings(**flags):
        yield
