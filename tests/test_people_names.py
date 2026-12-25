"""One list of people: every name that comes in is compared with it.

A name somebody has is that person, a new name is a new person, and where something does not
fit nobody is joined without an answer. All names here are invented.
"""

from __future__ import annotations

import json
import re
from io import StringIO
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from core.models import (
    AcademicAdvisor,
    Instructor,
    Person,
    PersonName,
    SectionInstructor,
    Student,
    UserScope,
)
from core.services import people_names as names
from core.services.access.structure import ensure_structure
from core.services.advisors import stored_advisor_for_portal_name
from core.services.people_names import ACCOUNT, ADVISOR, ANOTHER, TEACHER, Incoming
from core.services.timetable_pr4_instructor import normalise_instructor
from tests.access_kit import department, person, role

pytestmark = pytest.mark.django_db

SALEM = "سالم ناصر علي الغانم"
SALEM_LONG = "سـالم  ناصر علي الغانم"  # a lengthened letter and two spaces
AHMAD, AHMAD_PLAIN = "أحمد فهد سعد الراشد", "احمد فهد سعد الراشد"
PASSWORD = "SharedFirst!48213"


@pytest.fixture(autouse=True)
def _plain(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    ensure_structure()


@pytest.fixture
def boss() -> Client:
    client = Client()
    client.force_login(User.objects.create_superuser("the.boss", password=PASSWORD))
    return client


def student(number: int, advisor: str, side: str = "M", program: str = "CS") -> Student:
    return Student.objects.create(
        student_id=number, name="A Student", program=program, section=side, advisor_id=advisor
    )


def teacher(name: str, side: str = "M", department_text: str = "") -> Instructor:
    """A teacher as the college's page makes one."""
    settled = names.settle([Incoming(name, frozenset({side}))], TEACHER, source="college_page")
    row, _ = names.teacher_of(settled.people[names.name_key(name)], department=department_text)
    count = SectionInstructor.objects.count()
    SectionInstructor.objects.create(
        course_key="CS111", section=f"{side}{count + 1}", instructor=row
    )
    return row


def post(client: Client, name: str, payload: dict):
    return client.post(reverse(name), json.dumps(payload), content_type="application/json")


def seed(**options) -> str:
    out = StringIO()
    call_command("seed_advisors", stdout=out, password=PASSWORD, **options)
    return out.getvalue()


def ask(name: str, kind: str = TEACHER, side: str = "") -> names.Found:
    ((_, found),) = names.check([Incoming(name, frozenset({side} - {""}))], kind).items()
    return found


# ── What counts as the same spelling ─────────────────────────────


def test_marks_lengthening_and_spaces_do_not_make_another_name():
    key = names.name_key(SALEM)
    invisible = SALEM.replace(" ", chr(0x200F) + " ")
    for spelling in (SALEM_LONG, f"  {SALEM} ", invisible, SALEM.replace("س", "سَ", 1)):
        assert names.name_key(spelling) == key
    assert names.name_key("Sam  LEE") == names.name_key("sam lee")
    assert names.name_key("null") == names.name_key("  ") == ""


def test_a_nearly_equal_name_is_a_hint_and_never_a_match():
    teacher(AHMAD)
    found = ask(AHMAD_PLAIN)
    assert (found.status, found.similar) == (names.NEW, (AHMAD,))


# ── Known, new, or a question ────────────────────────────────────


def test_a_new_name_is_a_new_person_without_an_account():
    row = teacher(SALEM)
    assert (Person.objects.count(), PersonName.objects.count()) == (1, 1)
    assert (row.person.name, row.person.user, row.person.created_from) == (
        SALEM,
        None,
        "college_page",
    )
    assert not User.objects.exists()


def test_a_known_name_uses_the_person_it_has():
    row = teacher(SALEM)
    assert teacher(SALEM_LONG) == row
    assert ask(SALEM).person_id == row.person_id
    assert (Person.objects.count(), Instructor.objects.count()) == (1, 1)


def test_a_known_teacher_is_never_asked_about_again():
    row = teacher(SALEM, side="M")
    assert ask(SALEM, TEACHER, side="F").person_id == row.person_id


def test_a_new_kind_of_row_on_the_other_side_is_a_question():
    row = teacher(SALEM, side="F")
    assert ask(SALEM, ADVISOR, side="F").person_id == row.person_id
    found = ask(SALEM, ADVISOR, side="M")
    assert (found.status, found.why, found.person_id) == (names.QUESTION, "side", None)
    assert [who.person_id for who in found.candidates] == [row.person_id]


def test_a_question_without_a_usable_answer_gives_nobody():
    row = teacher(SALEM, side="F")
    one, key = Incoming(SALEM, frozenset({"M"})), names.name_key(SALEM)
    for answers in ({}, {key: ""}, {key: str(row.person_id + 99)}, {"other": ANOTHER}):
        settled = names.settle([one], ADVISOR, source="portal", answers=answers)
        assert (settled.people, [f.key for f in settled.open]) == ({}, [key])
    assert Person.objects.count() == 1
    same = names.settle([one], ADVISOR, source="portal", answers={key: str(row.person_id)})
    assert same.people[key] == row.person
    other = names.settle([one], ADVISOR, source="portal", answers={key: ANOTHER})
    assert (other.people[key].pk != row.person_id, other.made) == (True, 1)


def test_of_two_people_with_one_name_the_one_of_this_kind_is_meant():
    row = teacher(SALEM, side="F")
    key = names.name_key(SALEM)
    names.settle(
        [Incoming(SALEM, frozenset({"M"}))], ADVISOR, source="portal", answers={key: ANOTHER}
    )
    assert ask(SALEM, TEACHER).person_id == row.person_id
    assert (ask(SALEM, ADVISOR).status, ask(SALEM, ADVISOR).why) == (names.QUESTION, "several")


def test_a_row_older_than_the_list_is_known_by_its_name():
    old = Instructor.objects.create(full_name=SALEM, normalised_name=SALEM)
    assert ask(SALEM_LONG).old_row == old
    assert teacher(SALEM_LONG) == old
    old.refresh_from_db()
    assert (old.person.name, Instructor.objects.count()) == (SALEM, 1)


# ── The portal and the advisors ──────────────────────────────────


def test_the_portals_name_finds_the_advisor_in_any_known_spelling():
    student(1, SALEM)
    seed()
    row = AcademicAdvisor.objects.get()
    assert stored_advisor_for_portal_name(SALEM_LONG) == row.advisor_id
    assert stored_advisor_for_portal_name(AHMAD) == AHMAD
    names.add_spelling(row.person, AHMAD, source="advisor_screen")
    assert stored_advisor_for_portal_name(AHMAD) == row.advisor_id


def test_an_advisor_older_than_the_list_is_found_by_the_portals_name():
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    AcademicAdvisor.objects.create(advisor_id=AHMAD, full_name=AHMAD, email="b@x.test")
    assert stored_advisor_for_portal_name(SALEM_LONG) == "7"
    assert stored_advisor_for_portal_name(AHMAD) == AHMAD


def test_a_teacher_who_advises_becomes_the_advisor_as_the_same_person():
    row = teacher(SALEM, side="M")
    student(1, SALEM_LONG)
    student(2, AHMAD, side="F")
    output = seed()
    advisor = AcademicAdvisor.objects.get(person=row.person)
    account = UserScope.objects.get(advisor_id=advisor.advisor_id).user
    assert row.person.__class__.objects.get(pk=row.person_id).user == account
    assert Student.objects.get(pk=1).advisor_id == advisor.advisor_id
    assert (Person.objects.count(), AcademicAdvisor.objects.count()) == (2, 2)
    assert re.search(r"^ +\d+ +\d+ +teacher ", output, re.M)
    before = list(Person.objects.values_list("pk", "user"))
    seed()
    assert list(Person.objects.values_list("pk", "user")) == before


def test_an_unanswered_name_stays_on_its_students_and_is_asked_again():
    row = teacher(SALEM, side="F")
    student(1, SALEM)
    student(2, AHMAD)
    assert "ASK" in seed(dry_run=True)
    seed()
    assert Student.objects.get(pk=1).advisor_id == SALEM
    assert Student.objects.get(pk=2).advisor_id.isdigit()
    assert (Person.objects.count(), User.objects.count()) == (2, 1)
    seed(same=[SALEM])
    assert row.person.advisor.advisor_id == Student.objects.get(pk=1).advisor_id


def test_two_spellings_on_the_students_are_one_advisor():
    student(1, SALEM)
    student(2, SALEM_LONG)
    seed()
    advisor = AcademicAdvisor.objects.get()
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {advisor.advisor_id}
    assert (Person.objects.count(), User.objects.count()) == (1, 1)


def test_another_person_with_the_teachers_name_becomes_the_advisor():
    row = teacher(SALEM, side="F")
    student(1, SALEM)
    seed(another=[SALEM])
    advisor = AcademicAdvisor.objects.get()
    assert advisor.person_id != row.person_id
    assert stored_advisor_for_portal_name(SALEM) == advisor.advisor_id


def test_the_seed_button_asks_and_takes_the_answers(boss):
    row = teacher(SALEM, side="F")
    student(1, SALEM)
    shown = boss.post(reverse("seed_advisors_preview")).json()
    (question,) = shown["questions"]
    assert (question["name"], question["why"]) == (SALEM, "side")
    assert shown["new_accounts"] == 0  # only the answer makes one
    assert (question["people"][0]["sides"], question["people"][0]["teaches"]) == (["F"], True)
    body = {
        "fingerprint": shown["fingerprint"],
        "password": PASSWORD,
        "password_again": PASSWORD,
        "answers": {question["key"]: str(row.person_id)},
    }
    assert post(boss, "seed_advisors", body).json()["ok"] is True
    assert row.person.advisor.advisor_id == Student.objects.get().advisor_id


# ── Names that are typed ─────────────────────────────────────────


def test_an_advisor_typed_as_a_teacher_is_the_same_person(boss):
    student(1, SALEM)
    seed()
    advisor = AcademicAdvisor.objects.get()
    made = post(boss, "instructors_create", {"full_name": SALEM_LONG, "department": "CS"})
    assert made.status_code == 201
    assert Instructor.objects.get().person == advisor.person
    Instructor.objects.update(full_name=AHMAD, normalised_name=AHMAD)
    (shown,) = boss.get(reverse("instructor_advisors")).json()["advisors"]
    assert shown["already_instructor"] is True  # the same person, whatever the spelling
    Instructor.objects.update(
        full_name=SALEM_LONG, normalised_name=normalise_instructor(SALEM_LONG)
    )
    again = post(boss, "instructors_create", {"full_name": SALEM_LONG, "department": "CS"})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "DUPLICATE")
    respelt = post(boss, "instructors_create", {"full_name": SALEM, "department": "CS"})
    assert (respelt.status_code, respelt.json()["error"]["code"]) == (409, "NAME_QUESTION")
    assert (Person.objects.count(), Instructor.objects.count()) == (1, 1)


