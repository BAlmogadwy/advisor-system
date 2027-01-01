"""Changes with a real form behind them, while the roles decide.

Each case is asked three times: by a head whose department it is (it must be saved), by a
head of another department and by the Vice Dean (nothing may be saved). What counts is what
stands in the database afterwards, not only the answer.
"""

from __future__ import annotations

import html
import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection, transaction
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.urls import resolve, reverse
from django.utils import timezone

from core import authz, instructor_views, timetable_workspace_views
from core.models import (
    AdvisorConversation,
    AdvisorEscalation,
    AdvisorMessage,
    Course,
    CourseInstructor,
    DeliveryBoard,
    Department,
    ElectiveCourse,
    Instructor,
    PlannerJob,
    ProgrammeRequirement,
    RoleAssignment,
    ScenarioStudentMap,
    SectionLimit,
    SectionPlacement,
    Student,
    StudentTermSection,
    TermElective,
    TermSection,
    TermSectionMeeting,
    TimetableFeedback,
    TimetableRepairJob,
    TimetableRequest,
    TimetableScenario,
)
from core.services import db_admin_ops, planner_job_runner
from core.services import timetable_feedback_staff_copy as scopy
from core.services import timetable_repair_jobs as repair_jobs
from core.services import timetable_request_staff_copy as request_copy
from core.services import virtual_advisor_capabilities as capabilities
from core.services.access import writer
from core.services.access.gate import AccessMiddleware
from core.services.access.refusals import CHANGED
from core.services.access.write_guard import AccessRevoked, WriteGuard
from core.services.advisor_principal import AdvisorPrincipal
from core.services.instructor_availability import rules_revision
from core.services.policy import require_student_scope
from core.services.timetable_feedback_copy import REPLY_TEMPLATES
from core.services.timetable_feedback_staff import REDACTION_MARKER as REDACTED
from tests.access_kit import (
    ACTOR,
    college,
    department,
    keep_superuser,
    lesson,
    person,
    programme,
    role,
    student,
    timetable,
)
from tests.electives_support import version_now

pytestmark = pytest.mark.django_db

YEAR, TERM = "1448", "1"
MAN, WOMAN = 4460001, 4460002


@pytest.fixture(autouse=True)
def _on(settings, monkeypatch):
    # The tests' database is in memory: there is no file to copy before an import.
    monkeypatch.setattr(db_admin_ops, "create_backup_snapshot", lambda: {"ok": True})
    settings.ACCESS_ROLES_ENABLED = True
    settings.TIMETABLE_FEEDBACK_ENABLED = True
    settings.TIMETABLE_REQUESTS_ENABLED = True
    settings.STUDENT_ADVISOR_V2_ENABLED = True
    authz._rate_buckets.clear()


@pytest.fixture(autouse=True)
def is_department():
    """IS: a course, a man and a woman, a teacher and a timetable for the men."""
    Course.objects.create(course_code="IS201", description="Data", credit_hours=3)
    for code in ("IS", "CS"):
        ProgrammeRequirement.objects.create(
            program=code,
            course_code="IS201",
            course_name="Data",
            programme_term=3,
            credit_hours=3,
        )
    student(MAN, "IS", "M")
    student(WOMAN, "IS", "F")
    Instructor.objects.create(full_name="Dr Data", normalised_name="dr data", department="IS")
    lesson(timetable("IS men", ["IS"]), "IS201")


def client_of(user: User) -> Client:
    client = Client(raise_request_exception=False)
    client.force_login(user)
    return client


def post(client: Client, address: str, body: dict[str, Any], *args: object) -> Any:
    return client.post(
        reverse(address, args=args), json.dumps(body), content_type="application/json"
    )


def form(client: Client, address: str, body: dict[str, Any], *args: object) -> Any:
    return client.post(reverse(address, args=args), body)


# ── The changes ──────────────────────────────────────────────────


def _make_a_timetable(client):
    body = {"academic_year": YEAR, "term": TERM, "name": "New", "programs": ["IS"], "gender": "M"}
    return post(client, "tw_scenario_create", body)


def _copy_a_timetable(client):
    return post(client, "tw_scenario_copy", {"name": "New"}, TimetableScenario.objects.get().pk)


def _add_a_board(client):
    body = {"scenario_id": TimetableScenario.objects.get().pk, "label": "Term 9", "program": "IS"}
    return post(client, "tw_board_create", body)


def _set_students_per_section(client):
    section = TermSection.objects.get(scenario__isnull=False)
    return post(client, "tw_section_capacity", {"term_section_id": section.pk, "max_students": 7})


def _delete_a_lesson(client):
    return post(client, "tw_placement_remove", {}, SectionPlacement.objects.get().pk)


def _preview_then_save(client, address: str, body: dict[str, Any]):
    seen = post(client, address, {**body, "dry_run": True})
    token = seen.json().get("preview_token", "")
    return post(client, address, {**body, "dry_run": False, "preview_token": token})


def _set_a_seat_limit(client, **change):
    changes = [{"course_code": "IS201", "side": "M", "max_capacity": 11, **change}]
    return _preview_then_save(
        client, "section_plan_save_limits", {"programs": ["IS"], "changes": changes}
    )


def _set_weekly_meetings(client, **change):
    changes = [{"course_key": "IS201::DATA", "meeting_pattern": "2x100", **change}]
    return _preview_then_save(
        client, "section_plan_save_meeting_patterns", {"programs": ["IS"], "changes": changes}
    )


