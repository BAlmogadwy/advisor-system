"""The two repairs of the list of people: "same person" and "not the same person".

Whatever one of the two had, the one that stays has afterwards, and nothing keeps the number
of a record that is gone. A preview changes nothing. All names here are invented.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from itertools import combinations, product
from typing import Any
from uuid import uuid4

import pytest
from django.apps import apps
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from core.models import (
    AcademicAdvisor,
    AdvisorConversation,
    AdvisorEscalation,
    AdvisorMessage,
    AuditLog,
    CourseInstructor,
    Instructor,
    InstructorTimeRule,
    Person,
    PlannerJob,
    RoleAssignment,
    SectionInstructor,
    Student,
    TermSection,
    TermSectionMeeting,
    TimetableFeedback,
    TimetableRequest,
    UserScope,
)
from core.services import people_names, people_repair
from core.services.access import people, writer
from core.services.access.resolver import today
from core.services.access.writer import RoleChangeRefused
from core.services.people_names import ACCOUNT, ADVISOR, TEACHER, Incoming
from core.services.people_repair import BOTH, GOES, STAYS
from scheduler.models import SchedulerPlacement, SchedulerPlan
from tests.access_kit import ACTOR, department, keep_superuser, person, role, timetable
from tests.section_terms import term_of
from whatsapp_gateway.models import WhatsAppOtpChallenge, WhatsAppUserLink

pytestmark = pytest.mark.django_db

SAMI, SAMI_LONG = "Sami Alpha", "Sami Omar Alpha"
MONA = "Mona Beta"


@pytest.fixture(autouse=True)
def _on(settings):
    settings.ACCESS_ROLES_ENABLED = True
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    keep_superuser()


# ── People, written out ──────────────────────────────────────────


def entry(name: str, source: str = "college_page") -> Person:
    return people_names.new_person(name, source=source)


def advisor(number: str, name: str, *, of: Person | None = None, **values: str) -> Person:
    values = {"email": f"{number}@x.test", "department": "CS", **values}
    owner = of or entry(name, "portal")
    AcademicAdvisor.objects.create(advisor_id=number, full_name=name, person=owner, **values)
    return owner


def teacher(name: str, *sections: str, of: Person | None = None, **values: Any) -> Person:
    owner = of or entry(name)
    row = Instructor.objects.create(
        full_name=name,
        normalised_name=people_names.normalise_instructor(name),
        person=owner,
        **values,
    )
    for section in sections:
        SectionInstructor.objects.create(
            academic_year="1448", term="1", course_key="CS111", section=section, instructor=row
        )
    return owner


def account(username: str, *roles: Any, link: str = "", of: Person | None = None) -> User:
    """An account; with ``of`` it is that person's."""
    user = person(username, *roles, advisor_id=link)
    if of is not None:
        Person.objects.filter(user=user).update(user=None)
        Person.objects.filter(pk=of.pk).update(user=user)
        of.refresh_from_db()
    return user


def students(number: str, count: int, side: str = "M") -> None:
    first = Student.objects.count() + 1
    for one in range(first, first + count):
        Student.objects.create(
            student_id=one, name="A Student", program="CS", section=side, advisor_id=number
        )


def everything() -> dict[str, list[dict[str, Any]]]:
    """Every row of every table the two repairs could touch."""
    labels = ("core", "auth", "scheduler", "whatsapp_gateway")
    return {
        model._meta.label: list(model._default_manager.order_by("pk").values())
        for model in apps.get_models()
        if model._meta.app_label in labels
    }


def join(stays: Person, goes: Person, **options: Any) -> people_repair.Outcome:
    """The preview, which changes nothing, and then the yes to it."""
    before = everything()
    preview = people_repair.same(ACTOR, stays.pk, goes.pk, **options)
    assert everything() == before
    done = people_repair.same(
        ACTOR, stays.pk, goes.pk, **options, seen=preview.seen, confirmed=True
    )
    assert (done.lines, done.warnings) == (preview.lines, preview.warnings)
    assert not Person.objects.filter(pk=goes.pk).exists()
    return done


def split(one: Person, part: str, **names: str) -> tuple[Person, people_repair.Outcome]:
    """The preview and the yes; the new entry, and what was said."""
    choices = {people_names.name_key(name.replace("_", " ")): to for name, to in names.items()}
    before = everything()
    preview = people_repair.apart(ACTOR, one.pk, part, choices)
    assert everything() == before
    done = people_repair.apart(ACTOR, one.pk, part, choices, seen=preview.seen)
    assert done.lines == preview.lines
    one.refresh_from_db()
    return Person.objects.get(pk=done.made), done


def english(told: people_repair.Outcome) -> str:
    """What was said, without the marks around the names."""
    text = " ".join(one for one, _arabic in [*told.lines, *told.warnings])
    return text.replace(chr(0x2068), "").replace(chr(0x2069), "")


def spellings(one: Person) -> list[str]:
    return sorted(one.names.values_list("spelling", flat=True))


def refused(code: str, work, *args: Any, **options: Any) -> RoleChangeRefused:
    before = everything()
    with pytest.raises(RoleChangeRefused) as raised:
        work(ACTOR, *args, **options)
    assert raised.value.code == code
    assert everything() == before
    return raised.value


