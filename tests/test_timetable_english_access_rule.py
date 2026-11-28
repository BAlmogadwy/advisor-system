"""English access rule H-EA (docs/ENGLISH-ACCESS-DOR.md, phase 1).

The measure ``V`` of ``core.services.timetable_english_access`` (design A), its
report, its delta form and the greedy's ledger, the ``timetable_constraints``
wrappers, the flags, and the two score changes of design B (English pinned to
T2, English tolerance 0). Every test that names an English course runs for
ENG101 and for ENG102 with identical expectations: the rule never names a code.
Each test says which code it pins, i.e. the mutation that must turn it red.
"""

from __future__ import annotations

import random

import pytest
from django.test import override_settings

from core.services import timetable_english_access as ea
from core.services.timetable_assignment_models import (
    RiskTier,
    SectionMeeting,
    SectionState,
    StudentAssignmentState,
    StudentProfile,
    UnresolvedReason,
)
from core.services.timetable_constraints import (
    count_english_access_violations,
    move_worsens_english_access,
)
from core.services.timetable_course_policy import ENGLISH_INTENSIVE_POLICY
from core.services.timetable_course_tier import classify_course_tier
from core.services.timetable_demand import StudentCourseDemand, _course_key
from core.services.timetable_flags import (
    get_english_access_repair_max_evaluations,
    get_english_access_repair_seconds,
    is_english_access_rule_enabled,
    is_english_bundle_balance_enabled,
)
from core.services.timetable_pair_feasibility import _bfs_augment
from core.services.timetable_student_assignment import (
    TI_SOFT,
    TI_T2_OVER,
    assign_students_to_sections,
    build_sections_by_course,
    build_sections_by_id,
    evaluate_assignability_lexicographic,
)

ENGLISH_CODES = ("ENG101", "ENG102")
english = pytest.mark.parametrize("code", ENGLISH_CODES)
LOOKALIKES = ("ENGL103", "ENG103", "ENG1010", "ENG102A")

SUN, MON, TUE, WED, THU = range(5)
ENGLISH_DAYS = (SUN, MON, WED, THU)
AM = [(d, 540, 720) for d in ENGLISH_DAYS]
PM = [(d, 780, 960) for d in ENGLISH_DAYS]
STAT = "STAT103::STATISTICS"
S1_TIMES = [(MON, 960, 1035), (WED, 960, 1035)]  # 16:00-17:15, class N
S2_TIMES = [(MON, 885, 960), (WED, 885, 960)]  # 14:45-16:00, class A


def _key(code: str) -> str:
    return f"{code}::ENGLISH_LANGUAGE_SKILLS"


def _sec(sid, course, meetings, cap=50, online=False) -> SectionState:
    return SectionState(
        section_id=sid,
        course_code=course,
        meetings=[SectionMeeting(day=d, start_min=s, end_min=e) for d, s, e in meetings],
        max_capacity=cap,
        reserve_capacity=0,
        is_online=online,
        delivery_is_online=online,
    )


def _board(*sections: SectionState) -> dict[str, SectionState]:
    return {s.section_id: s for s in sections}


def _incident(eng: str, *, english=(PM, PM), s2=S2_TIMES, s2_online=False):
    """Scenario 63, Term 2: ENG 2x50 both PM; STAT103 S1 16:00 (N), S2 14:45 (A)."""
    return _board(
        _sec("ENG_1", eng, english[0]),
        _sec("ENG_2", eng, english[1]),
        _sec("STAT103_S1", STAT, S1_TIMES),
        _sec("STAT103_S2", STAT, s2, online=s2_online),
    )


def _shared(eng: str, n: int = 77, *extra: str) -> dict[str, list[str]]:
    return {f"st{i:03d}": [eng, STAT, *extra] for i in range(n)}


def _meetings(times) -> list[SectionMeeting]:
    return [SectionMeeting(day=d, start_min=s, end_min=e) for d, s, e in times]


# ── Rule: the incident ──────────────────────────────────────────────────