def _give_a_course_its_teacher(client):
    body = {"program": "IS", "section": "M", "course_code": "IS201"}
    return post(
        client, "course_assignment_set", {**body, "instructor_ids": [Instructor.objects.get().pk]}
    )


def _give_a_teacher_many_courses(client):
    body = {"program": "IS", "section": "M", "course_codes": ["IS201"]}
    return post(
        client, "course_assignment_bulk", {**body, "instructor_id": Instructor.objects.get().pk}
    )


def _change_a_teacher(client):
    body = {"id": Instructor.objects.get().pk, "max_weekly_hours": 9}
    return post(client, "instructors_update", body)


def _set_a_teachers_times(client):
    rule = {"kind": "unavailable", "days": ["SUN"], "start": "08:00", "end": "10:00", "note": ""}
    body = {"instructor_id": Instructor.objects.get().pk, "expected_revision": rules_revision([])}
    return post(client, "instructor_time_rules_set", {**body, "rules": [rule]})


def _switch_a_teacher_off(client):
    body = {"id": Instructor.objects.get().pk, "is_active": False}
    return post(client, "instructors_set_active", body)


def _make_a_teacher(client):
    return post(client, "instructors_create", {"full_name": "Dr New", "department": "IS"})


def _name_an_elective(client):
    """The men's course for an elective of the plan, in the term that is planned."""
    ProgrammeRequirement.objects.create(
        program="IS", course_code="IS1", type="Program Elective", credit_hours=3
    )
    ElectiveCourse.objects.create(programme="IS", course_code="IS481", credit_hours=3)
    body = {
        "academic_year": YEAR,
        "term": TERM,
        "programme": "IS",
        "section": "M",
        "seen": version_now("IS", year=YEAR, term=TERM),
        "mappings": [{"placeholder_code": "IS1", "course_code": "IS481"}],
    }
    return post(client, "elective_mapping_set", body)


def _import_the_electives(client):
    """The catalogue is for both sides, whatever side a request names."""
    body = {"programme": "IS", "content": "IS482\tBig data\t\tprogram\t3\t0\t3"}
    return post(client, "elective_catalogue_import", {**body, "section": "M"})


def _register_a_student(client):
    section = TermSection.objects.create(
        academic_year=YEAR,
        term=TERM,
        course_code="IS201",
        course_number="IS201",
        course_key="IS201",
        section="M7",
    )
    section.program_links.create(program="IS")
    TermSectionMeeting.objects.create(
        term_section=section, day="SUN", start_time="09:00", end_time="09:50"
    )
    body = {"student_id": MAN, "academic_year": YEAR, "term": TERM, "confirm_replace": True}
    return post(client, "planner_save_student_sections", {**body, "term_section_ids": [section.pk]})


def _note_on_feedback(client):
    case = TimetableFeedback.objects.create(
        student_id=MAN, academic_year=YEAR, term=TERM, program_at_submission="IS"
    )
    body = {"action": "note", "version": case.version, "body": "Seen"}
    return form(client, "staff_timetable_feedback_action", body, case.reference)


def _written_feedback(body: str, student_id: int = MAN) -> TimetableFeedback:
    case = TimetableFeedback.objects.create(
        student_id=student_id, academic_year=YEAR, term=TERM, program_at_submission="IS"
    )
    case.messages.create(author_kind="STUDENT", audience="STUDENT_VISIBLE", body=body)
    return case


def _take_words_out_of_feedback(client):
    case = _written_feedback("My clinic is on Monday")
    body = {"message": case.messages.get().pk, "version": case.version, "remove": "clinic"}
    return form(client, "staff_timetable_feedback_redact", body, case.reference)


def _pass_a_request_on(client):
    case = TimetableRequest.objects.create(
        student_id=MAN,
        academic_year=YEAR,
        term=TERM,
        program_at_submission="IS",
        held_kind="REGISTERED",
    )
    case.changes.create(position=1, kind="ADD", course_code="IS201", to_section="M1")
    mark = {f"answer-{case.changes.get().pk}": "DONE"}
    body = {"action": "save", "version": case.version, **mark}
    return form(client, "staff_timetable_request_action", body, case.reference)


def _note_on_a_question(client):
    talk = AdvisorConversation.objects.create(student_id=MAN)
    asked = AdvisorMessage.objects.create(conversation=talk, role="STUDENT", content="?")
    answer = AdvisorMessage.objects.create(
        conversation=talk, role="ASSISTANT", in_reply_to=asked, content="!"
    )
    case = AdvisorEscalation.objects.create(
        conversation=talk,
        source_message=answer,
        student_id=MAN,
        reason_code="STUDENT_REQUESTED",
        generated_summary="?",
        evidence_snapshot={},
    )
    body = {"action": "add_note", "text": "Seen"}
    return post(client, "advisor_inbox_case_action", body, case.reference)


def _exists(rows: Any) -> bool:
    return bool(rows.exists())