def last_audit(action: str) -> dict[str, Any]:
    return json.loads(AuditLog.objects.filter(action=action).latest("pk").details_json)


# ── The two lists name every place ───────────────────────────────


def test_no_table_with_an_advisors_or_a_teachers_number_is_forgotten():
    """A new column that speaks of an advisor or a teacher makes this fail: say there what
    happens to it. (A number inside JSON is not seen here. There is none.)"""
    elsewhere = {
        ("core.AcademicAdvisor", "advisor_id"),  # the record itself
        ("core.UserScope", "advisor_id"),  # the writer changes it
        ("core.TimetableFeedbackEvent", "actor_advisor_id"),  # what was, stays
        ("core.TermSectionMeeting", "instructor"),  # a name: _timetables_show
        ("core.AdvisorEscalation", "adviser_notes"),  # words
        ("core.TimetableScenario", "teachers_kept_at"),  # a time
        ("core.TimetableScenario", "teachers_kept_courses"),  # courses
        ("scheduler.SchedulerPlan", "instructor_days"),  # these three count
        ("scheduler.SchedulerPlan", "instructor_days_floor"),
        ("scheduler.SchedulerPlan", "instructor_idle_minutes"),
    }
    numbers, links = set(), set()
    for model in apps.get_models(include_auto_created=True):
        for column in model._meta.concrete_fields:
            at = (model._meta.label, column.attname)
            if column.is_relation:
                if column.related_model in (Person, Instructor, AcademicAdvisor):
                    links.add((column.related_model.__name__, *at))
            elif re.search(r"advis|instructor|teacher|lecturer|person", at[1]):
                numbers.add(at)
    assert numbers - elsewhere == {*people_repair.NUMBERS, people_repair.PLANS}
    assert elsewhere <= numbers
    taught = {
        ("Instructor", model._meta.label, "instructor_id") for model, _ in people_repair.TAUGHT
    }
    assert links == taught | {
        ("Person", "core.PersonName", "person_id"),
        ("Person", "core.AcademicAdvisor", "person_id"),
        ("Person", "core.Instructor", "person_id"),
    }


# ── The same person: two advisor records ─────────────────────────


def _with_the_number_everywhere(number: str) -> None:
    students(number, 2)
    talk = AdvisorConversation.objects.create(student_id=1)
    asked = AdvisorMessage.objects.create(conversation=talk, role="STUDENT", content="?")
    AdvisorEscalation.objects.create(
        conversation=talk,
        source_message=AdvisorMessage.objects.create(
            conversation=talk, role="ASSISTANT", in_reply_to=asked, content="!"
        ),
        student_id=1,
        reason_code="STUDENT_REQUESTED",
        generated_summary="?",
        evidence_snapshot={},
        assigned_adviser_id=number,
    )
    term = {"academic_year": "1448", "term": "1", "program_at_submission": "CS"}
    TimetableFeedback.objects.create(
        student_id=1,
        **term,
        handled_advisor_id=number,
        assigned_advisor_id=number,
        routed_advisor_id=number,
    )
    TimetableRequest.objects.create(
        student_id=1,
        **term,
        held_kind="REGISTERED",
        handled_advisor_id=number,
        routed_advisor_id=number,
    )
    WhatsAppUserLink.objects.create(wa_id="1", role="ADVISOR", advisor_id=number)
    WhatsAppOtpChallenge.objects.create(
        wa_id="1",
        university_id="1",
        resolved_role="ADVISOR",
        resolved_advisor_id=number,
        otp_hash="x",
        expires_at=timezone.now(),
    )


def test_whatever_had_the_removed_advisors_number_has_the_other_one():
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG, department="IS")
    _with_the_number_everywhere("9")
    students("7", 1)
    told = join(stays, goes)
    for table, column in people_repair.NUMBERS:
        rows = apps.get_model(table).objects
        assert not rows.filter(**{column: "9"}).exists(), (table, column)
        assert rows.filter(**{column: "7"}).exists(), (table, column)
    assert Student.objects.filter(advisor_id="7").count() == 3
    row = AcademicAdvisor.objects.get()
    assert (row.pk, row.full_name, row.department) == ("7", SAMI, "CS,IS")
    assert spellings(stays) == [SAMI, SAMI_LONG]
    said = english(told)
    assert f"{SAMI} and {SAMI_LONG} become one person with the name {SAMI}." in said
    assert f"Also known from now on: {SAMI_LONG}." in said
    assert "The advisor record no. 9 is removed. What it had goes to no. 7 " in said
    assert "(students: 2, requests and questions: 3)." in said
    assert "This cannot be taken back." in said


def test_a_name_that_only_a_removed_record_had_stays_known():
    """Not everything that writes a record tells the list of its name."""
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    for one in (stays, goes):
        teacher(one.name, of=one)
    AcademicAdvisor.objects.filter(pk="9").update(full_name="Name In The Portal")
    Instructor.objects.filter(person=goes).update(full_name="Name In Timetables")
    join(stays, goes)
    names = {SAMI, SAMI_LONG, "Name In The Portal", "Name In Timetables"}
    assert set(spellings(stays)) == names


def test_the_name_that_comes_in_again_finds_the_one_that_stays():
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    join(stays, goes)
    settled = people_names.settle([Incoming(SAMI_LONG)], ADVISOR, source="portal")
    assert [one.pk for one in settled.people.values()] == [stays.pk]
    assert Person.objects.filter(names__spelling=SAMI_LONG).count() == 1