@english
def test_incident_pair_shortfall_27(code: str) -> None:
    """Pins pi = min(cap_PM, N+P, s_P+s_B): dropping the N+P cap gives S = 0."""
    eng = _key(code)
    board, demand = _incident(eng), _shared(eng)

    report = ea.english_access_report(board, demand)

    assert report["violations"] == 27
    assert report["blocked_students"] == 0
    assert report["time_unseated"] is None  # the evaluator's slot (E_time)
    assert report["capacity_short"] == {eng: 0}
    row = report["by_course"][eng]
    assert row["unseated"] == 0  # T = 0
    assert row["seats"] == {"AM": 0, "PM": 100}
    assert (row["pair_shortfall"], row["violations"]) == (27, 27)
    assert report["pairs"] == [
        {
            "english": eng,
            "course": STAT,
            "shared": 77,
            "need": 77,
            "flow": 50,
            "shortfall": 27,
            "classes": {"N": 50, "A": 50, "P": 0, "X": 0},
            "students": {"AM": 0, "PM": 77, "both": 0, "blocked": 0},
            "binding_sections": ["STAT103_S2"],
        }
    ]
    assert ea.english_access_violations(board, demand) == 27
    assert count_english_access_violations(board, demand) == 27
    assert count_english_access_violations(board, {}) == 0


@english
def test_flip_one_english_section_clears(code: str) -> None:
    """Pins alpha (the AM flow): without it the flipped board still reads 27."""
    eng = _key(code)
    demand = _shared(eng)
    flipped = _incident(eng, english=(AM, PM))

    report = ea.english_access_report(flipped, demand)

    assert report["violations"] == 0
    assert report["pairs"] == []
    # Delta form: the flip lowers V by exactly the incident's 27, and is no worsening.
    before = {"ENG_1": _meetings(PM)}
    assert ea.english_access_delta(flipped, demand, before) == -27
    assert move_worsens_english_access(flipped, demand, before) is False
    # The reverse move (AM -> PM) raises V by 27 and worsens.
    incident = _incident(eng)
    assert ea.english_access_delta(incident, demand, {"ENG_1": _meetings(AM)}) == 27
    assert move_worsens_english_access(incident, demand, {"ENG_1": _meetings(AM)}) is True


@english
@pytest.mark.parametrize("start", [540, 630])  # MON/WED 09:00 or 10:30
def test_move_stat103_s2_to_1030_clears(code: str, start: int) -> None:
    """Pins the P class in pi (N+P): an AM-window STAT103 S2 fits beside PM English."""
    eng = _key(code)
    demand = _shared(eng)
    moved_times = [(MON, start, start + 75), (WED, start, start + 75)]
    moved = _incident(eng, s2=moved_times)

    assert ea.english_access_violations(moved, demand) == 0
    assert ea.english_access_delta(moved, demand, {"STAT103_S2": _meetings(S2_TIMES)}) == -27
    # Moving it back into the English window is the worsening move.
    back = _incident(eng)
    assert move_worsens_english_access(back, demand, {"STAT103_S2": _meetings(moved_times)})
    assert ea.english_access_delta(back, demand, {"STAT103_S2": _meetings(moved_times)}) == 27


# ── Rule: half-open windows ─────────────────────────────────────────────


@english
def test_half_open_boundary(code: str) -> None:
    """Pins the half-open overlap: a closed interval makes 16:00-17:15 touch PM."""
    assert ea.occ_class(_meetings([(MON, 960, 1035)])) == ea.CLASS_N  # 16:00-17:15
    assert ea.occ_class(_meetings([(MON, 955, 1030)])) == ea.CLASS_A  # 15:55-17:10: {PM}
    assert ea.occ_class(_meetings([(MON, 720, 780)])) == ea.CLASS_N  # 12:00-13:00
    assert ea.occ_class(_meetings([(MON, 715, 780)])) == ea.CLASS_P  # touches AM
    assert ea.occ_class(_meetings([(MON, 720, 785)])) == ea.CLASS_A  # touches PM
    assert ea.occ_class(_meetings([(MON, 480, 540)])) == ea.CLASS_N  # 08:00-09:00
    assert ea.occ_class(_meetings([(TUE, 600, 900)])) == ea.CLASS_N  # not an English day
    assert ea.occ_class(_meetings([(SUN, 700, 800)])) == ea.CLASS_X
    # The workspace's row form reads the same.
    assert ea.occ_class([{"day": "MON", "start": "16:00", "end": "17:15"}]) == ea.CLASS_N
    assert ea.occ_class([{"day": "MON", "start": "15:55", "end": "17:10"}]) == ea.CLASS_A

    eng = _key(code)
    demand = _shared(eng)
    touching = _incident(eng, s2=[(MON, 955, 1030), (WED, 955, 1030)])
    clear = _incident(eng, s2=[(MON, 960, 1035), (WED, 960, 1035)])
    assert ea.english_access_violations(touching, demand) == 27
    assert ea.english_access_violations(clear, demand) == 0


