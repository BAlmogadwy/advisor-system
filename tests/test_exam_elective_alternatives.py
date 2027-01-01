"""Alternatives for one elective slot may share an exam day (owner, 2026-12-01).

The department maps real courses onto a plan's elective slots each term. When
AI1 offers AI463 and AI481, a student takes ONE of them, never both, yet the
same-plan-same-day rule (hard rule B) kept the two exams on different days,
spending a day of the term on a pair nobody sits. They are alternatives now:
they may share a day with each other, and still with nothing else of their
plan term. A course a slot shares with another slot of the same term (AI2 and
AI3 are both term 10) stays a mate of everything there, because a student
owing both slots can sit it beside any course of either.

Every engine reads the rule through ``exam_plan_buckets``: Build, Check,
the min-change repair (Fix), Optimise, move suggestions, the day-count
pre-check and the add-courses explanation. A plain set is a bucket with no
alternatives, and the existing suites pin that nothing changes for it.
"""

from __future__ import annotations

import pytest

from core.exam_views import _loaded_solver_inputs
from core.models import Course, ElectiveCourse, ProgrammeRequirement, Student
from core.services import exam_optimise
from core.services.exam_add_courses import explain_unplaced
from core.services.exam_evaluation import evaluate_exam_schedule
from core.services.exam_min_change import (
    _move_lower_bound,
    find_violations,
    repair_minimum_change,
)
from core.services.exam_move_options import rank_move_options
from core.services.exam_optimise import Board, optimise_board
from core.services.exam_plan_buckets import (
    PlanTermBucket,
    bucket_mates,
    crowded_days,
    has_alternatives,
    mates_of,
    over_units,
    restrict,
    summary_row,
)
from core.services.exam_timetable import (
    build_enrolled_sets_with_meta,
    build_exam_timetable,
    build_plan_term_buckets,
    check_bucket_feasibility,
    is_heavy_credit_day,
)
from core.services.linked_exams import LinkedExams
from tests.electives_support import map_elective
from tests.exam_source_factory import EXAM_TERM, scraped_exam_registration

AI1 = ("slot", "AI1")


def _bucket(*own: str, alternatives: tuple[str, ...] = ("A", "B")) -> PlanTermBucket:
    """A term whose rows are ``own`` and whose AI1 slot offers ``alternatives``."""
    return PlanTermBucket({*own, *alternatives}, dict.fromkeys(alternatives, AI1))


# ── the rule itself ──────────────────────────────────────────────


def test_alternatives_are_no_mates_of_each_other_and_mates_of_every_other_exam():
    bucket = _bucket("C")

    assert has_alternatives(bucket)
    assert mates_of(bucket, "A") == {"C"}
    assert mates_of(bucket, "C") == {"A", "B"}
    assert bucket_mates({("AI", 9): bucket}) == {"A": {"C"}, "B": {"C"}, "C": {"A", "B"}}


def test_one_course_alone_on_a_slot_is_an_alternative_to_nothing():
    bucket = PlanTermBucket({"A", "C"}, {"A": AI1})

    assert not has_alternatives(bucket)
    assert mates_of(bucket, "A") == {"C"}


def test_a_plain_set_keeps_the_rule_exactly_as_it_was():
    assert mates_of({"A", "B", "C"}, "A") == {"B", "C"}
    assert crowded_days({"A", "B"}, {"A": 0, "B": 0}.get) == {0: ["A", "B"]}


def test_a_day_is_crowded_only_by_exams_of_two_parts():
    bucket = _bucket("C")

    assert crowded_days(bucket, {"A": 0, "B": 0, "C": 1}.get) == {}
    assert crowded_days(bucket, {"A": 0, "B": 1, "C": 0}.get) == {0: ["A", "C"]}
    assert crowded_days(bucket, {"A": 0, "B": 0, "C": 0}.get) == {0: ["A", "B", "C"]}


def test_a_restricted_or_linked_bucket_keeps_its_alternatives():
    bucket = _bucket("C")

    assert mates_of(restrict(bucket, {"A", "B"}), "A") == set()
    # A link with a course of another plan stays an alternative...
    outside = over_units(bucket, lambda c: {"A": "A+X"}.get(c, c))
    assert outside == {"A+X", "B", "C"}
    assert mates_of(outside, "A+X") == {"C"}
    # ...and a link that joins an alternative to a course of its own term is a
    # part of its own: it sits beside the other alternative's mate.
    joined = over_units(bucket, lambda c: {"A": "A+C", "C": "A+C"}.get(c, c))
    assert mates_of(joined, "B") == {"A+C"}


# ── where the alternatives come from ────────────────────────────

IOT = "Internet of Things and Smart Cities"