#: The change, and what the database says once it is saved.
CHANGES: dict[str, tuple[Callable[[Client], Any], Callable[[], bool]]] = {
    "make a timetable": (
        _make_a_timetable,
        lambda: _exists(TimetableScenario.objects.filter(name="New")),
    ),
    "copy a timetable": (
        _copy_a_timetable,
        lambda: _exists(TimetableScenario.objects.filter(name="New")),
    ),
    "add a board": (_add_a_board, lambda: _exists(DeliveryBoard.objects.filter(label="Term 9"))),
    "students per section": (
        _set_students_per_section,
        lambda: _exists(TimetableScenario.objects.filter(section_capacities__max_students=7)),
    ),
    "delete a lesson": (_delete_a_lesson, lambda: not _exists(SectionPlacement.objects.all())),
    "seat limit": (
        _set_a_seat_limit,
        lambda: _exists(SectionLimit.objects.filter(programme="IS", max_students=11)),
    ),
    "weekly meetings": (
        _set_weekly_meetings,
        lambda: _exists(
            ProgrammeRequirement.objects.filter(program="IS").exclude(meeting_pattern="")
        ),
    ),
    "a course's teacher": (
        _give_a_course_its_teacher,
        lambda: _exists(CourseInstructor.objects.all()),
    ),
    "a teacher's courses": (
        _give_a_teacher_many_courses,
        lambda: _exists(CourseInstructor.objects.all()),
    ),
    "change a teacher": (
        _change_a_teacher,
        lambda: _exists(Instructor.objects.filter(max_weekly_hours=9)),
    ),
    "a teacher's teaching times": (
        _set_a_teachers_times,
        lambda: _exists(Instructor.objects.filter(time_rules__isnull=False)),
    ),
    "switch a teacher off": (
        _switch_a_teacher_off,
        lambda: _exists(Instructor.objects.filter(is_active=False)),
    ),
    "make a teacher": (
        _make_a_teacher,
        lambda: _exists(Instructor.objects.filter(full_name="Dr New")),
    ),
    "an elective's course": (_name_an_elective, lambda: _exists(TermElective.objects.all())),
    "the catalogue of electives": (
        _import_the_electives,
        lambda: _exists(ElectiveCourse.objects.filter(course_code="IS482")),
    ),
    "register a student": (
        _register_a_student,
        lambda: _exists(StudentTermSection.objects.filter(student_id=MAN)),
    ),
    "note on feedback": (
        _note_on_feedback,
        lambda: _exists(TimetableFeedback.objects.filter(messages__body="Seen")),
    ),
    "words out of feedback": (
        _take_words_out_of_feedback,
        lambda: _exists(TimetableFeedback.objects.filter(messages__body__contains=REDACTED)),
    ),
    "answer in a request": (
        _pass_a_request_on,
        lambda: _exists(TimetableRequest.objects.filter(changes__answer="DONE")),
    ),
    "note on a question": (
        _note_on_a_question,
        lambda: _exists(AdvisorEscalation.objects.filter(adviser_notes="Seen")),
    ),
}
each_change = pytest.mark.parametrize("name", CHANGES)


def refused_by_the_page(answer: Any) -> None:
    """By its own check and in its words, not only by the write guard behind it."""
    assert answer.status_code in {403, 404}, answer.content[:300]
    assert CHANGED[0] not in answer.content.decode()


@each_change
def test_a_head_saves_it_in_their_own_department(name):
    change, saved = CHANGES[name]
    assert not saved()
    answer = change(client_of(person("head.is", role("head", department("IS")))))
    assert answer.status_code < 400, answer.content[:300]
    assert saved()


@each_change
@pytest.mark.parametrize(
    "roles",
    [
        [role("head", department("CS"))],
        [role("vice_dean", college())],
        [role("general_advisor", department("IS"))],
    ],
    ids=["head of CS", "vice dean", "general advisor of IS"],
)
def test_nobody_else_saves_it(name, roles):
    change, saved = CHANGES[name]
    answers_students = {"register a student", *(n for n in CHANGES if " a request" in n)}
    answers_students |= {"note on feedback", "words out of feedback", "note on a question"}
    if roles[0].role == "general_advisor" and name in answers_students:
        pytest.skip("a general advisor's own work")
    answer = change(client_of(person("other", *roles)))
    refused_by_the_page(answer)
    assert not saved()


@pytest.mark.parametrize(
    "spec, made",
    [
        (role("superuser"), True),
        (role("head", college()), False),
        (role("head", department("IS")), False),
    ],
    ids=["superuser", "head of the college", "head of IS"],
)
def test_an_empty_timetable_without_a_side_is_made_by_who_covers_everything(spec, made):
    """It names no programme and no side yet, so it is in nobody's department."""
    body = {"academic_year": YEAR, "term": TERM, "name": "New"}
    answer = post(client_of(person("maker", spec)), "tw_scenario_create", body)
    found = TimetableScenario.objects.filter(name="New").values_list("gender", "programs")
    if made:
        assert (answer.status_code, list(found)) == (201, [("", [])]), answer.content[:300]
    else:
        refused_by_the_page(answer)
        assert not found


#: What holds for men and women together takes a role for both sides.
BOTH_SIDES = {"weekly meetings", "the catalogue of electives"}


def _feedback():
    return TimetableFeedback.objects.create(
        student_id=MAN, academic_year=YEAR, term=TERM, program_at_submission="IS"
    )


