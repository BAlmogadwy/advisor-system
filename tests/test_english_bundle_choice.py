"""Owner decision D19 (2026-12-21): Generate chooses the English bundles by score.

Splitting the intensive English sections between the AM and PM bundles is not
mandatory: each English section has its own teacher. Generate surveys every
other split (all morning, all afternoon, each split), then the runner finishes
the best-surveyed ones as whole runs and keeps the best FINISHED timetable.

Covers the plan helpers (``timetable_english_plan``), the plan in both placers
(the greedy and the per-board solver), the plans surveyed
(``_english_plans_to_try``), Generate's survey
(``_survey_english_bundle_plans``) and the runner's tries
(``timetable_v2_runner._english_bundle_tries``).
"""

from __future__ import annotations

import pytest

from core.models import ScenarioStudentCourseRequest
from core.services.instructor_availability import KIND_AVAILABLE_ONLY
from core.services.timetable_english_plan import (
    active_plan,
    bundle_of,
    english_bundle_plan,
    english_bundle_survey,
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


# ── Generate's survey ────────────────────────────────────────────────────


def _morning_co_course(cs_window=("09:00", "12:00"), english_teachers=True):
    """ENG102 2 x 50 seats for 100 students, teachers free all day; CS101 2 x 50
    seats, its one teacher may teach only 09:00-12:00, and every English student
    needs it. CS101 meets on two days and only one of them can be Tuesday, so it
    always touches a morning English day: a morning English seat costs CS101.
    The default split leaves 50 students between the two; all-afternoon English
    seats everyone. ``cs_window`` moves the CS101 teacher's hours;
    ``english_teachers`` False links no English teacher (as in the department's
    data today)."""
    sc, board = ots.scenario("english choice")
    english = _course(sc, "ENG102", "ENGLISH", planned=2, seats=50, demand=100, credit=4)
    cs = _course(sc, "CS101", "INTRO", planned=2, seats=50, demand=100, credit=3)
    e1, e2, c = ots.instructor("Dr E1"), ots.instructor("Dr E2"), ots.instructor("Dr CS")
    if english_teachers:
        ots.link("AI", "ENG102", e1)
        ots.link("AI", "ENG102", e2, role="co")
    ots.link("AI", "CS101", c)
    rule(c, KIND_AVAILABLE_ONLY, start=cs_window[0], end=cs_window[1])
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


def _use_profiles(monkeypatch, english, cs) -> None:
    from core.services import timetable_optimizer_v2 as v2

    profiles = _profiles(english, cs)
    monkeypatch.setattr(v2, "build_student_profiles_for_scenario", lambda *a, **k: profiles)


def _generate(sc, english, cs, monkeypatch, *, surveyed=True, **kwargs) -> dict:
    """The optimiser's Generate alone, without the runner (no English tries),
    asked for the survey as the runner asks (``surveyed``)."""
    from core.services import timetable_optimizer_v2 as v2

    _use_profiles(monkeypatch, english, cs)
    with english_bundle_survey(surveyed):
        return v2.optimise_scenario_timetable_v2(
            sc.id,
            strategies=["compact"],
            max_search_iterations=2,
            max_chain_iterations=1,
            cpsat_time_limit=1.0,
            chain_time_limit_seconds=1.0,
            **kwargs,
        )


def _board_of(sc) -> list[tuple]:
    from core.models import SectionPlacement

    return sorted(
        SectionPlacement.objects.filter(board__scenario_id=sc.id).values_list(
            "term_section__course_key",
            "term_section__section",
            "day",
            "start_time",
            "end_time",
            "room",
        )
    )


def _start_afresh(sc) -> None:
    """A Generate leaves its board and the one-teacher map it picked, and the next
    Generate's teacher pick starts from them (two English sections met apart, so
    one teacher took both). Without them a second Generate starts as the first did."""
    from core.models import SectionInstructor, SectionPlacement
    from core.services.section_teacher_assignment import SOURCE_ENGINE

    SectionPlacement.objects.filter(board__scenario_id=sc.id).delete()
    SectionInstructor.objects.filter(scenario_id=sc.id, source=SOURCE_ENGINE).delete()


def test_generate_surveys_the_other_arrangements_and_changes_nothing(av_on, monkeypatch) -> None:
    """The survey builds all afternoon and all morning and ranks them (all
    afternoon seats everyone, so it ranks first). Its builds never join
    Generate's own rank: the winner and the board are those of the choice off.
    Mutations: skip the survey and the report is missing; drop the plan from
    the greedy and no surveyed build is all afternoon."""
    sc, _board, english, cs = _morning_co_course()

    result = _generate(sc, english, cs, monkeypatch)

    board_on = _board_of(sc)
    _start_afresh(sc)
    av_on.TIMETABLE_ENGLISH_BUNDLE_CHOICE = False
    off = _generate(sc, english, cs, monkeypatch)

    survey = result["english_bundle_survey"]
    assert survey["strategy"] == "compact"
    assert survey["start"]["arrangement"] == {english: {"morning": 1, "afternoon": 1}}
    assert [row["plan"] for row in survey["tried"]] == [{english: 0}, {english: 2}]
    assert [row["arrangement"][english] for row in survey["tried"]] == [
        {"morning": 0, "afternoon": 2},
        {"morning": 2, "afternoon": 0},
    ]
    assert result["candidates_evaluated"] == off["candidates_evaluated"] == 1
    assert result["best_candidate_id"] == off["best_candidate_id"] == "compact_0"
    assert result["final_score"] == off["final_score"]
    assert board_on == _board_of(sc)


def test_generate_surveys_only_when_the_runner_asks(av_on, monkeypatch) -> None:
    """Any other caller of Generate pays nothing for the survey. Mutation: drop
    the ``survey_wanted`` check and the survey runs."""
    sc, _board, english, cs = _morning_co_course()

    result = _generate(sc, english, cs, monkeypatch, surveyed=False)

    assert "english_bundle_survey" not in result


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


def test_the_survey_puts_the_board_and_the_releases_back(av_on, monkeypatch) -> None:
    """The survey's builds write the board (the last one is all morning) and may
    release sections from their teacher: both are put back. Mutations: drop the
    board restore and the board is the last build's; drop the release reset and
    a build's release stays."""
    from core.services import timetable_optimizer_v2 as v2
    from core.services.timetable_instructor_availability import (
        availability_scope,
        record_release,
        released_sections,
    )

    sc, _board, key = _english_only("ENG102")
    candidates = v2._generate_candidates_for_scenario(sc.id, ["compact"])
    real_build = v2._generate_candidates_for_scenario

    def build_and_release(scenario_id, *args, **kwargs):
        record_release(scenario_id, "SURVEY_S9", [99])
        return real_build(scenario_id, *args, **kwargs)

    monkeypatch.setattr(v2, "_generate_candidates_for_scenario", build_and_release)
    monkeypatch.setattr(
        v2,
        "evaluate_generated_timetable_candidate",
        lambda *, candidate_id, **_kwargs: _scored(candidate_id),
    )
    with availability_scope(sc.id), english_bundle_survey():
        record_release(sc.id, "RUN_S1", [7])
        board, released = _board_of(sc), released_sections(sc.id)

        report = v2._survey_english_bundle_plans(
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

        assert [row["arrangement"][key]["morning"] for row in report["tried"]] == [0, 2]
        assert _board_of(sc) == board
        assert sorted(_arrangement(sc, key)) == ["AM", "PM"]
        assert released_sections(sc.id) == released == {"RUN_S1": ((7,), None)}


def test_a_run_under_a_plan_places_by_it_and_surveys_nothing(av_on, monkeypatch) -> None:
    """A run the runner starts under a plan: every placement follows it (Step 5
    included) and it surveys nothing. Mutation: drop the ``active_plan`` check
    and the run surveys again."""
    from core.services import timetable_autoplace

    sc, _board, english, cs = _morning_co_course()
    seen = []
    real = timetable_autoplace.auto_place_scenario

    def spy(*args, **kwargs):
        seen.append(active_plan())
        return real(*args, **kwargs)

    monkeypatch.setattr(timetable_autoplace, "auto_place_scenario", spy)

    with english_bundle_plan({english: 0}):
        result = _generate(sc, english, cs, monkeypatch)  # asked for, yet none

    assert "english_bundle_survey" not in result
    assert len(seen) >= 2  # the strategies' build and Step 5
    assert set(map(str, seen)) == {str({english: 0})}
    assert _arrangement(sc, english) == ["PM", "PM"]


def test_with_the_choice_off_generate_is_as_before(av_on, monkeypatch) -> None:
    """Mutation: ignore the flag and the arrangements are surveyed."""
    av_on.TIMETABLE_ENGLISH_BUNDLE_CHOICE = False
    sc, _board, english, cs = _morning_co_course()

    result = _generate(sc, english, cs, monkeypatch)

    assert "english_bundle_survey" not in result
    assert result["candidates_evaluated"] == 1
    assert result["best_candidate_id"] == "compact_0"


def test_with_the_english_rule_off_nothing_is_tried(av_on, monkeypatch) -> None:
    """D4: the English access rule off changes nothing, the choice included.
    Mutation: drop the rule from ``is_english_bundle_choice_enabled``."""
    av_on.TIMETABLE_ENGLISH_ACCESS_RULE = False
    sc, _board, english, cs = _morning_co_course()

    result = _generate(sc, english, cs, monkeypatch)

    assert "english_bundle_survey" not in result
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

    assert "english_bundle_survey" not in result
    assert result["candidates_evaluated"] == 1


# ── the runner finishes the best-surveyed arrangements ───────────────────


def _run(sc, english, cs, monkeypatch, *, mode="full", checkpoint=None) -> dict:
    from core.services.timetable_v2_runner import run_v2_optimisation_guarded

    _use_profiles(monkeypatch, english, cs)
    return run_v2_optimisation_guarded(
        sc.id,
        mode=mode,
        strategies=["compact"],
        max_iterations=2,
        max_chain_iterations=1,
        cpsat_limit=1.0,
        checkpoint=checkpoint,
    )


def _spy_attempts(monkeypatch, after=None) -> list[dict]:
    """Record each whole run of the runner: its plan, and its board when it ends.
    ``after(index)`` runs once each attempt has finished (it may raise)."""
    from core.services import timetable_v2_runner as runner

    real = runner._run_v2_optimisation_guarded
    attempts: list[dict] = []

    def spy(scenario_id, **kwargs):
        result = real(scenario_id, **kwargs)
        attempts.append({"plan": active_plan(), "board": _board_of_id(scenario_id)})
        if after is not None:
            after(len(attempts) - 1)
        return result

    monkeypatch.setattr(runner, "_run_v2_optimisation_guarded", spy)
    return attempts


def _board_of_id(scenario_id: int) -> list[tuple]:
    from core.models import TimetableScenario

    return _board_of(TimetableScenario.objects.get(pk=scenario_id))


def test_generate_keeps_the_finished_timetable_that_seats_everyone(av_on, monkeypatch) -> None:
    """The first run's split leaves 50 students without CS101; the runner
    finishes the two best-surveyed arrangements as whole runs, keeps all
    afternoon (everyone seated) and leaves its board saved. Mutations: skip
    ``_english_bundle_tries`` and the split stays; run the tries without the
    plan and no try is all afternoon."""
    sc, _board, english, cs = _morning_co_course()
    attempts = _spy_attempts(monkeypatch)

    result = _run(sc, english, cs, monkeypatch)

    choice = result["english_bundle_choice"]
    assert choice["first_arrangement"] == {english: {"morning": 1, "afternoon": 1}}
    assert choice["first_score"][2] == 50  # T1 unresolved: the split's cost
    assert [(t["plan"], t["outcome"]) for t in choice["tries"]] == [
        ({english: 0}, "kept"),
        ({english: 2}, "not_better"),
    ]
    assert choice["kept"] == {english: 0}
    assert [a["plan"] for a in attempts] == [None, {english: 0}, {english: 2}]
    assert result["final_score"][2] == 0
    assert result["english_bundle_survey"]["tried"][0]["plan"] == {english: 0}
    assert _arrangement(sc, english) == ["PM", "PM"]
    assert _board_of(sc) == attempts[1]["board"]


def test_each_try_starts_with_the_releases_the_run_began_with(av_on, monkeypatch) -> None:
    """The run-wide teaching-time scope spans every try: a release the first run
    (or a try) leaves behind must not reach the next try. Mutation: drop the
    release reset before a try and the first run's release reaches it."""
    from core.services import timetable_v2_runner as runner
    from core.services.timetable_instructor_availability import (
        record_release,
        released_sections,
    )

    real = runner._run_v2_optimisation_guarded
    seen = []

    def leaves_a_release(scenario_id, **kwargs):
        seen.append(released_sections(scenario_id))
        result = real(scenario_id, **kwargs)
        record_release(scenario_id, f"LEFT_{len(seen)}", [99])
        return result

    monkeypatch.setattr(runner, "_run_v2_optimisation_guarded", leaves_a_release)
    sc, _board, english, cs = _morning_co_course()

    result = _run(sc, english, cs, monkeypatch)

    assert len(result["english_bundle_choice"]["tries"]) == 2
    assert seen == [{}, {}, {}]


def test_no_try_runs_when_the_first_board_cannot_be_judged(av_on, monkeypatch) -> None:
    """No try could be kept against a board that cannot be judged, so none is run.
    Mutation: drop the early return and two whole runs are spent for nothing."""
    from core.services import timetable_v2_runner as runner

    monkeypatch.setattr(runner, "_attempt_evaluation", lambda *_args: None)
    sc, _board, english, cs = _morning_co_course()
    attempts = _spy_attempts(monkeypatch)

    result = _run(sc, english, cs, monkeypatch)

    assert len(attempts) == 1
    assert "english_bundle_choice" not in result
    assert result["english_bundle_survey"]["tried"]


def test_a_try_that_is_not_better_leaves_the_first_board(av_on, monkeypatch) -> None:
    """Mutation: drop the closing restore and the last try's board stays."""
    from core.services import timetable_v2_runner as runner

    monkeypatch.setattr(runner, "_finished_is_better", lambda *_args: False)
    sc, _board, english, cs = _morning_co_course()
    attempts = _spy_attempts(monkeypatch)

    result = _run(sc, english, cs, monkeypatch)

    choice = result["english_bundle_choice"]
    assert [t["outcome"] for t in choice["tries"]] == ["not_better", "not_better"]
    assert choice["kept"] == "first"
    assert attempts[2]["board"] != attempts[0]["board"]
    assert _board_of(sc) == attempts[0]["board"]
    assert result["final_score"] == choice["first_score"]


def test_without_the_teacher_map_a_board_is_judged_under_the_links(av_on, monkeypatch) -> None:
    """With one teacher per section off there is no run map: the saved board is
    judged under the stored links, as the run judged it. Mutation: return None
    without the map and every try is "not_better" whatever it reaches."""
    from core.services.timetable_v2_runner import _attempt_evaluation

    av_on.TIMETABLE_ONE_TEACHER_PER_SECTION = False
    sc, _board, english, cs = _morning_co_course(english_teachers=False)

    result = _run(sc, english, cs, monkeypatch)

    judged = _attempt_evaluation(sc.id, None)
    assert judged is not None
    assert list(judged.lexicographic_score) == result["final_score"]


# Two finished timetables of one scenario, as a real run of several departments ended them
# (30 December 2026): the later one seats more students in every position of the score, and
# another teacher has the week without a day off.
FEWER_SEATED = (11, 0, 24, 7, 154_850, 8, 124, 25_460, 0)
MORE_SEATED = (6, 0, 8, 4, 154_165, 3, 161, 24_050, 0)


def _finished(score, days=(4, 4), idle=(0, 0), *, overloads=0, hours=0, english=None):
    """The evaluation of a finished timetable with two teachers: the days each one works,
    their idle minutes, and, where given, the English access measure V."""
    from dataclasses import replace

    names = ("1", "2")
    quality = {
        "instructor_schedule": {
            "affected_instructors": 2,
            "working_days": sum(days),
            "idle_minutes": sum(idle),
            "working_days_by_instructor": dict(zip(names, days, strict=True)),
            "idle_minutes_by_instructor": dict(zip(names, idle, strict=True)),
        },
        "instructor_availability": {"violations": hours},
    }
    if english is not None:
        quality["english_access"] = {"violations": english, "placed_sections": 9}
    return replace(
        _scored("finished", score), quality_score=quality, instructor_overload_count=overloads
    )


def _hard(*positions, cost=100):
    """A score with these four hard positions and this student cost."""
    return (*positions, cost, 0, 0, 0, 0)


@pytest.mark.parametrize(
    ("new", "kept", "better"),
    [
        # The case above. Mutation: ask ``stage_is_better`` and the first one stays.
        ((MORE_SEATED, (4, 5)), (FEWER_SEATED, (5, 4)), True),
        ((FEWER_SEATED, (5, 4)), (MORE_SEATED, (4, 5)), False),
        # An earlier position decides, whatever a later one says.
        ((_hard(7, 0, 11, 4),), (_hard(8, 0, 6, 13),), True),
        ((_hard(8, 0, 6, 13),), (_hard(7, 0, 11, 4),), False),
        # One student more in a hard position, against every teacher's week.
        ((_hard(0, 0, 3, 1), (5, 5), (300, 300)), (_hard(0, 0, 4, 1), (3, 3)), True),
        ((_hard(0, 0, 4, 1), (3, 3)), (_hard(0, 0, 3, 1), (5, 5), (300, 300)), False),
        # Students seated alike: a day off for every teacher, then less idle, then the
        # students' week, then fewer teacher days. The rest of each pair says the opposite.
        ((_hard(0, 0, 0, 0, cost=900), (4, 4), (90, 90)), (_hard(0, 0, 0, 0), (5, 1)), True),
        (
            (_hard(0, 0, 0, 0, cost=900), (4, 4), (0, 60)),
            (_hard(0, 0, 0, 0), (1, 1), (60, 60)),
            True,
        ),
        ((_hard(0, 0, 0, 0, cost=99), (4, 4)), (_hard(0, 0, 0, 0), (1, 1)), True),
        ((_hard(0, 0, 0, 0), (4, 3)), (_hard(0, 0, 0, 0), (4, 4)), True),
        # Two that are the same: the first stays.
        ((_hard(1, 0, 2, 3),), (_hard(1, 0, 2, 3),), False),
    ],
)
def test_finished_timetables_are_ranked(av_on, new, kept, better) -> None:
    from core.services.timetable_optimisation_policy import finished_timetable_is_better

    assert finished_timetable_is_better(_finished(*new), _finished(*kept)) is better


@pytest.mark.parametrize(
    ("new", "kept", "better", "placing_more"),
    [
        ({"overloads": 2}, {"overloads": 1}, False, False),
        ({"overloads": 1}, {"overloads": 1}, True, True),
        ({"hours": 2}, {"hours": 1}, False, True),
        ({"hours": 1}, {"hours": 1}, True, True),
        ({"english": 11}, {"english": 10}, False, True),
        ({"english": 10}, {"english": 10}, True, True),
    ],
)
def test_more_seats_never_buy_what_a_rule_forbids(av_on, new, kept, better, placing_more) -> None:
    """Each refusal beside the same case without it. A section without a time weighs less
    than the daily limit and more than the other rules, as within a run. Mutations: drop
    the check of the overloads, of the teaching times, or of the English measure; ask for
    the overloads after the sections without a time, or for the teaching times before."""
    from core.services.timetable_optimisation_policy import finished_timetable_is_better

    more, fewer = _finished(MORE_SEATED, **new), _finished(FEWER_SEATED, **kept)
    assert finished_timetable_is_better(more, fewer) is better
    assert finished_timetable_is_better(more, fewer, without_time=(1, 2)) is placing_more


@pytest.mark.parametrize(
    ("without_time", "without_teacher", "more_seated_wins", "fewer_seated_wins"),
    [
        ((1, 1), (2, 2), True, False),  # alike in both: the rank decides
        ((0, 1), (2, 2), True, True),
        ((1, 0), (2, 2), False, False),
        ((1, 1), (2, 1), False, False),
        ((1, 1), (1, 2), True, False),  # no reason to win, only one to lose
        ((0, 1), (2, 1), True, True),  # a time comes before a teacher
    ],
)
def test_sections_without_a_time_or_a_teacher_come_before_the_rank(
    av_on, without_time, without_teacher, more_seated_wins, fewer_seated_wins
) -> None:
    """Mutations: only refuse the one that leaves more sections without a time; do not
    count those without a teacher."""
    from core.services.timetable_optimisation_policy import finished_timetable_is_better

    more, fewer = _finished(MORE_SEATED), _finished(FEWER_SEATED)
    left = {"without_time": without_time, "without_teacher": without_teacher}
    assert finished_timetable_is_better(more, fewer, **left) is more_seated_wins
    assert finished_timetable_is_better(fewer, more, **left) is fewer_seated_wins


def test_a_lower_english_measure_wins_when_no_hard_position_is_worse(av_on) -> None:
    """As in every other comparison (``english_access_verdict``). Mutation: refuse a
    higher measure only, and the student cost decides."""
    from core.services.timetable_optimisation_policy import finished_timetable_is_better

    kept = _finished(_hard(3, 0, 5, 2), english=10)
    dear = _finished(_hard(3, 0, 5, 2, cost=900), english=9)
    assert finished_timetable_is_better(dear, kept)
    assert not finished_timetable_is_better(_finished(_hard(3, 0, 6, 2), english=9), kept)


def test_a_timetable_whose_teachers_cannot_be_read_does_not_win_a_tie(av_on) -> None:
    from dataclasses import replace

    from core.services.timetable_optimisation_policy import finished_timetable_is_better

    kept = _finished(_hard(0, 0, 0, 0, cost=900), (5, 5), (300, 300))
    unread = replace(kept, lexicographic_score=_hard(0, 0, 0, 0), quality_score={})
    assert not finished_timetable_is_better(unread, kept)
    assert finished_timetable_is_better(kept, unread)


def test_without_the_day_off_policy_the_order_is_that_of_the_builds(av_on) -> None:
    """Working days, then idle. Mutation: rank by the teachers without a day off always."""
    from core.services.timetable_optimisation_policy import finished_timetable_is_better

    five, four = _finished(_hard(0, 0, 0, 0), (5, 1)), _finished(_hard(0, 0, 0, 0), (4, 4))
    assert finished_timetable_is_better(four, five)
    av_on.TIMETABLE_INSTRUCTOR_DAY_OFF_POLICY = False
    assert finished_timetable_is_better(five, four)


def _judged(monkeypatch, *evaluations) -> None:
    """The runner's boards judged as given: the first run's, then each try's."""
    from core.services import timetable_v2_runner as runner

    given = iter(evaluations)
    monkeypatch.setattr(runner, "_attempt_evaluation", lambda *_args: next(given))


def test_generate_keeps_the_try_that_seats_more_students(av_on, monkeypatch) -> None:
    """The second try seats more than the first run, the first try less than both, and in
    each another teacher has no day off. Mutation: ask ``_second_is_better`` and the first
    run's timetable stays."""
    sc, _board, english, cs = _morning_co_course()
    attempts = _spy_attempts(monkeypatch)
    _judged(
        monkeypatch,
        _finished(FEWER_SEATED, (5, 4)),
        _finished(_hard(12, 0, 0, 0), (4, 5)),
        _finished(MORE_SEATED, (4, 5)),
    )

    result = _run(sc, english, cs, monkeypatch)

    choice = result["english_bundle_choice"]
    assert [t["outcome"] for t in choice["tries"]] == ["not_better", "kept"]
    assert choice["kept"] == {english: 2}
    assert _board_of(sc) == attempts[2]["board"]


def test_a_try_that_cannot_be_judged_is_not_kept(av_on, monkeypatch) -> None:
    """Mutation: compare it all the same and the try ends as an error."""
    sc, _board, english, cs = _morning_co_course()
    attempts = _spy_attempts(monkeypatch)
    _judged(monkeypatch, _finished(FEWER_SEATED), None, None)

    result = _run(sc, english, cs, monkeypatch)

    choice = result["english_bundle_choice"]
    assert [t["outcome"] for t in choice["tries"]] == ["not_better", "not_better"]
    assert _board_of(sc) == attempts[0]["board"]


def _leaving(monkeypatch, *left: tuple[int, int]) -> None:
    """Each run's result says this many sections without a time, and without a teacher."""
    from core.services import timetable_v2_runner as runner

    real, given = runner._run_v2_optimisation_guarded, iter(left)

    def leaves(scenario_id, **kwargs):
        result = real(scenario_id, **kwargs)
        time, teacher = next(given)
        result["required_sections"]["missing"] = [{"remaining_sections": time}]
        result["section_teachers"] = {"coverage": {"tbd_beyond_d10": teacher}}
        return result

    monkeypatch.setattr(runner, "_run_v2_optimisation_guarded", leaves)


@pytest.mark.parametrize(
    ("first", "tried", "outcome"),
    [
        ((1, 1), (1, 1), "kept"),
        ((0, 0), (1, 0), "not_better"),
        ((1, 0), (0, 0), "kept"),
        ((0, 0), (0, 1), "not_better"),
    ],
)
def test_the_runs_say_what_they_leave_without_a_time_or_a_teacher(
    av_on, monkeypatch, first, tried, outcome
) -> None:
    """The try ranks better by its students each time. Mutation: do not read the one or
    the other from the results."""
    sc, _board, english, cs = _morning_co_course()
    _leaving(monkeypatch, first, tried, (9, 9))
    _judged(monkeypatch, _finished(FEWER_SEATED), _finished(MORE_SEATED), _finished(MORE_SEATED))

    result = _run(sc, english, cs, monkeypatch)

    assert [t["outcome"] for t in result["english_bundle_choice"]["tries"]] == [
        outcome,
        "not_better",
    ]


def _first_run_is_blocked(monkeypatch) -> None:
    """The safety gate blocks the first run: its board is not saved."""
    from core.services import timetable_v2_runner as runner

    real = runner._run_v2_optimisation_guarded
    calls = []

    def first_blocked(scenario_id, **kwargs):
        result = real(scenario_id, **kwargs)
        calls.append(active_plan())
        if len(calls) == 1:
            result["candidate_final_score"] = result["final_score"]
            result["persist_result"] = {"action": "rolled_back_safety_regression"}
        return result

    monkeypatch.setattr(runner, "_run_v2_optimisation_guarded", first_blocked)


def test_after_a_blocked_first_run_any_finished_try_is_kept(av_on, monkeypatch) -> None:
    """The first try that the gate lets through is kept, better or not. Mutation: compare
    it with the blocked run and nothing is kept."""
    from core.services import timetable_v2_runner as runner

    monkeypatch.setattr(runner, "_finished_is_better", lambda *_args: False)
    _first_run_is_blocked(monkeypatch)
    sc, _board, english, cs = _morning_co_course()

    result = _run(sc, english, cs, monkeypatch)

    choice = result["english_bundle_choice"]
    assert [t["outcome"] for t in choice["tries"]] == ["kept", "not_better"]
    assert choice["kept"] == {english: 0}
    assert _arrangement(sc, english) == ["PM", "PM"]


@pytest.mark.parametrize(("left_out", "outcome"), [(1, "kept"), (2, "not_better")])
def test_a_try_that_can_be_judged_replaces_one_that_cannot(
    av_on, monkeypatch, left_out, outcome
) -> None:
    """After a blocked first run the first try is kept unjudged. Mutation: rank the next
    one against nothing, and it ends as an error."""
    _leaving(monkeypatch, (0, 0), (1, 0), (left_out, 0))
    _first_run_is_blocked(monkeypatch)
    sc, _board, english, cs = _morning_co_course()
    attempts = _spy_attempts(monkeypatch)
    _judged(monkeypatch, None, _finished(FEWER_SEATED))

    result = _run(sc, english, cs, monkeypatch)

    choice = result["english_bundle_choice"]
    assert [t["outcome"] for t in choice["tries"]] == ["kept", outcome]
    assert _board_of(sc) == attempts[-1 if outcome == "kept" else -2]["board"]


def test_a_try_that_fails_costs_nothing(av_on, monkeypatch) -> None:
    """The last try raises after writing its board: the board kept so far (all
    afternoon) comes back. Mutation: drop the closing restore and the failed
    try's board stays."""

    def fail_last_try(index):
        if index == 2:
            raise RuntimeError("boom")

    sc, _board, english, cs = _morning_co_course()
    attempts = _spy_attempts(monkeypatch, after=fail_last_try)

    result = _run(sc, english, cs, monkeypatch)

    choice = result["english_bundle_choice"]
    assert [t["outcome"] for t in choice["tries"]] == ["kept", "error"]
    assert choice["kept"] == {english: 0}
    assert attempts[2]["board"] != attempts[1]["board"]
    assert _board_of(sc) == attempts[1]["board"]


def test_a_cancelled_try_propagates(av_on, monkeypatch) -> None:
    """Cancelled in the last try (no later checkpoint would see it). Mutation:
    drop the ``checkpoint()`` from the try's ``except`` and the cancellation is
    swallowed as a failed try."""

    class Cancelled(Exception):
        pass

    state = {"cancel": False}

    def checkpoint():
        if state["cancel"]:
            raise Cancelled

    def cancel_in_last_try(index):
        if index == 2:
            state["cancel"] = True
            raise Cancelled

    sc, _board, english, cs = _morning_co_course()
    _spy_attempts(monkeypatch, after=cancel_in_last_try)

    with pytest.raises(Cancelled):
        _run(sc, english, cs, monkeypatch, checkpoint=checkpoint)


def test_the_finalist_is_the_best_surveyed_not_the_first_plan(av_on, monkeypatch) -> None:
    """The CS101 teacher teaches only in the afternoon, so all-morning English
    ranks first although the plans list all afternoon first. Mutation: survey
    in plan order and the one finalist is all afternoon."""
    av_on.TIMETABLE_ENGLISH_BUNDLE_CHOICE_FINALISTS = 1
    sc, _board, english, cs = _morning_co_course(cs_window=("13:00", "16:00"))

    result = _run(sc, english, cs, monkeypatch)

    survey = result["english_bundle_survey"]
    assert [row["plan"] for row in survey["tried"]] == [{english: 2}, {english: 0}]
    assert [t["plan"] for t in result["english_bundle_choice"]["tries"]] == [{english: 2}]


def test_the_finalists_are_the_best_surveyed_and_capped(av_on, monkeypatch) -> None:
    """One finalist: only the best-surveyed arrangement is finished; none: not
    even the survey runs. Mutations: ignore the setting in the tries and both are
    finished; ask for the survey whatever the setting and it runs for nothing."""
    sc, _board, english, cs = _morning_co_course()
    av_on.TIMETABLE_ENGLISH_BUNDLE_CHOICE_FINALISTS = 1
    attempts = _spy_attempts(monkeypatch)

    result = _run(sc, english, cs, monkeypatch)

    assert [t["plan"] for t in result["english_bundle_choice"]["tries"]] == [{english: 0}]
    assert len(attempts) == 2

    av_on.TIMETABLE_ENGLISH_BUNDLE_CHOICE_FINALISTS = 0
    attempts.clear()

    result = _run(sc, english, cs, monkeypatch)

    assert "english_bundle_choice" not in result
    assert "english_bundle_survey" not in result
    assert len(attempts) == 1


def test_optimise_current_tries_nothing(av_on, monkeypatch) -> None:
    """The choice is Generate's: Optimise Current keeps the board's own
    arrangement, even with a survey on its result. Mutation: drop the runner's
    "full" mode check and the survey's arrangements are tried."""
    from core.services import timetable_v2_runner as runner

    sc, _board, english, cs = _morning_co_course()
    survey = _run(sc, english, cs, monkeypatch)["english_bundle_survey"]
    real = runner._run_v2_optimisation_guarded
    plans = []

    def with_survey(scenario_id, **kwargs):
        plans.append(active_plan())
        return {**real(scenario_id, **kwargs), "english_bundle_survey": survey}

    monkeypatch.setattr(runner, "_run_v2_optimisation_guarded", with_survey)

    result = _run(sc, english, cs, monkeypatch, mode="current")

    assert "english_bundle_choice" not in result
    assert plans == [None]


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
