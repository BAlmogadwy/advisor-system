"""Programme lanes on the timetable boards: display only.

Owner, 2026-12-01: a board groups its sections by programme (one lane per
programme of the board, then Shared) instead of by section number, and "never
change the optimiser or the planner, it's only display". This module answers,
for every section placed on each board of a scenario, which lane it sits in
and why. It only reads. Nothing in the optimiser, seating, scheduler, planner
or exports imports it (``tests/test_timetable_board_lanes.py`` pins that).

The rule, first that applies, for one section on one board:

0. ``placed``: the user put it in a lane by hand (``BoardSectionArrangement``,
   PR 2; display only) → that lane. Its row also says where the rule below
   would put it (``auto``), so going back to automatic needs no new read.
1. ``mark``: its "Mainly for programme" mark → that programme's lane. A mark
   counts only while marks are honoured, which is exactly when the plan lens
   carries them (``TIMETABLE_SECTION_PROGRAMME_PREFERENCE``).
2. At least ``MAIN_SECTION_SHARE`` (70%, inclusive: the programme Excel's own
   rule) of its seated students on this board are one programme:
   ``share`` when that programme is one of the board's → its lane;
   ``outside`` when it is not → Shared.
3. ``mixed``: otherwise → Shared.

Nobody of this board seated there (a new or empty section, or a seating that
could not be evaluated): ``demand`` when exactly one programme asks for the
course and it is one of the board's → its lane; otherwise ``unseated`` →
Shared.

"This board's students" are its ``BoardStudentLink`` rows (primary and
visitor), so a section shown on two boards is judged on each. A board with no
links (one made by hand) counts every seated student. The board's programmes
are its ``program`` label, else the scenario's programmes, else those of its
linked students, plus any programme a section on it is marked for; they are
ordered by family, then generation (AI, AI2, DS, DS2).

Lane health (``health``): per programme lane, how many of the board's students
the seating could not register in a course placed on this board, and in which
courses and why (counts only, never a student id). Courses are matched by
course KEY, never by bare code.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from core.models import (
    BoardSectionArrangement,
    BoardStudentLink,
    DeliveryBoard,
    SectionPlacement,
    TimetableScenario,
)
from core.services.section_programme_preference import normalise_programme
from core.services.timetable_plan_lens import SeatingEvidence, _student_program_map
from core.services.timetable_programme_view import MAIN_SECTION_SHARE

#: The lane of the sections no single programme holds.
SHARED = "SHARED"
#: Why a section sits in its lane (see the module docstring).
REASONS = ("placed", "mark", "share", "outside", "mixed", "demand", "unseated")
#: A student with no student row (``_student_program_map``); never a lane.
UNKNOWN = "UNKNOWN"
#: The seating's raw "why not seated" reasons, folded into the buckets a
#: lane's health shows, in the order it lists them.
HEALTH_BUCKETS = ("full", "clash", "both", "other")
_HEALTH_BUCKET = {
    "full": "full",
    "reserve_only": "full",
    "all_clash": "clash",
    "mixed_blockers": "both",
}

_FAMILY = re.compile(r"^([A-Z]+?)(\d*)$")


def programme_order_key(code: str) -> tuple[str, int, str]:
    """A programme's place among lanes: family, then generation (AI, AI2, CS,
    DS, DS2). A code that is not letters then digits sorts by itself."""
    match = _FAMILY.match(code)
    if not match:
        return (code, 0, code)
    return (match.group(1), int(match.group(2) or 1), code)


def lane_for(
    *,
    placed: str = "",
    mark: str,
    mix: Mapping[str, int],
    programmes: Iterable[str],
    demand: Mapping[str, int],
) -> tuple[str, str]:
    """``(lane, reason)`` of one section on one board.

    ``placed``: the lane the user put it in by hand ("" for none);
    ``mark``: its honoured mark ("" for none); ``mix``: its seated students on
    this board by programme; ``programmes``: the board's programmes;
    ``demand``: students asking for the course, by programme (scenario-wide).
    """
    board_programmes = set(programmes)
    if placed:
        return placed, "placed"
    if mark:
        return mark, "mark"
    total = sum(mix.values())
    if total:
        top, count = min(mix.items(), key=lambda item: (-item[1], programme_order_key(item[0])))
        # The programme Excel's comparison (timetable_programme_view), so the
        # board and the file draw the line at the same seat.
        if count / total >= MAIN_SECTION_SHARE:
            return (top, "share") if top in board_programmes else (SHARED, "outside")
        return SHARED, "mixed"
    asking = [programme for programme, n in demand.items() if n > 0]
    if len(asking) == 1 and asking[0] in board_programmes:
        return asking[0], "demand"
    return SHARED, "unseated"


def _ordered_mix(mix: Counter[str]) -> dict[str, int]:
    """Most students first, then family order: the order a card lists them."""
    return dict(sorted(mix.items(), key=lambda item: (-item[1], programme_order_key(item[0]))))


def build_board_lanes(
    scenario_id: int, *, seating: SeatingEvidence | None, lens: Mapping[str, Any]
) -> dict[str, Any]:
    """Every board's lanes, keyed by board id (a string, as JSON keys are).

    Each board: ``programmes`` (its lanes, ordered; Shared is implied and
    last), ``students`` (its linked students by programme, for its lanes),
    ``board_scoped`` (whether mixes count only its linked students) and
    ``sections``, keyed by term section id: ``lane``, ``reason``, ``mark``
    (the honoured mark, "" for none), ``placed`` (the lane put by hand, ""
    for none), ``mix`` (its seated students on this board by programme, most
    first), ``total`` and ``group`` (the group inside its lane put by hand,
    1 = G1, None for the lane's own packing); a section placed by hand also
    has ``auto``, the ``lane`` and ``reason`` the rule would give it without
    the hand. ``health`` maps each programme lane that has problems to
    ``{"students": n, "courses": [{"key", "code", "students", "reasons"}]}``:
    the board's students of that programme left unseated in a course placed on
    this board, by course (most students first) and by reason bucket (``full``,
    ``clash``, ``both``, ``other``). It is ``{}`` when there is nothing to
    report or the seating was not assessed.

    ``lens`` is the plan lens of the same seating (``build_scenario_plan_lens``):
    its sections give the marks, its courses the demand by programme.
    ``seating`` is that seating's evidence; ``None`` or not assessed reads as
    nobody seated anywhere.
    """
    scenario_programmes = [
        code
        for code in (
            normalise_programme(p)
            for p in (
                TimetableScenario.objects.filter(id=scenario_id)
                .values_list("programs", flat=True)
                .first()
                or []
            )
        )
        if code
    ]
    boards = list(
        DeliveryBoard.objects.filter(scenario_id=scenario_id)
        .order_by("display_order", "id")
        .values_list("id", "program")
    )
    placed: dict[int, dict[int, tuple[str, str]]] = defaultdict(dict)
    codes: dict[str, str] = {}
    for board_id, ts_id, course_key, course_code, label in SectionPlacement.objects.filter(
        board__scenario_id=scenario_id
    ).values_list(
        "board_id",
        "term_section_id",
        "term_section__course_key",
        "term_section__course_code",
        "term_section__section",
    ):
        key = str(course_key or course_code or "")
        placed[board_id][ts_id] = (key, str(label or ""))
        codes.setdefault(key, str(course_code or key))
    by_hand: dict[int, dict[tuple[str, str], tuple[str, int | None]]] = defaultdict(dict)
    for (
        board_id,
        course_key,
        section_label,
        lane,
        group_no,
    ) in BoardSectionArrangement.objects.filter(board__scenario_id=scenario_id).values_list(
        "board_id", "course_key", "section_label", "lane", "group_no"
    ):
        by_hand[board_id][(course_key, section_label)] = (lane or "", group_no)
    linked: dict[int, set[int]] = defaultdict(set)
    for board_id, student_id in BoardStudentLink.objects.filter(
        board__scenario_id=scenario_id
    ).values_list("board_id", "student_id"):
        linked[board_id].add(int(student_id))

    evidence = seating if seating is not None and seating.assessed else None
    keys = {key for sections in placed.values() for key in sections.values()}
    seated: set[int] = set()
    if evidence is not None:
        for key in keys:
            seated.update(evidence.section_students.get(key, ()))
    unresolved = evidence.unresolved if evidence is not None else {}
    everyone = set().union(seated, set(unresolved), *linked.values())
    programs = _student_program_map(sorted(everyone)) if everyone else {}

    lens_sections: Mapping[str, Any] = lens.get("sections") or {}
    lens_courses: Mapping[str, Any] = lens.get("courses") or {}
    out: dict[str, Any] = {}
    for board_id, label in boards:
        board_links = linked.get(board_id, set())
        own = [
            code for code in (normalise_programme(p) for p in str(label or "").split(",")) if code
        ]
        if not own:
            own = list(scenario_programmes) or sorted(
                {programs.get(s, UNKNOWN) for s in board_links} - {UNKNOWN}
            )
        sections: dict[str, Any] = {}
        marked: set[str] = set()
        hand = by_hand.get(board_id, {})
        for ts_id, (course_key, section_label) in sorted(placed.get(board_id, {}).items()):
            row = lens_sections.get(str(ts_id)) or {}
            mark = normalise_programme(row.get("preferred_programme", ""))
            ids = evidence.section_students.get((course_key, section_label), ()) if evidence else ()
            if board_links:
                ids = [s for s in ids if s in board_links]
            mix = Counter(programs.get(s, UNKNOWN) for s in ids)
            demand = (lens_courses.get(course_key) or {}).get("plans") or {}
            auto = lane_for(mark=mark, mix=mix, programmes=own, demand=demand)
            hand_lane, hand_group = hand.get((course_key, section_label), ("", None))
            lane, reason = (hand_lane, "placed") if hand_lane else auto
            if mark:
                marked.add(mark)
            if hand_lane and hand_lane != SHARED:
                marked.add(hand_lane)
            sections[str(ts_id)] = {
                "lane": lane,
                "reason": reason,
                "mark": mark,
                "placed": hand_lane,
                "group": hand_group,
                "mix": _ordered_mix(mix),
                "total": sum(mix.values()),
            }
            if hand_lane:
                sections[str(ts_id)]["auto"] = {"lane": auto[0], "reason": auto[1]}
        programmes = sorted(set(own) | marked, key=programme_order_key)
        health = _board_health(
            programmes,
            board_keys={key for key, _label in placed.get(board_id, {}).values()},
            students=board_links or None,
            unresolved=unresolved,
            programs=programs,
            codes=codes,
        )
        counts = Counter(programs.get(s, UNKNOWN) for s in board_links)
        out[str(board_id)] = {
            "programmes": programmes,
            "students": {p: counts[p] for p in programmes if counts[p]},
            "board_scoped": bool(board_links),
            "sections": sections,
            "health": health,
        }
    return out


def _board_health(
    programmes: Iterable[str],
    *,
    board_keys: set[str],
    students: set[int] | None,
    unresolved: Mapping[int, Mapping[str, str]],
    programs: Mapping[int, str],
    codes: Mapping[str, str],
) -> dict[str, Any]:
    """The lane health of one board (see ``build_board_lanes``).

    ``students``: the board's linked students, or ``None`` for a board without
    links (every unresolved student counts)."""
    lanes = set(programmes) - {SHARED, UNKNOWN}
    seen: dict[str, set[int]] = defaultdict(set)
    per_course: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    per_course_n: dict[str, Counter[str]] = defaultdict(Counter)
    for student_id, courses in unresolved.items():
        programme = programs.get(student_id, UNKNOWN)
        if programme not in lanes or (students is not None and student_id not in students):
            continue
        for key, reason in courses.items():
            if key not in board_keys:
                continue
            seen[programme].add(student_id)
            per_course_n[programme][key] += 1
            per_course[programme][key][_HEALTH_BUCKET.get(reason, "other")] += 1
    health: dict[str, Any] = {}
    for programme in sorted(seen, key=programme_order_key):
        rows = [
            {
                "key": key,
                "code": codes.get(key, key),
                "students": count,
                "reasons": {
                    bucket: per_course[programme][key][bucket]
                    for bucket in HEALTH_BUCKETS
                    if per_course[programme][key][bucket]
                },
            }
            for key, count in per_course_n[programme].items()
        ]
        rows.sort(key=lambda row: (-row["students"], row["code"], row["key"]))
        health[programme] = {"students": len(seen[programme]), "courses": rows}
    return health