@pytest.mark.parametrize(
    ("own", "other", "left"),
    [
        ("advisor7@placeholder.local", "sami@x.test", "sami@x.test"),
        ("own@x.test", "sami@x.test", "own@x.test"),
        ("advisor7@placeholder.local", "advisor9@placeholder.local", "advisor7@placeholder.local"),
    ],
)
def test_a_real_address_is_kept_before_a_made_up_one(own, other, left):
    stays, goes = advisor("7", SAMI, email=own), advisor("9", SAMI_LONG, email=other)
    join(stays, goes)
    assert AcademicAdvisor.objects.get().email == left


def test_an_account_that_saw_those_students_still_sees_them():
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    helper = account("helper", role("advisor"), link="9")
    Person.objects.filter(user=helper).update(user=None)
    opened = UserScope.objects.get(user=helper).access_version
    told = join(stays, goes)
    now = UserScope.objects.get(user=helper)
    # A page of this account that is open would save the old number again.
    assert (now.advisor_id, now.access_version) == ("7", opened + 1)
    assert "Linked to no. 7 instead of 9: helper." in english(told)
    assert last_audit("access.roles") == {"username": "helper", "advisor_link": ["9", "7"]}
    # It is nobody's, so it is theirs.
    stays.refresh_from_db()
    assert stays.user == helper


@pytest.mark.parametrize("advises", [False, True])
def test_a_deputy_who_saw_those_students_stays_somebody_else(advises):
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    mona = advisor("5", MONA) if advises else entry(MONA, ACCOUNT)
    deputy = account("mona", role("advisor"), link="9", of=mona)
    told = join(stays, goes)
    assert UserScope.objects.get(user=deputy).advisor_id == "7"
    assert "Linked to no. 7 instead of 9: mona." in english(told)
    for one in (stays, mona):
        one.refresh_from_db()
    assert (stays.user, mona.user) == (None, deputy)
    assert not stays.names.filter(spelling=MONA).exists()


# ── The same person: two teacher records ─────────────────────────


def _lesson(owned: TermSection, name: str, day: str = "SUN", start: str = "08:00") -> None:
    end = f"{int(start[:2])}:50".zfill(5)
    TermSectionMeeting.objects.create(
        term_section=owned, day=day, start_time=start, end_time=end, instructor=name
    )


def _section(course: str, section: str, scenario: Any = None) -> TermSection:
    return TermSection.objects.create(
        scenario=scenario,
        course_key=course,
        course_code=course[:2],
        course_number=course[2:],
        section=section,
        **term_of(scenario),
    )


def test_all_that_the_removed_teacher_had_is_the_others():
    stays, goes = teacher(SAMI, "M1"), teacher(SAMI_LONG, "M2")
    keeps, leaves = stays.teacher, goes.teacher
    board = timetable("Draft", ["CS"])
    SectionInstructor.objects.create(
        scenario=board, course_key="CS111", section="S1", instructor=leaves, source="engine"
    )
    CourseInstructor.objects.create(
        program="CS", course_code="CS111", section="M", instructor=leaves
    )
    InstructorTimeRule.objects.create(
        instructor=leaves, kind="unavailable", day_mask=1, start_minute=0, end_minute=600
    )
    _lesson(_section("CS111", "S1", board), SAMI_LONG)
    plan = SchedulerPlan.objects.create(
        academic_year="1448",
        term=1,
        gender="M",
        programs="CS",
        snapshot_fingerprint="",
        rulebook_fingerprint="",
        config_fingerprint="",
        solver_status="",
        expected_clashes=0,
    )
    SchedulerPlacement.objects.create(
        plan=plan, meeting_index=1, start_minute=480, end_minute=530, instructor_id=leaves.pk
    )
    old = timezone.now() - timedelta(days=30)
    SectionInstructor.objects.update(updated_at=old)
    told = join(stays, goes)
    assert not Instructor.objects.filter(pk=leaves.pk).exists()
    held = SectionInstructor.objects.filter(instructor=keeps)
    assert sorted(held.values_list("section", flat=True)) == ["M1", "M2", "S1"]
    assert list(held.filter(updated_at=old).values_list("section", flat=True)) == ["M1"]
    assert CourseInstructor.objects.get().instructor_id == keeps.pk
    assert InstructorTimeRule.objects.get().instructor_id == keeps.pk
    assert TermSectionMeeting.objects.get().instructor == SAMI
    assert SchedulerPlacement.objects.get().instructor_id == keeps.pk
    said = english(told)
    assert f"The teacher record {SAMI_LONG} is removed. What it had goes to {SAMI} " in said
    assert (
        "(real sections: 1, sections in saved timetables: 1, courses: 1, rules about times: 1, "
        "names in timetables: 1)." in said
    )