# ── Rule: capacity is never counted ─────────────────────────────────────


@english
def test_single_bundle_capacity_not_counted(code: str) -> None:
    """Design A's H flaw: pins T = min(d, cap) - seat (``d - seat`` gives 30)."""
    eng = _key(code)
    math = "MATH101::CALCULUS"
    board = _board(
        _sec("ENG_1", eng, PM, cap=50),
        _sec("MATH_1", math, [(TUE, 540, 615), (THU, 1000, 1075)], cap=60),
        _sec("MATH_2", math, [(TUE, 630, 705)], cap=60),
    )
    demand = {f"st{i:03d}": [eng, math] for i in range(80)}

    report = ea.english_access_report(board, demand)

    assert report["violations"] == 0
    assert report["blocked_students"] == 0
    assert report["capacity_short"] == {eng: 30}
    assert report["by_course"][eng]["unseated"] == 0
    assert report["by_course"][eng]["seat_bound"] == 50


# ── Rule: a combination of co-courses ───────────────────────────────────


@english
def test_combination_block(code: str) -> None:
    """Pins G_i = the intersection of Free(C) over all the student's courses.

    C1 holds only AM, C2 holds only PM: each pair alone is clash-free (the
    pairwise H15 view), together they leave no English bundle.
    """
    eng = _key(code)
    c1, c2 = "AI101::ONE", "AI102::TWO"
    board = _board(
        _sec("ENG_AM", eng, AM),
        _sec("ENG_PM", eng, PM),
        _sec("C1_S1", c1, [(MON, 600, 675)]),
        _sec("C2_S1", c2, [(MON, 840, 915)]),
    )

    report = ea.english_access_report(board, {"st1": [eng, c1, c2]})

    assert report["blocked_students"] == 1
    assert report["by_course"][eng]["blocked"] == 1
    assert report["by_course"][eng]["unseated"] == 1  # T = 1
    assert report["violations"] >= 1
    assert report["violations"] == 1
    # Each pair alone is fine.
    assert ea.english_access_violations(board, {"st1": [eng, c1]}) == 0
    assert ea.english_access_violations(board, {"st1": [eng, c2]}) == 0


# ── Rule: closed forms against an exact max flow ────────────────────────

INF = 10**9


def _type_flow(s_am, s_pm, s_both, cap_am, cap_pm, n, a, p, flex=0) -> int:
    """Max flow students -> English bundle -> co-course class, flex split enumerated."""
    best = 0
    for u in range(flex + 1):
        graph = {
            "src": {"sA": s_am, "sP": s_pm, "sB": s_both},
            "sA": {"AMi": INF},
            "sP": {"PMi": INF},
            "sB": {"AMi": INF, "PMi": INF},
            "AMi": {"AMo": cap_am + u},
            "PMi": {"PMo": cap_pm + flex - u},
            "AMo": {"N": INF, "A": INF},
            "PMo": {"N": INF, "P": INF},
            "N": {"snk": n},
            "A": {"snk": a},
            "P": {"snk": p},
        }
        best = max(best, _bfs_augment(graph, "src", "snk"))
    return best


def _type_seats(n_am, n_pm, n_both, cap_am, cap_pm, flex=0) -> int:
    best = 0
    for u in range(flex + 1):
        graph = {
            "src": {"tA": n_am, "tP": n_pm, "tB": n_both},
            "tA": {"AM": INF},
            "tP": {"PM": INF},
            "tB": {"AM": INF, "PM": INF},
            "AM": {"snk": cap_am + u},
            "PM": {"snk": cap_pm + flex - u},
        }
        best = max(best, _bfs_augment(graph, "src", "snk"))
    return best


