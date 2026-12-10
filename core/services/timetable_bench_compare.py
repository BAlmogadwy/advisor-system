"""The step-3 pass bar over ``bench_timetable`` JSON results (docs/EXACT-OPTIMISE-DOR.md §7).

``bench_timetable --compare --arm-a A.json ... --arm-b B.json ...`` reads every row of every
file, pairs the two arms' runs by (scenario, action, seed) and decides each item of the bar in
code, so the bar cannot drift from the DoR:

1. proven gain: an exact one-sided sign test on the exact key, net-better scenarios;
2. the stage keeps every rule in every B run (from its ``exact_stage`` report);
3. no rule regression at the end of a run; rollbacks, drops and second tries per scenario;
4. the panel's numbers are not worse (greedy required block, unroomed meetings);
5. stage time within its ceiling, clean stops, one repeated seed on one board;
6. every run counts: the bar's run set exactly (§7: 663/665/666/669, seeds 1-12), no error,
   proven exact counts before and after, every run paired, both arms started from one board,
   from one clean build and one tuning, whose settings differ only in the switch.

Reported beside the bar, never judged: the line on required seats and the gains table, at-risk
and required (T1 + T2 over) seats apart, and the price per required seat (decision O10).

Arm A is today's optimiser: its runs carry no stage report. Arm B is the same build with
``TIMETABLE_EXACT_OPTIMISE`` on: each of its runs carries the stage's report, of which the bar
reads :data:`STAGE_REPORT_KEYS` (PR-B's stage must write them). With ``--arm-a`` alone it
reports one arm: the table, the headroom the bar needs on the set, and the per-stage exact
verdicts of ``--stage-exact`` runs (the baseline PR-A measures).

Measurement only: this module reads JSON files and nothing else.
"""

from __future__ import annotations

import glob
import json
import math
import statistics
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

#: The exact key, compared field by field in rank order: lower is better.
EXACT_KEY_FIELDS = ("exact_high_risk", "exact_t1", "exact_t2_over")
#: The significance level of every sign test of the bar.
ALPHA = 0.05
#: The switch that tells the two arms apart.
SWITCH = "TIMETABLE_EXACT_OPTIMISE"
#: Stops that end the stage without a wall-clock ceiling (item 5).
CLEAN_STOPS = frozenset({"converged", "incomplete", "move_limit", "work_limit"})
#: Stops that fail the bar outright (item 2).
FAILED_STOPS = frozenset({"error", "dropped_at_boundary"})
#: The runner's student gate (``optimiser_student_outcome_regression``): its metrics in the
#: tiered and the legacy layout.
STUDENT_GATE_METRICS = frozenset(
    {
        "highrisk_unresolved",
        "time_clashes",
        "t1_unresolved",
        "t2_over_tolerance",
        "tier_a_unresolved",
        "unresolved_students",
        "unassigned_courses",
    }
)
#: Item 3: a run "ends above its own stored board" on one of these when after > before.
RULE_REGRESSION_FIELDS = (
    "hard_clashes",
    "required_sections_missing",
    "instructor_overloads",
    "availability_violations",
    "english_access_violations",
    "teachers_on_five_days",
)
#: Item 2: the rule counts of the stage's input and output boards, in ``rules_before`` and
#: ``rules_after`` of its report: English V, overloads, teaching-time violations, day-off
#: breaches and five-day teachers. None of them may rise.
STAGE_RULE_KEYS = (
    "english_v",
    "overloads",
    "availability",
    "day_off_breaches",
    "five_day_teachers",
)
#: What the bar reads of a B run's ``exact_stage`` report (``docs/EXACT-OPTIMISE-DOR.md``
#: §4.7, whose last list PR-A added): whether it ran, how it stopped, its own seconds and its
#: ceiling, the moves taken (``{"section": id, ...}``), and the greedy 9-tuple and rule counts
#: of its input and output boards. A stage that did not run (``ran`` false) may leave the
#: greedy and rule pairs None, and must have taken no move.
STAGE_REPORT_KEYS = (
    "ran",
    "stop",
    "seconds",
    "ceiling_seconds",
    "moves",
    "greedy_before",
    "greedy_after",
    "rules_before",
    "rules_after",
)

#: The bar's run set (§7): Optimise Current on these scenarios, each with these seeds. A
#: comparison that leaves a run out, or adds one, fails item 6; changing the set is a change
#: to the bar, made here and in the DoR together.
BAR_SCENARIOS = (663, 665, 666, 669)
BAR_SEEDS = tuple(range(1, 13))
BAR_ACTION = "optimise_current"
#: The JSON meta both arms must share (besides the build and the settings): the bench's own
#: tuning (iterations, CP-SAT and chain switches, scheduler budgets), --stage-exact (its
#: proofs add wall time) and the Python version.
SHARED_META = ("tuning", "stage_exact", "python")

Row = dict[str, Any]
Key = tuple[Any, Any, Any]


# ── reading ────────────────────────────────────────────────────────────────