def _request():
    case = TimetableRequest.objects.create(
        student_id=MAN,
        academic_year=YEAR,
        term=TERM,
        program_at_submission="IS",
        held_kind="REGISTERED",
        forwarded_at=timezone.now(),
    )
    case.changes.create(position=1, kind="ADD", course_code="IS201", to_section="M1")
    return case


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize(
    "page, made, words",
    [
        ("staff_timetable_feedback_case", _feedback, scopy),
        ("staff_timetable_request", _request, request_copy),
    ],
)
def test_who_may_only_read_a_case_is_told_so_and_gets_no_button(page, made, words, language):
    address = reverse(page, args=[made().reference])
    pages = {}
    for name in ("vice_dean", "head"):
        client = client_of(person(name, role(name, college())))
        pages[name] = client.get(address, headers={"accept-language": language}).content.decode()
    told, save = words.refusal("VIEWS_ONLY", language), 'name="action"'
    assert (told in pages["vice_dean"], save in pages["vice_dean"]) == (True, False)
    assert (told in pages["head"], save in pages["head"]) == (False, True)


@pytest.mark.parametrize("name, why", [("head", "NO_DEPARTMENTS"), ("advisor", "NO_ADVISOR_ID")])
def test_who_sees_no_request_is_told_what_is_missing(name, why):
    """A head whose department has no programme left, and an advisor without an id."""
    empty = Department.objects.create(code="NEW", name="New", name_ar="جديد")
    spec = role("head", department(empty.code)) if name == "head" else role("advisor")
    page = client_of(person(name, spec)).get(reverse("staff_timetable_requests"))
    assert request_copy.strings("en")[f"empty_{why}"] in html.unescape(page.content.decode())


@pytest.mark.parametrize("place, answered", [("IS", 2), ("CS", 0)])
def test_many_cases_are_answered_at_once_in_ones_own_department_only(place, answered):
    cases = [_written_feedback("The hall is full"), _written_feedback("Too early", WOMAN)]
    picks = [f"{case.reference}@{case.version}" for case in cases]
    body = {"bulk": "answer", "template": next(iter(REPLY_TEMPLATES)), "pick": picks}
    head = client_of(person("head", role("head", department(place))))
    form(head, "staff_timetable_feedback_bulk", body)
    done = TimetableFeedback.objects.filter(messages__author_username="head")
    assert done.count() == answered


def test_an_advisor_has_not_the_powers_of_the_department_over_their_own_student():
    """Taking words out of a case is the department's."""
    Student.objects.filter(student_id=MAN).update(advisor_id="77")
    case = _written_feedback("My clinic is on Monday")
    address = reverse("staff_timetable_feedback_redact", args=[case.reference])
    asks = {"message": case.messages.get().pk}
    advisor = client_of(person("advisor", role("advisor"), advisor_id="77"))
    head = client_of(person("head", role("head", department("IS"))))
    assert (advisor.get(address, asks).status_code, head.get(address, asks).status_code) == (
        403,
        200,
    )


@pytest.mark.parametrize("place, found", [("IS", MAN), ("CS", None)])
def test_the_ai_adviser_answers_about_the_students_of_the_role_only(place, found):
    request = RequestFactory().get("/")
    request.user = person("head", role("head", department(place)))
    scope = AdvisorPrincipal.for_staff(request).as_scope()
    student_id, why = capabilities._resolve_scoped_student_id({"student_id": MAN}, scope)
    assert (student_id, bool(why)) == (found, found is None)


@pytest.mark.parametrize(
    "spec, alike",
    [
        (role("head", department("CS")), True),
        (role("vice_dean", college("M")), True),
        (role("advisor"), True),
        (role("vice_dean", college()), False),
    ],
    ids=["head of CS", "vice dean of the men", "advisor", "vice dean"],
)
def test_only_who_sees_everybody_is_told_that_a_student_number_is_unused(spec, alike):
    """Everybody else gets one answer for it and for a student who is not theirs."""
    request = RequestFactory().get("/")
    request.user = person("reader", spec, advisor_id="77")
    scope = AdvisorPrincipal.for_staff(request).as_scope()
    told = []
    for number in (WOMAN, 4469999):
        refused = require_student_scope(request, number)
        page = (refused.status_code, refused.content.decode()) if refused else (200, "")
        spoken = capabilities._resolve_scoped_student_id({"student_id": number}, scope)[1]
        told.append(str((*page, spoken)).replace(str(number), "N"))
    assert (told[0] == told[1]) is alike
    assert ("not found" in told[1]) is not alike


@each_change
def test_a_head_of_the_women_changes_nothing_of_the_men(name):
    change, saved = CHANGES[name]
    if "teacher" in name and "course" not in name:
        pytest.skip("a teacher has no side")
    answer = change(client_of(person("head.is.f", role("head", department("IS", "F")))))
    refused_by_the_page(answer)
    assert not saved()


@pytest.mark.parametrize("name", sorted(BOTH_SIDES))
def test_what_has_no_side_takes_a_role_for_men_and_women(name):
    change, saved = CHANGES[name]
    answer = change(client_of(person("men.only", role("head", department("IS", "M")))))
    refused_by_the_page(answer)
    assert not saved()


def test_weekly_meetings_are_for_both_whatever_a_change_says_of_a_side():
    """They are one value, so a change that names the men changes the women's weeks too."""
    men = client_of(person("men.only", role("head", department("IS", "M"))))
    refused_by_the_page(_set_weekly_meetings(men, side="M"))


