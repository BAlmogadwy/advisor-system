"""The acceptance relations' vetoes alone, as the exact seat stage asks them
(docs/EXACT-OPTIMISE-DOR.md §4.3): ``evaluation_vetoes``, ``stage_vetoes`` and the day-off
policy's ``core_vetoes`` and ``step_vetoes``.

Each relation is its vetoes, then its ranking, in one body, and the relations themselves are
pinned to their recorded outputs in ``tests/test_english_access_relations.py``. Here, on that
module's corpus, every relation must equal its vetoes AND its ranking, the ranking read from
the parts the relation ranks by: the English access verdict when it has one, else the order
key (``evaluation_order_key``, the plain score with the priority off, or the day-off policy's
key). So the vetoes never rank, and no veto is skipped when the vetoes are asked alone.
"""

from __future__ import annotations

import dataclasses
from collections import Counter

import pytest
from django.test import override_settings

from core.services.timetable_optimisation_policy import (
    DayOffMeasure,
    DayOffPolicy,
    day_off_scope,
    english_access_verdict,
    evaluation_is_better,
    evaluation_order_key,
    evaluation_vetoes,
    stage_is_better,
    stage_vetoes,
)
from tests.test_english_access_relations import _policy_for, relation_corpus


def _ranking(candidate, incumbent, base, order) -> tuple[bool, bool]:
    """Whether the candidate ranks first, and whether the English access rule refuses it
    (a veto: never a ranking)."""
    english = english_access_verdict(candidate, incumbent, base)
    if english is not None:
        return english == "better", english == "refuse"
    return order(candidate) < order(incumbent), False


def _plain(evaluation):
    return tuple(evaluation.lexicographic_score)


