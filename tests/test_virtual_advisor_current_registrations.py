"""current_term_registrations evidence in the verified student context.

Live bug (student 4404824, 2026-06-11): the chat reported 3 registered
courses because the plan-status ``studying`` set (StudentCourse) cannot
represent retakes — a course passed in an earlier term and re-registered
this term keeps status='passed' there. The Timetable Builder showed the
correct 5 sections because it reads StudentTermSection. The student
context now carries a section-level registration block from the same
source the Timetable Builder uses (get_student_term_baseline).
"""

from __future__ import annotations

import pytest

from core.models import (
    Course,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TimetableScenario,
)
from core.services.academic_settings import save_defaults
from core.services.virtual_advisor import build_verified_student_context
from tests.section_terms import in_term

pytestmark = pytest.mark.django_db

SID = 4404824


@pytest.fixture(autouse=True)
def terms(db) -> None:
    """1447/2 is running and 1448/1 is planned."""
    save_defaults(1448, 1, 1447, 2)


def _course(code: str, name: str, credits: int, plan_term: int = 4) -> Course:
    ProgrammeRequirement.objects.create(
        program="AI",
        course_code=code,
        course_name=name,
        type="Core",
        programme_term=plan_term,
        credit_hours=credits,
    )
    return Course.objects.create(course_code=code, description=name, credit_hours=credits)


def _register(student_id: int, code: str, section: str, year: str = "1447", term: str = "2"):
    # credits come from ProgrammeRequirement, keyed on the course code.
    ProgrammeRequirement.objects.get_or_create(
        program="AI",
        course_code="ZZ900",
        defaults={
            "course_name": "MULTI MEETING FIXTURE",
            "type": "Mandatory",
            "programme_term": 99,
            "credit_hours": 4,
        },
    )
    ts = TermSection.objects.create(
        academic_year=year,
        term=term,
        course_code=code.rstrip("0123456789"),
        course_number=code[len(code.rstrip("0123456789")) :],
        course_key=code,
        course_name=code,
        section=section,
    )
    StudentTermSection.objects.create(
        student_id=student_id,
        academic_year=year,
        term=term,
        term_section=ts,
        source="scraper_timetable",
    )
    return ts


def _make_retake_student() -> Student:
    student = Student.objects.create(
        student_id=SID,
        name="Retake Student",
        program="AI",
        section="M",
        gpa=2.7,
        total_earned_credits=88,
        current_registered_credits=16,
    )
    for code, name, credits, status in [
        ("CS289", "Software Engineering", 4, "passed"),
        ("GS103", "Islamic Studies", 2, "passed"),
        ("CS372", "Database Systems", 4, "studying"),
        ("ENGL214", "Technical Writing", 3, "studying"),
        ("MATH243", "Linear Algebra 1", 3, "studying"),
    ]:
        course = _course(code, name, credits)
        StudentCourse.objects.create(student=student, course=course, status=status)
    for code, section in [
        ("CS289", "M16"),
        ("CS372", "M2"),
        ("ENGL214", "M26"),
        ("GS103", "M5"),
        ("MATH243", "M17"),
    ]:
        _register(SID, code, section)
    return student


def test_retaken_courses_appear_in_current_registrations():
    _make_retake_student()
    context = build_verified_student_context(student_id=SID)

    block = context["course_evidence"]["current_term_registrations"]
    codes = {row["course_code"] for row in block["registrations"]}
    assert codes == {"CS289", "CS372", "ENGL214", "GS103", "MATH243"}
    assert block["registered_course_count"] == 5
    assert block["registered_credit_hours"] == 16
    assert block["academic_year"] == "1447"
    assert block["term"] == "2"
    assert block["source"] == "timetable_sections"


def test_newer_expected_plan_never_replaces_latest_real_registration_context():
    _make_retake_student()
    expected_section = in_term(TermSection.objects.first(), "1448", "1")
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year="1448",
        term="1",
        term_section=expected_section,
        source="registration_plan_1448_t1",
    )

    context = build_verified_student_context(student_id=SID)
    block = context["course_evidence"]["current_term_registrations"]

    assert (block["academic_year"], block["term"]) == ("1447", "2")
    assert block["registered_course_count"] == 5

    by_code = {row["course_code"]: row for row in block["registrations"]}
    assert by_code["CS289"]["retake"] is True
    assert by_code["GS103"]["retake"] is True
    assert by_code["CS372"]["retake"] is False
    assert by_code["CS289"]["section"] == "M16"

    # The plan-status list stays as-is (still useful for plan progress).
    assert set(context["course_evidence"]["studying"]) == {"CS372", "ENGL214", "MATH243"}


def test_only_the_registrations_of_the_running_term_are_current():
    """Not the term that is over, and not the next one, whose registration has begun."""
    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    course = _course("CS101", "Intro", 3)
    StudentCourse.objects.create(
        student=Student.objects.get(student_id=SID), course=course, status="passed"
    )
    _register(SID, "CS101", "M1", year="1447", term="1")
    _register(SID, "CS201", "M3", year="1447", term="2")
    _register(SID, "CS301", "M4", year="1448", term="1")

    block = build_verified_student_context(student_id=SID)["course_evidence"][
        "current_term_registrations"
    ]
    assert block["academic_year"] == "1447"
    assert block["term"] == "2"
    assert {row["course_code"] for row in block["registrations"]} == {"CS201"}


def test_future_scenario_assignment_is_not_current_registration_evidence() -> None:
    save_defaults(1448, 1, 1448, 1)
    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    _course("CS201", "Current course", 3)
    _register(SID, "CS201", "M3", year="1448", term="1")
    scenario = TimetableScenario.objects.create(
        academic_year="1450",
        term="1",
        name="Future scenario",
    )
    planned = TermSection.objects.create(
        scenario=scenario,
        course_code="CS",
        course_number="999",
        course_key="CS999",
        course_name="Scenario-only course",
        section="M9",
    )
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year="1450",
        term="1",
        term_section=planned,
        source="scenario_assignment",
    )

    block = build_verified_student_context(student_id=SID)["course_evidence"][
        "current_term_registrations"
    ]

    assert (block["academic_year"], block["term"]) == ("1448", "1")
    assert {row["course_code"] for row in block["registrations"]} == {"CS201"}


def test_plan_status_fallback_when_no_timetable_rows():
    student = Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    course = _course("CS372", "Database Systems", 4)
    StudentCourse.objects.create(student=student, course=course, status="studying")

    block = build_verified_student_context(student_id=SID)["course_evidence"][
        "current_term_registrations"
    ]
    assert block["source"] == "plan_status_fallback"
    # What the record says is being studied is being studied now.
    assert (block["academic_year"], block["term"]) == ("1447", "2")
    assert {row["course_code"] for row in block["registrations"]} == {"CS372"}
    assert block["registrations"][0]["section"] == ""


def test_unmapped_studying_course_unioned_into_registrations():
    student = Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    mapped = _course("CS372", "Database Systems", 4)
    unmapped = _course("ENGL214", "Technical Writing", 3)
    StudentCourse.objects.create(student=student, course=mapped, status="studying")
    StudentCourse.objects.create(student=student, course=unmapped, status="studying")
    _register(SID, "CS372", "M2")

    block = build_verified_student_context(student_id=SID)["course_evidence"][
        "current_term_registrations"
    ]
    codes = {row["course_code"] for row in block["registrations"]}
    assert codes == {"CS372", "ENGL214"}
    assert block["registered_credit_hours"] == 7