@pytest.mark.parametrize("seed", range(4))
def test_closed_forms_match_oracle(seed: int) -> None:
    """Pins the closed forms; removing the N+A+P cap from the pair flow turns it red."""
    rng = random.Random(seed)
    for _ in range(500):
        s_am, s_pm, s_both = (rng.randint(0, 12) for _ in range(3))
        cap_am, cap_pm = rng.choice([0, rng.randint(0, 15)]), rng.randint(0, 15)
        n, a, p, x = (rng.choice([0, rng.randint(0, 14)]) for _ in range(4))
        flex = rng.choice([0, 0, rng.randint(0, 6)])
        args = (s_am, s_pm, s_both, cap_am, cap_pm, n, a, p)
        flow = ea.pair_flow(*args, flex=flex)
        assert flow == _type_flow(*args, flex=flex), (args, flex)
        assert ea.pair_shortfall(*args, x, flex=flex) >= 0
        seat_args = (s_am, s_pm, s_both, cap_am, cap_pm)
        assert ea.english_seat_bound(*seat_args, flex=flex) == _type_seats(*seat_args, flex)
        assert ea.t_term(s_am + s_pm + s_both + rng.randint(0, 5), *seat_args, flex=flex) >= 0


# An independent, student-level reading of design A: own windows, own Free and
# F_i, and a max flow over the actual students and sections.
_WIN = {
    ea.AM_BIT: [(d, 540, 720) for d in ENGLISH_DAYS],
    ea.PM_BIT: [(d, 780, 960) for d in ENGLISH_DAYS],
}
_SLOTS = [
    (480, 555),
    (540, 615),
    (630, 705),
    (705, 780),
    (720, 795),
    (780, 855),
    (885, 960),
    (955, 1030),
    (960, 1035),
]


def _occ(section: SectionState) -> int:
    return sum(
        bit
        for bit, windows in _WIN.items()
        if any(
            m.day == d and m.start_min < e and s < m.end_min
            for m in section.meetings
            for d, s, e in windows
        )
    )


def _student_level_v(board: dict[str, SectionState], demand: dict[str, list[str]]):
    by_course: dict[str, list[SectionState]] = {}
    for sec in board.values():
        by_course.setdefault(sec.course_code, []).append(sec)
    free = {
        c: sum({b for s in secs for b in (1, 2) if not _occ(s) & b})
        for c, secs in by_course.items()
    }
    total = blocked = 0
    for eng in sorted(c for c in by_course if ea.is_english_course(c)):
        e_secs = by_course[eng]
        open_e = sum({_occ(s) for s in e_secs if _occ(s) in (1, 2)})
        students = sorted(sid for sid, cs in demand.items() if eng in cs)
        f_of = {}
        for sid in students:
            g = 3
            for c in demand[sid]:
                if c != eng and c in by_course:
                    g &= free[c]
            f_of[sid] = open_e & g
        blocked += sum(1 for f in f_of.values() if not f)
        cap_e = sum(s.max_capacity for s in e_secs)
        graph: dict = {"src": {}}
        for sid in students:
            graph["src"][sid] = 1
            graph[sid] = {e.section_id: 1 for e in e_secs if _occ(e) & f_of[sid]}
        for e in e_secs:
            graph[e.section_id] = {"snk": e.max_capacity}
        seat = _bfs_augment(graph, "src", "snk")
        total += min(len(students), cap_e) - seat
        for c in sorted(by_course):
            if c == eng or (ea.is_english_course(c) and c < eng):
                continue
            pair = [sid for sid in students if c in demand[sid] and f_of[sid]]
            if not pair:
                continue
            graph = {"src": {sid: 1 for sid in pair}}
            for sid in pair:
                graph[sid] = {"in:" + e.section_id: 1 for e in e_secs if _occ(e) & f_of[sid]}
            for e in e_secs:
                graph["in:" + e.section_id] = {"out:" + e.section_id: e.max_capacity}
                graph["out:" + e.section_id] = {
                    "cin:" + k.section_id: INF for k in by_course[c] if not _occ(k) & _occ(e)
                }
            for k in by_course[c]:
                graph["cin:" + k.section_id] = {"snk": k.max_capacity}
            flow = _bfs_augment(graph, "src", "snk")
            need = min(len(pair), cap_e, sum(k.max_capacity for k in by_course[c]))
            total += need - flow
    return total, blocked