def _row(program: str, code: str, term: int, name: str = "", kind: str = "Mandatory") -> None:
    ProgrammeRequirement.objects.create(
        program=program, course_code=code, course_name=name or code, programme_term=term, type=kind
    )


def _map(slot: str, code: str) -> None:
    elective, _ = ElectiveCourse.objects.get_or_create(
        programme="AI", course_code=code, defaults={"course_name": code}
    )
    map_elective(
        academic_year="1448", term=1, programme="AI", placeholder_code=slot, elective=elective
    )


def _register(code: str, description: str, student_ids: list[int]) -> None:
    course, _ = Course.objects.get_or_create(
        course_code=code, defaults={"description": description, "credit_hours": 3}
    )
    for sid in student_ids:
        student, _ = Student.objects.get_or_create(
            student_id=sid, defaults={"program": "AI", "section": "M"}
        )
        scraped_exam_registration(student, course)


def _plans() -> None:
    """The AI plans' real shape: AI1 at 9, AI2 and AI3 at 10; AI2's AI1 at 8."""
    slot = "Program Elective"
    _row("AI", "AI433", 9, "NEURAL NETWORKS AND DEEP LEARNING")
    _row("AI", "AI1", 9, "PROGRAM ELECTIVE I", slot)
    _row("AI", "AI2", 10, "PROGRAM ELECTIVE COURSE II", slot)
    _row("AI", "AI3", 10, "PROGRAM ELECTIVE COURSE III", slot)
    _row("AI2", "AI1", 8, "PROGRAM ELECTIVE COURSE I", slot)


@pytest.fixture
def two_on_ai1():
    """1448 T1: AI433 (term 9) and AI1 offering AI463 and AI481, no shared student."""
    _plans()
    _register("AI433", "Neural Networks", [1, 2, 3])
    _register("AI463", "Data Mining", [4, 5])
    _register("AI481", IOT, [6, 7])
    _map("AI1", "AI463")
    _map("AI1", "AI481")
    return build_enrolled_sets_with_meta(of=EXAM_TERM)


@pytest.mark.django_db
def test_two_courses_on_one_slot_are_alternatives_in_that_slots_term(two_on_ai1):
    enrolled, meta = two_on_ai1

    buckets, _ = build_plan_term_buckets(set(enrolled), meta, sides="MF")

    term_9 = buckets[("AI", 9)]
    assert term_9 == {"AI433", "AI463", "AI481"}
    assert mates_of(term_9, "AI463") == {"AI433"}
    assert mates_of(term_9, "AI433") == {"AI463", "AI481"}
    # AI2's own AI1 sits at term 8 and reads the AI mapping: alternatives there too.
    assert mates_of(buckets[("AI2", 8)], "AI463") == set()


@pytest.mark.django_db
def test_a_course_on_two_slots_of_one_term_is_a_mate_of_every_course_there():
    _plans()
    for sid, code in enumerate(("AI441", "AI463", "AI481"), start=1):
        _register(code, code, [sid])
    _map("AI2", "AI441")
    _map("AI2", "AI463")
    _map("AI2", "AI481")
    _map("AI3", "AI481")
    enrolled, meta = build_enrolled_sets_with_meta(of=EXAM_TERM)

    term_10 = build_plan_term_buckets(set(enrolled), meta, sides="MF")[0][("AI", 10)]

    assert mates_of(term_10, "AI441") == {"AI481"}
    assert mates_of(term_10, "AI481") == {"AI441", "AI463"}


@pytest.mark.django_db
def test_optimise_fix_and_move_suggestions_load_the_alternatives(two_on_ai1):
    enrolled, meta = two_on_ai1
    base = [{"course_code": code, **meta[code]} for code in ("AI433", "AI463", "AI481")]

    inputs = _loaded_solver_inputs(
        base, ["Sun", "Mon"], ["08:00-10:00"], None, None, 0, of=EXAM_TERM
    )

    assert mates_of(inputs.plan_term_buckets[("AI", 9)], "AI481") == {"AI433"}


# ── Build and Check ─────────────────────────────────────────────


@pytest.mark.django_db
def test_build_seats_a_term_whose_two_days_fit_only_with_the_alternatives_together(two_on_ai1):
    result = build_exam_timetable(
        "two days", ["Sun", "Mon"], ["08:00-10:00"], assign_rooms=False, persist=False, of=EXAM_TERM
    )

    assert result["status"] == "ok"
    days = {entry["course_code"]: entry["day"] for entry in result["schedule"]}
    assert days["AI463"] == days["AI481"] != days["AI433"]
    assert result["qa"]["bucket_day_violations"] == []
    # The summary - hashed into the run's input fingerprint - names them.
    assert {
        "program": "AI",
        "programme_term": 9,
        "course_count": 3,
        "courses": ["AI433", "AI463", "AI481"],
        "alternatives": [["AI463", "AI481"]],
    } in result["buckets_summary"]