@pytest.mark.parametrize(("role_goes", "role_stays"), [("primary", "co"), ("co", "primary")])
def test_a_section_that_both_teach_keeps_its_main_teacher(role_goes, role_stays):
    stays, goes = teacher(SAMI), teacher(SAMI_LONG)
    for one, part in ((goes, role_goes), (stays, role_stays)):
        SectionInstructor.objects.create(
            academic_year="1448",
            term="1",
            course_key="CS111",
            section="M1",
            instructor=one.teacher,
            role=part,
        )
        CourseInstructor.objects.create(
            program="CS", course_code="CS111", section="M", instructor=one.teacher, role=part
        )
        InstructorTimeRule.objects.create(
            instructor=one.teacher, kind="unavailable", day_mask=1, start_minute=0, end_minute=600
        )
    join(stays, goes)
    for model in (SectionInstructor, CourseInstructor):
        row = model.objects.get()
        assert (row.instructor_id, row.role) == (stays.teacher.pk, "primary")
    assert InstructorTimeRule.objects.get().instructor_id == stays.teacher.pk
    # What was removed is written down.
    taught = last_audit("people.same")["teacher"]["taught"]
    assert [len(taught[one]["removed"]) for one in sorted(taught)] == [1, 1, 1]


def test_one_class_that_named_both_teachers_names_one():
    stays, goes = teacher(SAMI), teacher(SAMI_LONG)
    owned = _section("CS111", "S1", timetable("Draft", ["CS"]))
    _lesson(owned, SAMI)
    _lesson(owned, SAMI_LONG)
    _lesson(owned, SAMI_LONG, day="MON")
    _lesson(owned, SAMI_LONG.upper(), day="MON")
    _lesson(owned, "Somebody Else", day="TUE")
    join(stays, goes)
    rows = TermSectionMeeting.objects.order_by("day").values_list("day", "instructor")
    assert list(rows) == [("MON", SAMI), ("SUN", SAMI), ("TUE", "Somebody Else")]


def test_what_is_missing_on_the_teacher_record_that_stays_comes_from_the_other():
    stays = teacher(SAMI, email="own@x.test", department="CS", is_active=False)
    goes = teacher(
        SAMI_LONG,
        email="other@x.test",
        employee_no="55",
        full_name_ar="سامي",
        department="IS;CS",
        max_weekly_hours=0,
    )
    join(stays, goes)
    row = Instructor.objects.get()
    assert (row.full_name, row.email, row.employee_no) == (SAMI, "own@x.test", "55")
    assert (row.full_name_ar, row.department, row.max_weekly_hours) == ("سامي", "CS,IS", 0)
    assert row.is_active


@pytest.mark.parametrize("status", [PlannerJob.STATUS_QUEUED, PlannerJob.STATUS_RUNNING])
def test_two_teachers_are_not_joined_while_a_timetable_is_calculated(status):
    stays, goes = teacher(SAMI), teacher(SAMI_LONG)
    board = timetable("Draft", ["CS"])
    job = PlannerJob.objects.create(id=uuid4(), scenario=board, mode="full_rebuild", status=status)
    refused("PLANNER_BUSY", people_repair.same, stays.pk, goes.pk)
    # An advisor and a teacher can be: no timetable reads that.
    join(advisor("7", MONA), goes)
    # One that stopped with its server long ago does not block for ever.
    another = teacher(SAMI_LONG + " Two")
    PlannerJob.objects.filter(pk=job.pk).update(submitted_at=timezone.now() - timedelta(days=2))
    people_repair.same(ACTOR, stays.pk, another.pk)


def test_what_speaks_against_one_person_is_said_first():
    stays, goes = teacher(SAMI, "M1", "M3"), teacher(SAMI_LONG, "F2", "F3")
    for section, start in (("M1", "08:00"), ("M3", "10:00"), ("F2", "08:30"), ("F3", "11:00")):
        _lesson(_section("CS111", section), "", start=start)
    told = join(stays, goes)
    warned = english(people_repair.Outcome(warnings=told.warnings))
    assert "CS111 M1 and CS111 F2 are at the same time" in warned
    assert "one of the two has only men, the other only women" in warned


def test_nothing_speaks_against_two_that_fit():
    stays, goes = teacher(SAMI, "M1"), teacher(SAMI_LONG, "M2")
    for section, start in (("M1", "08:00"), ("M2", "09:00")):
        _lesson(_section("CS111", section), "", start=start)
    assert [one for one, _ in join(stays, goes).warnings] == ["This cannot be taken back."]


# ── The same person: one record each, and the accounts ───────────


def test_a_teacher_and_an_advisor_become_one_person_and_that_can_be_taken_back():
    stays, goes = advisor("7", SAMI), teacher(SAMI_LONG, "M1")
    Person.objects.filter(pk=goes.pk).update(name_en="Sami O. Alpha")
    number = goes.teacher.pk
    told = join(stays, goes)
    stays.refresh_from_db()
    assert (stays.teacher.pk, stays.advisor.pk, stays.name) == (number, "7", SAMI)
    assert stays.name_en == "Sami O. Alpha"
    assert told.warnings == []
    assert [one.source for one in stays.names.order_by("pk")] == ["portal", "college_page"]


def test_an_account_and_the_advisor_it_did_not_know():
    stays = entry(SAMI, "account")
    user = account("sami", role("advisor"), of=stays)
    goes = advisor("7", SAMI_LONG)
    told = join(stays, goes)
    stays.refresh_from_db()
    assert (stays.user_id, stays.advisor.pk) == (user.pk, "7")
    assert UserScope.objects.get(user=user).advisor_id == "7"
    assert "sami is linked to advisor no. 7." in english(told)
    assert told.warnings == [("This cannot be taken back.", "لا يمكن التراجع عن هذا.")]
    assert (told.accounts, told.account, told.needs_password) == ((), None, False)