@pytest.mark.parametrize(("side", "status"), [("M", 200), ("F", 403), ("", 403), (None, 403)])
def test_a_head_of_the_men_names_the_electives_of_the_men_alone(side, status):
    """Also where the request names no side: that would be both."""
    men = client_of(person("head.is.m", role("head", department("IS", "M"))))
    ElectiveCourse.objects.create(programme="IS", course_code="IS481", credit_hours=3)
    ProgrammeRequirement.objects.create(
        program="IS", course_code="IS1", type="Program Elective", credit_hours=3
    )
    body = {"academic_year": YEAR, "term": TERM, "programme": "IS"}
    body |= {"seen": version_now("IS", year=YEAR, term=TERM)}
    body |= {"mappings": [{"placeholder_code": "IS1", "course_code": "IS481"}]}
    answer = post(men, "elective_mapping_set", body if side is None else {**body, "section": side})
    assert answer.status_code == status, answer.content[:300]
    saved = TermElective.objects.values_list("side", flat=True)
    assert list(saved) == (["M"] if status == 200 else [])


@pytest.mark.parametrize(("side", "status"), [("M", 200), ("F", 403), ("", 403), (None, 403)])
def test_a_head_of_the_men_sets_the_seat_limits_of_the_men_alone(side, status):
    """Also where a change names no side, and where only one of two changes is the women's."""
    men = client_of(person("head.is.m", role("head", department("IS", "M"))))
    answer = _set_a_seat_limit(men, side=side)
    assert answer.status_code == status, answer.content[:300]
    both = [
        {"course_code": "IS201", "side": one, "max_capacity": 12}
        for one in dict.fromkeys(["M", side])
    ]
    answer = _preview_then_save(
        men, "section_plan_save_limits", {"programs": ["IS"], "changes": both}
    )
    assert answer.status_code == status, answer.content[:300]
    saved = SectionLimit.objects.values_list("side", "max_students")
    assert list(saved) == ([("M", 12)] if status == 200 else [])


@pytest.mark.parametrize(("side", "status"), [("M", 200), ("F", 403)])
@pytest.mark.parametrize("programs", ["IS", "IS,IS2", ""])
def test_a_head_of_the_men_reads_the_seat_limits_of_the_men_alone(side, status, programs):
    """Without a programme the list is of their own; on the women's side they have none."""
    men = client_of(person("head.is.m", role("head", department("IS", "M"))))
    ProgrammeRequirement.objects.create(program="CS", course_code="CS201", credit_hours=3)
    answer = men.get(reverse("section_plan_courses"), {"program": programs, "section": side})
    assert answer.status_code == status, answer.content[:300]
    if status == 200:
        assert "CS201" not in {row["course_code"] for row in answer.json()["courses"]}
    else:
        assert answer.json()["code"] == "OUTSIDE_AREA"


def test_without_a_programme_the_seat_limits_are_of_the_programmes_of_that_side():
    """One person for the men of one department and the women of another. IS201 is of both."""
    for code, course in (("IS", "IS301"), ("CS", "CS201")):
        ProgrammeRequirement.objects.create(program=code, course_code=course, credit_hours=3)
    client = client_of(person("two", role("head", department("IS", "M"), department("CS", "F"))))
    for side, course in (("M", "IS301"), ("F", "CS201")):
        answer = client.get(reverse("section_plan_courses"), {"section": side})
        assert answer.status_code == 200, answer.content[:300]
        assert {row["course_code"] for row in answer.json()["courses"]} == {"IS201", course}


@pytest.mark.parametrize(
    ("roles", "men", "women"),
    [
        ([role("head", department("IS", "M"), department("CS", "F"))], "IS,IS2", "CS,CS2"),
        ([role("head", department("CS"), department("IS", "M"))], "CS,CS2,IS,IS2", "CS,CS2"),
        ([role("vice_dean", college("M")), role("head", department("IS", "F"))], "", "IS,IS2"),
    ],
    ids=["men and women of two departments", "one whole and the men of one", "men of the college"],
)
def test_section_planning_asks_on_each_side_for_what_the_person_plans_there(roles, men, women):
    """What the page sends while no programme is typed; an empty text is every programme."""
    client = client_of(person("two", *roles))
    own = client.get(reverse("section_plan_page")).context["plan_access"]["programmes"]
    assert {side: ",".join(own[side]) for side in "MF"} == {"M": men, "F": women}
    for side in "MF":
        asked = {"program": ",".join(own[side]), "section": side}
        limits = client.get(reverse("section_plan_courses"), asked)
        plan = post(client, "section_plan_generate", {**asked, "year": YEAR, "semester": TERM})
        assert (limits.status_code, plan.status_code) == (200, 200), (side, limits.content[:300])


def test_on_a_side_where_they_plan_nobody_the_refusal_is_about_their_own_programmes():
    men = client_of(person("head.is.m", role("head", department("IS", "M"))))
    own = men.get(reverse("section_plan_page")).context["plan_access"]["programmes"]
    assert own == {"": ["IS", "IS2"], "M": ["IS", "IS2"], "F": ["IS", "IS2"]}
    asked = {"program": ",".join(own["F"]), "section": "F"}
    answer = men.get(reverse("section_plan_courses"), asked)
    assert (answer.status_code, answer.json()["code"]) == (403, "OUTSIDE_AREA")
    assert "IS and IS2 (women)" in answer.json()["error"]


def _old_general_advisor():
    user = User.objects.create_user(username="before")
    user.groups.add(Group.objects.get_or_create(name="GENERAL_ACADEMIC_ADVISOR")[0])
    return user


