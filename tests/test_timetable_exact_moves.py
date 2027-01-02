"""The best single-meeting moves by the exact seat counts (``timetable_exact_moves``).

Checked against a brute force on many small random boards (short of times, so
moves matter, and short of seats), tiered and legacy, with locked meetings and
an ``admissible`` that refuses some moves: every move's
board counted cold by ``exact_seat_counts`` (itself checked against an
independent per-student model in ``tests/test_timetable_exact_seating.py``),
then the lists built by the rule the module states. Then the search's own
parts: the bound and dominance never rule out a move that improves, a move
proven in part is a true prefix, the moved section's weeks are the ones
``_list_weeks`` lists with the section taken, a search that runs out of time
says so, and every solve runs on one thread.
"""

from __future__ import annotations

import random
from dataclasses import replace
from time import perf_counter

import pytest
from ortools.math_opt.python import mathopt

from core.services import timetable_exact_moves as tem
from core.services.timetable_assignment_models import RiskTier, SectionMeeting
from core.services.timetable_exact_moves import (
    LEGACY_GROUPS,
    LISTS,
    TIERED_GROUPS,
    Move,
    best_single_moves,
)
from core.services.timetable_exact_seating import (
    MAX_WEEKS,
    ExactSeatingUnavailable,
    _fold_sections,
    _group_students,
    _list_weeks,
    _rules,
    exact_seat_counts,
)
from tests.test_timetable_exact_seating import (
    ENGLISH,
    _crowded_board,
    _flags,
    _random_board,
    _sec,
    _student,
    _two_triangles,
)


def _moves(sections, seed, *, per_meeting=3, locked=0.3):
    """Up to ``per_meeting`` random new times for every meeting of every
    section (same length, on the boards' grid: their three crowded days and two
    free ones, where a move ends its clashes), some locked."""
    rng = random.Random(seed)
    out = {}
    for section in sections:
        for i, meeting in enumerate(section.meetings):
            length = meeting.end_min - meeting.start_min
            for _ in range(per_meeting):
                day, start = rng.randint(0, 4), 480 + 30 * rng.randint(0, 6)
                new = (day, start, start + length)
                if new == (meeting.day, meeting.start_min, meeting.end_min):
                    continue
                meetings = tuple(
                    SectionMeeting(*new) if j == i else other
                    for j, other in enumerate(section.meetings)
                )
                key = (section.section_id, i, new)
                out[key] = Move(key, section.section_id, meetings, rng.random() < locked)
    return list(out.values())


COURSES = ["CS101::A", "CS102::B", "MATH201::C", "STAT103::D", ENGLISH, "GS111::F"]


def _clash_board(seed):
    """A board short of times, not seats: 3-6 courses, 1-2 roomy sections each,
    every meeting on two crowded days, 4-12 students wanting 2-4 courses each.
    Clashes leave requests unseated, and a move to a free day can seat them."""
    rng = random.Random(seed)
    courses = rng.sample(COURSES, rng.randint(3, 6))
    sections = []
    for course in courses:
        for k in range(rng.randint(1, 2)):
            meetings = []
            for _ in range(rng.randint(1, 2)):
                day, start = rng.randint(0, 1), 480 + 30 * rng.randint(0, 4)
                meetings.append((day, start, start + rng.choice([50, 75])))
            sections.append(_sec(f"{course}_S{k + 1}", course, meetings, rng.randint(2, 6)))
    profiles = {}
    for i in range(rng.randint(4, 12)):
        wanted = rng.sample(courses, rng.randint(2, min(4, len(courses))))
        profiles[f"s{i:02d}"] = _student(f"s{i:02d}", wanted, rng.choice(list(RiskTier)))
    tiers = {course: rng.choice(["T1", "T2", "T3"]) for course in courses}
    return sections, profiles, tiers, rng.randint(0, 2), rng.random() < 0.5