def expand(paths: Iterable[str]) -> list[str]:
    """The files named, a glob pattern expanded in name order (PowerShell does not expand
    them); a pattern that matches nothing is an error, never an empty arm, and so is a file
    named twice (its runs would count twice). An existing file is taken as named, even if
    its name holds a glob character."""
    out: list[str] = []
    seen: set[Path] = set()
    for path in paths:
        if any(ch in path for ch in "*?[") and not Path(path).exists():
            found = sorted(glob.glob(path))
            if not found:
                raise ValueError(f"{path!r} matches no file")
        else:
            found = [path]
        for name in found:
            resolved = Path(name).resolve()
            if resolved in seen:
                raise ValueError(f"{name!r} is named twice")
            seen.add(resolved)
            out.append(name)
    return out


def bar_keys(scenarios: Iterable[Any] = BAR_SCENARIOS, seeds: Iterable[Any] = BAR_SEEDS) -> set:
    """The (scenario, action, seed) keys of the bar's run set."""
    return {(scenario, BAR_ACTION, seed) for scenario in scenarios for seed in seeds}


def load_arm(paths: Iterable[str]) -> tuple[list[Row], list[dict[str, Any]]]:
    """Every row of every file, in file order (each tagged with its file), and each file's meta."""
    rows: list[Row] = []
    metas: list[dict[str, Any]] = []
    for path in expand(paths):
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
            raise ValueError(f"{path}: not a bench_timetable --json result")
        metas.append({**(payload.get("meta") or {}), "file": str(path)})
        rows.extend({**row, "_file": str(path)} for row in payload["rows"])
    return rows, metas


def key_of(row: Row) -> Key:
    return (row.get("scenario_id"), row.get("action"), row.get("seed"))


def by_key(rows: Iterable[Row]) -> dict[Key, list[Row]]:
    out: dict[Key, list[Row]] = {}
    for row in rows:
        out.setdefault(key_of(row), []).append(row)
    return out


def _label(row: Row) -> str:
    return f"scenario {row.get('scenario_id')} seed {row.get('seed')} rep {row.get('repeat')}"


# ── the numbers ────────────────────────────────────────────────────────────


def exact_key(measure: dict[str, Any] | None) -> tuple[int, ...] | None:
    if not isinstance(measure, dict):
        return None
    values = [measure.get(field) for field in EXACT_KEY_FIELDS]
    return None if any(v is None for v in values) else tuple(values)


def greedy_block(measure: dict[str, Any] | None) -> tuple[int, ...] | None:
    """The panel's greedy required block: score positions 0 (at-risk), 2 (T1), 3 (T2 over),
    compared in that order."""
    score = (measure or {}).get("score")
    if not isinstance(score, list) or len(score) < 4:
        return None
    return (score[0], score[2], score[3])


def sign_test_p(wins: int, losses: int) -> float:
    """One-sided exact sign test: the chance of at least ``wins`` wins in ``wins + losses``
    fair coin tosses (ties are left out before). 1.0 when there is nothing to test."""
    n = wins + losses
    if n == 0:
        return 1.0
    return sum(math.comb(n, k) for k in range(wins, n + 1)) / 2**n


def _order(a: Any, b: Any) -> str | None:
    """B's value against A's: "better" (lower), "worse", "tie", None when either is unread."""
    if a is None or b is None:
        return None
    return "better" if b < a else "worse" if b > a else "tie"


def _student_gate(row: Row) -> bool:
    return row.get("outcome") == "rolled_back" and any(
        reason in STUDENT_GATE_METRICS for reason in row.get("blocking_reasons") or []
    )


def _rose(row: Row, field: str) -> bool | None:
    before = (row.get("before") or {}).get(field)
    after = (row.get("after") or {}).get(field)
    if before is None or after is None:
        return None
    return after > before


def _spread(values: list[Any]) -> dict[str, Any] | None:
    numbers = [v for v in values if isinstance(v, int | float) and not isinstance(v, bool)]
    if not numbers:
        return None
    return {
        "median": statistics.median(numbers),
        "min": min(numbers),
        "max": max(numbers),
        "n": len(numbers),
    }


def _after(field: str) -> Callable[[Row], Any]:
    return lambda row: (row.get("after") or {}).get(field)


def _score_at(index: int) -> Callable[[Row], Any]:
    def read(row: Row) -> Any:
        score = (row.get("after") or {}).get("score")
        return score[index] if isinstance(score, list) and len(score) > index else None

    return read


#: The table's rows (§7 "Score"): label and how to read it off a run, as median [min-max].
TABLE_FIELDS: tuple[tuple[str, Callable[[Row], Any]], ...] = (
    ("exact at-risk", _after("exact_high_risk")),
    ("exact T1", _after("exact_t1")),
    ("exact T2 over", _after("exact_t2_over")),
    ("exact required", _after("exact_required")),
    ("exact flexible", _after("exact_flexible")),
    ("exact total", _after("exact_total")),
    ("greedy unresolved students", _after("unresolved_students")),
    ("greedy at-risk (0)", _score_at(0)),
    ("greedy T1 (2)", _score_at(2)),
    ("greedy T2 over (3)", _score_at(3)),
    ("hard clashes", _after("hard_clashes")),
    ("required sections missing", _after("required_sections_missing")),
    ("teacher overloads", _after("instructor_overloads")),
    ("teaching-time violations", _after("availability_violations")),
    ("English V", _after("english_access_violations")),
    ("five-day teachers", _after("teachers_on_five_days")),
    ("student gap minutes", _after("student_gap_minutes")),
    ("teacher working days", _after("teacher_working_days")),
    ("teacher idle minutes", _after("teacher_idle_minutes")),
    ("unroomed meetings", _after("room_missing")),
    ("room shortages", _after("room_shortages")),
    ("wall seconds", lambda row: row.get("wall_seconds")),
)


