"""English access rule H-EA (docs/ENGLISH-ACCESS-DOR.md, phase 1 + the attack fixes).

The measure ``V`` of ``core.services.timetable_english_access`` (design A), its
report, its delta form and the greedy's ledger, the ``timetable_constraints``
wrappers, the flags, and the score change of design B (English tolerance 0; the
tier pin was withdrawn, English keeps its plan-count tier). Every test that names
an English course runs for ENG101 and for ENG102 with identical expectations:
the rule never names a code. Each test says which code it pins, i.e. the
mutation that must turn it red.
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
    TI_T1,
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


def _other(code: str) -> str:
    return "ENG102" if code == "ENG101" else "ENG101"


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


def _seating(board: dict[str, SectionState], demand: dict[str, list[str]]):
    """The real seating's unresolved (student, course) pairs on a copy of ``board``."""
    profiles = {
        sid: StudentProfile(sid, "AI", list(cs), RiskTier.C, 1.0) for sid, cs in demand.items()
    }
    sections = build_sections_by_id(
        [
            _sec(
                s.section_id,
                s.course_code,
                [(m.day, m.start_min, m.end_min) for m in s.meetings],
                s.max_capacity,
            )
            for s in board.values()
        ]
    )
    states, _unresolved = assign_students_to_sections(
        profiles, sections, build_sections_by_course(sections), {}
    )
    return sum(len(state.unresolved_courses) for state in states.values())


# ── Rule: the incident ──────────────────────────────────────────────────


