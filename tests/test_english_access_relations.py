"""The English access rule in the acceptance relations (docs/ENGLISH-ACCESS-DOR.md C.13-C.16).

V (the English access measure, ``quality_score['english_access']['violations']``)
ranks below every hard rule and above every student-score position. Every
relation refuses a candidate whose V exceeds the board in hand, and ranks V
first: ``evaluation_is_better`` (priority on, priority off, and inside a
``day_off_scope`` through ``DayOffPolicy.step``), ``stage_is_better`` (plain and
``DayOffPolicy.core``), ``rank_timetable_candidates``, the secondary recovery's
``_student_safety_ok`` and its persisted re-check, and the V1 SA / load-balanced
persist guard (never the solver's, whose guard reads a reset board).

With ``TIMETABLE_ENGLISH_ACCESS_RULE`` off every relation is byte-identical to
5a642c6: the corpus golden below was recorded from 5a642c6 (``relation_outputs``
over ``relation_corpus``, rule off, by ``record_relations_golden.py`` in the
scratchpad) and must never be re-recorded from a branch that changes a relation.
This module imports nothing the relations added at module level, so the corpus
runs unchanged against the base. Unless noted every test runs for ENG101 and
ENG102 with identical numbers; each names the code it pins (the mutation that
must turn it red).
"""

from __future__ import annotations

import dataclasses
import random
from types import SimpleNamespace

import pytest
from django.test import override_settings

from core.services import timetable_candidate_eval as candidate_eval
from core.services import timetable_optimisation_policy as policy_module
from core.services.timetable_assignment_models import (
    RiskTier,
    SectionMeeting,
    SectionState,
    StudentProfile,
    TimetableEvaluationResult,
)
from core.services.timetable_optimisation_policy import (
    DayOffAnchor,
    DayOffPolicy,
    day_off_scope,
    evaluation_is_better,
    evaluation_order_key,
    stage_is_better,
)
from core.services.timetable_secondary_recovery import _student_safety_ok
from tests.test_timetable_secondary_recovery_runner import board as runner_board  # noqa: F401
from tests.test_timetable_secondary_recovery_runner import invoke as runner_invoke

english = pytest.mark.parametrize("code", ("ENG101", "ENG102"))
RULE_OFF = {"TIMETABLE_ENGLISH_ACCESS_RULE": False}
RULE_ON = {"TIMETABLE_ENGLISH_ACCESS_RULE": True}

SUN, MON, TUE, WED, THU = range(5)
PM = [(d, 780, 960) for d in (SUN, MON, WED, THU)]
AM = [(d, 540, 720) for d in (SUN, MON, WED, THU)]
STAT = "STAT103::STATISTICS"


# ── The pinned corpus (base-safe: nothing new is imported at module level) ──


def _band(violations: int) -> dict:
    return {
        "violations": violations,
        "blocked_students": 0,
        "time_unseated": 0,
        "by_course": {},
        "pairs": [],
        "capacity_short": {},
    }


def _metrics(rng: random.Random, teachers: list[str]) -> dict:
    days = {t: rng.randint(1, 5) for t in teachers}
    idle = {t: rng.choice((0, 30, 60, 90)) for t in teachers}
    return {
        "working_days": sum(days.values()),
        "idle_minutes": sum(idle.values()),
        "working_days_by_instructor": days,
        "idle_minutes_by_instructor": idle,
        "affected_instructors": len(teachers),
    }


def _corpus_evaluation(rng: random.Random, teachers: list[str], name: str = "corpus"):
    """Small value ranges, so ties (where a V-first order decides) are common."""
    score = tuple(rng.randint(0, 1) for _ in range(4)) + tuple(rng.randint(0, 3) for _ in range(5))
    quality: dict = {"instructor_schedule": _metrics(rng, teachers)}
    if rng.random() < 0.25:
        quality["instructor_availability"] = {"violations": rng.randint(0, 1)}
    if rng.random() < 0.9:
        quality["english_access"] = _band(rng.choice((0, 0, 1, 2, 27)))
    quality["penalty"] = rng.randint(0, 2)
    return TimetableEvaluationResult(
        name,
        score,
        {},
        [],
        [],
        [],
        [],
        quality_score=quality,
        instructor_overload_count=int(rng.random() < 0.15),
    )


def relation_corpus(seed: int = 20261129, size: int = 240) -> list[tuple]:
    """``(candidate, incumbent, ceilings)`` over 0-2 instructors, with V bands."""
    rng = random.Random(seed)
    cases = []
    for _ in range(size):
        teachers = [str(i) for i in range(1, rng.randint(0, 2) + 1)]
        cases.append(tuple(_corpus_evaluation(rng, teachers) for _ in range(3)))
    return cases


