"""Owner decision D19 (2026-12-21): Generate chooses the English bundles by score.

Splitting the intensive English sections between the AM and PM bundles is not
mandatory: each English section has its own teacher, so Generate builds its
winning strategy again under every other split (all morning, all afternoon,
each split) and keeps the best timetable by the candidate rank.

Covers the plan helpers (``timetable_english_plan``), the plan in both placers
(the greedy and the per-board solver), the plans Generate tries
(``_english_plans_to_try``) and Generate end to end
(``_try_english_bundle_plans`` and the Step 5 re-placement).
"""

from __future__ import annotations

import pytest

from core.models import ScenarioStudentCourseRequest
from core.services.instructor_availability import KIND_AVAILABLE_ONLY
from core.services.timetable_english_plan import (
    active_plan,
    bundle_of,
    english_bundle_plan,
    planned_bundle,
    restrict_to_plan,
)
from tests import one_teacher_support as ots
from tests._instructor_availability_fixture import AVAILABILITY_FLAGS, rule
from tests.test_english_access_greedy import (
    _bundle,
    _course,
    _english_only,
    _meetings,
    _place,
    _request,
)

pytestmark = pytest.mark.django_db

ENGLISH_DAYS = ("SUN", "MON", "WED", "THU")
ENG_KEY = "ENG102::ENGLISH_LANGUAGE_SKILLS_II"


@pytest.fixture
def av_on(settings):
    """Production's engine flags plus the teaching-time rules, as the English
    greedy tests run."""
    for name, value in AVAILABILITY_FLAGS.items():
        setattr(settings, name, value)
    return settings


def _option(start: str, end: str, days=ENGLISH_DAYS) -> list[dict]:
    return [{"day": day, "start": start, "end": end} for day in days]


AM_OPTION = _option("09:00", "12:00")
PM_OPTION = _option("13:00", "16:00")


# ── the plan helpers ─────────────────────────────────────────────────────


def test_bundle_of_names_only_a_complete_english_pattern() -> None:
    assert bundle_of(AM_OPTION) == "AM"
    assert bundle_of(PM_OPTION) == "PM"
    assert bundle_of(AM_OPTION[:3]) is None
    assert bundle_of(_option("10:30", "13:30")) is None
    assert bundle_of([]) is None


def test_without_a_plan_nothing_is_narrowed() -> None:
    assert active_plan() is None
    assert planned_bundle(ENG_KEY, 0) is None
    assert restrict_to_plan(ENG_KEY, 0, [AM_OPTION, PM_OPTION]) == [AM_OPTION, PM_OPTION]


def test_a_plan_puts_the_first_sections_in_the_morning() -> None:
    """Mutation: ``position <= plan`` and the second section goes to the morning."""
    with english_bundle_plan({ENG_KEY: 1}):
        assert restrict_to_plan(ENG_KEY, 0, [AM_OPTION, PM_OPTION]) == [AM_OPTION]
        assert restrict_to_plan(ENG_KEY, 1, [AM_OPTION, PM_OPTION]) == [PM_OPTION]
        assert restrict_to_plan(ENG_KEY, 5, [AM_OPTION, PM_OPTION]) == [PM_OPTION]
    with english_bundle_plan({ENG_KEY: 0}):
        assert restrict_to_plan(ENG_KEY, 0, [AM_OPTION, PM_OPTION]) == [PM_OPTION]
    with english_bundle_plan({ENG_KEY: 2}):
        assert restrict_to_plan(ENG_KEY, 1, [AM_OPTION, PM_OPTION]) == [AM_OPTION]


def test_a_plan_leaves_other_courses_and_unplanned_english_alone() -> None:
    other = [_option("09:00", "10:15", ("SUN", "TUE"))]
    with english_bundle_plan({ENG_KEY: 0}):
        assert restrict_to_plan("CS101::INTRO", 0, other) == other
        assert restrict_to_plan("ENG101::ENGLISH_LANGUAGE_SKILLS_I", 0, [AM_OPTION, PM_OPTION]) == [
            AM_OPTION,
            PM_OPTION,
        ]