def table(arms: dict[str, list[Row]]) -> dict[Any, dict[str, dict[str, Any]]]:
    """``{scenario: {label: {arm: spread}}}`` over each arm's runs of the scenario."""
    scenarios = sorted({row.get("scenario_id") for rows in arms.values() for row in rows}, key=repr)
    return {
        scenario: {
            label: {
                arm: _spread([read(r) for r in rows if r.get("scenario_id") == scenario])
                for arm, rows in arms.items()
            }
            for label, read in TABLE_FIELDS
        }
        for scenario in scenarios
    }


# ── the bar ────────────────────────────────────────────────────────────────


def _result(failures: list[str], **details: Any) -> dict[str, Any]:
    return {"passed": not failures, "failures": failures, **details}


def proven_gain(pairs: list[tuple[Key, Row, Row]]) -> dict[str, Any]:
    """Item 1: B's exact key beats A's in significantly more pairs than it loses (p <= ALPHA),
    B is net-better on at least 2 scenarios and net-worse on none; all ties fail."""
    per_scenario: dict[Any, dict[str, int]] = {}
    for key, a, b in pairs:
        tally = per_scenario.setdefault(key[0], {"better": 0, "worse": 0, "tie": 0, "unread": 0})
        verdict = _order(exact_key(a.get("after")), exact_key(b.get("after")))
        tally[verdict or "unread"] += 1
    better = sum(t["better"] for t in per_scenario.values())
    worse = sum(t["worse"] for t in per_scenario.values())
    p = sign_test_p(better, worse)
    net_better = sorted((s for s, t in per_scenario.items() if t["better"] > t["worse"]), key=repr)
    net_worse = sorted((s for s, t in per_scenario.items() if t["worse"] > t["better"]), key=repr)
    failures = []
    if better + worse == 0:
        failures.append("every pair ties: no gain")
    elif p > ALPHA:
        failures.append(f"sign test p = {p:.4f} > {ALPHA} ({better} better, {worse} worse)")
    if len(net_better) < 2:
        failures.append(f"net-better on {len(net_better)} scenario(s); the bar needs 2")
    if net_worse:
        failures.append(f"more B-worse than B-better pairs on scenario(s) {net_worse}")
    return _result(
        failures, better=better, worse=worse, p=p, net_better=net_better, per_scenario=per_scenario
    )


def stage_keeps_rules(arm_b: list[Row], a_by: dict[Key, list[Row]]) -> dict[str, Any]:
    """Item 2, on every B run: the stage report says it never raised a greedy position 0-3 or a
    rule count of STAGE_RULE_KEYS, never moved a frozen section (its moves against the bench's
    record of the frozen sections, and the bench's record of those that moved against A's run
    of the same seed), never ended on a failed stop; and no B run was rolled back by the
    student gate where A's run of the same seed was not."""
    failures: list[str] = []
    for row in arm_b:
        label = _label(row)
        report = row.get("exact_stage")
        if not isinstance(report, dict):
            failures.append(f"{label}: no stage report")
            continue
        missing = [k for k in STAGE_REPORT_KEYS if k not in report]
        if missing:
            failures.append(f"{label}: the stage report lacks {missing}")
            continue
        if report["stop"] in FAILED_STOPS:
            failures.append(f"{label}: the stage ended on {report['stop']}")
        moves = report["moves"] or []
        if report["ran"]:
            failures.extend(f"{label}: {msg}" for msg in _stage_rule_rises(report))
        elif moves:
            failures.append(f"{label}: a stage that did not run took {len(moves)} move(s)")
        twin = a_by.get(key_of(row), [])[:1]
        frozen = row.get("frozen") or {}
        if not isinstance(frozen.get("sections"), list) or not isinstance(
            frozen.get("moved"), list
        ):
            failures.append(f"{label}: the frozen sections were not read")
        else:
            moved = sorted({str(m.get("section")) for m in moves} & set(frozen["sections"]))
            if moved:
                failures.append(f"{label}: the stage moved frozen section(s) {moved}")
            # The bench's own record (the board before and after the run), whatever the stage
            # reports: a frozen section that moved in B's run but not in A's of the same seed.
            twin_moved = {str(s) for a in twin for s in (a.get("frozen") or {}).get("moved") or []}
            extra = sorted({str(s) for s in frozen["moved"]} - twin_moved)
            if extra:
                failures.append(f"{label}: frozen section(s) {extra} moved; A's run moved none")
        if _student_gate(row) and not any(_student_gate(a) for a in twin):
            failures.append(f"{label}: rolled back by the student gate where A's run was not")
    return _result(failures, runs=len(arm_b))