def test_a_bucket_without_alternatives_keeps_the_summary_and_so_the_fingerprint_it_had():
    assert summary_row("AI", 9, {"C", "A"}) == {
        "program": "AI",
        "programme_term": 9,
        "course_count": 2,
        "courses": ["A", "C"],
    }
    assert summary_row("AI", 9, _bucket("C"))["alternatives"] == [["A", "B"]]


def _check(meta: dict, placed: dict[str, tuple[str, str]]) -> dict:
    schedule = [
        {"course_code": code, **meta[code], "day": day, "period": period}
        for code, (day, period) in placed.items()
    ]
    return evaluate_exam_schedule(
        days=["Sun", "Mon"],
        periods=["08:00-10:00", "11:00-13:00"],
        max_per_day=2,
        schedule_raw=schedule,
        selected_courses=list(placed),
        assign_rooms=False,
        seed=None,
        thin_conflict_threshold=0,
        of=EXAM_TERM,
    )


@pytest.mark.django_db
def test_check_lets_alternatives_share_a_day_and_nothing_else_of_their_term(two_on_ai1):
    _enrolled, meta = two_on_ai1
    early, late = "08:00-10:00", "11:00-13:00"

    together = _check(
        meta, {"AI463": ("Sun", early), "AI481": ("Sun", late), "AI433": ("Mon", early)}
    )
    beside_a_row = _check(
        meta, {"AI463": ("Sun", early), "AI481": ("Mon", late), "AI433": ("Sun", late)}
    )

    assert together["qa"]["bucket_day_violations"] == []
    assert [
        (v["program"], v["programme_term"], v["day"], v["courses"])
        for v in beside_a_row["qa"]["bucket_day_violations"]
    ] == [("AI", 9, "Sun", ["AI433", "AI463"])]


# ── Fix: the minimum-change repair ──────────────────────────────

# Two days of two periods: slots 0-1 are day 0, slots 2-3 day 1.
SLOTS, PER_DAY = 4, 2


def test_alternatives_sharing_a_day_break_nothing():
    buckets = {("AI", 9): _bucket("C")}

    assert find_violations({"A": 0, "B": 1, "C": 2}, {}, buckets, PER_DAY) == (set(), 0)
    assert find_violations({"A": 0, "B": 2, "C": 1}, {}, buckets, PER_DAY) == ({"A", "C"}, 1)


def test_a_repair_moves_the_one_exam_that_crowds_the_alternatives_day():
    buckets = {("AI", 9): _bucket("C")}

    result = repair_minimum_change(
        placements={"A": 0, "B": 1, "C": 0},
        adj={},
        slot_count=SLOTS,
        periods_per_day=PER_DAY,
        plan_term_buckets=buckets,
    )

    assert result.violations_after == 0
    assert result.moved == ["C"]
    assert result.unseated == []
    assert result.proven_minimal