def _random_board(rng: random.Random, eng: str):
    other = _key("ENG102" if eng.startswith("ENG101") else "ENG101")
    courses = [f"C{i}::CO" for i in range(rng.randint(1, 4))]
    board = {}
    for k in range(rng.randint(1, 3)):
        board[f"E{k}"] = _sec(f"E{k}", eng, rng.choice([AM, PM]), cap=rng.randint(1, 8))
    if rng.random() < 0.4:
        courses.append(other)
        for k in range(rng.randint(1, 2)):
            board[f"F{k}"] = _sec(f"F{k}", other, rng.choice([AM, PM]), cap=rng.randint(1, 8))
    for course in courses:
        if course == other:
            continue
        for k in range(rng.randint(1, 3)):
            meetings = [(rng.randrange(5), *rng.choice(_SLOTS)) for _ in range(rng.randint(1, 2))]
            sid = f"{course}_{k}"
            board[sid] = _sec(sid, course, meetings, cap=rng.randint(1, 8))
    pool = [eng, *courses, "NOSEC::NONE"]
    demand = {}
    for i in range(rng.randint(3, 22)):
        picked = rng.sample(pool, rng.randint(1, min(4, len(pool))))
        if rng.random() < 0.8 and eng not in picked:
            picked.append(eng)
        demand[f"st{i:02d}"] = picked
    return board, demand


@english
@pytest.mark.parametrize("seed", range(3))
def test_report_matches_a_student_level_max_flow(code: str, seed: int) -> None:
    """Pins the aggregation (classes, Free, F_i, the once-only English pair).

    Mutation: Free(C) as the intersection over C's sections turns it red.
    """
    rng = random.Random(1000 * seed + int(code[-1]))
    for _ in range(60):
        board, demand = _random_board(rng, _key(code))
        report = ea.english_access_report(board, demand)
        assert (report["violations"], report["blocked_students"]) == _student_level_v(board, demand)


# ── Rule: identity and scope ────────────────────────────────────────────


def test_bundles_come_from_the_policy() -> None:
    """Pins the bundles to ENGLISH_INTENSIVE_POLICY's patterns (two, AM then PM)."""
    assert [b.name for b in ea.ENGLISH_BUNDLES] == ["AM", "PM"]
    assert [b.windows for b in ea.ENGLISH_BUNDLES] == [
        tuple(sorted((m.day, m.start_min, m.end_min) for m in p.meetings))
        for p in ENGLISH_INTENSIVE_POLICY.patterns
    ]
    assert ea.BOTH == ea.AM_BIT | ea.PM_BIT == 3


@english
def test_identity_and_scope(code: str) -> None:
    """Pins: the English pair counted once; visitors, online meetings and cross-board
    co-courses counted; unplaced courses ignored; look-alike codes have no rule."""
    eng = _key(code)
    other = _key("ENG102" if code == "ENG101" else "ENG101")

    # ENG101 x ENG102 once: the course under test has AM+PM, the other 2x PM.
    both = _board(
        _sec("A_AM", eng, AM),
        _sec("A_PM", eng, PM),
        _sec("B_PM1", other, PM),
        _sec("B_PM2", other, PM),
    )
    demand = {f"st{i:02d}": [eng, other] for i in range(60)}
    report = ea.english_access_report(both, demand)
    assert report["violations"] == 20  # 10 (T) + 10 (one pair); twice would be 30
    assert [(p["english"], p["course"]) for p in report["pairs"]] == [
        (_key("ENG101"), _key("ENG102"))
    ]
    assert report["pairs"][0]["shortfall"] == 10

    # A visitor counts; a co-course placed on another board is in the scenario map.
    profiles = {
        sid: StudentProfile(
            student_id=sid,
            department="AI",
            recommended_courses=courses,
            risk_tier=RiskTier.C,
            intra_tier_score=1.0,
            is_visitor=True,
        )
        for sid, courses in _shared(eng).items()
    }
    assert ea.english_access_violations(_incident(eng), profiles) == 27

    # An online meeting occupies its window like any other.
    assert ea.english_access_violations(_incident(eng, s2_online=True), _shared(eng)) == 27

    # A course with no placed section imposes nothing.
    with_unplaced = _shared(eng, 77, "CS999::NOT_PLACED")
    assert ea.english_access_report(_incident(eng), with_unplaced) == ea.english_access_report(
        _incident(eng), _shared(eng)
    )

    # Identity is the policy, not a prefix.
    assert ea.is_english_course(eng) and ea.is_english_course(code)
    assert ea.is_english_course(f" {code.lower()} ")
    for lookalike in LOOKALIKES:
        assert not ea.is_english_course(lookalike)
        assert not ea.is_english_course(f"{lookalike}::ENGLISH")
        board = _incident(f"{lookalike}::ENGLISH")
        report = ea.english_access_report(board, _shared(f"{lookalike}::ENGLISH"))
        assert (report["violations"], report["by_course"], report["pairs"]) == (0, {}, [])