def test_multi_section_course_counts_credits_once():
    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    _course("CS372", "Database Systems", 4)
    _register(SID, "CS372", "M2")
    _register(SID, "CS372", "M2L")

    block = build_verified_student_context(student_id=SID)["course_evidence"][
        "current_term_registrations"
    ]
    assert len(block["registrations"]) == 2
    assert block["registered_course_count"] == 1
    assert block["registered_credit_hours"] == 4


def test_recommendation_policy_exposes_real_credit_limit():
    """The model invented a '21-credit standard' and subtracted current-term
    credits from it (live failure, 2026-06-11). The context must carry the
    actual recommender cap so load answers are grounded."""
    _make_retake_student()
    # Eligible for the planning term: odd plan term to match next-term parity
    # for student 44xxxxx asked about 1448/1 (real term 8 → next term 9, odd).
    _course("AI305", "Neural Networks", 3, plan_term=5)

    context = build_verified_student_context(student_id=SID, academic_year=1448, term=1)

    policy = context["recommendation_policy"]
    # The suggestion cap and the registration ceiling are DIFFERENT numbers.
    assert policy["max_recommended_credit_hours"] == 18
    assert policy["regulatory_max_credit_hours"] == 19
    assert policy["regulatory_min_credit_hours"] == 12
    assert "max_term_credit_hours" not in policy, (
        "the old key conflated the advisory cap with the university limit"
    )
    assert policy["recommended_credit_hours"] <= 18
    recs = context["recommendations"]
    assert {rec["course_code"] for rec in recs} == {"AI305"}
    assert recs[0]["credit_hours"] == 3
    assert policy["recommended_credit_hours"] == 3
    assert policy["credit_hours_unknown_for"] == []
    assert context["term_context"]["role"] == "planning_term_for_recommendations"