def test_a_plan_never_leaves_a_section_without_options() -> None:
    """Mutation: return ``kept`` even when empty and the section has nothing left."""
    with english_bundle_plan({ENG_KEY: 2}):
        assert restrict_to_plan(ENG_KEY, 0, [PM_OPTION]) == [PM_OPTION]


def test_the_plan_ends_with_its_block_even_on_an_error() -> None:
    with pytest.raises(RuntimeError), english_bundle_plan({ENG_KEY: 2}):
        assert active_plan() == {ENG_KEY: 2}
        raise RuntimeError
    assert active_plan() is None
    with english_bundle_plan(None):
        assert active_plan() is None
    with english_bundle_plan({}):
        assert active_plan() is None


# ── the plans Generate tries ─────────────────────────────────────────────


def test_every_other_arrangement_is_tried_while_they_fit() -> None:
    from core.services.timetable_optimizer_v2 import _english_plans_to_try

    assert _english_plans_to_try({ENG_KEY: (1, 2)}, 8) == [{ENG_KEY: 0}, {ENG_KEY: 2}]
    assert _english_plans_to_try({ENG_KEY: (2, 2)}, 8) == [{ENG_KEY: 0}, {ENG_KEY: 1}]
    joint = _english_plans_to_try({"A": (1, 2), "B": (1, 2)}, 8)
    assert len(joint) == 8
    assert {"A": 1, "B": 1} not in joint
    assert {"A": 0, "B": 0} in joint and {"A": 2, "B": 2} in joint


def test_beyond_the_cap_each_course_is_varied_alone() -> None:
    """Mutation: return ``every[:max_plans]`` and the joint plans come back."""
    from core.services.timetable_optimizer_v2 import _english_plans_to_try

    assert _english_plans_to_try({"A": (1, 2), "B": (1, 2)}, 4) == [
        {"A": 0, "B": 1},
        {"A": 2, "B": 1},
        {"A": 1, "B": 0},
        {"A": 1, "B": 2},
    ]
    assert _english_plans_to_try({"A": (1, 2), "B": (1, 2)}, 3) == [
        {"A": 0, "B": 1},
        {"A": 2, "B": 1},
        {"A": 1, "B": 0},
    ]
    assert _english_plans_to_try({ENG_KEY: (1, 2)}, 0) == []
    assert _english_plans_to_try({}, 8) == []


def test_a_build_is_named_by_its_english_plan() -> None:
    from core.services.timetable_optimizer_v2 import _plan_label

    assert (
        _plan_label("compact", {ENG_KEY: 0}, {ENG_KEY: (1, 2)})
        == "compact + English ENG102 0 AM, 2 PM"
    )
    assert (
        _plan_label(
            "optimal",
            {"ENG102::B": 1, "ENG101::A": 3},
            {"ENG101::A": (1, 3), "ENG102::B": (0, 2)},
        )
        == "optimal + English ENG101 3 AM, 0 PM; ENG102 1 AM, 1 PM"
    )


# ── the plan in the placers ──────────────────────────────────────────────


def _arrangement(sc, key) -> list[str]:
    return [_bundle(_meetings(sc, key, label)) for label in ("S1", "S2")]


@pytest.mark.parametrize("strategy", ["compact", "morning", "balanced", "adaptive"])
@pytest.mark.parametrize(
    ("morning", "expected"),
    [(2, ["AM", "AM"]), (1, ["AM", "PM"]), (0, ["PM", "PM"])],
)
def test_the_greedy_places_english_as_planned(av_on, strategy, morning, expected) -> None:
    """Mutation: drop ``restrict_to_plan`` from the greedy and the balance splits
    every plan (AM, PM)."""
    sc, _board, key = _english_only("ENG102")

    with english_bundle_plan({key: morning}):
        _place(sc, strategy)

    assert _arrangement(sc, key) == expected