def _policy_for(base: TimetableEvaluationResult) -> DayOffPolicy | None:
    anchor = DayOffAnchor.from_metrics(base.quality_score["instructor_schedule"], padded=True)
    if anchor is None:
        return None
    return DayOffPolicy(anchor, tuple(base.lexicographic_score), "corpus")


RELATIONS = (
    "better",
    "better_pinned",
    "stage",
    "step",
    "core",
    "day_better",
    "day_stage",
    "legacy",
    "legacy_pinned",
    "legacy_stage",
    "safety",
)


def relation_outputs(cases: list[tuple]) -> dict[str, str]:
    """One character per case and relation: ``1`` accepts, ``0`` refuses."""
    out: dict[str, list[str]] = {name: [] for name in RELATIONS}

    def put(name: str, value: object) -> None:
        out[name].append("1" if value else "0")

    with override_settings(TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED=True):
        for candidate, incumbent, ceilings in cases:
            day = ceilings.quality_score["instructor_schedule"]
            put("better", evaluation_is_better(candidate, incumbent))
            put(
                "better_pinned",
                evaluation_is_better(
                    candidate, incumbent, feasibility_ceilings=ceilings, day_ceilings=day
                ),
            )
            put("stage", stage_is_better(candidate, incumbent))
            policy = _policy_for(ceilings)
            assert policy is not None  # complete evidence by construction
            put("step", policy.step(candidate, incumbent, base=ceilings))
            put("core", policy.core(candidate, incumbent))
            with day_off_scope(policy):
                put(
                    "day_better",
                    evaluation_is_better(candidate, incumbent, feasibility_ceilings=ceilings),
                )
                put("day_stage", stage_is_better(candidate, incumbent))
            put("safety", _student_safety_ok(candidate, incumbent))
    with override_settings(TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED=False):
        for candidate, incumbent, ceilings in cases:
            put("legacy", evaluation_is_better(candidate, incumbent))
            put(
                "legacy_pinned",
                evaluation_is_better(candidate, incumbent, feasibility_ceilings=ceilings),
            )
            put("legacy_stage", stage_is_better(candidate, incumbent))
    return {name: "".join(chars) for name, chars in out.items()}


def rank_corpus(seed: int = 20261130, size: int = 40) -> list[TimetableEvaluationResult]:
    """Candidates for ``rank_timetable_candidates``: equal keys are common."""
    rng = random.Random(seed)
    teachers = ["1", "2"]
    return [_corpus_evaluation(rng, teachers, f"c{n:02d}") for n in range(size)]


def rank_order(evaluations: list[TimetableEvaluationResult], monkeypatch) -> list[str]:
    """The ids ``rank_timetable_candidates`` returns, each candidate's evaluation
    being the corpus one (the evaluator is replaced, the ranking is real)."""
    by_id = {e.candidate_id: e for e in evaluations}
    monkeypatch.setattr(
        candidate_eval,
        "evaluate_generated_timetable_candidate",
        lambda candidate_id, **_kwargs: by_id[candidate_id],
    )
    with override_settings(TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED=True):
        ranked = candidate_eval.rank_timetable_candidates(
            [{"id": cid, "sections": []} for cid in sorted(by_id)], {}, {}
        )
    return [r.candidate_id for r in ranked]