@english
def test_incident_pair_shortfall_27(code: str) -> None:
    """Pins pi = min(cap_PM, N+P, s_P+s_B): dropping the N+P cap gives S = 0."""
    eng = _key(code)
    board, demand = _incident(eng), _shared(eng)

    report = ea.english_access_report(board, demand)

    assert report["violations"] == 27
    assert report["blocked_students"] == 0
    assert report["time_unseated"] is None  # the band's slot (E_time)
    assert report["capacity_short"] == {eng: 0}
    row = report["by_course"][eng]
    assert row["unseated"] == 0  # T = 0
    assert row["seats"] == {"AM": 0, "PM": 100}
    assert (row["pair_shortfall"], row["violations"]) == (27, 27)
    assert report["pairs"] == [
        {
            "english": eng,
            "course": STAT,
            "co_course": STAT,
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


# ── Rule: half-open windows on the seating's grid ───────────────────────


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


@english
def test_occupancy_is_read_on_the_seating_grid(code: str) -> None:
    """Pins occupancy on the 5-minute grid of ``SectionMeeting.mask`` (floored slots).

    Mutation: compare exact minutes, and 08:00-09:02 touches AM (the seating
    seats everyone beside AM English, the rule would read V = 100).
    """
    cases = [
        ((MON, 480, 542), ea.CLASS_N),  # 08:00-09:02: last slot starts 09:00
        ((MON, 955, 1030), ea.CLASS_A),  # 15:55-17:10: PM
        ((MON, 960, 1035), ea.CLASS_N),  # 16:00-17:15
        ((MON, 719, 780), ea.CLASS_P),  # 11:59-13:00: AM
        ((MON, 480, 545), ea.CLASS_P),  # 08:00-09:05: AM
        ((MON, 958, 1032), ea.CLASS_A),  # 15:58-17:12: slot 191 is PM's last
        ((MON, 961, 1000), ea.CLASS_N),
    ]
    am, pm = SectionMeeting(MON, 540, 720).mask, SectionMeeting(MON, 780, 960).mask
    for (day, start, end), want in cases:
        meeting = SectionMeeting(day, start, end)
        assert ea.occ_class([meeting]) == want, (start, end)
        # The seating's own clash test agrees bit for bit.
        assert bool(want & ea.AM_BIT) == bool(meeting.mask & am)
        assert bool(want & ea.PM_BIT) == bool(meeting.mask & pm)
    assert ea.occ_class([{"day": "MON", "start": "08:00", "end": "09:02"}]) == ea.CLASS_N

    eng, math = _key(code), "MATH101::CALCULUS"
    demand = {f"s{i:02d}": [eng, math] for i in range(50)}
    beside = _board(_sec("E_AM", eng, AM, cap=60), _sec("C1", math, [(MON, 480, 542)], cap=60))
    assert _seating(beside, demand) == 0  # the seating seats everyone
    assert ea.english_access_report(beside, demand)["violations"] == 0
    inside = _board(_sec("E_AM", eng, AM, cap=60), _sec("C1", math, [(MON, 480, 545)], cap=60))
    assert _seating(inside, demand) == 50  # every student loses one of the two
    report = ea.english_access_report(inside, demand)
    assert (report["violations"], report["blocked_students"]) == (100, 50)  # T 50 + S 50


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
    pairwise H15 view), together they leave no English bundle. The blocked
    student counts in T and stays in each pair's need: V = 1 + 1 + 1.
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
    assert report["violations"] == 3
    assert [
        (p["course"], p["shared"], p["students"]["blocked"], p["need"], p["flow"])
        for p in report["pairs"]
    ] == [
        (c1, 1, 1, 1, 0),
        (c2, 1, 1, 1, 0),
    ]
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
    """Pins the closed forms; removing the N+A+P cap from the pair flow turns it red.

    A blocked shared student (no free bundle) is in the need, never in the flow.
    """
    rng = random.Random(seed)
    for _ in range(500):
        s_am, s_pm, s_both = (rng.randint(0, 12) for _ in range(3))
        blocked = rng.choice([0, rng.randint(0, 6)])
        cap_am, cap_pm = rng.choice([0, rng.randint(0, 15)]), rng.randint(0, 15)
        n, a, p, x = (rng.choice([0, rng.randint(0, 14)]) for _ in range(4))
        flex = rng.choice([0, 0, rng.randint(0, 6)])
        args = (s_am, s_pm, s_both, cap_am, cap_pm, n, a, p)
        flow = ea.pair_flow(*args, flex=flex)
        assert flow == _type_flow(*args, flex=flex), (args, flex)
        need = min(s_am + s_pm + s_both + blocked, cap_am + cap_pm + flex, n + a + p + x)
        assert ea.pair_shortfall(*args, x, flex=flex, blocked=blocked) == need - flow >= 0
        seat_args = (s_am, s_pm, s_both, cap_am, cap_pm)
        assert ea.english_seat_bound(*seat_args, flex=flex) == _type_seats(*seat_args, flex)
        assert ea.t_term(s_am + s_pm + s_both + rng.randint(0, 5), *seat_args, flex=flex) >= 0


# An independent, student-level reading of the corrected design text: own window
# masks (the seating's ``SectionMeeting.mask``), own Free (sections with a seat)
# and F_i, every student needing both in a pair's need, the English pair as the
# larger orientation, and a max flow over the actual students and sections. With
# ``unplaced`` it materialises the ledger's projection: each planned co-course
# section is an N section at its planned seats, and an English course's planned
# seats are tried at every AM/PM split, keeping each term's best flow.
_WINDOW_MASKS = {
    ea.AM_BIT: {d: SectionMeeting(d, 540, 720).mask for d in ENGLISH_DAYS},
    ea.PM_BIT: {d: SectionMeeting(d, 780, 960).mask for d in ENGLISH_DAYS},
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
    (480, 542),  # off the 5-minute grid: clear of AM on the grid
    (958, 1032),
    (718, 783),
    (721, 779),
]


def _occ(section: SectionState) -> int:
    return sum(
        bit
        for bit, masks in _WINDOW_MASKS.items()
        if any(m.mask & masks.get(m.day, 0) for m in section.meetings)
    )


def _flow(edges) -> int:
    graph: dict[str, dict[str, int]] = {}
    for u, v, c in edges:
        if c > 0:
            row = graph.setdefault(u, {})
            row[v] = row.get(v, 0) + c
    return _bfs_augment(graph, "src", "snk") if "src" in graph else 0


def _student_level_v(board, demand, unplaced=None):
    unplaced = unplaced or {}
    co: dict[str, list[SectionState]] = {}
    for sec in board.values():
        co.setdefault(sec.course_code, []).append(sec)
    for course, blocks in unplaced.items():
        for k, seats in enumerate(blocks):
            co.setdefault(course, []).append(_sec(f"plan:{course}:{k}", course, [], cap=seats))
    co = {c: secs for c, secs in co.items() if any(s.max_capacity > 0 for s in secs)}
    patterns = (set(AM), set(PM))
    # Unmeasured: an English course with a seated section off both patterns.
    off = {
        c
        for c, secs in co.items()
        if ea.is_english_course(c)
        and any(
            s.max_capacity > 0
            and not s.section_id.startswith("plan:")  # projected seats are flex, not sections
            and {(m.day, m.start_min, m.end_min) for m in s.meetings} not in patterns
            for s in secs
        )
    }
    free = {}
    for c, secs in co.items():
        free[c] = 0
        for s in secs:
            if s.max_capacity > 0:
                free[c] |= 3 & ~_occ(s)

    def g_of(sid, eng):
        g = 3
        for c in demand[sid]:
            if c != eng and c in co:
                g &= free[c]
        return g

    def english_side(eng):
        bundled = [
            (s.section_id, _occ(s), s.max_capacity)
            for s in board.values()
            if s.course_code == eng and _occ(s) in (1, 2)
        ]
        flex = sum(unplaced.get(eng, ()))
        splits = [
            bundled + [x for x in (("flexAM", 1, u), ("flexPM", 2, flex - u)) if x[2]]
            for u in range(flex + 1)
        ]
        opened = 0
        for bit in (1, 2):
            if sum(c for _e, b, c in bundled if b == bit) + flex > 0:
                opened |= bit
        return splits, sum(c for _e, _b, c in bundled) + flex, opened

    def shortfall(eng, course, pair):
        splits, cap_e, _opened = english_side(eng)
        need = min(len(pair), cap_e, sum(k.max_capacity for k in co[course]))
        best = 0
        for secs in splits:
            edges = [("src", "s:" + sid, 1) for sid in pair]
            for sid in pair:
                g = g_of(sid, eng)
                edges += [("s:" + sid, "i:" + e, 1) for e, b, _c in secs if b & g]
            for e, b, c in secs:
                edges.append(("i:" + e, "o:" + e, c))
                edges += [
                    ("o:" + e, "k:" + k.section_id, INF) for k in co[course] if not _occ(k) & b
                ]
            edges += [("k:" + k.section_id, "snk", k.max_capacity) for k in co[course]]
            best = max(best, _flow(edges))
        return need - best

    total = blocked = 0
    for eng in sorted(c for c in co if ea.is_english_course(c) and c not in off):
        students = sorted(sid for sid, cs in demand.items() if eng in cs)
        splits, cap_e, opened = english_side(eng)
        blocked += sum(1 for sid in students if not opened & g_of(sid, eng))
        seat = 0
        for secs in splits:
            edges = [("src", "s:" + sid, 1) for sid in students]
            for sid in students:
                g = g_of(sid, eng)
                edges += [("s:" + sid, "e:" + e, 1) for e, b, _c in secs if b & g]
            edges += [("e:" + e, "snk", c) for e, _b, c in secs]
            seat = max(seat, _flow(edges))
        total += min(len(students), cap_e) - seat
        for c in sorted(co):
            if c == eng:
                continue
            pair = [sid for sid in students if c in demand[sid]]
            if not pair:
                continue
            if ea.is_english_course(c) and c not in off:
                if c < eng:
                    continue  # the English pair once, under the smaller key
                total += max(shortfall(eng, c, pair), shortfall(c, eng, pair))
            else:  # a co-course, or an unmeasured English course: forward only
                total += shortfall(eng, c, pair)
    return total, blocked


def _random_board(rng: random.Random, eng: str, *, offpattern=False, both_english=None):
    other = _key("ENG102" if eng.startswith("ENG101") else "ENG101")
    courses = [f"C{i}::CO" for i in range(rng.randint(1, 4))]

    def seats() -> int:
        return 0 if rng.random() < 0.12 else rng.randint(1, 8)

    def english_times():
        if offpattern and rng.random() < 0.2:
            return rng.choice([[(TUE, 540, 720)], AM[:2] + PM[:2], AM[:1]])
        return rng.choice([AM, PM])

    board = {}
    for k in range(rng.randint(1, 3)):
        board[f"E{k}"] = _sec(f"E{k}", eng, english_times(), cap=seats())
    if (rng.random() < 0.4) if both_english is None else both_english:
        courses.append(other)
        for k in range(rng.randint(1, 2)):
            board[f"F{k}"] = _sec(f"F{k}", other, english_times(), cap=seats())
    for course in courses:
        if course == other:
            continue
        for k in range(rng.randint(1, 3)):
            meetings = [(rng.randrange(5), *rng.choice(_SLOTS)) for _ in range(rng.randint(1, 2))]
            sid = f"{course}_{k}"
            board[sid] = _sec(sid, course, meetings, cap=seats())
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
    """Pins the aggregation (classes on the grid, Free from seated sections, F_i,
    blocked students in the need, the English pair as its larger orientation),
    on boards with 0-seat sections, off-grid times and off-pattern English.

    Mutations: Free(C) as the intersection over C's sections; Free from a 0-seat
    section; need without the blocked students.
    """
    rng = random.Random(1000 * seed + int(code[-1]))
    for _ in range(60):
        board, demand = _random_board(rng, _key(code), offpattern=True)
        report = ea.english_access_report(board, demand)
        want = _student_level_v(board, demand)
        assert (report["violations"], report["blocked_students"]) == want
        assert ea.english_access_violations(board, demand) == want[0]


# ── Rule: sections without a seat ───────────────────────────────────────


@english
def test_zero_seat_sections_free_nothing(code: str) -> None:
    """Pins Free(C) from sections with seats > 0, and an all-zero course = no course.

    A 0-seat section seats nobody, so it frees no bundle: C below is one 0-seat
    N section and one 50-seat AM section, and AM English is out of every
    student's reach (the seating loses all 50). Counting the 0-seat section
    (Free from any section) reads V = 50, B = 0. A course whose every section
    has 0 seats imposes nothing (counting it would block everyone).
    """
    eng, math = _key(code), "MATH101::CALCULUS"
    demand = {f"s{i:02d}": [eng, math] for i in range(50)}
    board = _board(
        _sec("E_AM", eng, AM, cap=60),
        _sec("C_ZERO", math, [(TUE, 600, 675)], cap=0),
        _sec("C_ZX", math, [(SUN, 600, 700), (SUN, 800, 900)], cap=0),
        _sec("C_AM", math, [(MON, 600, 675)], cap=50),
    )
    report = ea.english_access_report(board, demand)
    assert (report["violations"], report["blocked_students"]) == (100, 50)
    assert _student_level_v(board, demand) == (100, 50)
    assert _seating(board, demand) == 50
    assert report["pairs"][0]["classes"] == {"N": 0, "A": 0, "P": 50, "X": 0}
    assert report["pairs"][0]["binding_sections"] == []  # a 0-seat X section is never named

    # Every section of C has 0 seats: C imposes nothing, exactly as if unplaced.
    zero = _board(
        _sec("E_AM", eng, AM, cap=60), _sec("C_X", math, [(SUN, 600, 700), (SUN, 800, 900)], cap=0)
    )
    absent = _board(_sec("E_AM", eng, AM, cap=60))
    assert ea.english_access_report(zero, demand) == ea.english_access_report(absent, demand)
    assert ea.english_access_report(zero, demand)["violations"] == 0
    assert _student_level_v(zero, demand) == (0, 0)

    # An English course with no seat at all is not measured either.
    no_seat = _board(_sec("E_AM", eng, AM, cap=0), _sec("C_AM", math, [(MON, 600, 675)], cap=50))
    report = ea.english_access_report(no_seat, demand)
    assert (report["violations"], report["blocked_students"], report["by_course"]) == (0, 0, {})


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
    other = _key(_other(code))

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


# ── Rule: monotone under narrowing ──────────────────────────────────────


def _blocking_case(eng: str):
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
    return board, demand, _sec("D_X", "D::THREE", [(SUN, 600, 700), (SUN, 800, 900)], cap=30)


@english
def test_a_blocking_placement_never_lowers_v(code: str) -> None:
    """The attack's hand case: placing D (both bundles) blocks 15 of 20 students.

    Before: T = 0, S(E,C) = S(E,K) = 10 - 5 = 5, V = 10, B = 0. After: T = 5 (5
    routable seated of min(20, 10)), S(E,C) = S(E,K) = 10 - 5 = 5 (the blocked
    stay in need), S(E,D) = min(15, 10, 30) - 0 = 10: V = 25, B = 15. The old
    s' (routable students only) read V 10 -> 5. Pins: blocked students stay in
    every pair's need.
    """
    eng = _key(code)
    board, demand, d_x = _blocking_case(eng)
    before = ea.english_access_report(board, demand)
    board["D_X"] = d_x
    after = ea.english_access_report(board, demand)

    assert (before["violations"], before["blocked_students"]) == (10, 0)
    assert (after["violations"], after["blocked_students"]) == (25, 15)
    assert after["by_course"][eng]["unseated"] == 5
    assert [
        (p["course"], p["shared"], p["students"]["blocked"], p["need"], p["flow"])
        for p in after["pairs"]
    ] == [
        ("D::THREE", 15, 15, 10, 0),
        ("C::ONE", 20, 15, 10, 5),
        ("K::TWO", 20, 15, 10, 5),
    ]
    assert _student_level_v(board, demand) == (25, 15)
    # The ledger prices the same placement as +15, never as a gain.
    del board["D_X"]
    ledger = ea.EnglishAccessLedger(demand, placed=board.values(), unplaced={"D::THREE": [30]})
    assert ledger.violations == 10
    assert ledger.delta("D::THREE", ea.CLASS_X) == 15
    assert all(ledger.delta("D::THREE", cls) >= 0 for cls in range(4))


# ── Rule: ENG101 and ENG102 are interchangeable ─────────────────────────


def _swap(board, demand, a: str, b: str):
    rename = {a: b, b: a}
    swapped = {
        sid: _sec(
            sid,
            rename.get(s.course_code, s.course_code),
            [(m.day, m.start_min, m.end_min) for m in s.meetings],
            cap=s.max_capacity,
        )
        for sid, s in board.items()
    }
    return swapped, {sid: [rename.get(c, c) for c in cs] for sid, cs in demand.items()}, rename


def _signature(board, demand, rename=None):
    rename = rename or {}
    name = lambda c: rename.get(c, c)  # noqa: E731
    report = ea.english_access_report(board, demand)
    return (
        report["violations"],
        ea.english_access_violations(board, demand),
        report["blocked_students"],
        {name(e): row["unseated"] for e, row in report["by_course"].items()},
        {
            frozenset((name(p["english"]), name(p["course"]))): p["shortfall"]
            for p in report["pairs"]
        },
    )


@english
def test_english_pair_counts_its_larger_orientation(code: str) -> None:
    """Pins max(S(E1, E2), S(E2, E1)) for the English pair.

    X (the course under test) is PM 30, Y AM 40, C holds AM (MON 11:00) 40; ten
    students take all three. Through X's bundles nobody is blocked (S = 0);
    through Y's every student is blocked (Free(X) = {AM}, Free(C) = {PM}), so
    S(Y, X) = 10. V = T(Y) 10 + pair 10 + S(Y, C) 10 = 30 whichever course is
    ENG101. Mutation: the smaller key's orientation only reads 20 for ENG101.
    """
    x, y, c = _key(code), _key(_other(code)), "C::ONE"
    board = _board(
        _sec("X_PM", x, PM, cap=30),
        _sec("Y_AM", y, AM, cap=40),
        _sec("C_AM", c, [(MON, 660, 735)], cap=40),
    )
    demand = {f"s{i}": [x, y, c] for i in range(10)}
    report = ea.english_access_report(board, demand)
    assert (report["violations"], report["blocked_students"]) == (30, 10)
    assert ea.english_access_violations(board, demand) == 30
    assert _student_level_v(board, demand) == (30, 10)
    (pair,) = [p for p in report["pairs"] if p["course"] != c]
    assert (pair["english"], pair["course"]) == (_key("ENG101"), _key("ENG102"))
    assert pair["shortfall"] == 10
    assert pair["orientation"] == y
    # The numbers are Y's orientation, so the sections described are X's.
    assert pair["co_course"] == x
    assert {o["english"]: o["shortfall"] for o in pair["orientations"]} == {x: 0, y: 10}
    assert (pair["need"], pair["flow"], pair["students"]["blocked"]) == (10, 0, 10)
    swapped, demand2, rename = _swap(board, demand, x, y)
    assert _signature(swapped, demand2, rename) == _signature(board, demand)


@english
def test_english_pair_is_symmetric_under_a_label_swap(code: str) -> None:
    """Pins R2 (ENG101 = ENG102): swapping the two labels on the board and the
    demand keeps V, B, every course's T and every pair's S, on 40 random boards
    with both courses. Mutation: count the English pair in one orientation."""
    rng = random.Random(500 + int(code[-1]))
    eng, other = _key(code), _key(_other(code))
    for _ in range(40):
        board, demand = _random_board(rng, eng, both_english=True)
        swapped, demand2, rename = _swap(board, demand, eng, other)
        assert _signature(swapped, demand2, rename) == _signature(board, demand)


# ── Ledger: incremental deltas telescope to the from-scratch V ──────────

_BUNDLE_CLASSES = (ea.CLASS_P, ea.CLASS_A)  # an English section in AM / in PM


@english
def test_ledger_delta_equals_recompute(code: str) -> None:
    """Pins the ledger's affected-term bookkeeping, its projection, and monotonicity:
    from an empty projected board every placement only narrows, so every delta is
    >= 0 (the incident sequence and 40 random placement orders).

    Mutation: let a co-course's placement re-measure only English courses it IS
    (not those whose students take it) and the deltas stop matching; drop the
    blocked students from the pair need and a delta goes negative.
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
        classes = _BUNDLE_CLASSES if course == eng else range(4)
        assert all(quoted[cls] >= 0 for cls in classes)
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

    # Seeded random boards: every delta (quoted for every class, and applied) is
    # >= 0 and equals the from-scratch difference; the sum is the final V.
    rng = random.Random(int(code[-1]))
    boards = 0
    for _ in range(48):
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
            # An English section's policy placements are its two bundles (an
            # off-pattern English section removes bundle seats and may lower V).
            classes = _BUNDLE_CLASSES if ea.is_english_course(sec.course_code) else range(4)
            quotes = [ledger.delta(sec.course_code, cls, sec.max_capacity) for cls in classes]
            assert min(quotes) >= 0
            quoted = ledger.delta(sec.course_code, sec.meetings, sec.max_capacity)
            before = ledger.from_scratch()
            delta = ledger.apply(sec)
            assert delta == quoted == ledger.from_scratch() - before
            assert delta >= 0
            total += delta
        assert total == ledger.violations == ea.english_access_violations(board, demand)
        boards += 1
    assert boards >= 40


@english
def test_ledger_projection_matches_a_materialised_board(code: str) -> None:
    """Pins the projection (design E.21) against the independent student-level
    reading: every planned co-course section as an N section at its planned
    seats, English planned seats at every AM/PM split. Written without the
    module's facts. Mutation: a projected co-course section that is no N seat."""
    eng = _key(code)
    rng = random.Random(40 + int(code[-1]))
    checks = 0
    for _ in range(16):
        board, demand = _random_board(rng, eng, both_english=rng.random() < 0.5)
        rest: dict[str, list[int]] = {}
        for sec in board.values():
            rest.setdefault(sec.course_code, []).append(sec.max_capacity)
        ledger = ea.EnglishAccessLedger(demand, unplaced={c: list(b) for c, b in rest.items()})
        assert ledger.violations == _student_level_v({}, demand, rest)[0] == 0
        order = list(board.values())
        rng.shuffle(order)
        placed: dict[str, SectionState] = {}
        for sec in order:
            ledger.apply(sec)
            placed[sec.section_id] = sec
            rest[sec.course_code].remove(sec.max_capacity)
            projected = {c: b for c, b in rest.items() if b}
            want = _student_level_v(placed, demand, projected)
            assert ledger.violations == want[0]
            rows = [
                (s.course_code, ea.occ_class(s.meetings), s.max_capacity) for s in placed.values()
            ]
            # The public (V, B) under the same projection (the greedy's report).
            assert ea.projected_english_access_counts(rows, projected, demand) == want
            checks += 1
    assert checks > 60


@english
def test_ledger_removes_the_placed_section_from_the_projection(code: str) -> None:
    """Pins which planned section a placement takes out of the projection.

    C plans a 10-seat and a 40-seat section. Placing the 40-seat one in the PM
    window leaves the 10-seat one projected (N = 10): pi = min(40, 10, 40) = 10,
    S = 40 - 10 = 30. Removing the first planned block instead leaves N = 40 and
    reads 0. Then the 10-seat one in PM too: C holds PM only, all 40 students
    are blocked: T = 40, S = 40, V = 80.
    """
    eng, c = _key(code), "C::ONE"
    demand = {f"s{i:02d}": [eng, c] for i in range(40)}
    ledger = ea.EnglishAccessLedger(
        demand, placed=[_sec("E_PM", eng, PM, cap=40)], unplaced={c: [10, 40]}
    )
    assert ledger.violations == 0
    assert ledger.delta(c, ea.CLASS_A, 40) == 30
    assert ledger.delta(c, ea.CLASS_A, 10) == 0  # the 40-seat one stays projected
    assert ledger.apply(_sec("C_40", c, [(MON, 800, 875)], cap=40)) == 30
    placed = _board(_sec("E_PM", eng, PM, cap=40), _sec("C_40", c, [(MON, 800, 875)], cap=40))
    assert (
        ledger.violations
        == ledger.from_scratch()
        == _student_level_v(placed, demand, {c: [10]})[0]
        == 30
    )
    assert ledger.apply(_sec("C_10", c, [(WED, 800, 875)], cap=10)) == 50
    placed["C_10"] = _sec("C_10", c, [(WED, 800, 875)], cap=10)
    assert ledger.violations == ea.english_access_violations(placed, demand) == 80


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


# ── Report contract ─────────────────────────────────────────────────────


@english
def test_report_contract(code: str) -> None:
    """Pins the report's fields on one board with several pairs.

    E: AM 25, PM 15. Students: 12 E+C1,
    14 E+C2, 3 E+C1+D, 4 E only, 2 E+K (PM only), 5 E+L (AM only), 4 E+D,
    2 E+C2+D; D holds both bundles, so 9 are blocked. d = 46, cap = 40,
    seat = 37: T = 3, capacity_short = 6 (d - seat would be 9).
    C1 (N 5, A 30, X 10): alpha 12, pi = min(15, 5, 12) = 5 binds the A section,
    flow 12, need 15: S = 3. C2 (P 14, A 3, X 5): alpha = min(25, 3, 14) = 3
    binds P; pi = min(15, 14, 14) = 14 with N+P = 14 EQUAL to the bound, so the
    A section is not binding; flow 14, need 16: S = 2. D (X 15): S = 9 - 0.
    Mutations: binding without X sections or with <=; shared without the blocked;
    co_course dropped; pairs ascending; free_students AM/PM swapped;
    capacity_short from seat_bound.
    """
    eng = _key(code)
    c1, c2, d, k, lc = "C1::ONE", "C2::TWO", "D::THREE", "K::FOUR", "L::FIVE"
    board = _board(
        _sec("E_AM", eng, AM, cap=25),
        _sec("E_PM", eng, PM, cap=15),
        _sec("C1_N", c1, [(TUE, 780, 855)], cap=5),
        _sec("C1_A", c1, [(MON, 780, 855)], cap=30),
        _sec("C1_X", c1, [(SUN, 600, 675), (SUN, 840, 915)], cap=10),
        _sec("C2_P", c2, [(MON, 600, 675)], cap=14),
        _sec("C2_A", c2, [(WED, 780, 855)], cap=3),
        _sec("C2_X", c2, [(THU, 600, 675), (THU, 840, 915)], cap=5),
        _sec("D_X", d, [(THU, 540, 615), (WED, 840, 915)], cap=15),
        _sec("K_P", k, [(THU, 630, 705)], cap=20),
        _sec("L_A", lc, [(SUN, 810, 885)], cap=20),
    )
    groups = [
        (12, [c1]),
        (14, [c2]),
        (3, [c1, d]),
        (4, []),
        (2, [k]),
        (5, [lc]),
        (4, [d]),
        (2, [c2, d]),
    ]
    demand = {}
    for g, (count, courses) in enumerate(groups):
        for i in range(count):
            demand[f"g{g}s{i:02d}"] = [eng, *courses]

    report = ea.english_access_report(board, demand)

    assert (report["violations"], report["blocked_students"]) == (17, 9)
    assert _student_level_v(board, demand) == (17, 9)
    assert report["capacity_short"] == {eng: 6}
    assert report["by_course"][eng] == {
        "demand": 46,
        "seats": {"AM": 25, "PM": 15},
        "free_students": {"AM": 5, "PM": 2, "both": 30},
        "blocked": 9,
        "seat_bound": 37,
        "unseated": 3,
        "pair_shortfall": 14,
        "violations": 17,
        "capacity_short": 6,
    }
    assert [(p["course"], p["shortfall"]) for p in report["pairs"]] == [(d, 9), (c1, 3), (c2, 2)]
    by = {p["course"]: p for p in report["pairs"]}
    assert by[d] == {
        "english": eng,
        "course": d,
        "co_course": d,
        "shared": 9,
        "need": 9,
        "flow": 0,
        "shortfall": 9,
        "classes": {"N": 0, "A": 0, "P": 0, "X": 15},
        "students": {"AM": 0, "PM": 0, "both": 0, "blocked": 9},
        "binding_sections": ["D_X"],
    }
    assert (by[c1]["shared"], by[c1]["need"], by[c1]["flow"]) == (15, 15, 12)
    assert by[c1]["students"] == {"AM": 0, "PM": 0, "both": 12, "blocked": 3}
    assert by[c1]["binding_sections"] == ["C1_A", "C1_X"]
    assert by[c1]["classes"] == {"N": 5, "A": 30, "P": 0, "X": 10}
    assert (by[c2]["shared"], by[c2]["need"], by[c2]["flow"]) == (16, 16, 14)
    assert by[c2]["binding_sections"] == ["C2_P", "C2_X"]
    assert by[c2]["classes"] == {"N": 0, "A": 3, "P": 14, "X": 5}


@english
def test_english_pair_tie_takes_the_smaller_keys_orientation(code: str) -> None:
    """Pins the tie-break (``>=``): on equal orientations the row is the smaller key's.

    X (the course under test) has one AM section of 20; Y has P 10 and A 10; 20
    students take both. Through X's bundles only Y's A section fits beside X's
    AM: S = 20 - 10, binding Y's P section. Through Y's bundles X holds AM, so
    only Y's PM seats route: S = 20 - 10, nothing binding. T(X) = 0 and T(Y) = 10,
    so V = 20 for either code. Mutation: ``>`` in the tie-break takes ENG102's
    orientation, its binding sections and ``co_course``.
    """
    x, y = _key(code), _key(_other(code))
    small, large = sorted((x, y))
    board = _board(
        _sec("X_AM", x, AM, cap=20),
        _sec("Y_AM", y, AM, cap=10),
        _sec("Y_PM", y, PM, cap=10),
    )
    demand = {f"s{i:02d}": [x, y] for i in range(20)}
    report = ea.english_access_report(board, demand)
    assert (report["violations"], report["blocked_students"]) == (20, 0)
    assert _student_level_v(board, demand) == (20, 0)
    (pair,) = report["pairs"]
    first, second = pair["orientations"]
    assert (first["english"], second["english"]) == (small, large)
    assert first["shortfall"] == second["shortfall"] == 10
    assert first["binding_sections"] != second["binding_sections"]
    assert pair["orientation"] == small
    assert pair["co_course"] == large
    for field in ("shared", "need", "flow", "classes", "students", "binding_sections"):
        assert pair[field] == first[field], field


@english
def test_english_pattern_bundle_reads_the_policy_patterns(code: str) -> None:
    """Pins the pattern check: exact policy patterns only, duplicates counted once."""
    shifted = [(d, 538, 718) for d in ENGLISH_DAYS]  # 08:58-11:58: occupies AM
    assert ea.english_pattern_bundle(_meetings(AM)) == ea.AM_BIT
    assert ea.english_pattern_bundle(_meetings(PM)) == ea.PM_BIT
    assert ea.english_pattern_bundle(_meetings(AM + AM)) == ea.AM_BIT  # two board copies
    assert ea.english_pattern_bundle(_meetings(AM + PM)) is None
    assert ea.english_pattern_bundle(_meetings(AM[:1])) is None
    assert ea.english_pattern_bundle(_meetings(AM + [(TUE, 540, 615)])) is None
    assert ea.english_pattern_bundle(_meetings(shifted)) is None
    assert ea.occ_class(_meetings(shifted)) == ea.CLASS_P
    assert ea.english_pattern_bundle([]) is None
    rows = [{"day": "SUN", "start": "13:00", "end": "16:00"}] + [
        {"day": day, "start": "13:00", "end": "16:00"} for day in ("MON", "WED", "THU")
    ]
    assert ea.english_pattern_bundle(rows) == ea.PM_BIT


@english
def test_off_pattern_english_is_unmeasured(code: str) -> None:
    """Pins soundness on off-pattern English: such a course is never measured.

    E has one 10-seat section on SUN 09:00-12:00 only (it occupies AM but is no
    policy pattern); C is MON 10:00-11:15; five students take both. Every student
    can sit in both, yet the old rule counted the section as a full AM bundle and
    read V = 10, B = 5. Now E is ``unmeasured`` with V = 0. A 0-seat off-pattern
    section seats nobody, so it leaves its course measured. Mutation: classify
    English by occupancy alone, and V = 10 again.
    """
    eng, c = _key(code), "C::ONE"
    board = _board(
        _sec("E_SUN", eng, [(SUN, 540, 720)], cap=10),
        _sec("C_1", c, [(MON, 600, 675)], cap=10),
    )
    demand = {f"s{i}": [eng, c] for i in range(5)}
    assert _seating(board, demand) == 0
    report = ea.english_access_report(board, demand)
    assert (report["violations"], report["blocked_students"]) == (0, 0)
    assert ea.english_access_violations(board, demand) == 0
    assert _student_level_v(board, demand) == (0, 0)
    assert report["by_course"] == {} and report["pairs"] == [] and report["capacity_short"] == {}
    assert report["unmeasured"] == {
        eng: {"reason": "off_pattern", "sections": ["E_SUN"], "seats": 10}
    }

    shifted = _board(
        _sec("E_SHIFT", eng, [(d, 538, 718) for d in ENGLISH_DAYS], cap=10),
        _sec("C_1", c, [(MON, 600, 675)], cap=10),
    )
    assert ea.english_access_report(shifted, demand)["unmeasured"][eng]["sections"] == ["E_SHIFT"]
    assert ea.english_access_violations(shifted, demand) == 0

    # A 0-seat off-pattern section seats nobody: E stays measured (V = 10, B = 5).
    measured = _board(
        _sec("E_AM", eng, AM, cap=10),
        _sec("E_OFF", eng, [(TUE, 540, 720)], cap=0),
        _sec("C_1", c, [(MON, 600, 675)], cap=10),
    )
    report = ea.english_access_report(measured, demand)
    assert report["unmeasured"] == {}
    assert (report["violations"], report["blocked_students"]) == (10, 5)
    assert _student_level_v(measured, demand) == (10, 5)


@english
def test_off_pattern_partner_counts_forward_only(code: str) -> None:
    """Pins the English pair beside an unmeasured English course.

    X (the course under test) is PM 30; Y's only section is SUN 13:00-16:00 (off
    pattern, class A) of 40; ten students take both, so all are blocked and lose
    one of the two. Y has no term of its own; X counts T = 10 and the forward
    pair S(X, Y) = 10 whichever key is smaller: V = 20, B = 10. Mutation: skip the
    pair when Y < X (the smaller-key rule), and V = 10 for ENG102.
    """
    x, y = _key(code), _key(_other(code))
    board = _board(
        _sec("X_PM", x, PM, cap=30),
        _sec("Y_SUN", y, [(SUN, 780, 960)], cap=40),
    )
    demand = {f"s{i}": [x, y] for i in range(10)}
    assert _seating(board, demand) == 10
    report = ea.english_access_report(board, demand)
    assert (report["violations"], report["blocked_students"]) == (20, 10)
    assert ea.english_access_violations(board, demand) == 20
    assert _student_level_v(board, demand) == (20, 10)
    assert set(report["by_course"]) == {x}
    assert set(report["unmeasured"]) == {y}
    (pair,) = report["pairs"]
    assert (pair["english"], pair["course"], pair["co_course"]) == (x, y, y)
    assert pair["shortfall"] == 10 and "orientations" not in pair
    rows = [(s.course_code, ea.occ_class(s.meetings), s.max_capacity) for s in board.values()]
    assert ea.projected_english_access_counts(rows, {}, demand, unmeasured={y}) == (20, 10)


@english
def test_off_pattern_moves_in_the_delta_form_and_the_ledger(code: str) -> None:
    """Pins the delta form and the ledger when an English section goes off pattern.

    The incident (V = 27); ENG_2 moved to SUN 13:00-16:00 only makes the course
    unmeasured, so V = 0 and the delta is -27 (and +27 back). The ledger, fed the
    same placements one by one, quotes and applies the same deltas and agrees
    with its from-scratch oracle. Mutations: the early return on an unchanged
    class (both meetings are class A); the ledger ignoring the pattern.
    """
    eng = _key(code)
    off = [(SUN, 780, 960)]
    demand = _shared(eng)
    board = _incident(eng)
    v_before = ea.english_access_report(board, demand)["violations"]
    assert v_before == 27
    moved = dict(board)
    moved["ENG_2"] = _sec("ENG_2", eng, off)
    v_after = ea.english_access_report(moved, demand)["violations"]
    assert v_after == 0
    assert ea.english_access_delta(moved, demand, {"ENG_2": board["ENG_2"].meetings}) == -27
    assert ea.english_access_delta(board, demand, {"ENG_2": moved["ENG_2"].meetings}) == 27
    assert not move_worsens_english_access(moved, demand, {"ENG_2": board["ENG_2"].meetings})

    ledger = ea.EnglishAccessLedger(demand, unplaced={eng: [50, 50], STAT: [50, 50]})
    assert ledger.violations == 0
    for sec in (board["STAT103_S1"], board["STAT103_S2"], board["ENG_1"]):
        ledger.apply(sec)
    quote = ledger.delta(eng, moved["ENG_2"].meetings)
    assert quote == 0 - ledger.violations  # the course becomes unmeasured
    assert ledger.delta(eng, ea.CLASS_A) == 27 - ledger.violations  # on pattern: the incident
    assert ledger.delta(eng, board["ENG_2"].meetings) == 27 - ledger.violations
    assert ledger.apply(moved["ENG_2"]) == quote
    assert ledger.violations == ledger.from_scratch() == v_after == 0

    seeded = ea.EnglishAccessLedger(demand, placed=list(moved.values()))
    assert seeded.violations == seeded.from_scratch() == 0
    seeded_on = ea.EnglishAccessLedger(demand, placed=list(board.values()))
    assert seeded_on.violations == seeded_on.from_scratch() == 27


@english
def test_an_unplaced_state_is_not_a_section(code: str) -> None:
    """Pins: a section state with no meeting is not on the board.

    A repair that unplaces every meeting of a section leaves a zero-meeting state;
    counted as an N section it freed both bundles and hid the V rise of the board
    actually persisted (phase-2 attack, local 665: reported 0, persisted 0 -> 30).
    STAT103 S1 at 14:45 (A) and S2 unplaced: every English student is blocked,
    V = T 77 + S 50 = 127, exactly as with S2 absent. Placing S2 at 16:00 (class N,
    the same class as no meeting) gives V = 27, delta -100. Mutations: count the
    ghost as an N section; the delta form's early return on equal classes.
    """
    eng = _key(code)
    demand = _shared(eng)
    ghost = _incident(eng, s2=[])
    ghost["STAT103_S1"] = _sec("STAT103_S1", STAT, S2_TIMES)
    absent = {sid: sec for sid, sec in ghost.items() if sid != "STAT103_S2"}
    want = (127, 77)
    for board in (ghost, absent):
        report = ea.english_access_report(board, demand)
        assert (report["violations"], report["blocked_students"]) == want
        assert ea.english_access_violations(board, demand) == 127
    assert _student_level_v(absent, demand) == want
    assert ea.placed_section_count(ghost) == ea.placed_section_count(absent) == 3
    assert ea.english_access_band(ghost, demand, {})["placed_sections"] == 3

    placed = dict(ghost)
    placed["STAT103_S2"] = _sec("STAT103_S2", STAT, S1_TIMES)  # 16:00-17:15, class N
    assert ea.english_access_report(placed, demand)["violations"] == 27
    assert ea.english_access_delta(placed, demand, {"STAT103_S2": []}) == -100
    assert (
        ea.english_access_delta(ghost, demand, {"STAT103_S2": placed["STAT103_S2"].meetings}) == 100
    )
    assert ea.placed_section_count(placed) == 4

    seeded = ea.EnglishAccessLedger(demand, placed=list(ghost.values()))
    assert seeded.violations == seeded.from_scratch() == 127


def test_guard_rank_floors_and_caps() -> None:
    """Pins english_access_guard_rank = 1000 * min(max(delta, 0), 999) (design E.24):
    never negative (a rank must not reward an option) and always < 10**6."""
    deltas = (-(10**6), -27, -1, 0, 1, 27, 998, 999, 1000, 10**9)
    assert [ea.english_access_guard_rank(d) for d in deltas] == [
        0,
        0,
        0,
        0,
        1000,
        27000,
        998000,
        999000,
        999000,
        999000,
    ]
    assert all(0 <= ea.english_access_guard_rank(d) < 10**6 for d in range(-3000, 3000))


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


# ── Score (design B): English tolerance 0, no tier pin ──────────────────


def _profile(sid: str) -> StudentProfile:
    return StudentProfile(sid, "AI", [], RiskTier.C, 1.0)


def _unresolved(sid: str, course: str) -> StudentAssignmentState:
    state = StudentAssignmentState(student_id=sid)
    state.unresolved_courses = {course: UnresolvedReason(course, "all_clash")}
    return state


@english
@pytest.mark.parametrize("bare", [False, True])
@pytest.mark.parametrize("tolerance", [1, 3, 5])
def test_english_tolerance_is_zero_while_other_t2_courses_keep_the_global_one(
    code: str, bare: bool, tolerance: int
) -> None:
    """Pins the per-course tolerance in the tiered assembly: 0 for the policy's
    English courses, the global value for every other T2 course, look-alike codes
    included (ENG103, ENGL103, ENG1010, ENG102A).

    Mutations: tolerance 0 by an ``ENG1`` prefix (ENG103/ENG1010 get 0); English
    tolerance = global - 3 (wrong at tolerance 5).
    """
    eng = code if bare else _key(code)
    service = "CS111::INTRO_PROGRAMMING"
    tiers = {eng: "T2", service: "T2", **{f"{c}::X": "T2" for c in LOOKALIKES}}
    states = {f"e{i}": _unresolved(f"e{i}", eng) for i in range(2)}
    for course in [service, *(f"{c}::X" for c in LOOKALIKES)]:
        states.update(
            {f"{course}{i}": _unresolved(f"{course}{i}", course) for i in range(tolerance)}
        )
    profiles = {sid: _profile(sid) for sid in states}

    with override_settings(
        TIMETABLE_TIERED_OBJECTIVE_ENABLED=True,
        TIMETABLE_TIERED_T2_TOLERANCE=tolerance,
        TIMETABLE_TIERED_SOFT_GAP_BUDGET=0,
    ):
        score = evaluate_assignability_lexicographic(states, profiles, {}, None, tiers)
        assert len(score) == 9
        assert score[TI_T2_OVER] == 2  # both English students are near-hard
        assert score[TI_SOFT] == 5 * tolerance  # every other T2 course within tolerance

        with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
            off = evaluate_assignability_lexicographic(states, profiles, {}, None, tiers)
        assert off[TI_T2_OVER] == max(0, 2 - tolerance)  # today: English tolerates too
        assert off[TI_SOFT] == 5 * tolerance + min(2, tolerance)


@english
@pytest.mark.parametrize("rule", [True, False])
def test_english_keeps_its_plan_count_tier(code: str, rule: bool) -> None:
    """Pins no tier pin: English is classified by the plan-count rule like any
    course (T1 at 0..2 plans, T2 above, never T3), the same for ENG101 and ENG102,
    with the rule on and off. The local DB has both in all 12 plans (T2 by count).
    Mutation: pin English to T2 (a T1 English course would be demoted)."""
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule):
        for count in (0, 1, 2):
            assert classify_course_tier(code, count) == "T1"
            assert classify_course_tier(f" {code.lower()} ", count) == "T1"
        for count in (3, 12):
            assert classify_course_tier(code, count) == "T2"
        for count in (0, 1, 2, 3, 12):
            tier = classify_course_tier(code, count)
            assert tier == classify_course_tier(_other(code), count) != "T3"