def test_a_teacher_of_another_department_is_asked_about(boss):
    student(1, SALEM)
    seed()
    advisor = AcademicAdvisor.objects.get()
    typed = {"full_name": SALEM, "department": "IS"}
    refused = post(boss, "instructors_create", typed)
    error = refused.json()["error"]
    question = error["details"]["question"]
    assert (refused.status_code, error["code"]) == (409, "NAME_QUESTION")
    assert (question["why"], question["same_allowed"]) == ("department", True)
    assert not Instructor.objects.exists()
    same = post(boss, "instructors_create", {**typed, "person": str(advisor.person_id)})
    assert (same.status_code, Instructor.objects.get().person) == (201, advisor.person)


def test_a_head_learns_nothing_about_a_person_outside_the_department(settings):
    settings.ACCESS_ROLES_ENABLED = True
    student(1, SALEM)
    seed()
    head = Client()
    head.force_login(person("head.is", role("head", department("IS"))))
    for typed in ({"full_name": SALEM}, {"full_name": SALEM, "person": ANOTHER}):
        refused = post(head, "instructors_create", {**typed, "department": "IS"})
        error = refused.json()["error"]
        assert (refused.status_code, error["code"]) == (409, "NAME_IN_USE")
        assert "details" not in error
    assert not Instructor.objects.exists()