# Recorded from 5a642c6 with the rule off (record_relations_golden.py).
RECORDED_RELATIONS: dict[str, str] = {
    "better": (
        "00101000001000000000001000000000000000000010000000001000010000000000101001101000"
        "00000000001000000000000000000101000000000010000100000000010000010001000000000001"
        "01001001100000000001000100000001100010000000000000000000100000000000000000100010"
    ),
    "better_pinned": (
        "00000000010000000000001000000000000000000000000000000000000000000001001000100000"
        "00000010100000000000000000000100000000000000000000000100000000000000000000100001"
        "00000001100000000000000000000000100010000000000010000000100000000000001000000010"
    ),
    "stage": (
        "00101000001000000000001000000000000000000010000000001000010000000000101001101000"
        "00000000001000000000000000000101000000000010000100000000010000010001000000000001"
        "01001001100000000001000100000001100010000000000000000000100000000000000000100010"
    ),
    "step": (
        "00000000010010000000001000000000010001000001000000000000000000000001001000100010"
        "00000010100000000000000000001100000000000010000010000100000000000000000000100001"
        "00000001100000000001000000000000100010000000000010000000100000000000001000010110"
    ),
    "core": (
        "00101000011000000000011000000000010001000011000001000000010000000000101000101000"
        "00000000101000000000000000000101100000000010000100000000010000010001000000000001"
        "00001001100000000001000100000000100010000000001010010000100000000000000000100110"
    ),
    "day_better": (
        "00000000010010000000001000000000010001000001000000000000000000000001001000100010"
        "00000010100000000000000000001100000000000010000010000100000000000000000000100001"
        "00000001100000000001000000000000100010000000000010000000100000000000001000010110"
    ),
    "day_stage": (
        "00101000011000000000011000000000010001000011000001000000010000000000101000101000"
        "00000000101000000000000000000101100000000010000100000000010000010001000000000001"
        "00001001100000000001000100000000100010000000001010010000100000000000000000100110"
    ),
    "legacy": (
        "00101010011111100101011011010100001001101001100001000110011000001001101111101110"
        "00010010111100110000010101101111100100110010110110101101010001111001100000110101"
        "11001001101000000001000100010011110110000000001110011001100011011000111100110110"
    ),
    "legacy_pinned": (
        "00101010011111100101011011010100001001101001100001000110011000001001101111101110"
        "00010010111100110000010101101111100100110010110110101101010001111001100000110101"
        "11001001101000000001000100010011110110000000001110011001100011011000111100110110"
    ),
    "legacy_stage": (
        "00101010011111100101011011010100001001101001100001000110011000001001101111101110"
        "00010010111100110000010101101111100100110010110110101101010001111001100000110101"
        "11001001101000000001000100010011110110000000001110011001100011011000111100110110"
    ),
    "safety": (
        "00101000011100001000011000010000010001000011100001001000011000000010101011101101"
        "00100000111000000000000000000101100000000010010100000001010000010001000000000001"
        "01001001101000000001000100000001110010000100001010011000100010000000100000100110"
    ),
}
RECORDED_RANK: list[str] = [
    "c16",
    "c24",
    "c04",
    "c30",
    "c32",
    "c07",
    "c01",
    "c25",
    "c00",
    "c28",
    "c19",
    "c22",
    "c29",
    "c03",
    "c20",
    "c11",
    "c27",
    "c31",
    "c38",
    "c36",
    "c35",
    "c14",
    "c02",
    "c26",
    "c17",
    "c39",
    "c06",
    "c15",
    "c09",
    "c23",
    "c13",
    "c37",
    "c12",
    "c33",
    "c21",
    "c34",
    "c10",
    "c18",
    "c08",
    "c05",
]


def _v(evaluation: TimetableEvaluationResult) -> int:
    band = evaluation.quality_score.get("english_access")
    return int(band["violations"]) if band else 0


# ── Flag off: byte-identical to 5a642c6 ──────────────────────────────────────


def test_flag_off_every_relation_and_the_rank_order_equal_5a642c6(monkeypatch) -> None:
    """Pins the rule gate of every relation: with the rule off the bands in the
    corpus are ignored, exactly as at 5a642c6 (where no relation read them).

    Mutation: read V whatever the flag (the corpus has V rises, so the strings
    differ)."""
    with override_settings(**RULE_OFF):
        assert relation_outputs(relation_corpus()) == RECORDED_RELATIONS
        assert rank_order(rank_corpus(), monkeypatch) == RECORDED_RANK


def test_rule_on_relations_differ_only_where_v_differs(monkeypatch) -> None:
    """With the rule on, a case whose three evaluations carry the same V decides
    exactly as at 5a642c6; an accepted case never raises V against the incumbent
    (nor, where ceilings are passed, against them); and the corpus does exercise
    the rule (some cases change). The rank is V first, ties in 5a642c6's order.

    Mutations: drop the V veto or the V-first order (an accepted V rise); compare
    V the wrong way round."""
    cases = relation_corpus()
    with override_settings(**RULE_ON):
        outputs = relation_outputs(cases)
        ranked = rank_order(rank_corpus(), monkeypatch)
    pinned = {"better_pinned", "step", "day_better", "legacy_pinned"}
    changed = 0
    for name, bits in outputs.items():
        for index, (bit, recorded) in enumerate(zip(bits, RECORDED_RELATIONS[name], strict=True)):
            candidate, incumbent, ceilings = cases[index]
            if _v(candidate) == _v(incumbent) == _v(ceilings):
                assert bit == recorded, (name, index)
            changed += bit != recorded
            if bit == "1":
                assert _v(candidate) <= _v(incumbent), (name, index)
                if name in pinned:
                    assert _v(candidate) <= _v(ceilings), (name, index)
    assert changed > 0
    by_id = {e.candidate_id: e for e in rank_corpus()}
    assert [_v(by_id[c]) for c in ranked] == sorted(_v(by_id[c]) for c in ranked)
    for level in {_v(e) for e in by_id.values()}:
        assert [c for c in ranked if _v(by_id[c]) == level] == [
            c for c in RECORDED_RANK if _v(by_id[c]) == level
        ]