@pytest.mark.parametrize(
    ("who", "on", "sides"),
    [
        (lambda: person("both", role("head", department("IS"))), True, ["M", "F"]),
        (lambda: person("men", role("head", department("IS", "M"))), True, ["M"]),
        (lambda: person("women", role("head", department("IS", "F"))), True, ["F"]),
        (lambda: person("other", role("head", department("CS"))), True, []),
        (lambda: person("vice dean", role("vice_dean", college())), True, []),
        (keep_superuser, True, ["M", "F"]),
        # With the roles switched off the page offers both, and the save refuses by itself.
        (_old_general_advisor, False, ["M", "F"]),
    ],
    ids=["head", "head of the men", "head of the women", "another head", "vice dean", "superuser"]
    + ["roles off"],
)
def test_the_window_offers_to_change_the_lists_of_ones_own_role(settings, who, on, sides):
    for code in ("IS", "CS"):
        ProgrammeRequirement.objects.create(
            program=code, course_code=f"{code}1", type="Program Elective", credit_hours=3
        )
    user = who()
    settings.ACCESS_ROLES_ENABLED = on
    asked = {"academic_year": YEAR, "term": TERM, "programme": "IS"}
    answer = client_of(user).get(reverse("elective_mapping_list"), asked)
    assert (answer.status_code, answer.json()["programmes"]["IS"]) == (200, sides)


# ── Another department by a side door ────────────────────────────


@pytest.mark.parametrize("in_one_role", [True, False])
def test_a_timetable_of_two_programmes_takes_one_role_that_covers_both(in_one_role):
    """Half by one role and half by another is not the whole, also not at the door."""
    if in_one_role:
        roles = [role("head", programme("IS"), programme("IS2"))]
    else:
        roles = [role("head", programme("IS")), role("timetable_committee", programme("IS2"))]
    client, both = client_of(person("two", *roles)), timetable("Both", ["IS", "IS2"])
    placed = lesson(both)
    detail = client.get(reverse("tw_scenario_detail", args=[both.pk]))
    lock = post(client, "tw_placement_lock", {}, placed.pk)
    expected = 200 if in_one_role else 403
    assert (detail.status_code, lock.status_code) == (expected, expected), lock.content[:300]
    assert SectionPlacement.objects.get(pk=placed.pk).is_locked is in_one_role
    if not in_one_role:
        assert b"OUTSIDE_AREA" in detail.content and b"OUTSIDE_AREA" in lock.content


def test_a_seat_limit_for_every_programme_is_the_colleges():
    head = client_of(person("head.is", role("head", department("IS"))))
    refused_by_the_page(_set_a_seat_limit(head, all_programmes=True))
    assert not SectionLimit.objects.exists()


@pytest.mark.parametrize(
    "programs, gender",
    [(["CS"], "M"), (["IS", "CS"], "M"), ([], "M"), (["IS"], ""), (["ZZ"], "M")],
    ids=["another", "two departments", "none", "no side", "unknown"],
)
def test_a_new_timetable_names_programmes_of_the_persons_department(programs, gender):
    head = client_of(person("head.is", role("head", department("IS"))))
    body = {"academic_year": YEAR, "term": TERM, "name": "New"}
    answer = post(head, "tw_scenario_create", {**body, "programs": programs, "gender": gender})
    assert answer.status_code == 403
    assert not TimetableScenario.objects.filter(name="New").exists()


GENERATE = {"year": 1448, "semester": 1, "program": "IS", "scenario_name": "New"}


@pytest.mark.parametrize("key", ["section", "gender"])
def test_a_generated_timetable_holds_the_side_it_was_asked_for(key):
    """Both names of the side are read by the gate, so the page must read both too."""
    head = client_of(person("men.only", role("head", department("IS", "M"))))
    answer = post(head, "tw_generate_workspace", {**GENERATE, key: "M"})
    assert answer.status_code < 400, answer.content[:300]
    made = TimetableScenario.objects.get(name="New")
    assert made.gender == "M"
    assert not ScenarioStudentMap.objects.filter(student_id=WOMAN).exists()


@pytest.mark.parametrize(
    "side",
    [{}, {"gender": "F"}, {"section": "M", "gender": "F"}, {"section": "X", "gender": "M"}],
    ids=["none", "the other", "both", "unknown"],
)
def test_no_timetable_is_generated_for_a_side_outside_the_role(side):
    head = client_of(person("men.only", role("head", department("IS", "M"))))
    answer = post(head, "tw_generate_workspace", {**GENERATE, "defer_build": True, **side})
    assert answer.status_code == 403
    assert not TimetableScenario.objects.filter(name="New").exists()
    assert not ScenarioStudentMap.objects.exists()


def test_a_timetable_that_came_out_wider_than_the_role_is_not_kept(monkeypatch):
    """Whatever the request said, what was really made is looked at before it is saved."""
    real = timetable_workspace_views.generate_workspace_scenario

    def both_sides(**asked):
        return real(**{**asked, "section": None})

    monkeypatch.setattr(timetable_workspace_views, "generate_workspace_scenario", both_sides)
    head = client_of(person("men.only", role("head", department("IS", "M"))))
    answer = post(head, "tw_generate_workspace", {**GENERATE, "section": "M"})
    assert answer.status_code == 403
    assert not TimetableScenario.objects.filter(name="New").exists()
    assert not ScenarioStudentMap.objects.exists()