def _stage_rule_rises(report: dict[str, Any]) -> list[str]:
    out = []
    before, after = report["greedy_before"], report["greedy_after"]
    readable = isinstance(before, list) and isinstance(after, list)
    if not (readable and len(before) >= 4 and len(after) >= 4):
        out.append("the stage's greedy scores are unread")
    else:
        raised = [i for i in range(4) if after[i] > before[i]]
        if raised:
            out.append(f"the stage raised greedy position(s) {raised}")
    rules_before, rules_after = report["rules_before"] or {}, report["rules_after"] or {}
    for name in STAGE_RULE_KEYS:
        old, new = rules_before.get(name), rules_after.get(name)
        if old is None or new is None:
            out.append(f"the stage's {name} is unread")
        elif new > old:
            out.append(f"the stage raised {name} {old} -> {new}")
    return out


def no_rule_regression(pairs: list[tuple[Key, Row, Row]]) -> dict[str, Any]:
    """Item 3: for each RULE_REGRESSION_FIELDS count, B's runs ending above their own stored
    board are no more than A's (an unread B value counts as a rise, an unread A one does not);
    per scenario B's rollbacks, week-closure drops and second tries are each <= A's."""
    rises: dict[str, dict[str, int]] = {f: {"A": 0, "B": 0} for f in RULE_REGRESSION_FIELDS}
    for _key, a, b in pairs:
        for field in RULE_REGRESSION_FIELDS:
            rises[field]["A"] += int(bool(_rose(a, field)))
            rose = _rose(b, field)
            rises[field]["B"] += int(rose is None or rose)
    failures = [
        f"{field}: {n['B']} B runs ended above their stored board, A {n['A']}"
        for field, n in rises.items()
        if n["B"] > n["A"]
    ]
    events: dict[str, Callable[[Row], bool]] = {
        "rollbacks": lambda r: r.get("outcome") == "rolled_back",
        "week-closure drops": lambda r: bool(r.get("stages_dropped")),
        "second tries": lambda r: bool(r.get("second_try")),
    }
    per_scenario: dict[Any, dict[str, dict[str, int]]] = {}
    for key, a, b in pairs:
        counts = per_scenario.setdefault(key[0], {name: {"A": 0, "B": 0} for name in events})
        for name, happened in events.items():
            counts[name]["A"] += int(happened(a))
            counts[name]["B"] += int(happened(b))
    for scenario, counts in sorted(per_scenario.items(), key=lambda item: repr(item[0])):
        failures.extend(
            f"scenario {scenario}: {n['B']} B {name}, A {n['A']}"
            for name, n in counts.items()
            if n["B"] > n["A"]
        )
    return _result(failures, rises=rises, per_scenario=per_scenario)


def panel_not_worse(pairs: list[tuple[Key, Row, Row]]) -> dict[str, Any]:
    """Item 4: one-sided sign tests on the greedy required block and on unroomed meetings
    must not find B worse at p <= ALPHA. An unread pair fails: the test cannot be made."""
    reads: dict[str, Callable[[Row], Any]] = {
        "greedy required block": lambda r: greedy_block(r.get("after")),
        "unroomed meetings": _after("room_missing"),
    }
    failures: list[str] = []
    tests: dict[str, dict[str, Any]] = {}
    for name, read in reads.items():
        tally = {"better": 0, "worse": 0, "tie": 0, "unread": 0}
        for _key, a, b in pairs:
            tally[_order(read(a), read(b)) or "unread"] += 1
        p = sign_test_p(tally["worse"], tally["better"])
        tests[name] = {**tally, "p_worse": p}
        if tally["worse"] + tally["better"] and p <= ALPHA:
            failures.append(f"{name}: B worse ({tally['worse']} vs {tally['better']}), p = {p:.4f}")
        if tally["unread"]:
            failures.append(f"{name}: {tally['unread']} pair(s) unread")
    return _result(failures, tests=tests)


def time_and_repeatability(
    arm_b: list[Row], b_by: dict[Key, list[Row]], pairs: list[tuple[Key, Row, Row]]
) -> dict[str, Any]:
    """Item 5: every B run's stage seconds within its ceiling; per scenario at least 11 of
    every 12 paired B runs stop cleanly (CLEAN_STOPS); a B seed run twice, every repeat on one
    board digest. B's wall time minus A's is reported, not judged."""
    failures: list[str] = []
    for row in arm_b:
        report = row.get("exact_stage") or {}
        seconds, ceiling = report.get("seconds"), report.get("ceiling_seconds")
        if seconds is None or ceiling is None:
            failures.append(f"{_label(row)}: the stage's time or ceiling is unread")
        elif seconds > ceiling:
            failures.append(f"{_label(row)}: the stage took {seconds}s, over its {ceiling}s")
    clean: dict[Any, dict[str, int]] = {}
    for key, _a, b in pairs:
        tally = clean.setdefault(key[0], {"clean": 0, "runs": 0})
        tally["runs"] += 1
        tally["clean"] += int((b.get("exact_stage") or {}).get("stop") in CLEAN_STOPS)
    for scenario, tally in sorted(clean.items(), key=lambda item: repr(item[0])):
        need = tally["runs"] - tally["runs"] // 12  # 11 of 12
        if tally["clean"] < need:
            failures.append(
                f"scenario {scenario}: {tally['clean']} of {tally['runs']} B runs stopped"
                f" cleanly; the bar needs {need}"
            )
    repeats = {key: rows for key, rows in b_by.items() if len(rows) > 1}
    if not repeats:
        failures.append("no B seed was run twice")
    for key, rows in sorted(repeats.items(), key=lambda item: repr(item[0])):
        digests = {row.get("board_digest") for row in rows}
        if len(digests) != 1 or None in digests:
            failures.append(f"{key}: {len(rows)} runs of one seed ended on {len(digests)} boards")
    walls = [
        b["wall_seconds"] - a["wall_seconds"]
        for _key, a, b in pairs
        if a.get("wall_seconds") is not None and b.get("wall_seconds") is not None
    ]
    wall = {"median": statistics.median(walls), "max": max(walls)} if walls else None
    return _result(failures, clean=clean, repeated_seeds=len(repeats), wall_b_minus_a=wall)