# ── Hand cases on the incident's real V ─────────────────────────────────────

# (h0, h1, h2, T2-over, gap, soft, reserve, spread, instructor idle penalty)
START = (0, 0, 0, 10, 1000, 5, 0, 0, 0)
TEACHER = {"working_days": 3, "idle_minutes": 30}


def _key(code: str) -> str:
    return f"{code}::ENGLISH_LANGUAGE_SKILLS"


def _sec(sid: str, course: str, meetings, cap: int = 50) -> SectionState:
    return SectionState(
        section_id=sid,
        course_code=course,
        meetings=[SectionMeeting(day=d, start_min=s, end_min=e) for d, s, e in meetings],
        max_capacity=cap,
        reserve_capacity=0,
    )


def _incident(code: str, *, flipped: bool = False) -> list[SectionState]:
    """ENG 2x50 both PM, STAT103 S1 16:00-17:15 (N) and S2 14:45-16:00 (A): V = 27.
    ``flipped`` puts one English section in AM: V = 0."""
    eng = _key(code)
    return [
        _sec("ENG_1", eng, AM if flipped else PM),
        _sec("ENG_2", eng, PM),
        _sec("STAT103_S1", STAT, [(MON, 960, 1035), (WED, 960, 1035)]),
        _sec("STAT103_S2", STAT, [(MON, 885, 960), (WED, 885, 960)]),
    ]


def _demand(code: str) -> dict[str, StudentProfile]:
    return {
        f"st{i:03d}": StudentProfile(f"st{i:03d}", "AI", [_key(code), STAT], RiskTier.C, 1.0)
        for i in range(77)
    }


def _real_band(code: str, *, flipped: bool) -> dict:
    from core.services.timetable_english_access import english_access_report

    report = english_access_report(_incident(code, flipped=flipped), _demand(code))
    report["time_unseated"] = 0
    return report


def _ev(score=START, band: dict | None = None) -> TimetableEvaluationResult:
    quality: dict = {
        "instructor_schedule": {
            **TEACHER,
            "working_days_by_instructor": {"7": TEACHER["working_days"]},
            "idle_minutes_by_instructor": {"7": TEACHER["idle_minutes"]},
            "affected_instructors": 1,
        }
    }
    if band is not None:
        quality["english_access"] = band
    return TimetableEvaluationResult(
        "hand", tuple(score), {}, [], [], [], [], quality_score=quality
    )


def _student(**changes: int) -> tuple[int, ...]:
    names = ("hard0", "hard1", "hard2", "hard3", "gap", "soft", "reserve", "spread", "instr")
    score = list(START)
    for name, delta in changes.items():
        score[names.index(name)] += delta
    return tuple(score)


def _day_off_policy() -> DayOffPolicy:
    anchor = DayOffAnchor(
        days={"7": TEACHER["working_days"]},
        idle={"7": TEACHER["idle_minutes"]},
        total_idle=TEACHER["idle_minutes"],
        padded=True,
        saved_idle=0,
    )
    return DayOffPolicy(anchor, START, "hand")


def _all_relations(candidate, incumbent) -> dict[str, bool]:
    """Every acceptance relation on one candidate/incumbent pair (the incumbent
    is also the board in hand)."""
    policy = _day_off_policy()
    out = {}
    for priority in (True, False):
        with override_settings(TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED=priority):
            out[f"better/priority={priority}"] = evaluation_is_better(candidate, incumbent)
            out[f"stage/priority={priority}"] = stage_is_better(candidate, incumbent)
    with override_settings(TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED=True):
        with day_off_scope(policy):
            out["day_off/better"] = evaluation_is_better(
                candidate, incumbent, feasibility_ceilings=incumbent
            )
            out["day_off/stage"] = stage_is_better(candidate, incumbent)
        out["policy.step"] = policy.step(candidate, incumbent, base=incumbent)
        out["policy.core"] = policy.core(candidate, incumbent)
        out["secondary_safety"] = _student_safety_ok(candidate, incumbent)
    return out