def test_recommend_capability_reports_credit_policy():
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    _make_retake_student()
    _course("AI305", "Neural Networks", 3, plan_term=5)

    result = get_default_registry().execute(
        "recommend_courses",
        {"student_id": SID},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    assert result["ok"] is True
    assert result["credit_policy"]["max_recommended_credit_hours"] == 18
    assert result["credit_policy"]["regulatory_max_credit_hours"] == 19
    assert "max_term_credit_hours" not in result["credit_policy"]
    assert result["credit_policy"]["recommended_credit_hours"] == 3
    assert result["credit_policy"]["credit_hours_unknown_for"] == []
    assert result["recommendations"][0]["credit_hours"] == 3


def test_recommend_capability_never_offers_a_current_course_as_a_new_addition(monkeypatch):
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    _course("CS101", "Current", 3)
    _course("CS201", "Next", 4)
    _register(SID, "CS101", "M1", year="1448", term="1")
    monkeypatch.setattr(
        "core.services.recommender.recommend_next_courses",
        lambda *_args, **_kwargs: ["CS101", "CS201"],
    )

    result = get_default_registry().execute(
        "recommend_courses",
        {"student_id": SID},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )

    assert [row["course_code"] for row in result["recommendations"]] == ["CS201"]
    assert [row["course_code"] for row in result["already_in_current_timetable"]] == ["CS101"]
    assert result["recommendation_count"] == 1
    assert result["current_registered_credit_hours"] == 3
    assert result["credit_policy"]["recommended_credit_hours"] == 4


def test_recommendation_cap_is_below_the_registration_ceiling():
    """18 is what we SUGGEST; 19 is what the university lets a student register.

    Guarding the distinction itself rather than either number: if someone later
    "tidies" these into one constant, a student asking how many hours they may
    register gets told 18 and quietly loses a unit they are entitled to.
    """
    from core.services.credit_policy import (
        RECOMMENDED_MAX_CREDITS,
        REGULATORY_MAX_CREDITS,
        REGULATORY_MIN_CREDITS,
        credit_policy_evidence,
    )

    assert RECOMMENDED_MAX_CREDITS < REGULATORY_MAX_CREDITS
    assert REGULATORY_MIN_CREDITS < RECOMMENDED_MAX_CREDITS

    evidence = credit_policy_evidence(recommended_credit_hours=15, unknown_for=[], term=1)
    assert evidence["max_recommended_credit_hours"] == RECOMMENDED_MAX_CREDITS
    assert evidence["regulatory_max_credit_hours"] == REGULATORY_MAX_CREDITS
    assert "max_term_credit_hours" not in evidence
    # The note must tell the model the two differ, or the field names alone will
    # not stop it presenting the cap as the limit.
    assert "regulatory_max_credit_hours" in evidence["note"]
    assert "max_recommended_credit_hours" in evidence["note"]


def test_both_recommenders_share_one_cap():
    """recommender and recommender_batch held the literal 18 independently."""
    from core.services import recommender, recommender_batch
    from core.services.credit_policy import RECOMMENDED_MAX_CREDITS

    assert recommender.MAX_CREDITS == RECOMMENDED_MAX_CREDITS
    assert recommender_batch.MAX_CREDITS == RECOMMENDED_MAX_CREDITS


def test_advisor_prompts_teach_the_distinction():
    from core.services.virtual_advisor import SYSTEM_PROMPT, SYSTEM_PROMPT_AGENT

    for prompt in (SYSTEM_PROMPT, SYSTEM_PROMPT_AGENT):
        assert "regulatory_max_credit_hours" in prompt
        assert "max_recommended_credit_hours" in prompt
        assert "max_term_credit_hours" not in prompt


def test_summer_term_publishes_no_registration_limit():
    """Term 3's real cap is 9. Asserting 12..19 there overstates by three.

    The first version of this module documented "summer is not modelled" in a
    docstring and then served 19 anyway, because the warning lived in a constant
    nothing imported. Absence of the key is what makes the prompt's "say the system
    does not define one" branch fire.
    """
    from core.services.credit_policy import SUMMER_TERM, credit_policy_evidence

    ev = credit_policy_evidence(recommended_credit_hours=9, unknown_for=[], term=SUMMER_TERM)
    assert "regulatory_max_credit_hours" not in ev
    assert "regulatory_min_credit_hours" not in ev
    assert "regulatory_range_unknown" in ev
    assert "9" in ev["regulatory_range_unknown"]


def test_unknown_term_does_not_assume_a_main_term():
    """A caller that cannot say which term it is may not publish a term limit."""
    from core.services.credit_policy import credit_policy_evidence

    for term in (None, 0, 7, "1"):
        ev = credit_policy_evidence(recommended_credit_hours=12, unknown_for=[], term=term)
        assert "regulatory_max_credit_hours" not in ev, f"term={term!r} leaked a limit"
        assert "regulatory_range_unknown" in ev


def test_expected_graduates_get_the_unresolved_16_hour_qualification():
    """The source records a SEPARATE 16-hour ceiling for متوقع تخرجه, unresolved."""
    from core.services.credit_policy import EXPECTED_GRADUATE_STATUS, credit_policy_evidence

    ev = credit_policy_evidence(
        recommended_credit_hours=12,
        unknown_for=[],
        term=1,
        student_status=EXPECTED_GRADUATE_STATUS,
    )
    assert ev["qualification"]["unresolved"] is True
    assert "16" in ev["qualification"]["detail_ar"]

    ordinary = credit_policy_evidence(
        recommended_credit_hours=12, unknown_for=[], term=1, student_status="ACTIVE"
    )
    assert "qualification" not in ordinary


def test_regulatory_figure_carries_its_own_basis():
    """A number the model asserts to a student must arrive with its provenance.

    Written only in a docstring, the caveat reached nobody — which is exactly how
    the first version shipped an unhedged regulatory claim.
    """
    from core.services.credit_policy import credit_policy_evidence

    ev = credit_policy_evidence(recommended_credit_hours=12, unknown_for=[], term=1)
    basis = ev["regulatory_basis"]
    assert basis["page"] == 23
    assert "NOT_REGISTRAR_VERIFIED" in basis["verification_status"]
    assert basis["hedge"]


def test_evidence_supplies_ready_made_arabic():
    """Both limits translate to الحد الأعلى; leaving it to the model loses the distinction."""
    from core.services.credit_policy import credit_policy_evidence

    ev = credit_policy_evidence(recommended_credit_hours=12, unknown_for=[], term=1)
    assert ev["phrasing_ar"]["recommended"].startswith("سقف التوصية")
    assert "الحد الأعلى" in ev["phrasing_ar"]["regulatory"]


def test_capability_description_never_binds_the_list_to_the_regulatory_limit():
    """The tool description is shipped to the model verbatim and had no test.

    That is precisely where the conflation survived a green suite: the evidence dict
    and both prompts were fixed while the string telling the model what the tool
    GUARANTEES still said the list was capped to the university limit.
    """
    import re

    from core.services.virtual_advisor_capabilities import get_default_registry

    desc = get_default_registry().capabilities["recommend_courses"].description
    assert "max_recommended_credit_hours" in desc
    # "capped"/"limit" must never share a sentence with the regulatory figure.
    for sentence in re.split(r"(?<=[.!?])\s+", desc):
        if "regulatory_max_credit_hours" in sentence:
            assert not re.search(r"\bcapped\b|\bcap\b", sentence), (
                f"'capped' shares a clause with the regulatory limit: {sentence!r}"
            )


def test_planner_does_not_advertise_the_advisory_cap_as_the_limit():
    """The planner drawer labels credit_cap 'الحد الأعلى للساعات' and CP-SAT enforces it."""
    import inspect

    from core import planner_views
    from core.services.credit_policy import RECOMMENDED_MAX_CREDITS, REGULATORY_MAX_CREDITS

    src = inspect.getsource(planner_views)
    assert '"credit_cap": 18' not in src, "hardcoded literal is back"
    assert "RECOMMENDED_MAX_CREDITS" in src
    assert "regulatory_max_credits" in src
    assert RECOMMENDED_MAX_CREDITS < REGULATORY_MAX_CREDITS


def test_regulatory_minimum_has_one_definition():
    from core.services import credit_shortfall_analysis
    from core.services.credit_policy import REGULATORY_MIN_CREDITS

    assert credit_shortfall_analysis.MIN_CREDITS == REGULATORY_MIN_CREDITS


def test_prompts_teach_the_arabic_distinction_and_the_absent_case():
    from core.services.virtual_advisor import SYSTEM_PROMPT, SYSTEM_PROMPT_AGENT

    for prompt in (SYSTEM_PROMPT, SYSTEM_PROMPT_AGENT):
        assert "سقف التوصية" in prompt, "no Arabic term reserved for the advisory cap"
        assert "ABSENT" in prompt, "no rule for a term with no known limit"
        assert "qualification" in prompt
        # The load-bearing half is the PROHIBITION. Asserting only that the good term
        # appears somewhere lets the rule be gutted while a worked example keeps the
        # phrase alive — which is exactly what a mutation run showed.
        rule = next((ln for ln in prompt.splitlines() if "ARABIC TERMINOLOGY" in ln), "")
        assert rule, "the Arabic terminology rule is gone"
        # Pin the INSTRUCTION, not the vocabulary. Both Arabic terms appear in the
        # worked example on the same line, so any check for their mere presence
        # survives the rule being inverted — a mutation run proved exactly that.
        assert "الحد الأعلى المسموح بتسجيله» for regulatory_max_credit_hours ONLY" in rule, (
            "the regulatory term is no longer reserved to the regulatory figure"
        )
        assert "recommendation cap «سقف التوصية» — never «الحد الأعلى»" in rule, (
            "the rule no longer forbids calling the recommendation cap الحد الأعلى"
        )


def test_registered_credit_hours_counts_each_course_once():
    """get_student_term_baseline emits ONE ROW PER MEETING.

    Summing that field naively made a real student's 14 credits read as 36. The
    capability must de-duplicate on (course, section) before adding anything up.
    """
    from core.models import (
        StudentTermSection,
        TermSection,
        TermSectionMeeting,
    )
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    _make_retake_student()
    # The defect only shows when a section meets MORE THAN ONCE, so build that
    # explicitly. An earlier version of this test used a one-meeting fixture, where
    # de-duplication is a no-op and the assertion was tautological — a mutation run
    # summing the raw rows passed it.
    ts = TermSection.objects.create(
        academic_year="1448",
        term="1",
        course_code="ZZ900",
        course_number="ZZ900",
        course_key="ZZ900",
        section="M8",
        available_capacity=25,
    )
    for day, start, end in (
        ("SUN", "08:00", "09:15"),
        ("TUE", "08:00", "09:15"),
        ("THU", "08:00", "09:15"),
    ):
        TermSectionMeeting.objects.create(
            term_section=ts,
            day=day,
            start_time=start,
            end_time=end,
            room="101",
        )
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year="1448",
        term="1",
        term_section=ts,
        source="scraper_timetable",
    )

    out = get_default_registry().execute(
        "my_timetable",
        {"student_id": SID, "academic_year": 1448, "term": 1},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    regs = out.get("registrations", [])
    keys = [(r["course_code"], r["section"]) for r in regs]
    assert len(keys) == len(set(keys)), "a course/section appears twice — meetings leaked through"
    assert out["registered_course_count"] == len(regs)

    fixture = next(r for r in regs if r["course_code"] == "ZZ900" and r["section"] == "M8")
    assert fixture["meeting_count"] == 3, "fixture did not produce a multi-meeting section"
    # The whole point: three meetings, counted once.
    assert out["registered_credit_hours"] == sum(r["credits"] for r in regs)
    naive = sum(int(r["credits"]) * int(r["meeting_count"]) for r in regs)
    assert out["registered_credit_hours"] < naive, (
        f"credit total {out['registered_credit_hours']} equals the per-meeting sum "
        f"{naive} — the multi-count is back"
    )


def test_expected_timetable_uses_planning_totals_not_registered_totals():
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    _make_retake_student()
    expected_section = in_term(TermSection.objects.get(course_key="CS289"), "1448", "1")
    StudentTermSection.objects.all().delete()
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year="1448",
        term="1",
        term_section=expected_section,
        source="registration_plan_1448_t1",
    )

    out = get_default_registry().execute(
        "my_timetable",
        {"student_id": SID, "academic_year": 1448, "term": 1},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )

    assert out["schedule_kind"] == "EXPECTED_PLAN"
    assert out["expected_course_count"] == 1
    assert out["expected_credit_hours"] == 4
    assert "registered_course_count" not in out
    assert "not actual university registration" in out["note"]

    from core.services.llm_remote_privacy import (
        RemoteIdentityMap,
        project_tool_result_for_remote,
    )

    remote = project_tool_result_for_remote("my_timetable", out, RemoteIdentityMap())
    assert remote["schedule_kind"] == "EXPECTED_PLAN"
    assert remote["is_expected_plan"] is True
    assert "not actual university registration" in remote["note"]