def every_run_counts(
    arms: dict[str, list[Row]],
    metas: dict[str, list[dict[str, Any]]],
    pairs: list[tuple[Key, Row, Row]],
    expected: set,
) -> dict[str, Any]:
    """Item 6: the runs are the bar's set, no more and no fewer; every run of both arms
    (repeats too) is an Optimise Current run without an error outcome, with proven exact
    counts before and after; every (scenario, action, seed) is in both arms, once in A; arm A
    carries no stage report; each pair started from one board; every file ran production
    flags on one clean build with one tuning, the arms' settings differing only in the switch
    (off in A, on in B)."""
    failures: list[str] = []
    for arm, rows in arms.items():
        for row in rows:
            label = f"{arm} {_label(row)}"
            if row.get("action") != "optimise_current":
                failures.append(f"{label}: a {row.get('action')} run, not Optimise Current")
            if row.get("outcome") == "error" or row.get("error"):
                failures.append(f"{label}: error {str(row.get('error'))[:120]}")
            for side in ("before", "after"):
                if exact_key(row.get(side)) is None:
                    failures.append(f"{label}: exact counts {side} the run not proven")
            if arm == "A" and "exact_stage" in row:
                failures.append(f"{label}: carries a stage report; arm A is today's optimiser")
    keys = {arm: set(by_key(rows)) for arm, rows in arms.items()}
    for key in sorted(keys["A"] ^ keys["B"], key=repr):
        failures.append(f"{key}: run in one arm only")
    present = keys["A"] | keys["B"]
    for key in sorted(expected - present, key=repr):
        failures.append(f"{key}: in the bar's set, run in neither arm")
    for key in sorted(present - expected, key=repr):
        failures.append(f"{key}: not in the bar's set")
    for key, rows in sorted(by_key(arms["A"]).items(), key=lambda item: repr(item[0])):
        if len(rows) > 1:
            failures.append(f"{key}: run {len(rows)} times in arm A, which runs each seed once")
    for key, a, b in pairs:
        start_a = ((a.get("before") or {}).get("score"), exact_key(a.get("before")))
        start_b = ((b.get("before") or {}).get("score"), exact_key(b.get("before")))
        if None not in start_a and None not in start_b and start_a != start_b:
            failures.append(f"{key}: the arms did not start from one board")
    every = [meta for arm_metas in metas.values() for meta in arm_metas]
    commits = {(meta.get("build") or {}).get("commit") for meta in every}
    if len(commits) != 1 or None in commits:
        failures.append(f"the runs are not from one build: {sorted(commits, key=repr)}")
    unclean = [
        meta.get("file") for meta in every if (meta.get("build") or {}).get("dirty") is not False
    ]
    if unclean:
        failures.append(f"not a clean build (dirty, or git could not say): {unclean}")
    for name in SHARED_META:
        values = {json.dumps(meta.get(name), sort_keys=True, default=str) for meta in every}
        if len(values) != 1:
            failures.append(f"the files differ in {name}: {sorted(values)}")
    for meta in every:
        if meta.get("flags_mode") != "production":
            failures.append(f"{meta.get('file')}: flags {meta.get('flags_mode')!r}, not production")
    settings = {
        arm: [dict(m.get("effective_settings") or {}) for m in arm_metas]
        for arm, arm_metas in metas.items()
    }
    if any(bool(s.get(SWITCH)) for s in settings["A"]):
        failures.append(f"arm A ran with {SWITCH} on")
    if not all(s.get(SWITCH) is True for s in settings["B"]):
        failures.append(f"arm B did not run with {SWITCH} on in every file")
    others = {
        json.dumps({k: v for k, v in s.items() if k != SWITCH}, sort_keys=True, default=str)
        for arm_settings in settings.values()
        for s in arm_settings
    }
    if len(others) != 1:
        failures.append(f"the files differ in {len(others)} ways beyond {SWITCH}")
    return _result(failures, runs={arm: len(rows) for arm, rows in arms.items()})