@english
def test_a_blocking_placement_can_lower_v(code: str) -> None:
    """Documents a gap in design A.7 ("monotone"): placing D (both bundles) blocks
    15 students, who leave two short pairs and enter T once, so V falls 10 -> 5
    while B rises 0 -> 15. A ledger rank must floor its delta at 0. Pins s' (the
    pair counts only students with F_i != {}); change it with the design."""
    eng = _key(code)
    board = _board(
        _sec("E1", eng, PM, cap=10),
        _sec("C_N", "C::ONE", [(TUE, 540, 615)], cap=5),
        _sec("C_A", "C::ONE", [(MON, 800, 875)], cap=20),
        _sec("K_N", "K::TWO", [(TUE, 630, 705)], cap=5),
        _sec("K_A", "K::TWO", [(WED, 800, 875)], cap=20),
    )
    demand = {
        f"st{i:02d}": [eng, "C::ONE", "K::TWO"] + (["D::THREE"] if i < 15 else [])
        for i in range(20)
    }
    before = ea.english_access_report(board, demand)
    board["D_X"] = _sec("D_X", "D::THREE", [(SUN, 600, 700), (SUN, 800, 900)], cap=30)
    after = ea.english_access_report(board, demand)

    assert (before["violations"], before["blocked_students"]) == (10, 0)
    assert (after["violations"], after["blocked_students"]) == (5, 15)


# ── Ledger: incremental deltas telescope to the from-scratch V ──────────


@english
def test_ledger_delta_equals_recompute(code: str) -> None:
    """Pins the ledger's affected-term bookkeeping and its projection.

    Mutation: let a co-course's placement re-measure only English courses it IS
    (not those whose students take it) and the deltas stop matching.
    """
    eng = _key(code)
    demand = _shared(eng, 77, "MATH101::CALC")
    unplaced = {eng: [50, 50], STAT: [50, 50], "MATH101::CALC": [80]}
    ledger = ea.EnglishAccessLedger(demand, unplaced=unplaced)
    assert ledger.violations == ledger.from_scratch() == 0  # empty board, projected

    steps = [
        (eng, PM),
        ("MATH101::CALC", [(TUE, 540, 615)]),
        (STAT, S1_TIMES),
        (eng, PM),
        (STAT, S2_TIMES),
    ]
    placed = []
    deltas = []
    for course, times in steps:
        option = ea.EnglishAccessLedger.option_class(_meetings(times))
        quoted = {cls: ledger.delta(course, cls) for cls in range(4)}
        before = ledger.from_scratch()
        delta = ledger.apply(course, _meetings(times), 50 if course != "MATH101::CALC" else 80)
        assert delta == quoted[option] == ledger.from_scratch() - before
        assert delta >= 0
        assert ledger.violations == ledger.from_scratch()
        deltas.append(delta)
        placed.append((course, times))
    assert deltas == [0, 0, 0, 0, 27]
    assert sum(deltas) == ledger.violations == 27
    board = _board(
        *(
            _sec(f"S{i}", c, t, cap=80 if c == "MATH101::CALC" else 50)
            for i, (c, t) in enumerate(placed)
        )
    )
    assert ea.english_access_violations(board, demand) == 27

    # Seeded random boards: every delta equals the from-scratch difference, the
    # quoted (cached) delta equals the applied one, and the sum is the final V.
    rng = random.Random(int(code[-1]))
    for _ in range(40):
        board, demand = _random_board(rng, eng)
        unplaced = {}
        for sec in board.values():
            unplaced.setdefault(sec.course_code, []).append(sec.max_capacity)
        ledger = ea.EnglishAccessLedger(demand, unplaced=unplaced)
        assert ledger.violations == 0
        order = list(board.values())
        rng.shuffle(order)
        total = 0
        for sec in order:
            quoted = ledger.delta(sec.course_code, sec.meetings, sec.max_capacity)
            before = ledger.from_scratch()
            delta = ledger.apply(sec)
            assert delta == quoted == ledger.from_scratch() - before
            total += delta
        assert total == ledger.violations == ea.english_access_violations(board, demand)