def test_an_account_without_the_advisor_role_is_linked_and_that_is_said():
    goes = entry(SAMI, "account")
    user = account("sami", role("head", department("CS")), of=goes)
    stays = advisor("7", SAMI_LONG)
    told = join(stays, goes)
    assert UserScope.objects.get(user=user).advisor_id == "7"
    assert Person.objects.get().user_id == user.pk
    said = english(told)
    assert "The account sami belongs to this person from now on." in said
    assert "sami does not have the role Advisor, so it does not show the students yet." in said


def test_an_account_that_sees_somebody_elses_students_is_not_taken_from_them():
    advisor("5", MONA)
    stays, goes = entry(SAMI, "account"), advisor("7", SAMI_LONG)
    user = account("sami", role("advisor"), link="5", of=stays)
    refused("LINKED_ELSEWHERE", people_repair.same, stays.pk, goes.pk)
    # A number that nobody has any more is no reason to stop.
    UserScope.objects.filter(user=user).update(advisor_id="404")
    join(stays, goes)
    assert UserScope.objects.get(user=user).advisor_id == "7"


def _both_sign_in(*other_roles: Any) -> tuple[Person, User, Person, User]:
    """The one that stays has an account for the timetables; the other advises."""
    stays, goes = teacher(SAMI), advisor("7", SAMI_LONG)
    first = account("sami", role("head", department("CS")), of=stays)
    second = account("s.alpha", role("advisor"), *other_roles, link="7", of=goes)
    return stays, first, goes, second


def test_where_both_sign_in_one_account_stays_and_can_do_what_the_other_advised():
    stays, first, goes, second = _both_sign_in(role("superuser"))
    told = join(stays, goes)
    assert (told.accounts, told.account) == ((first.pk, second.pk), first.pk)
    assert told.needs_password
    stays.refresh_from_db()
    assert (stays.user_id, stays.advisor.pk) == (first.pk, "7")
    assert sorted(one.role for one in writer.specs_of(first.pk)) == ["advisor", "head"]
    assert UserScope.objects.get(user=first).advisor_id == "7"
    second.refresh_from_db()
    assert not second.is_active
    assert UserScope.objects.get(user=second).advisor_id == ""
    said = english(told)
    assert "sami gets the role Advisor and is linked to advisor no. 7." in said
    assert "The account s.alpha is switched off. sami stays." in said
    # Its other roles do not go along by themselves.
    assert "s.alpha also had: Superuser" in said


def test_two_advisors_who_both_sign_in():
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    account("sami", role("advisor"), link="7", of=stays)
    second = account("s.alpha", role("advisor"), link="9", of=goes)
    said = english(join(stays, goes))
    assert "The account s.alpha is switched off. sami stays." in said
    assert "s.alpha also had" not in said
    # Not first linked to the number that stays: it is switched off.
    assert "Linked to" not in said
    assert UserScope.objects.get(user=second).advisor_id == ""


@pytest.mark.parametrize("number", ["5", "99", ""])
def test_an_advisor_role_for_somebody_elses_students_does_not_go_along(number):
    advisor("5", MONA)
    stays, goes = advisor("7", SAMI), entry(SAMI_LONG)
    first = account("sami", role("head", department("CS")), of=stays)
    second = account("s.alpha", role("advisor"), link=number, of=goes)
    said = english(join(stays, goes))
    assert [one.role for one in writer.specs_of(first.pk)] == ["head"]
    assert "sami does not have the role Advisor" in said
    assert UserScope.objects.get(user=second).advisor_id == ""
    somebodys = number == "5"  # nobody has the other number
    assert ("s.alpha was linked to advisor no. 5, who is somebody else" in said) is somebodys
    assert ("who is somebody else" in said) is somebodys
    assert ("s.alpha also had: Advisor." in said) is not somebodys


def test_other_accounts_that_get_the_students_are_named():
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    account("sami", role("advisor"), link="7", of=stays)
    account("s.alpha", role("advisor"), link="9", of=goes)
    account("office", role("advisor"), link="7")
    account("office.9", role("advisor"), link="9")
    account("sees.nobody", role("head", department("CS")), link="7")
    off = account("off", role("advisor"), link="7")
    User.objects.filter(pk=off.pk).update(is_active=False)
    said = english(join(stays, goes))
    assert "Other accounts linked to no. 7, which get these students too: office." in said
    assert "Linked to no. 7 instead of 9: office.9." in said


@pytest.mark.parametrize(
    ("own", "other", "told"),
    [(2, None, True), (2, 5, True), (2, 2, False), (5, 2, False), (None, 2, False)],
)
def test_an_advisor_role_that_ends_sooner_than_the_others_is_told(own, other, told):
    def until(days: int | None) -> Any:
        return role("advisor", ends_on=days and today() + timedelta(days=days))

    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    first = account("sami", until(own), link="7", of=stays)
    account("s.alpha", until(other), link="9", of=goes)
    said = english(join(stays, goes))
    ends = today() + timedelta(days=2)
    assert (f"The role Advisor of sami ends on {ends}. The other account had" in said) is told
    assert [one.ends_on for one in writer.specs_of(first.pk)] == [until(own).ends_on]