def test_a_renamed_teacher_is_known_by_both_names_and_the_advisor_stays(boss):
    student(1, SALEM)
    seed()
    post(boss, "instructors_create", {"full_name": SALEM, "department": "CS"})
    row = Instructor.objects.get()
    assert post(boss, "instructors_update", {"id": row.pk, "full_name": AHMAD}).status_code == 200
    row.refresh_from_db()
    assert (row.full_name, AcademicAdvisor.objects.get().full_name) == (AHMAD, SALEM)
    assert (ask(SALEM).person_id, ask(AHMAD).person_id) == (row.person_id, row.person_id)


def test_a_rename_to_somebody_elses_name_is_asked_about(boss):
    row, other = teacher(SALEM), teacher(AHMAD)
    renamed = {"id": row.pk, "full_name": AHMAD.replace("ا", "ـا")}
    refused = post(boss, "instructors_update", renamed)
    question = refused.json()["error"]["details"]["question"]
    assert (refused.status_code, question["same_allowed"]) == (409, False)
    assert [who["id"] for who in question["people"]] == [other.person_id]
    assert post(boss, "instructors_update", {**renamed, "person": ANOTHER}).status_code == 200
    assert Instructor.objects.get(pk=row.pk).person_id == row.person_id


def test_the_advisor_screen_compares_the_name_too(boss):
    row = teacher(SALEM)
    typed = {"advisor_id": "7", "full_name": SALEM, "email": "a@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 200
    assert AcademicAdvisor.objects.get().person == row.person
    double = {**typed, "advisor_id": "8", "email": "b@x.test"}
    refused = post(boss, "advisor_upsert", double)
    assert (refused.status_code, refused.json()["code"]) == (409, "NAME_QUESTION")
    assert post(boss, "advisor_upsert", {**double, "person": ANOTHER}).status_code == 200
    assert Person.objects.count() == 2
    assert post(boss, "advisor_upsert", {**typed, "full_name": AHMAD}).status_code == 200
    row.person.refresh_from_db()
    row.refresh_from_db()
    assert (row.person.name, row.full_name) == (AHMAD, SALEM)
    known = set(row.person.names.values_list("spelling", flat=True))
    assert known == {SALEM, AHMAD}


# ── Accounts ─────────────────────────────────────────────────────


@pytest.fixture
def roles_on(settings):
    settings.ACCESS_ROLES_ENABLED = True


def test_a_new_account_belongs_to_the_person_whose_name_was_typed(boss, roles_on):
    student(1, SALEM)
    seed()
    advisor = AcademicAdvisor.objects.get()
    User.objects.filter(userscope__advisor_id=advisor.advisor_id).delete()
    assert Person.objects.get().user is None
    account = {"name": SALEM_LONG, "username": "salem.g", "first_password": PASSWORD}
    assert post(boss, "person_create", account).json()["ok"] is True
    user = User.objects.get(username="salem.g")
    assert (Person.objects.get().user, user.userscope.advisor_id) == (user, advisor.advisor_id)
    refused = post(boss, "person_create", {**account, "username": "salem.2"})
    assert (refused.status_code, refused.json()["question"]["same_allowed"]) == (409, False)
    assert not User.objects.filter(username="salem.2").exists()
    fresh = {**account, "name": AHMAD, "username": "ahmad.r"}
    assert post(boss, "person_create", fresh).json()["ok"] is True
    assert Person.objects.get(user__username="ahmad.r").name == AHMAD


def test_an_account_follows_its_advisor_link(roles_on):
    student(1, SALEM)
    student(2, AHMAD)
    seed()
    first, second = AcademicAdvisor.objects.order_by("full_name")
    User.objects.filter(userscope__advisor_id=second.advisor_id).delete()
    user = first.person.user
    names.link_account(user.pk, second.advisor_id)
    first.person.refresh_from_db()
    second.person.refresh_from_db()
    assert (first.person.user, second.person.user) == (None, user)
    names.link_account(user.pk, "")
    second.person.refresh_from_db()
    assert second.person.user is None


def test_a_second_account_of_an_advisor_does_not_push_out_the_first(roles_on):
    student(1, SALEM)
    seed()
    advisor = AcademicAdvisor.objects.get()
    first = advisor.person.user
    person("second", role("advisor"), advisor_id=advisor.advisor_id)
    advisor.person.refresh_from_db()
    assert advisor.person.user == first


def test_the_people_page_shows_who_has_no_account(boss, roles_on, django_assert_num_queries):
    from core.services.access import people

    teacher(SALEM)
    teacher(AHMAD, side="F")
    page = boss.get(f"{reverse('user_management_page')}?state=person").content.decode()
    assert SALEM in page and AHMAD in page and "No account" in page
    assert (
        AHMAD
        not in boss.get(
            f"{reverse('user_management_page')}?state=person&q={SALEM[:4]}"
        ).content.decode()
    )
    both = list(people.without_account())
    for some in (both, both[:1]):
        with django_assert_num_queries(2):  # advisors, teachers; students only for advisors
            people.people_lines(some, arabic=False)


# ── Nothing else makes a person ──────────────────────────────────


def test_only_the_list_of_people_makes_people_teachers_and_advisors():
    root = Path(__file__).resolve().parents[1]
    makes = re.compile(
        r"\b(Person|PersonName|Instructor|AcademicAdvisor)\.objects\s*\.\s*"
        r"(create|get_or_create|update_or_create|bulk_create)\b"
    )
    allowed = {
        "core/services/people_names.py",
        "core/management/commands/bench_english_fixture.py",
        "scripts/benchmark_planner_workspace.py",
    }
    found = {
        path.relative_to(root).as_posix()
        for folder in ("core", "scheduler", "scripts", "config")
        for path in (root / folder).rglob("*.py")
        if "migrations" not in path.parts and makes.search(path.read_text(encoding="utf-8"))
    }
    assert found == allowed


def test_an_account_named_twice_is_one_account_kind():
    assert ask(SALEM, ACCOUNT).status == names.NEW