@english
def test_ledger_seeded_with_placed_sections(code: str) -> None:
    """Pins the seeding: placed sections count as placed, the rest is projected."""
    eng = _key(code)
    incident = list(_incident(eng).values())
    ledger = ea.EnglishAccessLedger(_shared(eng), placed=incident[:3], unplaced={STAT: [50]})
    assert ledger.violations == ledger.from_scratch() == 0
    assert ledger.delta(STAT, ea.CLASS_A) == 27
    assert ledger.delta(STAT, ea.CLASS_P) == ledger.delta(STAT, ea.CLASS_N) == 0
    assert ledger.apply(incident[3]) == 27
    with pytest.raises(ValueError):
        ledger.delta(STAT, ea.CLASS_N)  # nothing planned is left; seats needed


@english
def test_delta_form_matches_two_reports(code: str) -> None:
    """Pins the delta form's affected set: V(after) - V(before) on random moves."""
    rng = random.Random(7 + int(code[-1]))
    for _ in range(60):
        board, demand = _random_board(rng, _key(code))
        moved = rng.sample(sorted(board), rng.randint(1, min(3, len(board))))
        before_board = {sid: sec for sid, sec in board.items()}
        before_meetings = {}
        after = dict(board)
        for sid in moved:
            sec = board[sid]
            before_meetings[sid] = list(sec.meetings)
            if ea.is_english_course(sec.course_code):
                times = rng.choice([AM, PM])
            else:
                times = [(rng.randrange(5), *rng.choice(_SLOTS))]
            after[sid] = _sec(sid, sec.course_code, times, cap=sec.max_capacity)
        want = ea.english_access_violations(after, demand) - ea.english_access_violations(
            before_board, demand
        )
        assert ea.english_access_delta(after, demand, before_meetings) == want
        assert move_worsens_english_access(after, demand, before_meetings) is (want > 0)


# ── Demand: built from profiles, rows or mappings, keyed like the seating ──


def test_demand_builders_agree_and_match_the_seating_keys() -> None:
    """Pins the course-key normalisation to ``timetable_demand._course_key``."""
    for value in (" ENG102::ENGLISH ", "eng102::english", "STAT103", "", None, "  "):
        assert ea.demand_course_key(value) == _course_key(value)

    rows = [
        StudentCourseDemand(scenario_id=1, student_id=7, course_key="ENG102::X", course_code="E"),
        StudentCourseDemand(scenario_id=1, student_id=7, course_key="STAT103::Y", course_code="S"),
        StudentCourseDemand(scenario_id=1, student_id=9, course_key="ENG102::X", course_code="E"),
    ]
    profiles = {
        "7": StudentProfile("7", "AI", ["ENG102::X", "STAT103::Y"], RiskTier.C, 1.0),
        "9": StudentProfile("9", "AI", ["ENG102::X"], RiskTier.A, 0.0),
    }
    from_rows = ea.EnglishDemand.from_demand_rows(rows)
    from_profiles = ea.EnglishDemand.from_profiles(profiles)
    from_mapping = ea.EnglishDemand.from_mapping(
        {7: [" ENG102::X", "STAT103::Y "], 9: ["ENG102::X"]}
    )
    assert from_rows == from_profiles == from_mapping
    assert from_rows.as_dict() == {"7": ["ENG102::X", "STAT103::Y"], "9": ["ENG102::X"]}
    assert from_rows.students_of("ENG102::X") == ("7", "9")
    assert from_rows.demand_of("ENG102::X") == 2 and from_rows.demand_of("NONE") == 0

    # One-entry identity cache: the same profiles object, the same demand.
    assert ea.EnglishDemand.from_profiles(profiles) is from_profiles
    assert ea.EnglishDemand.from_profiles(dict(profiles)) is not from_profiles
    assert ea.as_english_demand(profiles) == from_profiles
    assert ea.as_english_demand(None) == ea.EMPTY_DEMAND

    # The seating matches a demand key to SectionState.course_code by exact
    # equality, and so does the rule: a differently-cased section is another course.
    sections = build_sections_by_id(
        [_sec("X_1", "ENG102::X", PM), _sec("x_1", "eng102::x", AM, cap=5)]
    )
    states, _unresolved = assign_students_to_sections(
        profiles, sections, build_sections_by_course(sections), {}
    )
    assert states["9"].assigned_sections == {"ENG102::X": "X_1"}
    report = ea.english_access_report(sections, profiles)
    assert report["by_course"]["eng102::x"]["demand"] == 0
    assert report["by_course"]["ENG102::X"]["demand"] == 2


