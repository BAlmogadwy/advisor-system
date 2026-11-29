"""The evaluator's English access side band (docs/ENGLISH-ACCESS-DOR.md C.12).

``evaluate_generated_timetable_candidate`` sets ``quality_score['english_access']``
(V, B, E_time and their explanation) only with ``TIMETABLE_ENGLISH_ACCESS_RULE``
on and an English section on the board; every other key is untouched. ``E_time``
is ``timetable_english_access.english_time_unseated`` (design A.6). Every test
runs for ENG101 and for ENG102 with identical expectations. Each test names the
code it pins (the mutation that must turn it red).
"""

from __future__ import annotations

import json

import pytest
from django.test import override_settings

from core.services import timetable_english_access as ea
from core.services.timetable_assignment_models import (
    RiskTier,
    SectionMeeting,
    SectionState,
    StudentAssignmentState,
    StudentProfile,
    TimetableEvaluationResult,
    UnresolvedReason,
)
from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
from core.services.timetable_optimisation_policy import (
    english_access_band_of,
    english_access_violation_count,
)

english = pytest.mark.parametrize("code", ("ENG101", "ENG102"))

SUN, MON, TUE, WED, THU = range(5)
AM = [(d, 540, 720) for d in (SUN, MON, WED, THU)]
PM = [(d, 780, 960) for d in (SUN, MON, WED, THU)]
STAT = "STAT103::STATISTICS"


def _key(code: str) -> str:
    return f"{code}::ENGLISH_LANGUAGE_SKILLS"


def _sec(sid, course, meetings, cap=50) -> SectionState:
    return SectionState(
        section_id=sid,
        course_code=course,
        meetings=[SectionMeeting(day=d, start_min=s, end_min=e) for d, s, e in meetings],
        max_capacity=cap,
        reserve_capacity=0,
    )


def _profiles(demand: dict[str, list[str]]) -> dict[str, StudentProfile]:
    return {sid: StudentProfile(sid, "AI", list(cs), RiskTier.C, 1.0) for sid, cs in demand.items()}


def _incident(eng: str) -> list[SectionState]:
    """ENG 2x50 both PM; STAT103 S1 16:00-17:15 (N), S2 14:45-16:00 (A); V = 27."""
    return [
        _sec("ENG_1", eng, PM),
        _sec("ENG_2", eng, PM),
        _sec("STAT103_S1", STAT, [(MON, 960, 1035), (WED, 960, 1035)]),
        _sec("STAT103_S2", STAT, [(MON, 885, 960), (WED, 885, 960)]),
    ]


def _evaluate(sections, profiles, rigidity=None):
    return evaluate_generated_timetable_candidate(
        candidate_id="c",
        generated_sections=sections,
        student_profiles=profiles,
        course_rigidity=rigidity or {},
    )


@english
def test_band_is_present_only_with_the_rule_and_an_english_section(code: str) -> None:
    """Pins the band's guard (flag on AND an English section) and that it adds one
    key: with it removed, quality_score is exactly the rule-off one.

    Mutations: set the band whatever the flag; set it on boards with no English.
    """
    eng = _key(code)
    sections = _incident(eng)
    profiles = _profiles({f"st{i:03d}": [eng, STAT] for i in range(77)})

    on = _evaluate(sections, profiles)
    band = on.quality_score["english_access"]
    assert ea._PROFILES_CACHE[0][0] is profiles  # demand indexed from this profiles object
    assert set(band) == {
        "violations",
        "blocked_students",
        "time_unseated",
        "by_course",
        "pairs",
        "capacity_short",
        "unmeasured",
        "placed_sections",
    }
    report = ea.english_access_report(sections, profiles)
    assert band == {**report, "time_unseated": band["time_unseated"], "placed_sections": 4}
    assert (band["violations"], band["blocked_students"]) == (27, 0)
    assert band["time_unseated"] == ea.english_time_unseated(
        on.assignment_states, {s.section_id: s for s in sections}
    )
    assert json.loads(json.dumps(band)) == band  # JSON-ready
    assert english_access_violation_count(on) == 27
    assert english_access_band_of(on) is band

    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
        off = _evaluate(sections, profiles)
    assert "english_access" not in off.quality_score
    assert english_access_violation_count(off) == 0
    assert english_access_band_of(off) is None
    rest = {k: v for k, v in on.quality_score.items() if k != "english_access"}
    assert rest == off.quality_score
    assert repr(rest) == repr(off.quality_score)

    # No English section on the board: no band, even with the rule on.
    no_english = [s for s in sections if not ea.is_english_course(s.course_code)]
    plain_on = _evaluate(no_english, profiles)
    with override_settings(TIMETABLE_ENGLISH_ACCESS_RULE=False):
        plain_off = _evaluate(no_english, profiles)
    assert "english_access" not in plain_on.quality_score
    assert repr(plain_on.quality_score) == repr(plain_off.quality_score)