@english
@pytest.mark.parametrize(("tier", "position"), [("T1", TI_T1), ("T2", TI_T2_OVER)])
@override_settings(
    TIMETABLE_TIERED_OBJECTIVE_ENABLED=True,
    TIMETABLE_TIERED_T2_TOLERANCE=3,
    TIMETABLE_TIERED_SOFT_GAP_BUDGET=0,
)
def test_an_unseated_english_student_costs_a_hard_position_in_either_tier(
    code: str, tier: str, position: int
) -> None:
    """Pins: with tiers on, one unseated English student costs a hard position
    whatever its tier: position 2 as T1, position 3 as T2 (tolerance 0), never the
    soft count. Mutation: drop the English tolerance 0 (T2 reads soft)."""
    eng = _key(code)
    states = {"e1": _unresolved("e1", eng)}
    score = evaluate_assignability_lexicographic(
        states, {"e1": _profile("e1")}, {}, None, {eng: tier}
    )
    assert score[position] == 1
    assert score[TI_SOFT] == 0
    assert sum(score[TI_T1 : TI_T2_OVER + 1]) == 1


@pytest.mark.parametrize("rule", [True, False])
def test_lookalike_codes_keep_their_tiers(rule: bool) -> None:
    """Pins the tiers of the look-alike codes: ENGL103 stays T3, the others follow counts."""
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule):
        assert classify_course_tier("ENGL103", 12) == "T3"
        assert classify_course_tier("ENGL103", 1) == "T3"
        for code in ("ENG103", "ENG1010", "ENG102A"):
            assert classify_course_tier(code, 1) == "T1"
            assert classify_course_tier(code, 12) == "T2"