@english
def test_every_relation_refuses_a_lower_lex_candidate_that_raises_v(code: str) -> None:
    """The incident board (V = 27) with a better student score against the
    flipped board (V = 0): refused by evaluation_is_better (priority on and off,
    and inside a day-off scope through DayOffPolicy.step), stage_is_better
    (plain and DayOffPolicy.core) and the secondary recovery's safety check.
    Rule off: every one accepts (the lower lex wins), the control.

    Mutations: drop the V-first order of a relation together with its veto;
    drop the V clause of _student_safety_ok."""
    candidate = _ev(_student(gap=-50), _real_band(code, flipped=False))
    incumbent = _ev(START, _real_band(code, flipped=True))
    assert (_v(candidate), _v(incumbent)) == (27, 0)
    with override_settings(**RULE_ON):
        result = _all_relations(candidate, incumbent)
    assert not any(result.values()), result
    with override_settings(**RULE_OFF):
        result = _all_relations(candidate, incumbent)
    assert all(result.values()), result


@english
def test_v_first_accepts_a_lower_v_with_equal_hard_positions_and_a_worse_key(code: str) -> None:
    """The flipped board (V = 0) with a worse gap against the incident board
    (V = 27), the four hard positions equal: V ranks above every student-score
    position, so every relation accepts it. Rule off: every one refuses (its
    order key is worse), the control. The hard positions still win: one more
    hard failure is refused with the rule on (priority on and in a day-off scope).

    Mutations: drop V from the priority-off '<', from the final key comparison,
    from DayOffPolicy.step's or DayOffPolicy.core's final return."""
    candidate = _ev(_student(gap=50), _real_band(code, flipped=True))
    incumbent = _ev(START, _real_band(code, flipped=False))
    with override_settings(**RULE_ON):
        result = _all_relations(candidate, incumbent)
    assert result.pop("secondary_safety") is True  # a gate, never a rank
    assert all(result.values()), result
    with override_settings(**RULE_OFF):
        result = _all_relations(candidate, incumbent)
    assert result.pop("secondary_safety") is True
    assert not any(result.values()), result
    harder = _ev(_student(gap=50, hard3=1), _real_band(code, flipped=True))
    with override_settings(**RULE_ON):
        result = _all_relations(harder, incumbent)
    gated = {name: value for name, value in result.items() if "priority=False" not in name}
    assert not any(gated.values()), gated


@english
def test_the_veto_reads_the_board_in_hand_not_the_tentative_winner(code: str) -> None:
    """evaluation_is_better gates against ``feasibility_ceilings`` (the board in
    hand) and ranks against the incumbent (a tentative winner), as every other
    hard ceiling there does: a candidate with V = 3 beats an incumbent with
    V = 27 on the V-first rank, but the board in hand has V = 0, so it is
    refused, priority on, priority off and inside a day-off scope. With the
    board in hand at V = 3 it is accepted.

    Mutations: delete the top-of-function veto; veto against the incumbent."""
    band3 = {**_real_band(code, flipped=False), "violations": 3}
    candidate = _ev(_student(gap=-5), band3)
    incumbent = _ev(START, _real_band(code, flipped=False))
    in_hand = _ev(START, _real_band(code, flipped=True))
    at_three = _ev(START, band3)
    with override_settings(**RULE_ON):
        for priority in (True, False):
            with override_settings(TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED=priority):
                assert not evaluation_is_better(candidate, incumbent, feasibility_ceilings=in_hand)
                assert evaluation_is_better(candidate, incumbent, feasibility_ceilings=at_three)
        with day_off_scope(_day_off_policy()):
            assert not evaluation_is_better(candidate, incumbent, feasibility_ceilings=in_hand)
            assert evaluation_is_better(candidate, incumbent, feasibility_ceilings=at_three)


@english
def test_rank_puts_the_v_zero_candidate_first(code: str, monkeypatch) -> None:
    """rank_timetable_candidates sorts by (V, evaluation_order_key, penalty, id):
    the flipped board (V = 0) with a worse score ranks above the incident board.
    Rule off: the better score first (the control).

    Mutation: drop V from the sort key."""
    evaluations = [
        dataclasses.replace(
            _ev(_student(gap=40), _real_band(code, flipped=True)), candidate_id="a"
        ),
        dataclasses.replace(_ev(START, _real_band(code, flipped=False)), candidate_id="b"),
    ]
    with override_settings(**RULE_ON):
        assert rank_order(evaluations, monkeypatch) == ["a", "b"]
    with override_settings(**RULE_OFF):
        assert rank_order(evaluations, monkeypatch) == ["b", "a"]