def test_graduation_progress_returns_the_fields_the_report_computes():
    """build_graduation_report computed these and the executor dropped them."""
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    _make_retake_student()
    out = get_default_registry().execute(
        "graduation_progress",
        {"student_id": SID},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    for field in (
        "final_term_possible",
        "plan_completion_in_planning_baseline_possible",
        "passed_credits_in_plan",
        "registered_credits_now",
        "registered_credits_at_planning_baseline",
        "planning_baseline_academic_year",
        "planning_baseline_term",
        "planning_baseline_kind",
        "planning_baseline_credits",
        "planning_baseline_courses_assumed_passed",
        "estimated_terms_including_planning_baseline",
        "courses_in_progress",
        "plan_changed",
        "term_plan_changes",
    ):
        assert field in out, f"{field} is computed by the report and still dropped"
    # Plan completion is not graduation — that is a University Council decision.
    assert "Council" in out["note"]
    assert out["planning_baseline_kind"] == "recommended_current_term"
    assert out["planning_baseline_credits"] == out["registered_credits_at_planning_baseline"]


def test_graduation_what_if_exposes_registered_provenance_and_plan_delta() -> None:
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    _make_retake_student()
    out = get_default_registry().execute(
        "graduation_progress",
        {
            "student_id": SID,
            "planning_baseline_kind": "registered_timetable",
            "remove_current_courses": ["CS372"],
        },
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1447, "term": 2},
    )

    comparison = out["what_if"]["comparison"]
    assert out["planning_baseline_kind"] == "registered_timetable"
    assert comparison["baseline_planning_credits"] == 16
    assert out["planning_baseline_credits"] == comparison["scenario_planning_credits"] == 12
    assert out["plan_changed"] is comparison["plan_changed"]
    assert out["term_plan_changes"] == comparison["term_plan_changes"]


def test_graduation_remote_projection_keeps_safe_baseline_and_plan_delta() -> None:
    from core.services.llm_remote_privacy import (
        RemoteIdentityMap,
        project_tool_result_for_remote,
    )

    raw = {
        "tool": "graduation_progress",
        "ok": True,
        "planning_baseline_kind": "registered_timetable",
        "planning_baseline_credits": 15,
        "registered_credits_at_planning_baseline": 999,
        "plan_changed": True,
        "term_plan_changes": [
            {
                "code": "DS341",
                "before": {
                    "academic_year": 1448,
                    "term": 1,
                    "sequence": 0,
                    "baseline": True,
                    "student_name": "must not cross",
                },
                "after": {
                    "academic_year": 1448,
                    "term": 2,
                    "sequence": 1,
                    "baseline": False,
                },
                "became_unresolved": False,
                "student_email": "must not cross",
            }
        ],
        "what_if": {
            "mode": "explicit_changes",
            "valid": True,
            "comparison": {
                "timing_effect": "SAME",
                "plan_changed": True,
                "term_plan_changes": [
                    {
                        "code": "DS341",
                        "before": {
                            "academic_year": 1448,
                            "term": 1,
                            "sequence": 0,
                            "baseline": True,
                        },
                        "after": {
                            "academic_year": 1448,
                            "term": 2,
                            "sequence": 1,
                            "baseline": False,
                        },
                        "became_unresolved": False,
                    }
                ],
            },
        },
    }

    projected = project_tool_result_for_remote("graduation_progress", raw, RemoteIdentityMap())

    assert projected["planning_baseline_kind"] == "registered_timetable"
    assert projected["planning_baseline_credits"] == 15
    assert "registered_credits_at_planning_baseline" not in projected
    assert projected["plan_changed"] is True
    assert projected["term_plan_changes"][0]["code"] == "DS341"
    assert projected["what_if"]["comparison"]["plan_changed"] is True
    assert "student_name" not in str(projected)
    assert "student_email" not in str(projected)