def test_without_a_plan_the_greedy_still_splits_by_default(av_on) -> None:
    sc, _board, key = _english_only("ENG102")

    _place(sc, "compact")

    assert sorted(_arrangement(sc, key)) == ["AM", "PM"]


@pytest.mark.parametrize(
    ("morning", "expected"),
    [(2, ["AM", "AM"]), (0, ["PM", "PM"])],
)
def test_the_solver_places_english_as_planned(av_on, morning, expected) -> None:
    """The per-board CP-SAT placer (the "optimal" strategy's), not its greedy
    fallback. Mutation: drop ``restrict_to_plan`` from the solver's section
    bundles."""
    from core.services.timetable_solver import solve_scenario

    sc, board, key = _english_only("ENG102")

    with english_bundle_plan({key: morning}):
        result = solve_scenario(sc.id, time_limit_seconds=5.0)

    assert result["boards"][board.label]["placed"] == 2, result
    assert _arrangement(sc, key) == expected


@pytest.mark.parametrize(
    ("morning", "expected"),
    [(2, ["AM", "AM"]), (0, ["PM", "PM"])],
)
def test_the_hinted_solver_places_english_as_planned(av_on, morning, expected) -> None:
    """``solve_board_with_hints`` builds its sections the same way (no live caller
    today). Mutation: drop ``restrict_to_plan`` from its section bundles."""
    from core.services.timetable_solver import solve_board_with_hints

    sc, board, key = _english_only("ENG102")

    with english_bundle_plan({key: morning}):
        result = solve_board_with_hints(board.id, [], time_limit_seconds=5)

    bundles = sorted(bundle_of(row["meetings"]) for row in result["placements"])
    assert bundles == expected, result


# ── Generate end to end ──────────────────────────────────────────────────


def _morning_co_course():
    """ENG102 2 x 50 seats for 100 students, teachers free all day; CS101 2 x 50
    seats, its one teacher may teach only 09:00-12:00, and every English student
    needs it. CS101 meets on two days and only one of them can be Tuesday, so it
    always touches a morning English day: a morning English seat costs CS101.
    The default split leaves 50 students between the two; all-afternoon English
    seats everyone."""
    sc, board = ots.scenario("english choice")
    english = _course(sc, "ENG102", "ENGLISH", planned=2, seats=50, demand=100, credit=4)
    cs = _course(sc, "CS101", "INTRO", planned=2, seats=50, demand=100, credit=3)
    e1, e2, c = ots.instructor("Dr E1"), ots.instructor("Dr E2"), ots.instructor("Dr CS")
    ots.link("AI", "ENG102", e1)
    ots.link("AI", "ENG102", e2, role="co")
    ots.link("AI", "CS101", c)
    rule(c, KIND_AVAILABLE_ONLY, start="09:00", end="12:00")
    rows = []
    for index in range(100):
        sid = 8_000_000 + index
        rows.append(_request(sc, sid, english))
        rows.append(_request(sc, sid, cs))
    ScenarioStudentCourseRequest.objects.bulk_create(rows)
    return sc, board, english, cs


def _profiles(english, cs):
    from core.services.timetable_assignment_models import RiskTier, StudentProfile

    return {
        f"s{index}": StudentProfile(f"s{index}", "AI", [english, cs], RiskTier.C, 0)
        for index in range(100)
    }


def _generate(sc, english, cs, monkeypatch, **kwargs) -> dict:
    from core.services import timetable_optimizer_v2 as v2

    profiles = _profiles(english, cs)
    monkeypatch.setattr(v2, "build_student_profiles_for_scenario", lambda *a, **k: profiles)
    return v2.optimise_scenario_timetable_v2(
        sc.id,
        strategies=["compact"],
        max_search_iterations=2,
        max_chain_iterations=1,
        cpsat_time_limit=1.0,
        chain_time_limit_seconds=1.0,
        **kwargs,
    )