def price_per_seat(pairs: list[tuple[Key, Row, Row]]) -> dict[str, Any] | None:
    """Decision O10, reported, not judged: over the pairs where B proves fewer required misses,
    the student gap and teacher idle minutes B added per required seat it gained; None when B
    gained no required seat in any pair. Each price reads only the pairs that measure it and
    says over how many seats (``gap_seats``, ``idle_seats``). A board with no teacher assigned
    (no teacher working days) has 0 idle minutes that measure nothing, so its pairs stay out
    of the idle price, never out of the seats."""
    gained = []
    for _key, a, b in pairs:
        ra, rb = _after("exact_required")(a), _after("exact_required")(b)
        if ra is None or rb is None or rb >= ra:
            continue
        teachers = _has_teachers(a) or _has_teachers(b)
        idle = _added(a, b, "teacher_idle_minutes") if teachers else None
        gained.append((ra - rb, _added(a, b, "student_gap_minutes"), idle))
    if not gained:
        return None
    out: dict[str, Any] = {"pairs": len(gained), "seats": sum(g[0] for g in gained)}
    for name, index in (("gap", 1), ("idle", 2)):
        measured = [(g[0], g[index]) for g in gained if g[index] is not None]
        seats = sum(s for s, _added_minutes in measured)
        out[f"{name}_seats"] = seats
        out[f"{name}_minutes_per_seat_median"] = (
            statistics.median(added / s for s, added in measured) if measured else None
        )
        out[f"{name}_minutes_per_seat_pooled"] = (
            sum(added for _s, added in measured) / seats if measured else None
        )
    return out


def _added(a: Row, b: Row, field: str) -> Any:
    """B's after-value of ``field`` minus A's; None when either is unread."""
    va, vb = _after(field)(a), _after(field)(b)
    return None if va is None or vb is None else vb - va


def _has_teachers(row: Row) -> bool:
    days = _after("teacher_working_days")(row)
    return isinstance(days, int | float) and not isinstance(days, bool) and days > 0


#: The gains table (§7, "What the bar decides"), reported, not judged: per scenario, the
#: students A leaves unseated that B seats, by the exact count. At-risk and required (T1 + T2
#: over) stand in separate columns, so at-risk seats never read as required ones; flexible
#: seats stand beside them, because the key never weighs them.
GAIN_FIELDS = (
    ("at-risk", "exact_high_risk"),
    ("required", "exact_required"),
    ("flexible", "exact_flexible"),
)


def gains(pairs: list[tuple[Key, Row, Row]]) -> dict[str, Any]:
    """``{"per_scenario": {scenario: tally}, "all": tally}``. A tally counts its ``pairs`` and,
    for each of GAIN_FIELDS, ``seats`` (A's unseated minus B's, summed over its pairs: the seats
    B gained, below 0 when it lost more than it gained), ``fewer`` and ``more`` (the pairs where
    B leaves fewer, or more, unseated) and ``unread`` (pairs missing either count; they add no
    seat)."""

    def tally() -> dict[str, Any]:
        cells = ("seats", "fewer", "more", "unread")
        return {"pairs": 0, **{name: dict.fromkeys(cells, 0) for name, _field in GAIN_FIELDS}}

    per_scenario: dict[Any, dict[str, Any]] = {}
    every = tally()
    for key, a, b in pairs:
        if key[0] not in per_scenario:
            per_scenario[key[0]] = tally()
        for counts in (per_scenario[key[0]], every):
            counts["pairs"] += 1
            for name, field in GAIN_FIELDS:
                cell = counts[name]
                va, vb = _after(field)(a), _after(field)(b)
                if va is None or vb is None:
                    cell["unread"] += 1
                    continue
                cell["seats"] += va - vb
                cell["fewer"] += int(vb < va)
                cell["more"] += int(vb > va)
    ordered = dict(sorted(per_scenario.items(), key=lambda item: repr(item[0])))
    return {"per_scenario": ordered, "all": every}


def required_line(gain: dict[str, Any]) -> str:
    """§7's verdict line on required seats (T1 + T2 over), read before O9 is asked: whether B
    gained any, net over every pair, and the pairs where it left fewer and more unseated."""
    cell = gain["all"]["required"]
    where = [s for s, t in gain["per_scenario"].items() if t["required"]["fewer"]]
    seats = cell["seats"]
    head = f"GAINED, {seats:g} net" if seats > 0 else "NONE GAINED"
    if seats < 0:
        head += f", net {seats:g}"
    text = (
        f"required seats (T1 + T2 over): {head}: B leaves fewer unseated in {cell['fewer']}"
        f" pair(s){f' (scenario(s) {where})' if where else ''} and more in {cell['more']}"
    )
    if cell["unread"]:
        text += f"; {cell['unread']} pair(s) unread"
    return text