def test_the_other_account_can_be_the_one_that_stays():
    stays, first, goes, second = _both_sign_in()
    told = join(stays, goes, account=second.pk)
    stays.refresh_from_db()
    assert (stays.user_id, told.account) == (second.pk, second.pk)
    assert UserScope.objects.get(user=second).advisor_id == "7"
    first.refresh_from_db()
    assert not first.is_active
    assert "sami also had: Head of department: " in english(told)
    assert not told.needs_password


def test_which_account_is_proposed():
    """The open person's, unless it cannot stay, is off already or the other is one's own."""
    stays, first, goes, second = _both_sign_in()

    def proposed(user_id: int | None = None) -> int | None:
        actor = writer.Actor(user_id, "x", "SYSTEM", "tests", "TEST")
        return people_repair.same(actor, stays.pk, goes.pk).account

    assert proposed() == first.pk
    assert proposed(second.pk) == second.pk
    User.objects.filter(pk=first.pk).update(is_active=False)
    assert proposed() == second.pk
    assert proposed(first.pk) == first.pk
    User.objects.filter(pk=second.pk).update(is_active=False)
    assert proposed() == first.pk
    # Linked to somebody else's number, it would only be refused.
    advisor("5", MONA)
    UserScope.objects.filter(user=first).update(advisor_id="5")
    User.objects.filter(pk=first.pk).update(is_active=True)
    assert proposed() == second.pk


def test_an_account_that_is_off_already_is_not_switched_off_again():
    stays, first, goes, second = _both_sign_in()
    User.objects.filter(pk=second.pk).update(is_active=False)
    said = english(join(stays, goes))
    assert "The account s.alpha is switched off already. sami stays." in said
    assert "switched off too" not in said
    assert UserScope.objects.get(user=second).advisor_id == ""
    assert User.objects.get(pk=first.pk).is_active


def test_it_is_said_when_the_account_that_stays_is_off():
    stays, first, goes, second = _both_sign_in()
    User.objects.filter(pk=second.pk).update(is_active=False)
    choices = people.account_choices([first.pk, second.pk], arabic=False)
    assert [one["is"] for one in choices] == [
        ["Head of department: CS department"],
        ["Advisor", "switched off"],
    ]
    said = english(join(stays, goes, account=second.pk))
    assert "The account sami is switched off. s.alpha stays." in said
    assert "s.alpha is switched off too, so this person cannot sign in." in said


def test_it_is_said_when_both_accounts_were_off():
    stays, first, goes, second = _both_sign_in()
    User.objects.filter(pk__in=[first.pk, second.pk]).update(is_active=False)
    said = english(join(stays, goes))
    assert "The account s.alpha is switched off already. sami stays." in said
    assert "sami is switched off too, so this person cannot sign in." in said


def test_a_superusers_account_goes_only_with_the_password():
    stays, _first, goes, _second = _both_sign_in(role("superuser"))
    seen = people_repair.same(ACTOR, stays.pk, goes.pk).seen
    me = writer.Actor(keep_superuser().pk, "the-superuser", "SUPERUSER", "tests", "TEST")
    before = everything()
    with pytest.raises(RoleChangeRefused) as raised:
        people_repair.same(me, stays.pk, goes.pk, seen=seen)
    assert raised.value.code == "PASSWORD_NEEDED"
    assert everything() == before
    people_repair.same(me, stays.pk, goes.pk, seen=seen, confirmed=True)


def test_an_account_of_neither_cannot_be_chosen():
    stays, _first, goes, _second = _both_sign_in()
    stranger = account("stranger")
    refused("ACCOUNT_UNKNOWN", people_repair.same, stays.pk, goes.pk, account=stranger.pk)


# ── What cannot be taken back ────────────────────────────────────


KINDS = [set(some) for size in range(4) for some in combinations((ADVISOR, TEACHER, ACCOUNT), size)]


def _made_of(kinds: set[str], number: str) -> Person:
    one = entry(f"Person {number}", ACCOUNT if kinds == {ACCOUNT} else "college_page")
    if ADVISOR in kinds:
        advisor(number, one.name, of=one)
    if TEACHER in kinds:
        teacher(one.name, of=one)
    if ACCOUNT in kinds:
        advises = ADVISOR in kinds
        has = role("advisor") if advises else role("head", department("CS"))
        account(f"user{number}", has, link=number if advises else "", of=one)
    return one


def _who_has_what() -> list[list[tuple[str, Any]]]:
    """The records of each entry: an advisor's, a teacher's, an account."""
    kinds = {ADVISOR: "advisor__pk", TEACHER: "teacher__pk", ACCOUNT: "user_id"}
    rows = Person.objects.exclude(user__username="the-superuser").values(*kinds.values())
    return sorted([(kind, row[at]) for kind, at in kinds.items() if row[at]] for row in rows)