@pytest.mark.parametrize("rule", [False, True])
def test_every_relation_is_its_vetoes_and_then_its_ranking(rule):
    """An English refusal is a veto too. Mutations: move the English refusal of ``core``
    after its vetoes; rank in the vetoes; return the priority-off ranking from the vetoes.
    (A move R2 or the spare day refuses never ranks better either, so this cannot see those
    two vetoes dropped from the vetoes alone: the test below pins them.)"""
    seen: Counter = Counter()

    def check(name, better, vetoes, ranking):
        ranks, refused = ranking
        assert better == (vetoes and ranks), (name, better, vetoes, ranks)
        assert not (refused and vetoes), name
        seen[name, "vetoed"] += not vetoes
        seen[name, "ranked below"] += vetoes and not ranks
        seen[name, "refused"] += refused

    # The corpus, each pair the other way round too, and each candidate against itself: a
    # board that passes every veto and does not rank better is common then.
    corpus = relation_corpus()
    cases = [
        *corpus,
        *((incumbent, candidate, ceilings) for candidate, incumbent, ceilings in corpus),
        *((candidate, candidate, ceilings) for candidate, _incumbent, ceilings in corpus),
    ]
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=rule):
        with override_settings(TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED=True):
            for candidate, incumbent, ceilings in cases:
                day = ceilings.quality_score["instructor_schedule"]
                check(
                    "better",
                    evaluation_is_better(candidate, incumbent),
                    evaluation_vetoes(candidate, incumbent),
                    _ranking(candidate, incumbent, incumbent, evaluation_order_key),
                )
                pinned = {"feasibility_ceilings": ceilings, "day_ceilings": day}
                check(
                    "better_pinned",
                    evaluation_is_better(candidate, incumbent, **pinned),
                    evaluation_vetoes(candidate, incumbent, **pinned),
                    _ranking(candidate, incumbent, ceilings, evaluation_order_key),
                )
                check(
                    "stage",
                    stage_is_better(candidate, incumbent),
                    stage_vetoes(candidate, incumbent),
                    _ranking(candidate, incumbent, incumbent, evaluation_order_key),
                )
                policy = _policy_for(ceilings)
                assert policy is not None
                check(
                    "step",
                    policy.step(candidate, incumbent, base=ceilings),
                    policy.step_vetoes(candidate, incumbent, base=ceilings),
                    _ranking(candidate, incumbent, ceilings, policy.key),
                )
                check(
                    "core",
                    policy.core(candidate, incumbent),
                    policy.core_vetoes(candidate, incumbent),
                    _ranking(candidate, incumbent, incumbent, policy.key),
                )
                with day_off_scope(policy):
                    check(
                        "day_better",
                        evaluation_is_better(candidate, incumbent, feasibility_ceilings=ceilings),
                        evaluation_vetoes(candidate, incumbent, feasibility_ceilings=ceilings),
                        _ranking(candidate, incumbent, ceilings, policy.key),
                    )
                    check(
                        "day_stage",
                        stage_is_better(candidate, incumbent),
                        stage_vetoes(candidate, incumbent),
                        _ranking(candidate, incumbent, incumbent, policy.key),
                    )
        with override_settings(TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED=False):
            for candidate, incumbent, ceilings in cases:
                check(
                    "legacy",
                    evaluation_is_better(candidate, incumbent),
                    evaluation_vetoes(candidate, incumbent),
                    _ranking(candidate, incumbent, incumbent, _plain),
                )
                check(
                    "legacy_pinned",
                    evaluation_is_better(candidate, incumbent, feasibility_ceilings=ceilings),
                    evaluation_vetoes(candidate, incumbent, feasibility_ceilings=ceilings),
                    _ranking(candidate, incumbent, ceilings, _plain),
                )
                check(
                    "legacy_stage",
                    stage_is_better(candidate, incumbent),
                    stage_vetoes(candidate, incumbent),
                    _ranking(candidate, incumbent, incumbent, _plain),
                )
    # The corpus exercises both halves of every relation it can: some candidates are vetoed,
    # others pass the vetoes and lose on the ranking. With the priority off and the rule off
    # nothing is a veto, so only the ranking speaks there.
    for name in ("better", "better_pinned", "stage", "step", "core", "day_better", "day_stage"):
        assert seen[name, "vetoed"] and seen[name, "ranked below"], (name, seen)
    for name in ("legacy", "legacy_pinned", "legacy_stage"):
        assert seen[name, "ranked below"], (name, seen)
        assert bool(seen[name, "vetoed"]) == rule, (name, seen)
    # The English rule refuses some candidates in every relation when it is on.
    names = {name for name, _what in seen}
    assert all(bool(seen[name, "refused"]) == rule for name in names), seen


#: Teacher 7 on two days, no idle: the board in hand, measured against the run's start.
IN_HAND = DayOffMeasure(
    days={"7": 2},
    idle={"7": 0},
    covered={"7": 0},
    breaches=(0, 0, 0, 0),
    unsanctioned=0,
    student_gain=False,
)


@pytest.mark.parametrize(
    "move, vetoes",
    [
        ("as in hand", True),
        ("a day given up, the score no better (R2)", False),
        ("a second day off paid in idle", False),
    ],
)
def test_the_step_vetoes_refuse_r2_and_the_spare_day_alone(monkeypatch, move, vetoes):
    """The stage asks a move's day-off vetoes without the ranking (``evaluation_vetoes`` in a
    day-off scope), so R2 per move and the spare day paid in idle must refuse on their own.
    The measures are stood in for, on a board whose score the move leaves as it is.
    Mutations: return the vetoes before R2; return them before the spare day."""
    board, _incumbent, _ceilings = relation_corpus()[0]
    policy = _policy_for(board)
    assert policy is not None
    after = {
        "as in hand": IN_HAND,
        "a day given up, the score no better (R2)": dataclasses.replace(IN_HAND, days={"7": 3}),
        "a second day off paid in idle": dataclasses.replace(
            IN_HAND, days={"7": 1}, idle={"7": 30}
        ),
    }[move]
    measures = iter([after, IN_HAND])  # the move's board, then the board in hand
    monkeypatch.setattr(DayOffPolicy, "measure", lambda self, metrics, score: next(measures))
    assert policy.step_vetoes(board, board, base=board) is vetoes