def test_a_repair_may_seat_both_alternatives_on_the_day_left_to_them():
    """With C frozen on day 0, A and B both need day 1: only together do they fit."""
    buckets = {("AI", 9): _bucket("C")}

    result = repair_minimum_change(
        placements={"A": 0, "B": 1, "C": 0},
        adj={},
        slot_count=SLOTS,
        periods_per_day=PER_DAY,
        plan_term_buckets=buckets,
        protected={"C"},
    )

    assert result.violations_after == 0
    assert sorted(result.moved) == ["A", "B"]
    assert result.unseated == []
    assert {result.placements["A"] // PER_DAY, result.placements["B"] // PER_DAY} == {1}


def test_a_frozen_alternative_lends_its_day_to_the_other_one():
    """A is frozen on day 0 and C on day 1, beside B: B's only way out is A's day."""
    buckets = {("AI", 9): _bucket("C")}

    result = repair_minimum_change(
        placements={"A": 0, "B": 2, "C": 3},
        adj={},
        slot_count=SLOTS,
        periods_per_day=PER_DAY,
        plan_term_buckets=buckets,
        protected={"A", "C"},
    )

    assert result.violations_after == 0
    assert result.moved == ["B"]
    assert result.placements["B"] // PER_DAY == 0


def test_a_link_keeps_the_alternatives_of_the_bucket_it_is_read_over():
    links = LinkedExams(unit_of={"A": "A+X", "X": "A+X"}, members={"A+X": ("A", "X")})

    units, _ = links.buckets({("AI", 9): _bucket("C")}, None)

    assert mates_of(units[("AI", 9)], "A+X") == {"C"}
    assert mates_of(units[("AI", 9)], "B") == {"C"}


def test_the_floor_counts_parts_that_must_leave_the_day():
    buckets = {("AI", 9): _bucket("C")}
    crowded = {"A": 0, "B": 1, "C": 0}

    def floor(protected: set[str]) -> int:
        return _move_lower_bound(protected, crowded, {}, buckets, PER_DAY)

    assert floor(set()) == 1  # C leaves
    assert floor({"C"}) == 2  # A and B leave
    assert floor({"A"}) == 1  # the frozen alternative keeps B; C leaves


# ── Optimise and move suggestions ───────────────────────────────


def _board(current: dict[str, int], **overrides) -> Board:
    base = {
        "exams": ["A", "B", "C"],
        "current": current,
        "fixed": frozenset(),
        "adj": {},
        "buckets": {("AI", 9): _bucket("C")},
        "slot_count": SLOTS,
        "periods_per_day": PER_DAY,
        "sittings": {},
    }
    base.update(overrides)
    return Board(**base)


def test_optimise_counts_no_break_and_no_spacing_pair_between_alternatives():
    board = _board({"A": 2, "B": 3, "C": 0})

    assert exam_optimise._rule_breaks(board, board.current) == []
    assert exam_optimise._bucket_pairs(board) == [("A", "C", 1), ("B", "C", 1)]


@pytest.mark.parametrize(
    "current, fixed",
    [
        # B sits on day 0 and moves; A, in OVERFLOW, may only join it there.
        ({"B": 0, "C": 2}, {"C"}),
        # B is fixed on day 0: its day is still open to A.
        ({"B": 0, "C": 2}, {"B", "C"}),
    ],
    ids=["both-free", "one-fixed"],
)
def test_optimise_seats_an_alternative_on_the_only_day_its_term_has_left(current, fixed):
    board = _board(current, fixed=frozenset(fixed))

    result = optimise_board(board, day_is_heavy=is_heavy_credit_day)

    assert result.after.rule_breaks == 0
    assert result.after.unseated == 0
    assert result.placements["A"] // PER_DAY == result.placements["B"] // PER_DAY == 0


def test_a_move_beside_the_other_alternative_names_no_same_day_mate():
    board = _board({"A": 2, "B": 3, "C": 0})

    options = {
        option.slot: option
        for option in rank_move_options(board, "A", board.current, is_heavy_credit_day).options
    }

    assert options[3].same_day_with == ()
    assert options[3].levels["rule_breaks"] == 0
    assert options[1].same_day_with == ("C",)


# ── the day-count pre-check and the add-courses explanation ─────


def _pin(code: str, day: str) -> dict[str, str]:
    return {"course_code": code, "day": day, "period": "08:00-10:00"}


def test_a_term_needs_a_day_per_part_not_per_exam():
    alternatives = {("AI", 9): _bucket("C")}

    assert check_bucket_feasibility(alternatives, 2) == []
    assert check_bucket_feasibility({("AI", 9): {"A", "B", "C"}}, 2) != []
    # A fixed alternative lends the other one its day, when that day is open.
    assert check_bucket_feasibility(alternatives, 2, pinned=[_pin("A", "Sun")]) == []
    assert (
        check_bucket_feasibility(
            alternatives, 2, pinned=[_pin("A", "Sun")], open_days={"Sun", "Mon"}
        )
        == []
    )
    assert (
        check_bucket_feasibility(alternatives, 3, pinned=[_pin("A", "Tue")], open_days={"Sun"})
        != []
    )


def test_a_term_is_not_called_full_while_a_new_alternative_can_join_its_own_slots_day():
    # Three days of two periods. C and D (rows of the term) hold days 0 and 1;
    # A holds day 2, and the new exam N is A's alternative. Day 2 is open to N
    # for the plan's rule, and only N's clashes with A and E keep it out.
    bucket = _bucket("C", "D", alternatives=("A", "N"))
    why = explain_unplaced(
        "N",
        board={"C": 0, "D": 2, "A": 4, "E": 5},
        adj={"N": {"A": 1, "E": 1}, "A": {"N": 1}, "E": {"N": 1}},
        plan_term_buckets={("AI", 9): bucket},
        protected={"A", "C", "D", "E"},
        closed_slots=frozenset(),
        slot_count=6,
        periods_per_day=2,
        search_stopped=False,
        members_of=lambda unit: (unit,),
    )

    assert why["reason"] == "blocked_by_fixed_exams"
    assert why["blocked_by"]["bucket"] == [
        {"program": "AI", "programme_term": 9, "courses": ["C", "D"]}
    ]