def test_generate_keeps_the_english_arrangement_that_seats_everyone(av_on, monkeypatch) -> None:
    """The default split costs 50 students; Generate tries all morning and all
    afternoon, keeps all afternoon and saves it. Mutation: skip
    ``_try_english_bundle_plans`` and the report is missing; drop the plan from
    the greedy and no tried build is all afternoon."""
    sc, _board, english, cs = _morning_co_course()

    result = _generate(sc, english, cs, monkeypatch)

    choice = result["english_bundle_choice"]
    assert choice["start"]["arrangement"] == {english: {"morning": 1, "afternoon": 1}}
    tried = {
        (row["arrangement"][english]["morning"], row["arrangement"][english]["afternoon"])
        for row in choice["tried"]
    }
    assert tried == {(2, 0), (0, 2)}
    assert choice["kept_arrangement"] == {english: {"morning": 0, "afternoon": 2}}
    assert result["best_candidate_id"] == choice["kept"]
    assert choice["kept"] != choice["start"]["id"]
    # The candidate comparison names the build by its English plan.
    assert choice["kept"].startswith("compact + English ENG102 0 AM, 2 PM_")
    assert result["candidates_evaluated"] == 3
    assert _arrangement(sc, english) == ["PM", "PM"]


def test_the_winner_is_placed_again_under_its_own_plan(av_on, monkeypatch) -> None:
    """Step 5 re-places the winning strategy under the plan the winner was built
    with. Mutations: drop ``english_bundle_plan`` from Step 5 and the last
    placement runs without a plan; read the strategy from the id stem again and
    it is the label, not "compact"."""
    from core.services import timetable_autoplace

    sc, _board, english, cs = _morning_co_course()
    seen = []
    real = timetable_autoplace.auto_place_scenario

    def spy(*args, **kwargs):
        seen.append((active_plan(), kwargs.get("strategy")))
        return real(*args, **kwargs)

    monkeypatch.setattr(timetable_autoplace, "auto_place_scenario", spy)

    result = _generate(sc, english, cs, monkeypatch)

    plan = next(
        row["plan"]
        for row in result["english_bundle_choice"]["tried"]
        if row["id"] == result["best_candidate_id"]
    )
    assert seen[0] == (None, "compact")  # the strategies' own build
    assert seen[-1] == ({english: 0}, "compact")
    assert plan == {english: 0}


def test_with_the_choice_off_generate_is_as_before(av_on, monkeypatch) -> None:
    """Mutation: ignore the flag and the arrangements are tried."""
    av_on.TIMETABLE_ENGLISH_BUNDLE_CHOICE = False
    sc, _board, english, cs = _morning_co_course()

    result = _generate(sc, english, cs, monkeypatch)

    assert "english_bundle_choice" not in result
    assert result["candidates_evaluated"] == 1
    assert result["best_candidate_id"] == "compact_0"


def test_with_the_english_rule_off_nothing_is_tried(av_on, monkeypatch) -> None:
    """D4: the English access rule off changes nothing, the choice included.
    Mutation: drop the rule from ``is_english_bundle_choice_enabled``."""
    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = False
    sc, _board, english, cs = _morning_co_course()

    result = _generate(sc, english, cs, monkeypatch)

    assert "english_bundle_choice" not in result
    assert result["candidates_evaluated"] == 1


def test_without_english_nothing_is_tried(av_on, monkeypatch) -> None:
    from core.services import timetable_optimizer_v2 as v2
    from core.services.timetable_assignment_models import RiskTier, StudentProfile

    sc, _board = ots.scenario("no english")
    cs = _course(sc, "CS101", "INTRO", planned=2, seats=50, demand=60, credit=3)
    ScenarioStudentCourseRequest.objects.bulk_create(
        [_request(sc, 8_100_000 + n, cs) for n in range(60)]
    )
    profiles = {f"s{n}": StudentProfile(f"s{n}", "AI", [cs], RiskTier.C, 0) for n in range(60)}
    monkeypatch.setattr(v2, "build_student_profiles_for_scenario", lambda *a, **k: profiles)

    result = v2.optimise_scenario_timetable_v2(
        sc.id,
        strategies=["compact"],
        max_search_iterations=1,
        max_chain_iterations=1,
        cpsat_time_limit=1.0,
        chain_time_limit_seconds=1.0,
    )

    assert "english_bundle_choice" not in result
    assert result["candidates_evaluated"] == 1