@english
def test_time_unseated_counts_english_time_losses(code: str) -> None:
    """Pins E_time (design A.6) on hand-built seatings.

    Counted: an English request unresolved all_clash or mixed_blockers; a
    co-course unresolved all_clash or mixed_blockers for a student seated in
    English when a section of it overlaps that English section on the 5-minute
    grid. Not counted: capacity reasons, a co-course clear of the student's
    English section (on the grid: 08:00-09:02 is clear of AM), and a co-course
    lost with no English seat.

    Mutations: drop mixed_blockers (English or co-course); count capacity
    reasons; drop the overlap test; compare exact minutes; drop the
    seated-in-English condition.
    """
    eng = _key(code)
    sections = {
        s.section_id: s
        for s in (
            _sec("E_PM", eng, PM),
            _sec("E_AM", eng, AM),
            _sec("C_PM", "C::OVER", [(MON, 780, 855)]),
            _sec("D_TUE", "D::CLEAR", [(TUE, 780, 855)]),
            _sec("G_1600", "G::AFTER", [(MON, 960, 1035)]),
            _sec("H_0902", "H::EDGE", [(MON, 480, 542)]),
            _sec("H_0905", "J::EDGE", [(MON, 480, 545)]),
        )
    }

    def state(sid, seated=None, **unresolved):
        st = StudentAssignmentState(student_id=sid)
        if seated:
            st.assigned_sections = {eng: seated}
            st.section_ids = {seated}
        st.unresolved_courses = {
            course.replace("_", "::"): UnresolvedReason(course.replace("_", "::"), reason)
            for course, reason in unresolved.items()
        }
        return st

    english_lost = {
        "e1": StudentAssignmentState(
            "e1", unresolved_courses={eng: UnresolvedReason(eng, "all_clash")}
        ),
        "e2": StudentAssignmentState(
            "e2", unresolved_courses={eng: UnresolvedReason(eng, "mixed_blockers")}
        ),
        **{
            f"e_{why}": StudentAssignmentState(
                f"e_{why}", unresolved_courses={eng: UnresolvedReason(eng, why)}
            )
            for why in ("full", "reserve_only", "no_sections", "unknown")
        },
    }
    co_lost = {
        "s1": state("s1", "E_PM", C_OVER="all_clash"),  # counted
        "s2": state("s2", "E_PM", D_CLEAR="all_clash"),  # D never meets PM English
        "s3": state("s3", "E_PM", C_OVER="full"),  # capacity
        "s4": state("s4", "E_PM", G_AFTER="all_clash"),  # 16:00 is clear of PM
        "s5": state("s5", "E_AM", H_EDGE="all_clash"),  # 08:00-09:02 clear of AM on the grid
        "s6": state("s6", "E_AM", J_EDGE="all_clash"),  # 08:00-09:05 is not: counted
        "s7": state("s7", None, C_OVER="all_clash"),  # no English seat
        "s8": state("s8", "E_PM", C_OVER="mixed_blockers"),  # counted: S1 full, S2 in English
        "s9": state("s9", "E_PM", D_CLEAR="mixed_blockers"),  # D never meets PM English
    }
    assert ea.english_time_unseated(english_lost, sections) == 2
    assert ea.english_time_unseated(co_lost, sections) == 3
    assert ea.english_time_unseated({**english_lost, **co_lost}, list(sections.values())) == 5
    assert ea.english_time_unseated({}, sections) == 0


@english
@pytest.mark.parametrize("first", ["english", "co-course"])
def test_time_unseated_through_the_evaluator(code: str, first: str) -> None:
    """Pins the band's E_time on a real seating: one student, ENG in PM and a
    co-course inside the PM window. Whichever the seating seats first, the other
    is unresolved all_clash and E_time = 1 (V = T 1 + S 1, B = 1)."""
    eng, c = _key(code), "C::OVER"
    sections = [_sec("E_PM", eng, PM, cap=30), _sec("C_PM", c, [(MON, 780, 855)], cap=30)]
    rigidity = {eng: 1.0} if first == "english" else {c: 1.0}
    result = _evaluate(sections, _profiles({"s1": [eng, c]}), rigidity)
    lost = result.assignment_states["s1"].unresolved_courses
    assert list(lost) == [c if first == "english" else eng]
    assert next(iter(lost.values())).reason == "all_clash"
    band = result.quality_score["english_access"]
    assert (band["violations"], band["blocked_students"], band["time_unseated"]) == (2, 1, 1)


def test_accessors_read_zero_without_a_band() -> None:
    """Pins the accessors: 0 and None when the band is absent, V when present."""
    bare = TimetableEvaluationResult("c", (0,), {}, [], [], [], [])
    assert english_access_violation_count(bare) == 0
    assert english_access_band_of(bare) is None
    bare.quality_score = None  # type: ignore[assignment]
    assert english_access_violation_count(bare) == 0
    with_band = TimetableEvaluationResult(
        "c", (0,), {}, [], [], [], [], quality_score={"english_access": {"violations": 5}}
    )
    assert english_access_violation_count(with_band) == 5
    assert english_access_band_of(with_band) == {"violations": 5}