def _refuses_some(move):
    """A deterministic ``admissible``: about one move in three is refused."""
    _sid, _i, (day, start, _end) = move.key
    return (day + start // 30) % 3 != 0


def _moved(sections, move):
    return [
        replace(s, meetings=list(move.meetings)) if s.section_id == move.section_id else s
        for s in sections
    ]


def _brute(sections, profiles, tiers, moves, *, admissible=None, keep=3):
    """The module's lists, from every admissible move counted cold.

    A move's group is the first goal it changes, when that change is an
    improvement; within a group a section's row is its best move, ranked by the
    goals from the group's first one on; a list keeps the ``keep`` best rows."""
    base = exact_seat_counts(sections, profiles, tiers)["goals"]
    names, z = list(base), tuple(base.values())
    layout = TIERED_GROUPS if "t1" in base else LEGACY_GROUPS
    first = [names.index(goals[0]) for _name, goals in layout]
    group_of = {names.index(g): i for i, (_name, goals) in enumerate(layout) for g in goals}
    proven = {}
    for move in moves:
        if admissible is None or admissible(move):
            counts = exact_seat_counts(_moved(sections, move), profiles, tiers)["goals"]
            proven[move.key] = (tuple(counts.values()), move)
    lists = {}
    for g, (group, _goals) in enumerate(layout):
        for name in LISTS:
            best = {}
            for goals, move in proven.values():
                j = next((j for j in range(len(z)) if goals[j] != z[j]), None)
                if j is None or goals[j] > z[j] or group_of[j] != g:
                    continue
                if name == "unlocked" and move.locked:
                    continue
                key = goals[first[g] :]
                if move.section_id not in best or key < best[move.section_id]:
                    best[move.section_id] = key
            lists[group, name] = sorted(best.values())[:keep]
    return base, lists, {key: goals for key, (goals, _move) in proven.items()}, first


def _check(sections, profiles, tiers, moves, *, admissible=None, keep=3):
    asked = []

    def spy(move):
        asked.append(move.key)
        return admissible(move)

    got = best_single_moves(
        sections, profiles, tiers, moves, admissible=spy if admissible else None, keep=keep
    )
    base, lists, proven, first = _brute(
        sections, profiles, tiers, moves, admissible=admissible, keep=keep
    )
    assert got["goals"] == base
    assert got["complete"] is True
    assert got["moves"] == len(moves)
    layout = TIERED_GROUPS if got["layout"] == "tiered" else LEGACY_GROUPS
    assert list(got["groups"]) == [name for name, _goals in layout]
    by_key = {move.key: move for move in moves}
    for g, (group, _goals) in enumerate(layout):
        for name in LISTS:
            rows = got["groups"][group][name]
            # The same rows, best first (which of two equal sections shows may differ).
            assert [tuple(r["goals"].values())[first[g] :] for r in rows] == lists[group, name]
            assert len({by_key[r["move"]].section_id for r in rows}) == len(rows)
            for row in rows:
                # Every count shown is the moved board's own, proven in full.
                assert tuple(row["goals"].values()) == proven[row["move"]]
                if name == "unlocked":
                    assert not by_key[row["move"]].locked
    if admissible:
        assert len(asked) == len(set(asked))  # asked at most once a move
    return got


@pytest.mark.parametrize("seed", range(40))
def test_tiered_lists_match_a_brute_force(seed):
    sections, profiles, tiers, tolerance, english_rule = _clash_board(seed)
    moves = _moves(sections, seed)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        _check(sections, profiles, tiers, moves, admissible=_refuses_some if seed % 2 else None)


@pytest.mark.parametrize("seed", range(10))
def test_on_boards_short_of_seats_the_lists_match_a_brute_force_too(seed):
    sections, profiles, tiers, tolerance, english_rule = _crowded_board(seed, 2, 8)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        _check(sections, profiles, tiers, _moves(sections, seed), admissible=_refuses_some)


@pytest.mark.parametrize("seed", range(20))
def test_legacy_lists_match_a_brute_force(seed):
    sections, profiles, _tiers, _tolerance, _english = _clash_board(500 + seed)
    moves = _moves(sections, seed)
    with _flags(tiered=False):
        got = _check(sections, profiles, None, moves, admissible=_refuses_some)
    assert got["layout"] == "legacy"


def _no_bound(search, candidates):
    """Every bound 0, which no count is below: no move is ruled out before it is
    counted, and none dominates another."""
    for candidate in candidates:
        candidate.bound = (0,) * len(search.goals)


@pytest.mark.parametrize("seed", range(20))
def test_with_no_bound_the_lists_still_match_a_brute_force(monkeypatch, seed):
    """Without the bound, a move that ties on every goal but the last and loses on
    that one is counted in full (whether a move can still make a list is asked
    after every goal but the last). It improves nothing, so it is never listed."""
    monkeypatch.setattr(tem._Search, "_bounds", _no_bound)
    tiered = seed % 2 == 0
    sections, profiles, tiers, tolerance, english_rule = _clash_board(seed)
    moves = _moves(sections, seed)
    with _flags(tiered=tiered, tolerance=tolerance, english_rule=english_rule):
        got = _check(
            sections,
            profiles,
            tiers if tiered else None,
            moves,
            admissible=_refuses_some if seed % 4 < 2 else None,
        )
    assert got["layout"] == ("tiered" if tiered else "legacy")


@pytest.mark.parametrize("tiered", [True, False])
def test_a_move_that_only_loses_seats_is_never_listed(monkeypatch, tiered):
    """A student wants A, C and D (flexible courses), and A and C clash. D on
    Sunday too ties on every goal but the last (the student is unseated either
    way) and loses one more seat there: with no bound it is counted in full,
    and it is never listed. C on Wednesday seats everything."""
    monkeypatch.setattr(tem._Search, "_bounds", _no_bound)
    counted = {}
    real = tem._Search.evaluate

    def spy(self, candidate, useful):
        counted[candidate.move.key] = got = real(self, candidate, useful)
        return got

    monkeypatch.setattr(tem._Search, "evaluate", spy)
    sections = [
        _sec("A_S1", "A::A", [(0, 480, 555)], 1),
        _sec("C_S1", "C::C", [(0, 480, 555)], 1),
        _sec("D_S1", "D::D", [(2, 480, 555)], 1),
    ]
    profiles = {"s1": _student("s1", ["A::A", "C::C", "D::D"])}
    moves = [
        Move("D to Sunday", "D_S1", (SectionMeeting(0, 480, 555),)),
        Move("C to Wednesday", "C_S1", (SectionMeeting(3, 480, 555),)),
    ]
    tiers = {course: "T3" for course in ("A::A", "C::C", "D::D")} if tiered else None
    with _flags(tiered=tiered):
        got = _check(sections, profiles, tiers, moves)
    z = tuple(got["goals"].values())
    goals, complete = counted["D to Sunday"]
    assert complete and goals[:-1] == z[:-1] and goals[-1] == z[-1] + 1
    shown = {
        (group, name): [row["move"] for row in rows]
        for group, lists in got["groups"].items()
        for name, rows in lists.items()
    }
    group = "flexible" if tiered else "students"
    assert shown.pop((group, "best")) == shown.pop((group, "unlocked")) == ["C to Wednesday"]
    assert not any(shown.values())


def _triangle():
    """Three high-risk students, each wanting two of three courses with one seat
    each: the LP seats each of them half (1.5 at risk), a whole seating one of
    them (2), which the rounding finds."""
    sections = [
        _sec("A_S1", "A::A", [(0, 480, 555)], 1),
        _sec("B_S1", "B::B", [(1, 480, 555)], 1),
        _sec("C_S1", "C::C", [(2, 480, 555)], 1),
    ]
    profiles = {
        "r1": _student("r1", ["A::A", "B::B"], RiskTier.A),
        "r2": _student("r2", ["B::B", "C::C"], RiskTier.A),
        "r3": _student("r3", ["C::C", "A::A"], RiskTier.A),
    }
    return sections, profiles, {"A::A": "T1", "B::B": "T1", "C::C": "T1"}, 3, True


BOARDS = {
    "triangle": _triangle,
    **{f"crowded {seed}": lambda seed=seed: _crowded_board(seed, 8, 14) for seed in (73, 387)},
    **{f"crowded {seed}": lambda seed=seed: _crowded_board(seed, 4, 8) for seed in range(8)},
}


@pytest.mark.parametrize("board", list(BOARDS))
def test_the_rounding_and_the_integer_step_give_the_same_lists(monkeypatch, board):
    """A fractional LP answer is rounded when the rounding is as good as the LP
    (on the triangle it is: a tie on the share goes to the week cheaper on the
    goal), else solved by the integer step: both match the brute force."""
    sections, profiles, tiers, tolerance, english_rule = BOARDS[board]()
    moves = _moves(sections, 3, per_meeting=3)
    rounded = []
    real = tem._Search._round

    def spy(self, *args, **kwargs):
        out = real(self, *args, **kwargs)
        rounded.append(out is not None)
        return out

    with _flags(tolerance=tolerance, english_rule=english_rule):
        monkeypatch.setattr(tem._Search, "_round", spy)
        _check(sections, profiles, tiers, moves)
        monkeypatch.setattr(tem._Search, "_round", lambda self, *args, **kwargs: None)
        _check(sections, profiles, tiers, moves)
    if board == "triangle":
        assert any(rounded)


@pytest.mark.parametrize("board", ["triangle", "crowded 73"])
def test_a_none_of_highs_presolve_never_raises_a_proven_count(monkeypatch, board):
    """As ``timetable_exact_seating``: HiGHS's presolve can say "none" of a set that holds
    an answer. Were it to say so every time, the lists would still match the brute force.
    Mutations: no second question; the second with presolve on; presolve not switched off
    at the solver."""
    sections, profiles, tiers, tolerance, english_rule = BOARDS[board]()
    moves = _moves(sections, 3, per_meeting=3)
    real, real_run, asked, reached = tem._Lp.whole, tem._Lp._run, [], []

    def whole(self, *args, presolve=True):
        asked.append(presolve)
        return None if presolve else real(self, *args, presolve=False)

    def run(self, message, solver, params, model_params):
        if solver == mathopt.SolverType.HIGHS:
            reached.append(dict(params.highs.string_options))
        return real_run(self, message, solver, params, model_params)

    monkeypatch.setattr(tem._Search, "_round", lambda self, *args, **kwargs: None)
    monkeypatch.setattr(tem._Lp, "whole", whole)
    monkeypatch.setattr(tem._Lp, "_run", run)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        _check(sections, profiles, tiers, moves)
    assert False in asked and reached
    assert all(options == {"presolve": "off"} for options in reached)


def test_highs_is_asked_without_presolve_just_before_a_count_rises(monkeypatch):
    """And nowhere else, for it takes longer: a "none" of the first two searches only widens
    the set of weeks. Mutations: ask after one of those too; raise the count after the first
    "none" of the last search."""
    real_step, real, steps = tem._Search._integer_step, tem._Lp.whole, []

    def step(self, *args):
        steps.append([])
        return real_step(self, *args)

    def whole(self, arrays, keep, caps, holds, goal, worth, seconds, *, presolve=True):
        got = real(self, arrays, keep, caps, holds, goal, worth, seconds, presolve=presolve)
        steps[-1].append((worth, presolve, got is not None))
        return got

    monkeypatch.setattr(tem._Search, "_round", lambda self, *args, **kwargs: None)
    monkeypatch.setattr(tem._Search, "_integer_step", step)
    monkeypatch.setattr(tem._Lp, "whole", whole)
    sections, profiles = _two_triangles()
    with _flags(tiered=False):
        best_single_moves(sections, profiles, None, _moves(sections, 3))
    rises = 0
    for asked in steps:
        for number, (worth, presolve, _found) in enumerate(asked):
            if not presolve:
                assert number >= 3 and asked[number - 1] == (worth, True, False), asked
            if number and worth != asked[number - 1][0]:
                assert asked[number - 1] == (worth - 1, False, False), asked
                rises += 1
    assert rises


@pytest.mark.parametrize("keep", [1, 2, 5])
def test_each_list_keeps_its_best_rows(keep):
    sections, profiles, tiers, tolerance, english_rule = _clash_board(7)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        _check(sections, profiles, tiers, _moves(sections, 7, per_meeting=5), keep=keep)


def _two_clashing_courses(*, locked_a=False):
    """Four students want A and B, whose one section each meet at the same time:
    each student gets one of them, so 4 requests are unseated. Moving either
    section seats everyone; A also has a move that clashes again."""
    sections = [
        _sec("A_S1", "A::A", [(0, 480, 555)], 10),
        _sec("B_S1", "B::B", [(0, 480, 555)], 10),
    ]
    profiles = {f"s{i}": _student(f"s{i}", ["A::A", "B::B"]) for i in range(4)}
    moves = [
        Move("A to 10:00", "A_S1", (SectionMeeting(0, 600, 675),), locked_a),
        Move("A to 8:30", "A_S1", (SectionMeeting(0, 510, 585),), locked_a),  # still clashes
        Move("B to 13:00", "B_S1", (SectionMeeting(1, 780, 855),)),
        Move("A as it is", "A_S1", (SectionMeeting(0, 480, 555),)),
    ]
    return sections, profiles, {"A::A": "T1", "B::B": "T1"}, moves


def test_a_move_that_ends_a_clash_seats_everyone():
    sections, profiles, tiers, moves = _two_clashing_courses()
    with _flags():
        got = best_single_moves(sections, profiles, tiers, moves)
    assert got["goals"] == {"high_risk": 0, "t1": 4, "t2_over": 0, "total": 4}
    rows = got["groups"]["required"]["best"]
    assert [row["move"] for row in rows] == ["A to 10:00", "B to 13:00"]
    assert all(row["goals"] == {"high_risk": 0, "t1": 0, "t2_over": 0, "total": 0} for row in rows)
    assert got["groups"]["required"]["unlocked"] == rows
    assert got["groups"]["high_risk"] == {"best": [], "unlocked": []}
    assert got["groups"]["flexible"] == {"best": [], "unlocked": []}


def test_a_locked_meeting_is_only_on_the_best_list():
    sections, profiles, tiers, moves = _two_clashing_courses(locked_a=True)
    with _flags():
        got = best_single_moves(sections, profiles, tiers, moves)
    assert [r["move"] for r in got["groups"]["required"]["best"]] == ["A to 10:00", "B to 13:00"]
    assert [r["move"] for r in got["groups"]["required"]["unlocked"]] == ["B to 13:00"]


def test_a_refused_move_is_never_shown_and_never_proven(monkeypatch):
    sections, profiles, tiers, moves = _two_clashing_courses()
    proven = []
    real = tem._Search.evaluate

    def spy(self, candidate, useful=None):
        proven.append(candidate.move.key)
        return real(self, candidate, useful)

    monkeypatch.setattr(tem._Search, "evaluate", spy)
    with _flags():
        got = best_single_moves(
            sections, profiles, tiers, moves, admissible=lambda m: m.key != "A to 10:00"
        )
    assert [r["move"] for r in got["groups"]["required"]["best"]] == ["B to 13:00"]
    assert "A to 10:00" not in proven


def test_a_board_with_nothing_to_decide_has_empty_lists():
    sections = [_sec("A_S1", "A::A", [(0, 480, 555)], 10)]
    profiles = {"s0": _student("s0", ["GS999::NO_SECTION"])}  # no section to seat in
    with _flags():
        got = best_single_moves(
            sections, profiles, {}, [Move("A", "A_S1", (SectionMeeting(1, 480, 555),))]
        )
    assert got["goals"] == {"high_risk": 0, "t1": 1, "t2_over": 0, "total": 1}
    assert all(rows == [] for lists in got["groups"].values() for rows in lists.values())
    assert (got["may_improve"], got["checked"], got["complete"]) == (0, 0, True)


# ── the search's parts ─────────────────────────────────────────────────────


def _search(sections, profiles, tiers):
    return tem._Search(
        sections, profiles, tiers, deadline=perf_counter() + 600, max_weeks=MAX_WEEKS
    )


@pytest.mark.parametrize("seed", range(25))
def test_the_bound_and_dominance_never_rule_out_a_move_that_improves(seed):
    """The bound is a lexicographic lower bound on every move's goals, and of two
    moves of one section the one that clashes with fewer is at least as good."""
    sections, profiles, tiers, tolerance, english_rule = _clash_board(seed)
    moves = _moves(sections, seed, per_meeting=4)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        search = _search(sections, profiles, tiers)
        if not search.deciding:
            return
        candidates = [
            c for c in (search._candidate(m, i) for i, m in enumerate(moves)) if c is not None
        ]
        search._bounds(candidates)
        search._clashes(candidates)
        cold = {
            c.move.key: tuple(
                exact_seat_counts(_moved(sections, c.move), profiles, tiers)["goals"].values()
            )
            for c in candidates
        }
    for c in candidates:
        assert c.bound <= cold[c.move.key], c.move.key
        for other in candidates:
            if other.move.section_id == c.move.section_id and other.clash <= c.clash:
                assert cold[other.move.key] <= cold[c.move.key], (other.move.key, c.move.key)


@pytest.mark.parametrize("seed", range(15))
def test_a_move_proven_in_part_is_a_true_prefix(seed):
    sections, profiles, tiers, tolerance, english_rule = _clash_board(seed)
    moves = _moves(sections, seed, per_meeting=2)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        search = _search(sections, profiles, tiers)
        if not search.deciding:
            return
        for index, move in enumerate(moves):
            candidate = search._candidate(move, index)
            if candidate is None:
                continue
            cold = tuple(
                exact_seat_counts(_moved(sections, move), profiles, tiers)["goals"].values()
            )
            for stop in range(1, len(cold) + 1):
                goals, complete = search.evaluate(candidate, lambda proven, n=stop: len(proven) < n)
                assert len(goals) >= stop and goals == cold[: len(goals)]
                assert complete == (len(goals) == len(cold))


@pytest.mark.parametrize("seed", range(20))
def test_take_lists_only_the_weeks_that_take_the_section(seed):
    """A moved section's weeks are ``_list_weeks``' own with the section taken:
    exactly the full listing's weeks that take it, at the same costs, and every
    week of a group that does not want its course."""
    sections, profiles, tiers, tolerance, english_rule = _random_board(seed)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        rules = _rules(tiers)
        board = _fold_sections(sections)
        groups = _group_students(profiles, board, rules)
        deadline = perf_counter() + 60
        full = _list_weeks(groups, board, rules, MAX_WEEKS, deadline)
        for course, reps in board.reps_by_course.items():
            for rep in reps:
                taken = _list_weeks(groups, board, rules, MAX_WEEKS, deadline, take={course: rep})
                want = []
                for j, (g, week) in enumerate(zip(full.group, full.week, strict=True)):
                    courses = groups.keys[g][0]
                    if course not in courses or week[courses.index(course)] == rep:
                        want.append((g, week, *(full.coef[goal][j] for goal in rules.goals)))
                got = [
                    (g, week, *(taken.coef[goal][j] for goal in rules.goals))
                    for j, (g, week) in enumerate(zip(taken.group, taken.week, strict=True))
                ]
                assert sorted(got) == sorted(want), (course, rep)


def test_a_board_that_cannot_be_listed_is_refused():
    sections, profiles, tiers, moves = _two_clashing_courses()
    with _flags(), pytest.raises(ExactSeatingUnavailable) as refused:
        best_single_moves(sections, profiles, tiers, moves, max_weeks=1)
    assert refused.value.reason == "too_large"


@pytest.mark.parametrize("reason", ["out_of_time", "not_proven"])
def test_a_move_that_cannot_be_proven_leaves_the_search_incomplete(monkeypatch, reason):
    """Out of time, the search stops; a board that cannot be proven is skipped.
    Either way the rows shown are proven and ``complete`` says a better move may
    exist."""
    sections, profiles, tiers, moves = _two_clashing_courses()
    real = tem._Search.evaluate

    def refuse_a(self, candidate, useful=None):
        if candidate.move.key == "A to 10:00":
            raise ExactSeatingUnavailable("refused", reason=reason)
        return real(self, candidate, useful)

    monkeypatch.setattr(tem._Search, "evaluate", refuse_a)
    with _flags():
        got = best_single_moves(sections, profiles, tiers, moves)
    assert got["complete"] is False
    shown = [r["move"] for r in got["groups"]["required"]["best"]]
    assert shown == ([] if reason == "out_of_time" else ["B to 13:00"])


def test_time_that_runs_out_while_bounding_weighs_no_move(monkeypatch):
    """The bound keeps to the budget too: out of time there, the search stops
    before it weighs any move, and says it is incomplete."""
    sections, profiles, tiers, moves = _two_clashing_courses()
    real = tem._Search._bounds
    weighed = []

    def late(self, candidates):
        self.deadline = perf_counter() - 1  # the board itself took the budget
        real(self, candidates)

    monkeypatch.setattr(tem._Search, "_bounds", late)
    monkeypatch.setattr(tem._Search, "_clashes", lambda self, cands: weighed.append(cands))
    with _flags():
        got = best_single_moves(sections, profiles, tiers, moves)
    assert (got["complete"], got["may_improve"], got["checked"]) == (False, 0, 0)
    assert not any(rows for lists in got["groups"].values() for rows in lists.values())
    assert weighed == []


def test_a_new_time_with_too_many_weeks_is_listed_once(monkeypatch):
    """Two sections of A moved to one new time add the same weeks. Past the
    board's room for weeks, the first move's listing is refused, and so is the
    second's at once, without listing them again."""
    sections, profiles, tiers, _moves = _two_clashing_courses()
    sections = [*sections, _sec("A_S2", "A::A", [(0, 480, 555)], 10)]
    moves = [
        Move("A_S1 to 10:00", "A_S1", (SectionMeeting(0, 600, 675),)),
        Move("A_S2 to 10:00", "A_S2", (SectionMeeting(0, 600, 675),)),
    ]
    listed = []
    real = tem._list_weeks

    def spy(*args, **kwargs):
        listed.append(kwargs.get("take"))
        return real(*args, **kwargs)

    with _flags():
        roomy = best_single_moves(sections, profiles, tiers, moves)
        assert roomy["complete"] is True and roomy["checked"] == 2
        monkeypatch.setattr(tem, "_list_weeks", spy)
        got = best_single_moves(sections, profiles, tiers, moves, max_weeks=roomy["weeks"])
    assert (got["complete"], got["checked"], got["weeks"]) == (False, 0, roomy["weeks"])
    assert len(listed) == 2 and listed[0] is None and list(listed[1]) == ["A::A"]


def test_every_solve_runs_on_one_thread(monkeypatch):
    """GLOP by mathopt's own setting, HiGHS by its own option (mathopt refuses
    its generic one for HiGHS), as every solver of the app."""
    seen = []
    real = tem._Lp._run

    def spy(self, message, solver, params, model_params):
        seen.append((solver, params))
        return real(self, message, solver, params, model_params)

    monkeypatch.setattr(tem._Lp, "_run", spy)
    # Without the rounding, this board's fractional LP answers go to the integer step.
    monkeypatch.setattr(tem._Search, "_round", lambda self, *args, **kwargs: None)
    sections, profiles, tiers, tolerance, english_rule = _crowded_board(73, 8, 14)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        best_single_moves(sections, profiles, tiers, _moves(sections, 73))
    glop = [p for solver, p in seen if solver == mathopt.SolverType.GLOP]
    highs = [p for solver, p in seen if solver == mathopt.SolverType.HIGHS]
    assert glop and highs
    assert all(p.threads == 1 for p in glop)
    assert all(p.highs.int_options["threads"] == 1 for p in highs)
    # No question of this board ends in a "none" that would raise a count, so none is asked
    # again without presolve, which takes longer.
    assert not any("presolve" in p.highs.string_options for p in highs)


def test_a_high_risk_move_comes_first():
    """A move that seats a high-risk student is in the high-risk group even when
    it leaves more requests unseated in all."""
    sections = [
        _sec("A_S1", "A::A", [(0, 480, 555)], 1),
        _sec("B_S1", "B::B", [(0, 480, 555)], 5),
    ]
    profiles = {"r": _student("r", ["A::A", "B::B"], RiskTier.A)}
    profiles.update({f"s{i}": _student(f"s{i}", ["B::B"]) for i in range(3)})
    moves = [Move("A away", "A_S1", (SectionMeeting(1, 480, 555),))]
    with _flags():
        got = best_single_moves(sections, profiles, {"A::A": "T1", "B::B": "T1"}, moves)
    assert got["goals"]["high_risk"] == 1
    (row,) = got["groups"]["high_risk"]["best"]
    assert row["move"] == "A away" and row["goals"]["high_risk"] == 0


# ── whole re-patterns, the groups asked for, the work cap (the exact seat stage's use) ──


def _repatterns(sections, seed, *, per_section=4, locked=0.2):
    """Up to ``per_section`` random whole new patterns for every section: every meeting at a
    new time on its own day (same lengths), as the exact seat stage moves a section."""
    rng = random.Random(seed)
    out = {}
    for section in sections:
        for _ in range(per_section):
            days = rng.sample(range(5), len(section.meetings))
            meetings = tuple(
                SectionMeeting(day, start, start + (m.end_min - m.start_min))
                for m, day, start in zip(
                    section.meetings,
                    days,
                    [480 + 30 * rng.randint(0, 6) for _ in section.meetings],
                    strict=True,
                )
            )
            same = [(m.day, m.start_min, m.end_min) for m in section.meetings]
            if [(m.day, m.start_min, m.end_min) for m in meetings] == same:
                continue
            key = (section.section_id, tuple((m.day, m.start_min) for m in meetings))
            out[key] = Move(key, section.section_id, meetings, rng.random() < locked)
    return list(out.values())


def _refuses_some_patterns(move):
    """A deterministic ``admissible`` for ``_repatterns``: about one move in three refused."""
    _sid, times = move.key
    return sum(day + start // 30 for day, start in times) % 3 != 0


@pytest.mark.parametrize("seed", range(24))
def test_whole_re_patterns_match_a_brute_force(seed):
    """A move may set every meeting of its section at once (the exact seat stage's
    re-patterns, two meetings on these boards as often as one): the lists are still the
    brute force's. Mutations: bound a move by its first meeting only; take a move's clash
    set from one meeting."""
    sections, profiles, tiers, tolerance, english_rule = _clash_board(700 + seed)
    moves = _repatterns(sections, seed)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        _check(
            sections,
            profiles,
            tiers,
            moves,
            admissible=_refuses_some_patterns if seed % 2 else None,
        )


def test_the_re_pattern_boards_move_two_meetings_at_once():
    """Keeps the brute force above honest: its boards' moves set two meetings at once."""
    both = 0
    for seed in range(24):
        sections, *_rest = _clash_board(700 + seed)
        by_id = {s.section_id: s for s in sections}
        for move in _repatterns(sections, seed):
            old = by_id[move.section_id].meetings
            both += len(old) == 2 and all(a != b for a, b in zip(old, move.meetings, strict=True))
    assert both >= 50, both


@pytest.mark.parametrize("seed", range(20))
def test_the_groups_asked_for_hold_the_rows_they_hold_without_the_filter(seed):
    """``groups`` lists only the groups named, with the brute force's rows (which of two
    equal sections shows may differ: the search without the filter may rule a move out with
    a proof the filtered search never makes). Mutations: keep the other groups in
    ``useful``; ignore ``groups``. (``place``'s own check of the groups never fires:
    ``useful`` stops every proof outside them before it completes.)"""
    sections, profiles, tiers, tolerance, english_rule = _clash_board(seed)
    moves = _repatterns(sections, seed) if seed % 2 else _moves(sections, seed)
    admissible = None
    if seed % 4 < 2:
        admissible = _refuses_some_patterns if seed % 2 else _refuses_some
    asked = {"all": [], "named": []}

    def spy(name):
        def ask(move):
            asked[name].append(move.key)
            return admissible(move) if admissible else True

        return ask

    named = ("high_risk", "required")
    with _flags(tolerance=tolerance, english_rule=english_rule):
        full = best_single_moves(sections, profiles, tiers, moves, admissible=spy("all"))
        got = best_single_moves(
            sections, profiles, tiers, moves, admissible=spy("named"), groups=named
        )
        _base, lists, proven, first = _brute(
            sections, profiles, tiers, moves, admissible=admissible
        )
    assert got["goals"] == full["goals"] and got["complete"] is True
    for g, (group, _goals) in enumerate(TIERED_GROUPS):
        for name in LISTS:
            rows = got["groups"][group][name]
            if group not in named:
                assert rows == [], (group, name)
                continue
            assert [tuple(r["goals"].values())[first[g] :] for r in rows] == lists[group, name]
            for row in rows:
                assert tuple(row["goals"].values()) == proven[row["move"]]
    for move in asked["named"]:
        assert asked["named"].count(move) == 1  # asked at most once a move


def test_the_groups_asked_for_save_work_on_these_boards():
    """What the filter is for: the stage reads two groups, so the flexible moves are not
    weighed. Mutations: ignore ``groups`` in ``useful``."""
    weighed = {"all": 0, "named": 0}
    for seed in range(20):
        sections, profiles, tiers, tolerance, english_rule = _clash_board(seed)
        moves = _repatterns(sections, seed)
        with _flags(tolerance=tolerance, english_rule=english_rule):
            weighed["all"] += best_single_moves(sections, profiles, tiers, moves)["checked"]
            weighed["named"] += best_single_moves(
                sections, profiles, tiers, moves, groups=("high_risk", "required")
            )["checked"]
    assert weighed["named"] < weighed["all"], weighed


def test_an_unknown_group_is_refused_and_no_group_weighs_nothing():
    sections, profiles, tiers, moves = _two_clashing_courses()
    with _flags():
        with pytest.raises(ValueError, match="unknown groups"):
            best_single_moves(sections, profiles, tiers, moves, groups=("required", "seats"))
        got = best_single_moves(sections, profiles, tiers, moves, groups=())
    assert got["checked"] == 0 and got["complete"] is True
    assert not any(rows for lists in got["groups"].values() for rows in lists.values())


@pytest.mark.parametrize("seed", range(12))
def test_the_work_cap_weighs_at_most_that_many_moves_and_says_so(seed):
    """Every row shown is still a move proven in full; a search the cap cut says it is
    incomplete; with room enough it is the search without a cap. Mutations: check the cap
    after weighing; leave ``complete`` True when the cap cuts; ask about a move past it."""
    sections, profiles, tiers, tolerance, english_rule = _clash_board(seed)
    moves = _repatterns(sections, seed)
    with _flags(tolerance=tolerance, english_rule=english_rule):
        full = best_single_moves(sections, profiles, tiers, moves)
        _base, _lists, proven, _first = _brute(sections, profiles, tiers, moves)
        for cap in range(full["checked"] + 2):
            asked = []

            def ask(move, asked=asked):
                asked.append(move.key)
                return True

            got = best_single_moves(
                sections, profiles, tiers, moves, admissible=ask, max_checked=cap
            )
            assert got["checked"] <= cap and len(asked) <= cap, (cap, got["checked"])
            assert got["complete"] is (cap >= full["checked"]), cap
            if cap >= full["checked"]:
                assert {**got, "seconds": 0} == {**full, "seconds": 0}
            for lists in got["groups"].values():
                for rows in lists.values():
                    for row in rows:
                        assert tuple(row["goals"].values()) == proven[row["move"]]