def test_a_board_of_another_programme_does_not_enter_a_timetable():
    head = client_of(person("head.two", role("head", department("IS"), department("CS"))))
    body = {"scenario_id": TimetableScenario.objects.get().pk, "label": "Term 9", "program": "CS"}
    answer = post(head, "tw_board_create", body)
    assert answer.status_code == 400
    assert answer.json()["error"]["code"] == "BOARD_OUTSIDE_TIMETABLE"
    assert DeliveryBoard.objects.count() == 1


def test_a_section_of_another_timetable_is_not_placed_through_an_own_board():
    """The board is the head's; the section named in the body is not."""
    theirs = lesson(timetable("CS men", ["CS"]), "CS111").term_section
    board = DeliveryBoard.objects.get(scenario__name="IS men")
    body = {"board_id": board.pk, "term_section_id": theirs.pk, "day": "MON"}
    head = client_of(person("head.is", role("head", department("IS"))))
    answer = post(head, "tw_placement_create", {**body, "start_time": "10:00", "end_time": "10:50"})
    assert answer.status_code == 403
    assert SectionPlacement.objects.count() == 2


def test_a_teacher_is_not_taken_out_of_another_department():
    """A shared teacher stays the other department's too."""
    teacher = Instructor.objects.create(
        full_name="Dr Both", normalised_name="dr both", department="IS,CS"
    )
    head = client_of(person("head.is", role("head", department("IS"))))
    post(head, "instructors_update", {"id": teacher.pk, "department": "IS"})
    teacher.refresh_from_db()
    assert {code.strip() for code in teacher.department.split(",")} == {"IS", "CS"}


@pytest.mark.parametrize("one_role", [False, True])
def test_a_teacher_moves_between_departments_that_one_role_covers(one_role):
    teacher = Instructor.objects.create(full_name="Dr Is", normalised_name="dr is", department="IS")
    first, second = department("IS"), department("CS")
    apart = (role("head", first), role("timetable_committee", second))
    roles = (role("head", first, second),) if one_role else apart
    client = client_of(person("moves", *roles))
    answer = post(client, "instructors_update", {"id": teacher.pk, "department": "CS"})
    teacher.refresh_from_db()
    assert (answer.status_code, teacher.department) == ((200, "CS") if one_role else (403, "IS"))


# ── A role that ends while the change is on its way ──────────────


@pytest.mark.parametrize("ended", [False, True])
def test_a_planner_job_changes_nothing_once_its_person_lost_the_role(ended, monkeypatch):
    member = person("head.is", role("head", department("IS")))
    job = PlannerJob.objects.create(
        id=uuid.uuid4(),
        scenario=TimetableScenario.objects.get(),
        submitted_by=member,
        mode=PlannerJob.MODE_FULL_REBUILD,
    )
    monkeypatch.setattr(planner_job_runner, "_execute_engine", lambda job, report: {"ok": True})
    if ended:
        writer.set_roles(ACTOR, member.pk, ())
    planner_job_runner._run_planner_job(job.pk)
    job.refresh_from_db()
    # A full rebuild clears the timetable first: the class is gone when it was published.
    assert (job.status, SectionPlacement.objects.exists()) == (
        ("failed", True) if ended else ("succeeded", False)
    )


@pytest.mark.parametrize("ended", [False, True])
def test_a_repair_job_gives_no_result_once_its_person_lost_the_role(ended, monkeypatch):
    member = person("head.is", role("head", department("IS")))
    job = TimetableRepairJob.objects.create(
        kind=TimetableRepairJob.KIND_ANALYSIS,
        scenario=TimetableScenario.objects.get(),
        submitted_by=member,
        request_signature="one",
    )
    monkeypatch.setattr(repair_jobs, "_execute_repair_job_payload", lambda job: {"found": 1})
    if ended:
        writer.set_roles(ACTOR, member.pk, ())
    done = repair_jobs.run_repair_job(job.pk)
    assert (done.status, bool(done.result_json)) == (
        ("failed", False) if ended else ("succeeded", True)
    )


@each_change
def test_a_role_taken_away_before_the_save_saves_nothing(name, monkeypatch):
    """The page has let the person in; their role ends before the first row is written."""
    change, saved = CHANGES[name]
    user = person("head.is", role("head", department("IS")))
    client = client_of(user)
    decide = WriteGuard._decide

    def ended_first(self, using):
        monkeypatch.setattr(WriteGuard, "_decide", decide)
        self._checking = True
        writer.set_roles(ACTOR, user.pk, [])
        self._checking = False
        return decide(self, using)

    monkeypatch.setattr(WriteGuard, "_decide", ended_first)
    answer = change(client)
    assert answer.status_code == 403, answer.content[:300]
    # Refused before the first row, inside the test's own transaction.
    connection.set_rollback(False)
    assert not saved()


@each_change
def test_an_area_made_smaller_before_the_save_saves_nothing(name, monkeypatch):
    change, saved = CHANGES[name]
    user = person("head", role("head", department("IS"), department("CS")))
    client = client_of(user)
    decide = WriteGuard._decide

    def narrowed_first(self, using):
        monkeypatch.setattr(WriteGuard, "_decide", decide)
        self._checking = True
        writer.set_roles(ACTOR, user.pk, [role("head", programme("CS"))])
        self._checking = False
        return decide(self, using)

    monkeypatch.setattr(WriteGuard, "_decide", narrowed_first)
    answer = change(client)
    assert answer.status_code == 403, answer.content[:300]
    # Refused before the first row, inside the test's own transaction.
    connection.set_rollback(False)
    assert not saved()