@english
def test_the_relations_read_v_from_the_real_evaluator_only_with_the_rule_on(code: str) -> None:
    """The real evaluator on the incident board carries V = 27 with the rule on
    and no band with it off; the relations' reading of V is 0 with the rule off
    even on an evaluation that carries a band, and 0 for an object with no
    quality_score at all (the repair tests' stand-in evaluations).

    Mutation: read the band whatever the flag."""
    from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate

    with override_settings(**RULE_ON):
        on = evaluate_generated_timetable_candidate("on", _incident(code), _demand(code), {})
        assert policy_module.english_access_rule_count(on) == 27
        assert policy_module.english_access_rule_count(SimpleNamespace()) == 0
    with override_settings(**RULE_OFF):
        off = evaluate_generated_timetable_candidate("off", _incident(code), _demand(code), {})
        assert "english_access" not in off.quality_score
        assert policy_module.english_access_rule_count(on) == 0
    assert evaluation_order_key(on) == evaluation_order_key(off)


# ── Paths that bypass evaluation_is_better (C.15), on real rows ────────────

ENG_DAYS = ("SUN", "MON", "WED", "THU")
S2_CLEAR = (("MON", "09:00", "10:15"), ("WED", "09:00", "10:15"))  # P: beside PM English
S2_INCIDENT = (("MON", "14:45", "16:00"), ("WED", "14:45", "16:00"))  # A: inside PM