# ── Flags ───────────────────────────────────────────────────────────────


def test_flags_default_on_and_are_read_at_call_time() -> None:
    """Pins the defaults (rule and balance on, 60 evaluations, 30 s) and call-time reads."""
    assert is_english_access_rule_enabled() is True
    assert is_english_bundle_balance_enabled() is True
    assert get_english_access_repair_max_evaluations() == 60
    assert get_english_access_repair_seconds() == 30.0
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
        assert is_english_access_rule_enabled() is False
        assert is_english_bundle_balance_enabled() is False  # a sub-flag of the rule
    with override_settings(TIMETABLE_ENGLISH_BUNDLE_BALANCE=False):
        assert is_english_access_rule_enabled() is True
        assert is_english_bundle_balance_enabled() is False
    with override_settings(
        TIMETABLE_ENGLISH_ACCESS_REPAIR_MAX_EVALUATIONS=-3,
        TIMETABLE_ENGLISH_ACCESS_REPAIR_SECONDS=-1,
    ):
        assert get_english_access_repair_max_evaluations() == 0
        assert get_english_access_repair_seconds() == 0.0


# ── Score (design B): the tier pin and English tolerance 0 ──────────────


def _profile(sid: str) -> StudentProfile:
    return StudentProfile(sid, "AI", [], RiskTier.C, 1.0)


def _unresolved(sid: str, course: str) -> StudentAssignmentState:
    state = StudentAssignmentState(student_id=sid)
    state.unresolved_courses = {course: UnresolvedReason(course, "all_clash")}
    return state


@english
@pytest.mark.parametrize("bare", [False, True])
@override_settings(
    TIMETABLE_TIERED_OBJECTIVE_ENABLED=True,
    TIMETABLE_TIERED_T2_TOLERANCE=3,
    TIMETABLE_TIERED_SOFT_GAP_BUDGET=0,
)
def test_english_tolerance_is_zero_while_another_t2_course_tolerates_three(
    code: str, bare: bool
) -> None:
    """Pins the per-course tolerance in the tiered assembly (0 for English)."""
    eng = code if bare else _key(code)
    service = "CS111::INTRO_PROGRAMMING"
    tiers = {eng: "T2", service: "T2"}
    states = {"e1": _unresolved("e1", eng)}
    states.update({f"c{i}": _unresolved(f"c{i}", service) for i in range(3)})
    profiles = {sid: _profile(sid) for sid in states}

    score = evaluate_assignability_lexicographic(states, profiles, {}, None, tiers)
    assert len(score) == 9
    assert score[TI_T2_OVER] == 1  # the one English student is near-hard
    assert score[TI_SOFT] == 3  # the service course's three stay within tolerance

    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
        off = evaluate_assignability_lexicographic(states, profiles, {}, None, tiers)
    assert off[TI_T2_OVER] == 0  # today: English tolerates 3 too
    assert off[TI_SOFT] == 4


@english
def test_english_is_pinned_t2_whatever_its_plan_count(code: str) -> None:
    """Pins the tier pin before the prefix and count rules; off = today's tiers."""
    for count in (0, 1, 2, 12):
        assert classify_course_tier(code, count) == "T2"
        assert classify_course_tier(f" {code.lower()} ", count) == "T2"
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
        assert classify_course_tier(code, 1) == "T1"
        assert classify_course_tier(code, 0) == "T1"
        assert classify_course_tier(code, 12) == "T2"


@pytest.mark.parametrize("rule", [True, False])
def test_lookalike_codes_keep_their_tiers(rule: bool) -> None:
    """Pins the pin to the policy identity: ENGL103 stays T3, the others follow counts."""
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule):
        assert classify_course_tier("ENGL103", 12) == "T3"
        assert classify_course_tier("ENGL103", 1) == "T3"
        for code in ("ENG103", "ENG1010", "ENG102A"):
            assert classify_course_tier(code, 1) == "T1"
            assert classify_course_tier(code, 12) == "T2"