def compare(
    arm_a: list[Row],
    arm_b: list[Row],
    meta_a: list[dict[str, Any]],
    meta_b: list[dict[str, Any]],
    expected: set | None = None,
) -> dict[str, Any]:
    """The bar's verdict on two arms. A pair is the first run of a (scenario, action, seed) in
    each arm, in file order; items 2, 5 and 6 also read every repeat. ``expected`` is the run
    set item 6 holds them to (default :func:`bar_keys`)."""
    expected = bar_keys() if expected is None else set(expected)
    a_by, b_by = by_key(arm_a), by_key(arm_b)
    keys = sorted(set(a_by) & set(b_by), key=repr)
    pairs = [(key, a_by[key][0], b_by[key][0]) for key in keys]
    items = {
        "1 proven gain": proven_gain(pairs),
        "2 the stage keeps every rule": stage_keeps_rules(arm_b, a_by),
        "3 no rule regression": no_rule_regression(pairs),
        "4 the panel's numbers are not worse": panel_not_worse(pairs),
        "5 time and repeatability": time_and_repeatability(arm_b, b_by, pairs),
        "6 every run counts": every_run_counts(
            {"A": arm_a, "B": arm_b}, {"A": meta_a, "B": meta_b}, pairs, expected
        ),
    }
    return {
        "passed": all(item["passed"] for item in items.values()),
        "pairs": len(pairs),
        "scenarios": sorted({key[0] for key in keys}, key=repr),
        "seeds": sorted({key[2] for key in keys}, key=repr),
        "items": items,
        "price_per_seat": price_per_seat(pairs),
        "gains": gains(pairs),
        "table": table({"A": [p[1] for p in pairs], "B": [p[2] for p in pairs]}),
    }


# ── one arm: the baseline ──────────────────────────────────────────────────


def headroom(rows: list[Row]) -> dict[str, Any]:
    """Per scenario, the runs whose after-board misses an at-risk, T1 or T2-over seat by the
    exact count. Item 1 needs B net-better on 2 scenarios, so fewer than 2 scenarios with any
    such miss means the bar cannot be met on the set (§7, decision O5). A miss is necessary,
    not sufficient: one that is real capacity no timetable can seat."""
    per_scenario: dict[Any, dict[str, int]] = {}
    for row in rows:
        tally = per_scenario.setdefault(
            row.get("scenario_id"), {"runs": 0, "missing": 0, "unread": 0}
        )
        tally["runs"] += 1
        key = exact_key(row.get("after"))
        if key is None:
            tally["unread"] += 1
        elif any(key):
            tally["missing"] += 1
    with_room = sorted((s for s, t in per_scenario.items() if t["missing"]), key=repr)
    return {
        "per_scenario": per_scenario,
        "scenarios_with_misses": with_room,
        "enough": len(with_room) >= 2,
    }


def stage_verdicts(rows: list[Row]) -> dict[Any, dict[str, dict[str, int]]]:
    """``{scenario: {stage: tallies}}``: the ``--stage-exact`` verdicts summed over the runs."""
    out: dict[Any, dict[str, dict[str, int]]] = {}
    for row in rows:
        stages = out.setdefault(row.get("scenario_id"), {})
        for stage, tally in (row.get("stage_exact_verdicts") or {}).items():
            total = stages.setdefault(stage, {})
            for name, count in tally.items():
                total[name] = total.get(name, 0) + count
    return out


def one_arm(rows: list[Row]) -> dict[str, Any]:
    """One arm's report (PR-A's baseline): errors, unproven runs, the bar's runs it lacks, the
    frozen sections a run moved (today's engine should move none), the headroom, the stage
    verdicts and the table."""
    return {
        "runs": len(rows),
        "errors": [_label(r) for r in rows if r.get("outcome") == "error" or r.get("error")],
        "missing": sorted(bar_keys() - set(by_key(rows)), key=repr),
        "frozen_moved": {
            _label(r): (r.get("frozen") or {}).get("moved")
            for r in rows
            if r.get("action") == BAR_ACTION and (r.get("frozen") or {}).get("moved") != []
        },
        "unproven": [
            _label(r)
            for r in rows
            if exact_key(r.get("before")) is None or exact_key(r.get("after")) is None
        ],
        "headroom": headroom(rows),
        "stage_verdicts": stage_verdicts(rows),
        "table": table({"A": rows}),
    }


# ── text ───────────────────────────────────────────────────────────────────


def _cell(spread: dict[str, Any] | None) -> str:
    if spread is None:
        return "-"
    median = spread["median"]
    text = f"{median:g}" if isinstance(median, float) else str(median)
    if spread["min"] == spread["max"]:
        return text
    return f"{text} [{spread['min']:g}-{spread['max']:g}]"


def _grid(lines: list[tuple[str, ...]]) -> list[str]:
    widths = [max(len(line[i]) for line in lines) for i in range(len(lines[0]))]
    return [
        "  ".join(c.ljust(w) for c, w in zip(line, widths, strict=True)).rstrip() for line in lines
    ]


def render_table(grid: dict[Any, dict[str, dict[str, Any]]]) -> list[str]:
    out: list[str] = []
    for scenario, fields in grid.items():
        arms = list(next(iter(fields.values())))
        lines = [(f"scenario {scenario}", *arms)]
        lines.extend(
            (label, *(_cell(spreads[a]) for a in arms)) for label, spreads in fields.items()
        )
        out.extend([*_grid(lines), ""])
    return out


def _signed(value: Any) -> str:
    return f"{value:+g}" if value else "0"


def _gain_cell(cell: dict[str, int]) -> str:
    text = f"{_signed(cell['seats'])} [{cell['fewer']}/{cell['more']}]"
    return f"{text} {cell['unread']} unread" if cell["unread"] else text


def _key_cell(tally: dict[str, int]) -> str:
    text = f"{tally['better']}/{tally['worse']}/{tally['tie']}"
    return f"{text} {tally['unread']} unread" if tally.get("unread") else text