def _incident_rows(code: str, *, s2=S2_CLEAR, name: str = ""):
    """The incident on real rows: ENG ``code`` 2x50 both PM (not auto-placed, so
    no writer moves it); STAT103 S1 MON/WED 16:00-17:15 and S2 at ``s2`` (both
    auto-placed). With ``S2_CLEAR`` V = 0; with ``S2_INCIDENT`` V = 27."""
    from core.models import (
        DeliveryBoard,
        ScenarioSectionBudget,
        SectionPlacement,
        TermSection,
        TermSectionMeeting,
        TimetableScenario,
    )
    from core.services.section_source_tags import AUTO_SECTION_SOURCE_TAG

    scenario = TimetableScenario.objects.create(
        academic_year="1448",
        term="1",
        name=f"english access {code} {name}",
        gender="M",
        programs=["AI"],
        slot_config=[
            {"start": "09:00", "end": "10:15"},
            {"start": "14:45", "end": "16:00"},
            {"start": "16:00", "end": "17:15"},
        ],
        lab_slot_config=[],
    )
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="T1", nominal_term=1, program="AI"
    )
    for course in (code, "STAT103"):
        ScenarioSectionBudget.objects.create(
            scenario=scenario,
            course_key=course,
            course_code=course,
            department="AI",
            credit_hours=3,
            total_demand=77,
            planned_sections=2,
            max_per_section=50,
            programme_term=1,
        )
    sections = {}
    plan = [
        (code, "S1", [(day, "13:00", "16:00") for day in ENG_DAYS], "english_access_test"),
        (code, "S2", [(day, "13:00", "16:00") for day in ENG_DAYS], "english_access_test"),
        ("STAT103", "S1", [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")], None),
        ("STAT103", "S2", list(s2), None),
    ]
    for course, label, meetings, tag in plan:
        ts = TermSection.objects.create(
            scenario=scenario,
            course_key=course,
            course_code=course,
            course_number=course,
            course_name=course,
            section=label,
            available_capacity=50,
            source_tag=tag or AUTO_SECTION_SOURCE_TAG,
        )
        sections[f"{course}_{label}"] = ts
        for day, start, end in meetings:
            TermSectionMeeting.objects.create(
                term_section=ts, day=day, start_time=start, end_time=end, room="", instructor=""
            )
            SectionPlacement.objects.create(
                board=board, term_section=ts, day=day, start_time=start, end_time=end, room=""
            )
    return scenario, board, sections


def _incident_profiles(code: str) -> dict[str, StudentProfile]:
    return {
        f"st{i:03d}": StudentProfile(f"st{i:03d}", "AI", [code, "STAT103"], RiskTier.C, 1.0)
        for i in range(77)
    }


@pytest.fixture
def incident_scope(monkeypatch):
    """The scenario's demand is the incident's 77 students; the evaluator's
    student score is flattened (its V band is the real one), so a V rise is the
    only thing a persist guard can see."""
    from core.services import timetable_optimizer_v2 as v2

    state: dict = {}
    real = candidate_eval.evaluate_generated_timetable_candidate

    def flattened(*args, **kwargs):
        result = real(*args, **kwargs)
        return dataclasses.replace(
            result, lexicographic_score=(0,) * len(result.lexicographic_score)
        )

    monkeypatch.setattr(
        v2, "build_student_profiles_for_scenario", lambda _sid, **_kw: state["profiles"]
    )
    monkeypatch.setattr(v2, "build_course_rigidity_for_scenario", lambda _sid: {})
    monkeypatch.setattr(candidate_eval, "evaluate_generated_timetable_candidate", flattened)

    def use(code: str) -> None:
        state["profiles"] = _incident_profiles(code)

    return use


def _stat_s2(board) -> list[tuple[str, str, str]]:
    from core.models import SectionPlacement

    return sorted(
        SectionPlacement.objects.filter(
            board=board, term_section__course_code="STAT103", term_section__section="S2"
        ).values_list("day", "start_time", "end_time")
    )


def _writer_result(sections, *, scored: str) -> dict:
    """A pass's in-memory result that moves STAT103 S2 into the PM English window."""
    stat = [sections["STAT103_S1"], sections["STAT103_S2"]]
    s1 = [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")]
    return {
        "status": "optimized",
        "sections": [{"term_section_id": ts.id} for ts in stat],
        "schedule": {
            0: [{"day": d, "start": s, "end": e} for d, s, e in s1],
            1: [{"day": d, "start": s, "end": e} for d, s, e in S2_INCIDENT],
        },
        f"{scored}_before": 10,
        f"{scored}_after": 5,
        "improvements": 1,
    }


@pytest.mark.django_db
@english
def test_the_persist_guard_records_v_only_with_the_rule_on(code: str, incident_scope) -> None:
    """_capture_persist_guard records the board's V from its own evaluation (27 on
    the incident board, 0 once S2 is clear); with the rule off it has no key, so
    the guard is exactly as before.

    Mutation: record V whatever the flag; record 0."""
    from core.services.timetable_local_search import _capture_persist_guard

    incident_scope(code)
    _scenario, board, _sections = _incident_rows(code, s2=S2_INCIDENT)
    with override_settings(**RULE_ON):
        assert _capture_persist_guard(board)["english_access"] == 27
    with override_settings(**RULE_OFF):
        assert "english_access" not in _capture_persist_guard(board)
    _scenario, clear_board, _sections = _incident_rows(code, name="clear")
    with override_settings(**RULE_ON):
        assert _capture_persist_guard(clear_board)["english_access"] == 0


@pytest.mark.django_db
@english
@pytest.mark.parametrize("priority", [True, False], ids=["priority-on", "priority-off"])
@pytest.mark.parametrize("rule", [True, False], ids=["rule-on", "rule-off"])
def test_the_sa_persist_guard_rolls_back_a_v_rise(
    code: str, rule: bool, priority: bool, incident_scope, monkeypatch
):
    """V1 SA moves STAT103 S2 into the English window (V 0 -> 27). The student
    score is flattened, so the SA's own score gate lets it through (priority
    off: the score is no worse; priority on: an equal order key with no teacher
    regression), and the persist guard, whose before is the full board SA
    polished, rolls it back with 'English access shortfall increased'. Rule
    off: the move persists (the control).

    Mutation: drop check_english_access=True at the SA call site."""
    from core.services import timetable_local_search as sa

    incident_scope(code)
    _scenario, board, sections = _incident_rows(code)
    monkeypatch.setattr(
        sa, "optimize_board", lambda *_a, **_k: _writer_result(sections, scored="cost")
    )
    flags = {
        "TIMETABLE_ENGLISH_ACCESS_RULE": rule,
        "TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED": priority,
    }
    with override_settings(**flags):
        result = sa.optimize_and_persist_board(board.id, max_seconds=1)
    assert result.get("sa_evaluator_rolled_back") is False
    if rule:
        assert result.get("persist_rolled_back") is True
        assert result["rollback_reasons"] == ["English access shortfall increased"]
        assert _stat_s2(board) == sorted(S2_CLEAR)
    else:
        assert not result.get("persist_rolled_back"), result.get("rollback_reasons")
        assert _stat_s2(board) == sorted(S2_INCIDENT)


@pytest.mark.django_db
@english
@pytest.mark.parametrize("rule", [True, False], ids=["rule-on", "rule-off"])
def test_the_load_balanced_persist_guard_rolls_back_a_v_rise(
    code: str, rule: bool, incident_scope, monkeypatch
):
    """The load balancer moves STAT103 S2 into the English window: its persist
    guard rolls it back with 'English access shortfall increased'. Rule off: it
    persists.

    Mutation: drop check_english_access=True at the load-balanced call site."""
    from core.services import timetable_load_balanced as balancer

    incident_scope(code)
    _scenario, board, sections = _incident_rows(code)
    monkeypatch.setattr(
        balancer, "rebalance_board", lambda *_a, **_k: _writer_result(sections, scored="score")
    )
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule):
        result = balancer.rebalance_and_persist_board(board.id, max_seconds=1)
    if rule:
        assert result.get("persist_rolled_back") is True
        assert result["rollback_reasons"] == ["English access shortfall increased"]
        assert _stat_s2(board) == sorted(S2_CLEAR)
    else:
        assert not result.get("persist_rolled_back"), result.get("rollback_reasons")
        assert _stat_s2(board) == sorted(S2_INCIDENT)


@pytest.mark.django_db
@english
def test_the_solver_persist_keeps_a_board_that_raises_v(code: str, incident_scope) -> None:
    """persist_solver_result's guard reads a board reset for the solve, so it never
    checks V: a solver result that raises V against the board it found is kept
    (the rule is on), while the same guard asked for V gives the reason.

    Mutations: default check_english_access to True; enable it for the solver."""
    from core.services.timetable_local_search import (
        _capture_persist_guard,
        _persist_guard_rejections,
    )
    from core.services.timetable_solver import persist_solver_result

    incident_scope(code)
    _scenario, board, _sections = _incident_rows(code)
    s1 = [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")]
    placements = [
        {
            "course_code": "STAT103",
            "display_code": "STAT103",
            "section": label,
            "meetings": [{"day": d, "start": s, "end": e} for d, s, e in meetings],
        }
        for label, meetings in (("S1", s1), ("S2", S2_INCIDENT))
    ]
    with override_settings(**RULE_ON):
        before = _capture_persist_guard(board)
        result = persist_solver_result(board.id, {"status": "optimal", "placements": placements})
        assert not result.get("persist_rolled_back"), result.get("rollback_reasons")
        assert _stat_s2(board) == sorted(S2_INCIDENT)
        assert (before["english_access"], _capture_persist_guard(board)["english_access"]) == (
            0,
            27,
        )
        assert "English access shortfall increased" not in _persist_guard_rejections(board, before)
        assert "English access shortfall increased" in _persist_guard_rejections(
            board, before, check_english_access=True
        )


@pytest.mark.django_db
@pytest.mark.parametrize("rule", [True, False], ids=["rule-on", "rule-off"])
def test_the_secondary_runner_rolls_back_a_persisted_v_rise(rule: bool, runner_board, monkeypatch):  # noqa: F811
    """The persisted re-check has a V no-rise row: when the persisted board's V
    (5) exceeds the baseline's (0) the recovery is undone with the row
    'english_access_violations'. Rule off: the same recovery applies (the
    control; the stand-in bands are ignored). Course-free: the bands are
    injected on the runner's own two evaluations (baseline, then persisted).

    Mutation: drop the persisted V row."""
    scenario, _rows = runner_board
    real = candidate_eval.evaluate_generated_timetable_candidate
    persisted_calls: list[str] = []

    def banded(candidate_id, *args, **kwargs):
        result = real(candidate_id, *args, **kwargs)
        if candidate_id == "secondary_persisted":
            persisted_calls.append(candidate_id)
            result.quality_score["english_access"] = _band(5 if len(persisted_calls) > 1 else 0)
        return result

    monkeypatch.setattr(candidate_eval, "evaluate_generated_timetable_candidate", banded)
    from core.models import SectionPlacement

    def rows_now() -> list[dict]:
        return list(
            SectionPlacement.objects.filter(board__scenario=scenario).order_by("id").values()
        )

    before = rows_now()
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule):
        report, _result, _profiles = runner_invoke(scenario)
    assert len(persisted_calls) == 2
    if rule:
        assert not report["applied"]
        assert report["stop_reason"] == "persistence_guard_rejected"
        rows = [r for r in report["regressions"] if r["metric"] == "english_access_violations"]
        assert rows == [
            {
                "metric": "english_access_violations",
                "label": "Persisted recovery increased the English access shortfall",
                "before": 0,
                "after": 5,
                "delta": 5,
            }
        ]
        assert rows_now() == before
    else:
        assert report["applied"], report