def test_why_course_locked_answers_the_forward_direction():
    """build_unlock_report returns a prerequisite graph every caller threw away."""
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    _make_retake_student()
    _course("AI305", "Neural Networks", 3, plan_term=5)
    out = get_default_registry().execute(
        "why_course_locked",
        {"student_id": SID, "course_code": "AI305"},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    # Both forward relations, not one number under a name that promised the
    # other. AI305 has no dependents in this fixture, so the assertion that
    # carries weight is that the two fields EXIST and agree with their lists —
    # the sharp version, on data where the counts differ, is in
    # `tests/test_advisor_unlock_semantics.py`.
    assert out["listed_as_prerequisite_count"] == len(out["listed_as_prerequisite_for"])
    assert out["sole_remaining_prerequisite_count"] == len(out["sole_remaining_prerequisite_for"])
    assert out["sole_remaining_prerequisite_count"] <= out["listed_as_prerequisite_count"]
    assert "unlocks_directly" not in out, "the name that carried the false claim"


def test_elective_placeholder_is_not_reported_as_a_course_without_prerequisites():
    """FE1/CS1 are SLOTS. 'prerequisites: []' on a slot is a wrong answer, not a gap."""
    from core.models import ElectiveCourse, ElectiveTermMapping, ProgrammeRequirement
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    ProgrammeRequirement.objects.create(
        program="AI",
        course_code="AI1",
        course_name="PROGRAM ELECTIVE I",
        type="Program Elective",
        programme_term=6,
        credit_hours=3,
    )
    e = ElectiveCourse.objects.create(
        course_code="AI411",
        course_name="Expert Systems",
        programme="AI",
        category="AI",
        credit_hours=3,
        prerequisites_csv="AI212",
    )
    ElectiveTermMapping.objects.create(
        academic_year="1448",
        term=1,
        programme="AI",
        placeholder_code="AI1",
        elective=e,
    )
    out = get_default_registry().execute(
        "course_prerequisites",
        {"course_code": "AI1", "program": "AI"},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={},
    )
    assert out["is_elective_placeholder"] is True
    assert "per_program" not in out, "a slot must not be answered like a course"
    assert out["options"][0]["prerequisites"] == ["AI212"]


def test_a_declared_elective_is_answered_as_the_course_it_is():
    """The docstring above says "FE1/CS1 are SLOTS". FE1 is not, and never was.

    111 students have passed `FE1` and 139 `GSE1`; they are 2-hour courses taken
    under those codes. Answering one as a placeholder tells the model to reply with
    a list of options that does not exist, for a course the student may already
    hold. The `AI1` test above is the positive control -- both must hold, or the
    rule has simply been inverted.
    """
    from core.models import Course, ProgrammeRequirement
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    for code, name, type_ in (
        ("FE1", "FREE ELECTIVE COURSE I", "Free Elective"),
        ("GSE1", "UNIVERSITY ELECTIVE COURSE I", "University Elective"),
    ):
        Course.objects.update_or_create(
            course_code=code, defaults={"description": name, "credit_hours": 2}
        )
        ProgrammeRequirement.objects.create(
            program="AI",
            course_code=code,
            course_name=name,
            type=type_,
            programme_term=5,
            credit_hours=2,
        )
        out = get_default_registry().execute(
            "course_prerequisites",
            {"course_code": code, "program": "AI"},
            scope={"role": ROLE_SUPER_ADMIN},
            ctx={},
        )
        assert not out.get("is_elective_placeholder"), f"{code} answered as a slot"
        assert "per_program" in out, f"{code}: a course must be answered like a course"
        assert "options" not in out, f"{code}: offered options it does not have"


def test_unknown_cohort_refuses_instead_of_showing_both():
    """gender_section_filter('') is an ALL-PASS filter.

    722 of 3,807 ids in StudentTermSection have no Student row, so a fallback to ""
    showed those students the other cohort's sections — total, not partial, because
    every real section is gendered.
    """
    import pytest

    from core.models import TermSection
    from core.services.student_sections import (
        UnknownStudentGender,
        gender_section_filter,
        student_gender_strict,
    )

    # The old behaviour, pinned so a regression is visible rather than silent.
    assert TermSection.objects.filter(gender_section_filter("")).count() == (
        TermSection.objects.count()
    ), "blank gender is no longer all-pass — update the callers before relaxing this"

    with pytest.raises(UnknownStudentGender):
        student_gender_strict(999999999)


def test_my_plan_by_term_is_student_scoped_and_level_filtered():
    from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    _make_retake_student()
    reg = get_default_registry()

    full = reg.execute(
        "my_plan_by_term", {"student_id": SID}, scope={"role": ROLE_SUPER_ADMIN}, ctx={}
    )
    assert full["ok"] is True
    assert full["terms"], "the plan came back empty"

    level = int(full["terms"][0]["term"])
    one = reg.execute(
        "my_plan_by_term",
        {"student_id": SID, "term": level},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={},
    )
    assert [int(t["term"]) for t in one["terms"]] == [level]

    # A student may only ever see their own plan.
    other = reg.execute(
        "my_plan_by_term",
        {"student_id": SID + 1},
        scope={"role": ROLE_STUDENT, "student_id": SID},
        ctx={},
    )
    assert other["ok"] is False
    assert "own records" in other["error"]

    # can_register is about prerequisites, never about a section existing. The note
    # has to say so or the model will read it as "a seat is waiting" — and it now
    # says it in the words the whole payload surface uses, beside the canonical
    # field name that replaced it.
    assert "is NOT a registration permission" in full["note"]
    assert "does not confirm that a section is offered" in full["note"]


def test_my_advisor_never_hands_out_the_placeholder_email():
    """All 89 AcademicAdvisor rows carry advisorNN@placeholder.local.

    Returning it would send a student to an address that does not exist — worse than
    saying nothing, because it looks actionable.
    """
    from core.models import AcademicAdvisor, Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M", advisor_id="7")
    AcademicAdvisor.objects.create(
        advisor_id="7",
        full_name="د. اختبار",
        department="AI",
        email="advisor7@placeholder.local",
    )
    out = get_default_registry().execute(
        "my_advisor",
        {"student_id": SID},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={},
    )
    assert out["advisor_name"] == "د. اختبار"
    assert out["advisor_email"] is None, "a placeholder address reached the student"
    assert "placeholder" not in str(out).lower() or "contact_note" in out


def test_my_advisor_says_so_when_none_is_assigned():
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M", advisor_id="")
    out = get_default_registry().execute(
        "my_advisor",
        {"student_id": SID},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={},
    )
    assert out["ok"] is True
    assert out["advisor_assigned"] is False
    assert "advisor_name" not in out, "an unassigned adviser must not get an empty name"


def test_new_capabilities_are_student_reachable():
    from core.services.rbac import ROLE_STUDENT
    from core.services.virtual_advisor_capabilities import get_default_registry

    reg = get_default_registry().capabilities
    for name in ("my_plan_by_term", "my_advisor"):
        assert name in reg, f"{name} is not registered"
        assert ROLE_STUDENT in reg[name].allowed_roles, f"{name} is not reachable by a student"


def _section_with(
    course_key: str,
    section: str,
    meetings: list[tuple[str, str, str]],
    *,
    program: str = "AI",
    term: str = "1",
):
    from core.models import TermSection, TermSectionMeeting, TermSectionProgram

    ts = TermSection.objects.create(
        academic_year="1448",
        term=term,
        course_code=course_key,
        course_number=course_key,
        course_key=course_key,
        section=section,
        available_capacity=25,
    )
    TermSectionProgram.objects.create(term_section=ts, program=program)
    for day, start, end in meetings:
        TermSectionMeeting.objects.create(
            term_section=ts,
            day=day,
            start_time=start,
            end_time=end,
            room="1",
        )
    return ts


def test_clash_free_sections_separates_fitting_from_colliding():
    from core.models import ProgrammeRequirement, Student, StudentTermSection
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    ProgrammeRequirement.objects.create(
        program="AI",
        course_code="ZZ100",
        course_name="BUSY",
        type="Mandatory",
        programme_term=1,
        credit_hours=3,
    )
    busy = _section_with("ZZ100", "M1", [("SUN", "08:00", "09:15")])
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year="1448",
        term="1",
        term_section=busy,
        source="scraper_timetable",
    )
    _section_with("ZZ200", "M1", [("SUN", "08:30", "09:45")])  # overlaps
    _section_with("ZZ200", "M2", [("MON", "08:00", "09:15")])  # free

    out = get_default_registry().execute(
        "my_clash_free_sections",
        {"student_id": SID, "course_code": "ZZ200"},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    course = out["courses"][0]
    assert course["status"] == "OK"
    assert [s["section"] for s in course["clash_free"]] == ["M2"]
    assert [s["section"] for s in course["clashing"]] == ["M1"]
    # The collision must name the offending course, not merely say "conflict".
    assert course["clashing"][0]["conflicts"][0]["conflicts_with"].startswith("ZZ100")


def test_a_course_with_no_sections_is_not_on_file_not_unavailable():
    """Only 77 of 246 plan courses have any section recorded.

    Reporting "no sections available" for the other 169 asserts something about the
    university's offering that the data does not support.
    """
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    out = get_default_registry().execute(
        "my_clash_free_sections",
        {"student_id": SID, "course_code": "ZZ999"},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    assert out["courses"][0]["status"] == "NOT_ON_FILE"
    assert "NOT_ON_FILE" in out["note"] and "no sections available" in out["note"]


def test_recorded_sections_outside_student_profile_are_not_reported_as_missing():
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    _section_with(
        "AI113",
        "M6",
        [("MON", "09:00", "10:15")],
        program="AI2",
    )

    out = get_default_registry().execute(
        "my_clash_free_sections",
        {"student_id": SID, "course_code": "AI113"},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )

    course = out["courses"][0]
    assert course["status"] == "NOT_MATCHING_STUDENT_PROFILE"
    assert course["sections_on_file"] == 0
    assert course["recorded_sections_on_file"] == 1
    assert course["clash_free"] == []
    assert "programme and study cohort" in out["note"]


def test_a_current_section_is_marked_and_does_not_clash_with_itself():
    """Checking CS285-M3 must not collide with the CS285-M3 already on the grid."""
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    busy = _section_with("ZZ100", "M1", [("SUN", "08:00", "09:15")])
    other = _section_with("ZZ200", "M1", [("SUN", "08:30", "09:45")])
    current = _section_with("ZZ200", "M3", [("TUE", "10:30", "11:45")])
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year="1448",
        term="1",
        term_section=busy,
        source="scraper_timetable",
    )
    StudentTermSection.objects.create(
        student_id=SID,
        academic_year="1448",
        term="1",
        term_section=current,
        source="scraper_timetable",
    )

    out = get_default_registry().execute(
        "my_clash_free_sections",
        {"student_id": SID, "course_code": "ZZ200"},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    course = out["courses"][0]

    assert course["currently_registered_sections"] == ["M3"]
    assert [row["section"] for row in course["clashing"]] == [other.section]
    current_row = next(row for row in course["clash_free"] if row["section"] == "M3")
    assert current_row["is_current_section"] is True
    assert all(
        hit["conflicts_with"] != "ZZ200 M3"
        for row in course["clashing"]
        for hit in row["conflicts"]
    )


def test_clash_free_sections_refuses_when_the_cohort_cannot_be_resolved():
    """gender_section_filter('') is ALL-PASS, so a fallback shows the other cohort."""
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="")
    out = get_default_registry().execute(
        "my_clash_free_sections",
        {"student_id": SID, "course_code": "ZZ200"},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    assert out["ok"] is False
    assert out["reason"] == "COHORT_UNRESOLVED"


def test_clash_free_sections_are_those_of_the_term_the_answer_names():
    """1448/2 has sections of the same course, one of them under the same label."""
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    _section_with("ZZ200", "M1", [("SUN", "08:00", "09:15")])
    _section_with("ZZ200", "M1", [("TUE", "08:00", "09:15")], term="2")
    _section_with("ZZ200", "M2", [("WED", "08:00", "09:15")], term="2")

    out = get_default_registry().execute(
        "my_clash_free_sections",
        {"student_id": SID, "course_code": "ZZ200"},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    course = out["courses"][0]

    assert out["compared_against_term"] == "1448/1"
    assert "The sections are those of compared_against_term and of no other term" in out["note"]
    assert [row["section"] for row in course["clash_free"]] == ["M1"]
    assert course["clash_free"][0]["meetings"] == ["SUN 08:00-09:15"]
    assert (course["sections_on_file"], course["recorded_sections_on_file"]) == (1, 1)


def _plan_course(program: str, code: str, credits: int, term: int = 1):
    from core.models import ProgrammeRequirement

    ProgrammeRequirement.objects.get_or_create(
        program=program,
        course_code=code,
        defaults={
            "course_name": code,
            "type": "Mandatory",
            "programme_term": term,
            "credit_hours": credits,
        },
    )


def test_build_my_timetable_places_what_it_can_and_explains_the_rest():
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    _plan_course("AI", "ZZ310", 3)
    _plan_course("AI", "ZZ320", 3)
    _section_with("ZZ310", "M1", [("SUN", "08:00", "09:15")])
    # ZZ320 is in the plan but has NO section on file — the common case, 169 of 246.

    out = get_default_registry().execute(
        "build_my_timetable",
        {"student_id": SID, "must_include": ["ZZ310", "ZZ320"]},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    assert out["ok"] is True
    # `new_sections`, not `placed`. The rename is not cosmetic: `placed` held only
    # what the solver chose and was read as the whole week, which is how an answer
    # claimed to keep a section it had just replaced.
    assert [p["course_code"] for p in out["new_sections"]] == ["ZZ310"]
    assert out["new_sections"][0]["meetings"] == ["SUN 08:00-09:15"]
    assert out["new_sections"][0]["source"] == "STUDENT_REQUEST"
    assert out["new_sections"][0]["change"] == "ADD"

    gap = next(u for u in out["unplaced_courses"] if u["course_code"] == "ZZ320")
    assert gap["reason_code"] == "NOT_ON_FILE"
    assert gap["source"] == "STUDENT_REQUEST"


def test_build_my_timetable_never_says_a_course_is_unavailable():
    """build_plans emits 'No sections available'. That claims the university offers
    none, when it means our catalogue holds none — 169 of 246 plan codes."""
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    _plan_course("AI", "ZZ330", 3)
    out = get_default_registry().execute(
        "build_my_timetable",
        {"student_id": SID, "must_include": ["ZZ330"]},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    assert "No sections available" not in str(out), "the raw builder wording leaked through"
    assert "NOT_ON_FILE" in out["note"]


def test_build_my_timetable_respects_a_credit_ceiling():
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    for i, day in enumerate(("SUN", "MON", "TUE", "WED")):
        _plan_course("AI", f"ZZ4{i}0", 3)
        _section_with(f"ZZ4{i}0", "M1", [(day, "08:00", "09:15")])

    codes = [f"ZZ4{i}0" for i in range(4)]
    capped = get_default_registry().execute(
        "build_my_timetable",
        {"student_id": SID, "must_include": codes, "max_credits": 6},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    # `credit_summary.new`, because the cap governs what this build ADDS. The old
    # `planned_credit_hours` conflated that with the student's whole load, and read
    # the credits through a second lookup whose fallback was None — so a course the
    # solver charged 3 hours against this very ceiling was reported as contributing
    # nothing, and the ceiling could be exceeded by a sum that said it was not.
    assert capped["credit_summary"]["new_credit_hours"] <= 6, (
        "the ceiling is a hard constraint, not a hint"
    )
    assert capped["credit_summary"]["new_courses_credit_cap"] == 6


def test_build_my_timetable_promises_nothing_it_cannot_deliver():
    """No seat counts exist (available_capacity NULL on every section), and the tool
    registers nothing."""
    from core.models import Student
    from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    _plan_course("AI", "ZZ500", 3)
    _section_with("ZZ500", "M1", [("SUN", "08:00", "09:15")])
    reg = get_default_registry()
    out = reg.execute(
        "build_my_timetable",
        {"student_id": SID, "must_include": ["ZZ500"]},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    note = out["note"]
    assert "never say a section has room" in note
    assert "not a registration" in note

    denied = reg.execute(
        "build_my_timetable",
        {"student_id": SID + 1},
        scope={"role": ROLE_STUDENT, "student_id": SID},
        ctx={"academic_year": 1448, "term": 1},
    )
    assert denied["ok"] is False


def test_must_include_beats_the_recommendation():
    """A course the student insists on must be scheduled even if the recommender
    never suggested it — that is the whole point of 'I must take X'."""
    from core.models import Student
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.recommender import recommend_next_courses
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    # Plan term 9 with an unmet prerequisite keeps it out of the recommendation.
    from core.models import Prerequisite

    _plan_course("AI", "ZZ610", 3, term=9)
    _plan_course("AI", "ZZ600", 3, term=8)
    # An unmet prerequisite keeps ZZ610 out of the recommendation, so the only way it
    # can appear in the result is via must_include.
    Prerequisite.objects.create(program="AI", course_code="ZZ610", prerequisite_course_code="ZZ600")
    _section_with("ZZ610", "M1", [("TUE", "08:00", "09:15")])
    assert "ZZ610" not in (recommend_next_courses(SID, 1448, 1) or []), (
        "fixture invalid: the recommender already suggests this course"
    )

    out = get_default_registry().execute(
        "build_my_timetable",
        {"student_id": SID, "must_include": ["ZZ610"]},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    # In the STUDENT'S list specifically. The old `requested` held the student's
    # courses and the recommender's in one array, so this assertion passed whichever
    # of the two had put the code there — which is the confusion the split removes.
    assert "ZZ610" in [c["course_code"] for c in out["student_requested_courses"]], (
        "must_include never reached the builder"
    )
    assert "ZZ610" not in [c["course_code"] for c in out["system_recommended_courses"]]
    handled = [p["course_code"] for p in out["new_sections"]] + [
        u["course_code"] for u in out["unplaced_courses"]
    ]
    assert "ZZ610" in handled


@pytest.mark.django_db
def test_builder_is_called_with_the_levers_that_are_safe_on_this_data():
    """Three build_plans levers that the chat's build must keep pinned off.

    consider_capacity is dead — available_capacity is NULL on every section and is
    coerced to 0, so enabling it would mean 'no section has any seat' the moment the
    coercion changes. strict_per_course returns scheduled=0 on real data.
    suggest_swaps returns real suggestions, but nothing in the chat reads those of a
    build (`my_clash_free_sections` asks `planner_swaps` itself). None of these is
    observable in the chat's answer, which is why they are pinned rather than trusted.

    Asserted on what the SOLVER receives, not on the source text of one caller. The
    grep version passed for the wrong reason and then failed for the wrong reason:
    it was pointed at `_exec_build_my_timetable`, and when the pinning moved into
    the shared adapter — one place instead of two copies, which is an improvement —
    the test reported the levers had been re-enabled. They had not.
    """
    from unittest import mock

    from core.models import Student
    from core.services.virtual_advisor_capabilities import _exec_build_my_timetable

    seen: dict = {}

    def fake_build_plans(**kwargs):
        seen.update(kwargs)
        return {"options": []}

    Student.objects.get_or_create(
        student_id=4400001, defaults={"name": "S", "program": "CS", "section": "M"}
    )
    with (
        mock.patch("core.services.planner_builder.build_plans", fake_build_plans),
        mock.patch("core.services.recommender.recommend_next_courses", return_value=["CS113"]),
    ):
        _exec_build_my_timetable(
            {}, {"role": "STUDENT", "student_id": 4400001}, {"academic_year": 1448, "term": 1}
        )

    assert seen["consider_capacity"] is False, "the dead capacity lever was re-enabled"
    assert seen["suggest_swaps"] is False, "the chat's build asked for swaps nobody reads"
    assert seen["strict_per_course"] is False, "strict mode returns scheduled=0 on real data"


def test_the_planner_pins_the_same_dead_levers_as_the_chat():
    """One adapter, so the two student paths cannot drift apart on this.

    The planner reaching the solver by a second route with its own copy of the
    levers is precisely how the chat and the screen come to disagree about the same
    student in the same minute.
    """
    import inspect

    from core.services import planner_drafts, student_planner

    assert "build_plans(" not in inspect.getsource(planner_drafts), (
        "the planner reached the solver without going through the adapter"
    )
    adapter = inspect.getsource(student_planner.run_solver)
    for lever in ("consider_capacity=False", "strict_per_course=False"):
        assert lever in adapter, f"{lever} is no longer pinned in the one adapter"
    # The student's own planner page asks for swaps, so the adapter passes it on. A
    # caller that says nothing, like the chat, gets none.
    assert "suggest_swaps=suggest_swaps," in adapter
    assert (
        inspect.signature(student_planner.run_solver).parameters["suggest_swaps"].default is False
    )


# ── the whole week stays within the registration limit ──────────


def _week(kept: int, offered: int, *, args: dict | None = None, term: int = 1) -> dict:
    """A student who keeps `kept` 3-hour sections and asks for `offered` more."""
    from core.models import Student, StudentTermSection
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    days = ("SUN", "MON", "TUE", "WED", "THU")
    slots = [(day, f"{hour:02d}:00", f"{hour:02d}:50") for hour in (8, 9, 10) for day in days]
    codes = [f"ZZ{700 + i}" for i in range(kept + offered)]
    for code, slot in zip(codes, slots, strict=False):
        _plan_course("AI", code, 3)
        section = _section_with(code, "M1", [slot], term=str(term))
        if code in codes[:kept]:
            StudentTermSection.objects.create(
                student_id=SID,
                academic_year="1448",
                term=str(term),
                term_section=section,
                source="scraper_timetable",
            )
    out = get_default_registry().execute(
        "build_my_timetable",
        {"student_id": SID, "must_include": codes[kept:], **(args or {})},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": term},
    )
    assert out["ok"] is True, out
    return out


@pytest.mark.parametrize(
    ("kept", "args", "term", "new", "limit"),
    [
        (0, {}, 1, 18, 19),  # no argument is the ceiling, never "no limit"
        (4, {}, 1, 6, 19),  # the kept hours count
        (4, {"max_credits": 30}, 1, 6, 19),  # a request never raises it
        (2, {"max_credits": 12}, 1, 6, 12),  # and lowers the whole week
        (2, {"max_credits": 0}, 1, 12, 19),
    ],
)
def test_a_suggested_week_stays_within_the_registration_limit(kept, args, term, new, limit):
    summary = _week(kept, 8, args=args, term=term)["credit_summary"]
    assert summary["new_credit_hours"] == new
    assert summary["total_plan_credit_hours"] == kept * 3 + new <= limit
    assert summary["whole_week_credit_limit"] == limit
    assert summary["new_courses_credit_cap"] == limit - kept * 3


@pytest.mark.parametrize(("kept", "args"), [(7, {}), (3, {"max_credits": 9})])
def test_no_new_course_is_proposed_when_the_kept_ones_fill_the_limit(kept, args):
    out = _week(kept, 3, args=args)
    assert out["new_sections"] == []
    assert len(out["retained_sections"]) == kept
    refused = [u for u in out["unplaced_courses"] if u["outcome"] == "NOT_PLACED"]
    assert [u["reason_code"] for u in refused] == ["DID_NOT_FIT"] * 3
    assert "No new course is proposed" in out["note"]
    assert out["credit_summary"]["new_courses_credit_cap"] == 0


@pytest.mark.parametrize(
    ("args", "new", "limit", "cap"),
    [
        ({}, 9, None, None),  # summer: bounded, but no figure to quote
        ({"max_credits": 30}, 9, None, None),
        ({"max_credits": 6}, 6, 6, 6),  # the student's own number is theirs
    ],
)
def test_a_summer_week_is_bounded_without_stating_a_limit(args, new, limit, cap):
    summary = _week(0, 8, args=args, term=3)["credit_summary"]
    assert summary["new_credit_hours"] == new
    assert summary["whole_week_credit_limit"] == limit
    assert summary["new_courses_credit_cap"] == cap


def test_a_full_summer_week_is_said_without_the_figure():
    out = _week(3, 3, term=3)
    assert out["new_sections"] == []
    assert "refer the student to the registrar" in out["note"]
    assert "limit for the whole week" not in out["note"]


@pytest.mark.parametrize(
    ("args", "answer", "refused"),
    [
        ({"max_credits": 12}, "The limit you requested is 12 hours.", False),
        ({"max_credits": 12}, "The limit you requested is 19 hours.", True),
        ({"max_credits": 12}, "Within the limit you requested, I added 6 hours.", False),
        ({"max_credits": 12}, "ضمن الحد المطلوب أضفت 6 ساعات.", False),
        ({}, "The limit you requested is 19 hours.", True),
        ({}, "الحد الذي طلبته هو 19 ساعة.", True),
        ({}, "أضيفت المقررات بحد أقصى 19 ساعة.", False),
        ({"max_credits": 30}, "أضيفت المقررات بحد أقصى 30 ساعة.", True),
        ({"max_credits": 30}, "أضيفت المقررات بحد أقصى 19 ساعة.", False),
        ({"max_credits": 30}, "The limit you asked for is 30 hours.", False),
    ],
)
def test_only_a_limit_the_student_asked_for_is_called_requested(args, answer, refused):
    from core.services.answer_consistency import CREDIT_CAP_CONTRADICTION, check_answer

    out = _week(2, 8, args=args) | {"tool": "build_my_timetable"}
    assert (CREDIT_CAP_CONTRADICTION in check_answer(answer, tool_results=[out])) is refused


@pytest.mark.parametrize(
    "answer",
    ["The courses you requested add 6 hours.", "المقررات التي طلبتها مجموعها 6 ساعات."],
)
def test_the_hours_of_requested_courses_are_not_read_as_a_limit(answer):
    from core.services.answer_consistency import CREDIT_CAP_CONTRADICTION, check_answer

    out = _week(0, 2) | {"tool": "build_my_timetable"}
    assert out["credit_summary"]["new_credit_hours"] == 6
    assert CREDIT_CAP_CONTRADICTION not in check_answer(answer, tool_results=[out])


def test_a_course_no_table_knows_counts_the_default_and_says_so():
    out = _week_with_other_courses(0, [None], [(None, False)])
    for rows in (out["retained_sections"], out["new_sections"]):
        assert [(r["credit_hours"], r.get("credits_estimated")) for r in rows] == [(3, True)]


def _week_with_other_courses(plan_kept: int, other_kept: list, offered: list[tuple]) -> dict:
    """Kept plan courses of 3 hours, plus kept and offered courses with their own
    hours; `offered` is (hours, is in the plan). Courses outside the plan are known
    to the course table only, and one with no hours (None) to no table."""
    from core.models import Course, Student, StudentTermSection
    from core.services.rbac import ROLE_SUPER_ADMIN
    from core.services.virtual_advisor_capabilities import get_default_registry

    Student.objects.create(student_id=SID, name="S", program="AI", section="M")
    days = ("SUN", "MON", "TUE", "WED", "THU")
    slots = iter((day, f"{hour:02d}:00", f"{hour:02d}:50") for hour in (8, 9, 10) for day in days)

    def add(code: str, hours: int | None, in_plan: bool, kept: bool) -> None:
        if in_plan:
            _plan_course("AI", code, hours)
        elif hours is not None:
            Course.objects.create(course_code=code, description=code, credit_hours=hours)
        section = _section_with(code, "M1", [next(slots)])
        if kept:
            StudentTermSection.objects.create(
                student_id=SID,
                academic_year="1448",
                term="1",
                term_section=section,
                source="scraper_timetable",
            )

    for i in range(plan_kept):
        add(f"ZZ{700 + i}", 3, True, True)
    for i, hours in enumerate(other_kept):
        add(f"YY{800 + i}", hours, False, True)
    wanted = [f"XX{900 + i}" for i in range(len(offered))]
    for code, (hours, in_plan) in zip(wanted, offered, strict=True):
        add(code, hours, in_plan, False)
    out = get_default_registry().execute(
        "build_my_timetable",
        {"student_id": SID, "must_include": wanted},
        scope={"role": ROLE_SUPER_ADMIN},
        ctx={"academic_year": 1448, "term": 1},
    )
    assert out["ok"] is True, out
    return out


@pytest.mark.parametrize(
    ("plan_kept", "other_kept", "offered", "room", "new_hours"),
    [
        (5, [2], [(2, False)], 2, 2),  # a 2-hour course counts 2: an exact fit stays
        (4, [4], [(3, True)], 3, 3),  # a 4-hour course counts 4
        (4, [4], [(4, True)], 3, 0),  # so the week never passes the limit
        (4, [4], [(4, False)], 3, 0),  # nor with a new 4-hour course outside the plan
        (5, [], [(4, False)], 4, 4),
    ],
)
def test_a_course_outside_the_plan_counts_its_own_hours(
    plan_kept, other_kept, offered, room, new_hours
):
    summary = _week_with_other_courses(plan_kept, other_kept, offered)["credit_summary"]
    held = plan_kept * 3 + sum(other_kept)
    assert summary["retained_credit_hours"] == held
    assert summary["new_courses_credit_cap"] == room
    assert summary["new_credit_hours"] == new_hours
    assert held + new_hours <= 19


def test_the_no_room_note_gives_the_real_hours():
    out = _week_with_other_courses(5, [4], [(2, False)])
    assert out["new_sections"] == []
    assert "already carry 19 credit hours" in out["note"]


@pytest.mark.parametrize(
    ("role", "scope", "sentence"),
    [
        ("ADVISOR", {"advisor_id": "A1"}, "This student is outside your advisor portfolio."),
        (
            "GENERAL_ACADEMIC_ADVISOR",
            {"departments": ["AI"]},
            "This student is outside your department scope.",
        ),
        ("SUPER_ADMIN", {}, None),
    ],
)
def test_a_limited_role_hears_one_answer_for_every_other_number(role, scope, sentence):
    from core.models import Student
    from core.services.virtual_advisor_capabilities import _resolve_scoped_student_id

    Student.objects.create(student_id=SID, name="S", program="CS", section="M", advisor_id="B2")
    recorded = _resolve_scoped_student_id({"student_id": SID}, {"role": role, **scope})
    unknown = _resolve_scoped_student_id({"student_id": SID + 1}, {"role": role, **scope})
    if sentence:
        assert recorded == unknown == (None, sentence)
    else:
        assert recorded == (SID, None)
        assert unknown == (None, f"Student not found: {SID + 1}")


def test_the_credit_argument_no_longer_promises_no_limit():
    from core.services.rbac import ROLE_STUDENT
    from core.services.virtual_advisor_capabilities import get_default_registry

    schemas = get_default_registry().tool_schemas_for_scope({"role": ROLE_STUDENT})
    fn = next(
        s.get("function", s)
        for s in schemas
        if s.get("function", s).get("name") == "build_my_timetable"
    )
    description = fn["parameters"]["properties"]["max_credits"]["description"]
    assert "no cap" not in description
    assert "can only lower" in description