def test_what_cannot_be_taken_back_is_said():
    """Every pair of entries is joined, and then really taken apart again where that is offered."""
    wrong = []
    for first, second in product(KINDS, KINDS):
        with transaction.atomic():
            stays, goes = _made_of(first, "7"), _made_of(second, "9")
            before = _who_has_what()
            told = people_repair.same(ACTOR, stays.pk, goes.pk)
            people_repair.same(ACTOR, stays.pk, goes.pk, seen=told.seen, confirmed=True)
            stays.refresh_from_db()
            again = False
            for part in people_repair.parts(stays):
                with transaction.atomic():
                    preview = people_repair.apart(ACTOR, stays.pk, part, {})
                    people_repair.apart(ACTOR, stays.pk, part, {}, seen=preview.seen)
                    again |= _who_has_what() == before
                    transaction.set_rollback(True)
            if again == ("This cannot be taken back." in english(told)):
                wrong.append((first, second))
            transaction.set_rollback(True)
    assert not wrong


# ── What both repairs refuse ─────────────────────────────────────


def test_a_yes_to_something_else_than_what_was_shown_changes_nothing():
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    seen = people_repair.same(ACTOR, stays.pk, goes.pk).seen
    students("9", 1)
    refused("CHANGED_MEANWHILE", people_repair.same, stays.pk, goes.pk, seen=seen)
    refused("SAME_ENTRY", people_repair.same, stays.pk, stays.pk)
    refused("NOT_FOUND", people_repair.same, stays.pk, goes.pk + 100)
    refused("NOT_FOUND", people_repair.apart, goes.pk + 100, TEACHER, {})


def test_the_audit_row_tells_what_was_joined():
    stays, goes = advisor("7", SAMI), advisor("9", SAMI_LONG)
    students("9", 1)
    join(stays, goes)
    told = last_audit("people.same")
    assert (told["person"], told["joined"]) == (stays.pk, goes.pk)
    assert (told["name"], told["joined_name"], told["names"]) == (SAMI, SAMI_LONG, [SAMI_LONG])
    moved = told["sign_in"]["advisor"]
    assert (moved["from"], moved["to"]) == ("9", "7")
    assert moved["moved"] == {"core.Student.advisor_id": ["1"]}
    assert moved["row"]["email"] == "9@x.test"
    assert AuditLog.objects.filter(action="people.same").count() == 1


# ── One entry is two people ──────────────────────────────────────


def _joined_by_name() -> Person:
    """An advisor and a teacher with one name, and one more spelling of the teacher."""
    one = advisor("7", SAMI)
    teacher(SAMI, "M1", of=one)
    people_names.add_spelling(one, SAMI_LONG, source="college_page")
    return one


def test_the_teacher_is_somebody_else():
    one = _joined_by_name()
    user = account("sami", role("advisor"), link="7", of=one)
    assert people_repair.parts(one) == [TEACHER]
    made, told = split(one, TEACHER)
    assert (one.advisor.pk, one.user_id, one.name) == ("7", user.pk, SAMI)
    assert not hasattr(one, "teacher")
    assert (made.teacher.full_name, made.user_id, made.created_from) == (SAMI, None, "apart")
    # The name on both records is a name of both; the college page's spelling goes along.
    assert (spellings(one), spellings(made)) == ([SAMI], [SAMI, SAMI_LONG])
    assert SectionInstructor.objects.get().instructor.person_id == made.pk
    said = english(told)
    assert f"{SAMI} stays here: Advisor no. 7 (" in said
    assert f"{SAMI} becomes a person of their own: Teacher (" in said
    record = last_audit("people.apart")
    assert (record["person"], record["made"], record["part"]) == (one.pk, made.pk, TEACHER)
    assert (record["names_gone"], record["names_of_both"]) == ([SAMI_LONG], [SAMI])


def test_after_that_every_file_finds_its_own_person():
    """The one name of both, too: a file of teachers means the teacher, the portal the advisor."""
    one = _joined_by_name()
    made, _told = split(one, TEACHER)
    for kind, name, who in (
        (TEACHER, SAMI, made),
        (TEACHER, SAMI_LONG, made),
        (ADVISOR, SAMI, one),
    ):
        (found,) = people_names.check([Incoming(name)], kind).values()
        assert (found.status, found.person_id) == (people_names.KNOWN, who.pk)


def test_a_name_can_stay_or_be_a_name_of_both():
    one = _joined_by_name()
    made, _told = split(one, TEACHER, Sami_Omar_Alpha=STAYS)
    assert (spellings(one), spellings(made)) == ([SAMI, SAMI_LONG], [SAMI])
    two = advisor("8", MONA)
    teacher("Mona Gamma", of=two)
    people_names.add_spelling(two, "Mona Gamma", source="teacher_screen")
    people_names.add_spelling(two, "M. Beta", source="portal")
    made, _told = split(two, TEACHER, M__Beta=GOES, **{"M. Beta": BOTH})
    assert spellings(two) == ["M. Beta", MONA]
    assert spellings(made) == ["M. Beta", "Mona Gamma"]


def test_the_name_on_a_record_goes_where_the_record_is_whatever_is_chosen():
    one = advisor("7", SAMI)
    teacher(SAMI_LONG, of=one)
    people_names.add_spelling(one, SAMI_LONG, source="college_page")
    made, _told = split(one, TEACHER, Sami_Alpha=GOES, Sami_Omar_Alpha=STAYS)
    came_from = {SAMI: "portal", SAMI_LONG: "college_page"}
    for person_now in (one, made):
        assert dict(person_now.names.values_list("spelling", "source")) == came_from