def _scored(candidate_id: str, score=(0, 0, 0, 0, 100, 0, 0, 0, 0)):
    from core.services.timetable_assignment_models import TimetableEvaluationResult

    return TimetableEvaluationResult(
        candidate_id=candidate_id,
        lexicographic_score=tuple(score),
        assignment_states={},
        unresolved_student_ids=[],
        hotspot_courses=[],
        capacity_pressure_courses=[],
        reserve_heavy_sections=[],
    )


def test_a_plan_build_loses_every_exact_tie() -> None:
    """An id that sorts first ("compact + ..." < "compact_0") still loses a tie
    when it is named in ``lose_ties``, and wins on a better score."""
    from core.services.timetable_candidate_eval import rank_evaluated_candidates

    plan = _scored("compact + English ENG102 2 AM, 0 PM_1")
    original = _scored("compact_0")

    assert [r.candidate_id for r in rank_evaluated_candidates([original, plan])] == [
        plan.candidate_id,
        "compact_0",
    ]  # the id order alone
    assert [
        r.candidate_id
        for r in rank_evaluated_candidates([original, plan], lose_ties={plan.candidate_id})
    ] == ["compact_0", plan.candidate_id]
    better = _scored("compact + English ENG102 0 AM, 2 PM_2", (0, 0, 0, 0, 99, 0, 0, 0, 0))
    assert (
        rank_evaluated_candidates([original, better], lose_ties={better.candidate_id})[
            0
        ].candidate_id
        == better.candidate_id
    )


def test_generate_keeps_its_own_arrangement_on_a_tie(av_on, monkeypatch) -> None:
    """Every arrangement scores the same: the strategies' own build stays the
    winner. Mutation: drop ``lose_ties`` from the merge in
    ``_try_english_bundle_plans`` and a plan build wins on its id."""
    from core.services import timetable_optimizer_v2 as v2

    sc, _board, key = _english_only("ENG102")
    candidates = v2._generate_candidates_for_scenario(sc.id, ["compact"])
    monkeypatch.setattr(
        v2,
        "evaluate_generated_timetable_candidate",
        lambda *, candidate_id, **_kwargs: _scored(candidate_id),
    )

    merged, plans, report = v2._try_english_bundle_plans(
        sc.id,
        candidates,
        [_scored("compact_0")],
        student_profiles={},
        course_rigidity={},
        section_instructor_ids=None,
        course_tiers=None,
        locked_section_ids=set(),
        align_shared_days=False,
    )

    assert len(report["tried"]) == 2
    assert merged[0].candidate_id == "compact_0"
    assert report["kept"] == "compact_0"
    assert plans and "compact_0" not in plans


def test_a_locked_english_section_keeps_its_bundle_and_is_not_counted(av_on) -> None:
    """Mutation: count locked sections in the arrangement."""
    from core.services.timetable_optimizer_v2 import (
        _english_arrangement,
        build_section_states_for_scenario,
    )

    sc, board, key = _english_only("ENG102")
    ots.place(board, ots.section(sc, key, "S1"), [(d, "09:00", "12:00") for d in ENGLISH_DAYS])
    _place(sc, "compact")
    sections = build_section_states_for_scenario(sc.id)
    s1 = next(s.section_id for s in sections if s.section_id.endswith("_S1"))

    assert _english_arrangement(sections, set()) == {key: (1, 2)}
    assert _english_arrangement(sections, {s1}) == {key: (0, 1)}
