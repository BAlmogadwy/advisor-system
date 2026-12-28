"""Who answers a student's requests: the advisor they have today, and whoever is in charge of
their programme.

Their page names both, and promises an answer by the department only where somebody there could
give one. So what it asks (`place_of`) is held against what each person may really do, under the
roles and under the older ones.
"""

from __future__ import annotations

from datetime import timedelta
from itertools import product

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.models import AcademicAdvisor, Department, RoleAssignment, Student
from core.services import timetable_request_staff as staff_service
from core.services.access.catalogue import REQUESTS_ANSWER
from core.services.access.resolver import access_of
from core.services.rbac import ROLE_EXAM_COMMITTEE, ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN
from core.services.timetable_feedback_staff import department_can_answer, holders_of
from core.services.timetable_request_where import place_of
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.access_kit import college as whole
from tests.access_kit import department as of
from tests.access_kit import keep_superuser, person, programme, role
from tests.access_kit import student as add_student

pytestmark = pytest.mark.django_db

PROGRAMMES = ("CS", "CS2", "IS", "AI", "COE")
STUDENTS = tuple({"program": code, "section": side} for code, side in product(PROGRAMMES, "MF"))


@pytest.fixture(autouse=True)
def _here(settings):
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.ACCESS_ROLES_ENABLED = True
    keep_superuser()


def covered() -> set[str]:
    """The students for whom a page may say that their department can answer."""
    return {f"{one['program']} {one['section']}" for one in STUDENTS if department_can_answer(one)}


@pytest.mark.parametrize(
    ("held", "expected"),
    [
        (role("head", of("CS")), {"CS M", "CS F", "CS2 M", "CS2 F"}),
        (role("head", of("IS", "F")), {"IS F"}),
        (role("general_advisor", programme("CS2", "M")), {"CS2 M"}),
        (role("general_advisor", whole("F")), {f"{code} F" for code in PROGRAMMES}),
        # They look, and answer nothing.
        (role("vice_dean", whole()), set()),
        (role("timetable_committee", of("CS")), set()),
        (role("exam_committee", whole()), set()),
    ],
    ids=lambda value: value.name if hasattr(value, "name") else "",
)
def test_the_department_can_answer_where_somebody_in_charge_may(held, expected):
    assert covered() == set(), "the superuser is not a department"
    user = person("somebody", held)
    assert covered() == expected
    # An advisor of their own students is not the department either.
    person("an.advisor", role("advisor"), advisor_id="9001")
    assert covered() == expected
    User.objects.filter(pk=user.pk).update(is_active=False)
    assert covered() == set()


def test_a_role_that_is_over_answers_nothing():
    person("a.head", role("head", of("CS")))
    assert covered()
    yesterday = timezone.localdate() - timedelta(days=1)
    RoleAssignment.objects.update(ends_on=yesterday)
    assert covered() == set()
    RoleAssignment.objects.update(ends_on=None)
    assert covered()
    RoleAssignment.objects.update(ended_at=timezone.now())
    assert covered() == set()


def test_what_two_people_cover_is_not_added_up_to_more_than_each_of_them_does():
    """One has the men of one programme, the other the women of another."""
    people = [
        person("one", role("general_advisor", programme("CS", "M")), role("vice_dean", whole())),
        person("two", role("head", of("IS", "F")), role("advisor"), advisor_id="9001"),
        person("three", role("exam_committee", whole())),
    ]
    assert covered() == {"CS M", "IS F"}
    for one in STUDENTS:
        really = any(
            access_of(user).covers_student(REQUESTS_ANSWER, one, in_area=True) for user in people
        )
        assert department_can_answer(one) is really, one


def test_under_the_older_roles_it_is_a_general_advisor_of_the_programme(settings):
    settings.ACCESS_ROLES_ENABLED = False
    tr.staff_user("an.admin", ROLE_SUPER_ADMIN, departments="CS")
    tr.staff_user("exams", ROLE_EXAM_COMMITTEE, departments="CS")
    tr.staff_user("gone", ROLE_GENERAL_ADVISOR, departments="AI", active=False)
    assert covered() == set()
    general = tr.staff_user("a.general", ROLE_GENERAL_ADVISOR, departments=" cs2; IS ")
    assert covered() == {"CS2 M", "CS2 F", "IS M", "IS F"}
    assert not department_can_answer({}) and not department_can_answer({"program": " "})
    for one in STUDENTS:
        student = add_student(4490001, one["program"], one["section"])
        reached = staff_service.staff_of(general)
        case_of = Student.objects.filter(pk=student.pk)
        assert department_can_answer(one) is (one["program"] in reached.programmes), one
        case_of.delete()


def test_the_advisor_is_whoever_holds_the_students_number_today():
    first = person("first", role("advisor"), advisor_id="9001")
    second = person("second", role("advisor"), advisor_id="9002")
    AcademicAdvisor.objects.create(
        advisor_id="9001", full_name="Omar Sami", email="omar@example.invalid"
    )
    student = add_student(4490001, "CS", "M", advisor_id="9001")

    place = place_of(student.pk)
    assert (place.advisor, place.holders, place.signed_in) == ("Omar Sami", {first.pk}, False)
    names = Department.objects.values_list("name", "name_ar").get(code="CS")
    assert place.department == names and not place.in_charge
    User.objects.filter(pk=first.pk).update(last_login=timezone.now())
    assert place_of(student.pk).signed_in and holders_of("9001") == {first.pk: True}

    # The name of an account is not the college's, and is not shown to a student.
    User.objects.filter(pk=second.pk).update(first_name="Amina", last_name="Salem")
    Student.objects.filter(pk=student.pk).update(advisor_id=" 9002 ")
    place = place_of(student.pk)
    assert (place.advisor, place.holders, place.signed_in) == ("", {second.pk}, False)

    User.objects.filter(pk=second.pk).update(is_active=False)
    assert place_of(student.pk).holders == frozenset()
    Student.objects.filter(pk=student.pk).update(advisor_id="", program="XYZ")
    assert place_of(student.pk) == type(place)()
    assert place_of(4499999) == type(place)(), "no such student"


def test_it_is_asked_in_the_same_number_of_questions_however_many_people_there_are():
    student = add_student(4490001, "CS", "M", advisor_id="9001")
    person("an.advisor", role("advisor"), advisor_id="9001")

    def questions() -> int:
        with CaptureQueriesContext(connection) as asked:
            place_of(student.pk)
        return len(asked)

    person("a.head", role("head", of("IS")))
    few = questions()
    for number in range(6):
        person(f"head.{number}", role("head", of("CS")), role("general_advisor", of("AIDS")))
        person(f"advisor.{number}", role("advisor"), advisor_id=f"90{number}2")
    assert questions() == few <= 6


def test_an_opening_is_noted_again_once_the_request_came_to_them_again(settings):
    """At most once an hour otherwise: the student reads whether it was opened since."""
    settings.ACCESS_ROLES_ENABLED = False
    tr.switch_on(settings)
    sp.build_world()
    people = tr.make_people()
    case = tr.sent_request("SP211")
    advisor, department = tr.staff(people.advisor), tr.staff(people.department)

    def noted() -> int:
        for _ in range(2):
            staff_service.record_view(advisor, case)
        return case.events.filter(kind="VIEWED", actor=people.advisor).count()

    def goes(act, who) -> None:
        case.refresh_from_db()
        act(who, case.reference, version=case.version, marks={}, note="Between us")

    assert noted() == 1
    goes(staff_service.forward, advisor)
    assert noted() == 2
    goes(staff_service.give_back, department)
    assert noted() == 3