def render_gains(report: dict[str, Any]) -> list[str]:
    """The gains table: per scenario and in all, the pairs, the exact key's verdicts (item 1)
    and the seats B gains over A, at-risk, required and flexible apart."""
    gain, keys = report["gains"], report["items"]["1 proven gain"]["per_scenario"]
    every = {
        v: sum(t.get(v, 0) for t in keys.values()) for v in ("better", "worse", "tie", "unread")
    }

    def cells(tally: dict[str, Any]) -> list[str]:
        return [_gain_cell(tally[name]) for name, _field in GAIN_FIELDS]

    lines = [
        (
            "scenario",
            "pairs",
            "key better/worse/tie",
            "at-risk",
            "required (T1 + T2 over)",
            "flexible",
        )
    ]
    lines.extend(
        (str(scenario), str(tally["pairs"]), _key_cell(keys[scenario]), *cells(tally))
        for scenario, tally in gain["per_scenario"].items()
    )
    lines.append(("all", str(gain["all"]["pairs"]), _key_cell(every), *cells(gain["all"])))
    return [
        "seats B gains over A by the exact count: A's unseated minus B's, summed over the pairs"
        " [the pairs where B leaves fewer/more unseated]",
        *_grid(lines),
    ]


def _price_text(price: dict[str, Any] | None) -> str:
    if price is None:
        return "price per exact required seat: no required seat gained"
    unmeasured = {
        "gap": "student gap unread",
        "idle": "teacher idle not measured: no teacher assigned on those boards (or unread)",
    }
    parts = []
    for name, label in (("gap", "student gap"), ("idle", "teacher idle")):
        seats = price[f"{name}_seats"]
        if not seats:
            parts.append(unmeasured[name])
            continue
        part = (
            f"{label} {price[f'{name}_minutes_per_seat_median']:.1f} min"
            f" (median; pooled {price[f'{name}_minutes_per_seat_pooled']:.1f})"
        )
        if seats != price["seats"]:
            part += f" over {seats:g} of the {price['seats']:g} seats"
        parts.append(part)
    return (
        f"price per exact required seat ({price['seats']} seats in {price['pairs']} pairs): "
        + "; ".join(parts)
    )


def render(report: dict[str, Any]) -> str:
    """The verdict, item by item with every failure; the exact key, the line on required seats,
    the price per seat and B's extra wall time; then the gains table and the table."""
    lines = [
        f"VERDICT: {'PASS' if report['passed'] else 'FAIL'} — {report['pairs']} pairs,"
        f" scenarios {report['scenarios']}, seeds {report['seeds']}",
        "",
    ]
    for name, item in report["items"].items():
        lines.append(f"{'pass' if item['passed'] else 'FAIL'}  {name}")
        lines.extend(f"      - {failure}" for failure in item["failures"])
    gain = report["items"]["1 proven gain"]
    lines.append(
        f"\nexact key: B better in {gain['better']} pairs, worse in {gain['worse']}"
        f" (one-sided sign test p = {gain['p']:.4f})"
    )
    lines.append(required_line(report["gains"]))
    lines.append(_price_text(report["price_per_seat"]))
    wall = report["items"]["5 time and repeatability"]["wall_b_minus_a"]
    if wall:
        lines.append(f"wall seconds B - A: median {wall['median']:.1f}, max {wall['max']:.1f}")
    lines.extend(["", *render_gains(report), "", *render_table(report["table"])])
    return "\n".join(lines).rstrip() + "\n"


def render_one_arm(report: dict[str, Any]) -> str:
    room = report["headroom"]
    lines = [
        f"{report['runs']} runs; errors {len(report['errors'])}; unproven {len(report['unproven'])};"
        f" missing from the bar's set {len(report['missing'])}"
    ]
    lines.extend(f"  error: {label}" for label in report["errors"])
    lines.extend(f"  unproven: {label}" for label in report["unproven"])
    lines.extend(f"  missing: {key}" for key in report["missing"])
    lines.extend(
        f"  frozen sections moved (or unread): {label}: {moved}"
        for label, moved in report["frozen_moved"].items()
    )
    lines.append(
        f"headroom: {len(room['scenarios_with_misses'])} scenario(s) with an exact at-risk/T1/T2-over"
        f" miss {room['scenarios_with_misses']} — {'enough' if room['enough'] else 'NOT enough'}"
        " for item 1 (needs 2)"
    )
    for scenario, tally in room["per_scenario"].items():
        lines.append(f"  scenario {scenario}: {tally['missing']} of {tally['runs']} runs miss one")
    verdicts = report["stage_verdicts"]
    if any(verdicts.values()):
        lines.extend(
            ["", "stage verdicts (better/same/worse/unknown/phantom), summed over the runs:"]
        )
        rows = [("scenario", "stage", "better", "same", "worse", "unknown", "phantom")]
        for scenario, stages in verdicts.items():
            rows.extend(
                (
                    str(scenario),
                    stage,
                    *(str(t.get(k, 0)) for k in ("better", "same", "worse", "unknown", "phantom")),
                )
                for stage, t in stages.items()
            )
        lines.extend(_grid(rows))
    lines.extend(["", *render_table(report["table"])])
    return "\n".join(lines).rstrip() + "\n"