def test_where_the_choice_for_each_name_starts():
    one = advisor("7", SAMI)
    teacher(SAMI_LONG, of=one)
    for name, source in (
        (SAMI_LONG, "advisor_screen"),  # wherever it came from, it is on the teacher's record
        ("From The Portal", "portal"),
        ("From The College", "college_page"),
        ("Of The Account", "account"),
    ):
        people_names.add_spelling(one, name, source=source)
    assert list(people_repair.begins(one, TEACHER).values()) == [STAYS, GOES, STAYS, GOES, STAYS]
    Instructor.objects.update(full_name=SAMI)
    assert people_repair.begins(one, TEACHER)[people_names.name_key(SAMI)] == BOTH


@pytest.mark.parametrize("name", [MONA, "A Name With A Number (2)"])
def test_an_account_without_a_name_of_its_own_starts_with_the_name_of_the_entry(name):
    one = teacher(SAMI)
    people_names.add_spelling(one, MONA, source="college_page")
    Person.objects.filter(pk=one.pk).update(name=name)
    account("sami", role("head", department("CS")), of=one)
    first, second = map(people_names.name_key, (SAMI, MONA))
    begins = {MONA: {first: STAYS, second: BOTH}}.get(name, {first: BOTH, second: STAYS})
    assert people_repair.begins(one, ACCOUNT) == begins
    made, _told = split(one, ACCOUNT)
    assert (made.user.username, len(spellings(made)), len(spellings(one))) == ("sami", 1, 2)


def test_the_one_that_stays_has_a_name_of_their_own_afterwards():
    """The entry had the teacher's name; the advisor's is another one."""
    one = teacher(SAMI)
    advisor("7", SAMI_LONG, of=one)
    people_names.add_spelling(one, SAMI_LONG, source="portal")
    made, _told = split(one, TEACHER)
    assert (one.name, spellings(one)) == (SAMI_LONG, [SAMI_LONG])
    assert (made.name, spellings(made)) == (SAMI, [SAMI])


def test_an_account_that_belongs_to_somebody_else():
    one = teacher(SAMI)
    people_names.add_spelling(one, MONA, source="account", by="the-superuser")
    user = account("mona", role("head", department("CS")), of=one)
    assert people_repair.parts(one) == [ACCOUNT]
    made, told = split(one, ACCOUNT)
    assert (made.user_id, made.name, one.user_id) == (user.pk, MONA, None)
    assert made.names.get().confirmed_by == "the-superuser"
    assert [one.role for one in writer.specs_of(user.pk)] == ["head"]
    assert f"{MONA} becomes a person of their own: account mona." in english(told)


def test_an_account_can_only_leave_with_a_name():
    one = teacher(SAMI)
    account("mona", of=one)
    choices = {people_names.name_key(SAMI): STAYS}
    refused("NAME_MISSING", people_repair.apart, one.pk, ACCOUNT, choices)


def test_of_three_that_are_one_each_can_be_the_other():
    one = advisor("7", SAMI)
    teacher(SAMI, of=one)
    user = account("sami", role("head", department("CS")), of=one)
    people_names.add_spelling(one, MONA, source="account")
    assert people_repair.parts(one) == [ADVISOR, TEACHER, ACCOUNT]
    made, _told = split(one, ADVISOR)
    assert (made.advisor.pk, made.user_id) == ("7", None)
    assert (one.user_id, one.teacher.full_name) == (user.pk, SAMI)


@pytest.mark.parametrize("part", [ADVISOR, ACCOUNT])
def test_the_advisor_who_loses_the_account_has_the_next_one_of_the_number(part):
    one = advisor("7", SAMI)
    teacher(SAMI, of=one)
    head = account("head", role("head", department("CS")), of=one)
    other = account("sami7", role("advisor"), link="7")
    made, told = split(one, part)
    advises, signs_in = (made, one) if part == ADVISOR else (one, made)
    assert (advises.advisor.pk, advises.user, signs_in.user) == ("7", other, head)
    assert "Advisor no. 7 (0 students)" in english(told)
    assert f"account {other.username}. Names: {SAMI}." in english(told)


@pytest.mark.parametrize("part", [ADVISOR, TEACHER, ACCOUNT, "", "x"])
def test_one_record_alone_cannot_be_two_people(part):
    one = advisor("7", SAMI)
    account("sami", role("advisor"), link="7", of=one)
    assert people_repair.parts(one) == []
    refused("NOT_TWO", people_repair.apart, one.pk, part, {})


def test_two_that_were_taken_apart_can_be_joined_again():
    one = _joined_by_name()
    before = (spellings(one), one.advisor.pk, one.teacher.pk)
    made, _told = split(one, TEACHER)
    join(one, made)
    one = Person.objects.get()
    assert (spellings(one), one.advisor.pk, one.teacher.pk) == before


def test_a_role_that_ended_is_no_reason_for_a_warning():
    stays, _first, goes, second = _both_sign_in()
    exams = role("exam_committee", department("CS"), ends_on=today())
    writer.set_roles(ACTOR, second.pk, [role("advisor"), exams])
    assert "also had" in english(people_repair.same(ACTOR, stays.pk, goes.pk))
    rows = RoleAssignment.objects.filter(user=second, role="exam_committee")
    rows.update(ends_on=today() - timedelta(days=1))
    assert "also had" not in english(people_repair.same(ACTOR, stays.pk, goes.pk))