def saves_after(user: User, address: str, meanwhile: Callable[[], object]) -> bool:
    """Whether a page at this address still saves once ``meanwhile`` happened in it."""
    request = RequestFactory().post(address)
    request.user, request.resolver_match = user, resolve(address)

    def page(asked):
        assert gate.process_view(asked, page, (), asked.resolver_match.kwargs) is None
        meanwhile()
        try:
            with transaction.atomic():
                Instructor.objects.create(full_name="After", normalised_name="after")
        except AccessRevoked:
            pass  # the gate answers by itself
        return HttpResponse("done")

    gate = AccessMiddleware(page)
    status = gate(request).status_code
    saved = Instructor.objects.filter(full_name="After").exists()
    assert status == (200 if saved else 403)
    return saved


@pytest.mark.parametrize("role_ends", [False, True])
def test_what_a_request_deleted_is_judged_by_what_it_covered(role_ends):
    """Its later saves still belong to the timetable that is gone, and to its head."""
    head, gone = person("head.is", role("head", department("IS"))), timetable("Gone", ["IS"])

    def meanwhile():
        with transaction.atomic():
            TimetableScenario.objects.filter(pk=gone.pk).delete()
        if role_ends:
            RoleAssignment.objects.filter(user=head).update(ended_at=timezone.now())

    address = reverse("tw_scenario_publish", args=[gone.pk])
    assert saves_after(head, address, meanwhile) is not role_ends
    assert not TimetableScenario.objects.filter(pk=gone.pk).exists()


def test_a_page_that_forgot_to_ask_whose_work_it_is_saves_nothing():
    """The table leaves the area to the page; one that checks nothing is stopped."""
    head = person("head", role("head", college()))
    assert not saves_after(head, reverse("section_plan_save_limits"), lambda: None)


@pytest.mark.parametrize("loses_it", [False, True])
def test_what_has_no_area_is_asked_again_by_its_ability(loses_it):
    """The college's settings: whoever is only a head by now does not save them."""
    user = person("both", role("superuser"), role("head", college()))

    def meanwhile():
        if loses_it:
            held = RoleAssignment.objects.filter(user=user, role="superuser")
            assert held.update(ended_at=timezone.now()) == 1

    assert saves_after(user, reverse("registration_day"), meanwhile) is not loses_it


@pytest.mark.parametrize(
    "sql, changes",
    [
        ('INSERT INTO "core_student" ("name") VALUES (%s)', True),
        ('INSERT OR IGNORE INTO "core_student" ("name") VALUES (%s)', True),
        ('  /* a note */ UPDATE "core_student" SET "name" = %s', True),
        ('DELETE FROM "core_student"', True),
        ('TRUNCATE TABLE "core_student"', True),
        ("COPY core_student FROM STDIN", True),
        ('WITH old AS (SELECT 1) UPDATE "core_student" SET "name" = %s', True),
        ('WITH gone AS (DELETE FROM "core_student" RETURNING 1) SELECT * FROM gone', True),
        ('WITH old AS (SELECT 1) SELECT "updated_at" FROM old', False),
        ('SELECT "core_student"."name" FROM "core_student" FOR UPDATE', False),
        ('INSERT INTO "core_audit_log" ("action") VALUES (%s)', False),
        ('UPDATE "django_session" SET "session_data" = %s', False),
    ],
)
def test_the_write_guard_knows_a_change_when_it_sees_one(sql, changes):
    assert WriteGuard._is_change(sql) is changes


def test_each_later_transaction_of_one_request_asks_again(monkeypatch):
    """Many courses in one request: each is a transaction of the same decorated function."""
    _bulk_with_the_role_ended_after_the_first(monkeypatch)


@pytest.mark.django_db(transaction=True)
def test_the_same_with_transactions_that_really_end(monkeypatch):
    _bulk_with_the_role_ended_after_the_first(monkeypatch)


def _bulk_with_the_role_ended_after_the_first(monkeypatch) -> None:
    codes = ["IS201", "IS202", "IS203"]
    for code in codes[1:]:
        ProgrammeRequirement.objects.create(
            program="IS", course_code=code, course_name=code, programme_term=3, credit_hours=3
        )
    user = person("head.is", role("head", department("IS")))
    real, done = instructor_views.set_course_instructors, []

    def then_the_role_ends(program, code, *rest):
        found = real(program, code, *rest)
        done.append(code)
        if len(done) == 1:
            WriteGuard._is_change, kept = staticmethod(lambda sql: False), WriteGuard._is_change
            writer.set_roles(ACTOR, user.pk, [])
            WriteGuard._is_change = staticmethod(kept)
        return found

    monkeypatch.setattr(instructor_views, "set_course_instructors", then_the_role_ends)
    body = {"program": "IS", "section": "M", "course_codes": codes}
    answer = post(
        client_of(user),
        "course_assignment_bulk",
        {**body, "instructor_id": Instructor.objects.get().pk},
    )
    assert answer.status_code == 403
    if connection.in_atomic_block:
        connection.set_rollback(False)
    assert done == ["IS201"]
    assert list(CourseInstructor.objects.values_list("course_code", flat=True)) == ["IS201"]
