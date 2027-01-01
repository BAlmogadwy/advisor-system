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
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import (
    AcademicAdvisor,
    Instructor,
    Person,
    PersonName,
    RoleAssignment,
    SectionInstructor,
    Student,
    UserScope,
)
from core.services import people_names as names
from core.services.access import writer
from core.services.access.structure import ensure_structure
from core.services.access.writer import RoleChangeRefused
from core.services.advisors import stored_advisor_for_portal_name
from core.services.people_names import (
    ACCOUNT,
    ADVISOR,
    ANOTHER,
    TEACHER,
    TEACHER_SCREEN,
    Incoming,
)
from core.services.rbac import set_user_scope
from core.services.timetable_pr4_instructor import normalise_instructor
from tests.access_kit import ACTOR, department, person, role

pytestmark = pytest.mark.django_db

SALEM = "سالم ناصر علي الغانم"
SALEM_LONG = "سـالم  ناصر علي الغانم"  # a lengthened letter and two spaces
AHMAD, AHMAD_PLAIN = "أحمد فهد سعد الراشد", "احمد فهد سعد الراشد"
NOURA = "نورة صالح عمر الهلالي"
NO_NAME = chr(0x640) * 3  # only the lengthening stroke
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


@pytest.fixture
def roles_on(settings):
    settings.ACCESS_ROLES_ENABLED = True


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
        academic_year="1448",
        term="1",
        course_key="CS111",
        section=f"{side}{count + 1}",
        instructor=row,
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
    for nothing in ("null", "  ", NO_NAME, None):
        assert (names.clean_name(nothing), names.name_key(nothing)) == ("", "")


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


def test_an_older_teacher_is_the_advisor_who_already_has_the_name():
    old = Instructor.objects.create(full_name=SALEM, normalised_name=SALEM)
    student(1, SALEM)
    seed()
    advisor = AcademicAdvisor.objects.get()
    assert teacher(SALEM_LONG) == old
    old.refresh_from_db()
    assert (old.person, Person.objects.count()) == (advisor.person, 1)


def test_an_older_teacher_is_found_by_another_spelling_of_the_person():
    old = Instructor.objects.create(full_name=SALEM, normalised_name=SALEM)
    student(1, SALEM)
    seed()
    advisor = AcademicAdvisor.objects.get()
    names.add_spelling(advisor.person, AHMAD, source="advisor_screen")
    assert teacher(AHMAD) == old
    old.refresh_from_db()
    assert (old.person, Instructor.objects.count()) == (advisor.person, 1)


def test_two_older_rows_of_one_person_never_meet():
    """The first is theirs from now on. The second stays as it is and nothing uses it."""
    for name in (SALEM, AHMAD):
        Instructor.objects.create(full_name=name, normalised_name=normalise_instructor(name))
    both = names.settle([Incoming(SALEM)], ACCOUNT, source="account").people[names.name_key(SALEM)]
    names.add_spelling(both, AHMAD, source="advisor_screen")
    settled = names.settle([Incoming(SALEM), Incoming(AHMAD)], TEACHER, source="college_page")
    assert set(settled.people.values()) == {both}
    assert names.teacher_of(both)[0].full_name == SALEM
    assert Instructor.objects.get(person=None).full_name == AHMAD
    assert (Person.objects.count(), settled.made, ask(AHMAD).person_id) == (1, 0, both.pk)


def test_a_row_is_known_by_its_own_name_when_nobody_told_the_list(boss):
    """Another program renamed it: the new name is that person's, and nobody else's."""
    row, other = teacher(AHMAD), teacher(NOURA)
    normalised = normalise_instructor(SALEM)
    Instructor.objects.filter(pk=row.pk).update(full_name=SALEM, normalised_name=normalised)
    assert ask(SALEM).person_id == row.person_id
    refused = post(boss, "instructors_update", {"id": other.pk, "full_name": SALEM_LONG})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "NAME_QUESTION")
    assert teacher(SALEM) == row
    assert (Person.objects.count(), PersonName.objects.count()) == (2, 3)


def test_an_older_advisor_whom_the_name_does_not_fit_stays_somebody_else():
    row = teacher(SALEM, side="F")
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    student(1, "7")
    student(2, SALEM)
    seed()
    advisor = AcademicAdvisor.objects.get()
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {"7"}
    assert advisor.person_id not in {None, row.person_id}


def test_the_advisor_screen_does_not_join_them_either(boss):
    row = teacher(SALEM, side="F")
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    student(1, "7")
    typed = {"advisor_id": "7", "full_name": AHMAD, "email": "a@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 200
    assert AcademicAdvisor.objects.get().person_id not in {None, row.person_id}


def test_an_older_advisor_who_got_a_person_meanwhile_keeps_them(boss, monkeypatch):
    """Two saves at once: the second waited for the list, and the first gave the row its person."""
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    hold, others = names.hold_the_list, []

    def after_the_other_save() -> None:
        hold()
        if not others:
            others.append("the save beside this one")
            names.person_of_row(AcademicAdvisor.objects.get(), source="tests")

    monkeypatch.setattr(names, "hold_the_list", after_the_other_save)
    typed = {"advisor_id": "7", "full_name": SALEM, "email": "a@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 200
    assert (Person.objects.count(), AcademicAdvisor.objects.get().person) == (
        1,
        Person.objects.get(),
    )


def test_two_older_rows_with_one_name_are_a_question(boss):
    for number in ("7", "8"):
        AcademicAdvisor.objects.create(advisor_id=number, full_name=SALEM, email=f"{number}@x.test")
    assert (ask(SALEM, ADVISOR).status, ask(SALEM, ADVISOR).why) == (names.QUESTION, "several")
    typed = {"advisor_id": "9", "full_name": SALEM, "email": "9@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 409
    AcademicAdvisor.objects.filter(advisor_id="8").delete()
    refused = post(boss, "advisor_upsert", typed)  # one older row: already here as well
    assert (refused.status_code, refused.json()["question"]["people"]) == (409, [])
    assert post(boss, "advisor_upsert", {**typed, "person": ANOTHER}).status_code == 200


def test_neither_of_two_older_rows_with_one_name_is_joined_with_somebody(boss):
    row = teacher(SALEM)
    for number in ("7", "8"):
        AcademicAdvisor.objects.create(advisor_id=number, full_name=SALEM, email=f"{number}@x.test")
    typed = {"advisor_id": "7", "full_name": SALEM, "email": "7@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 200
    assert AcademicAdvisor.objects.get(pk="7").person_id not in {None, row.person_id}


def test_an_older_row_that_is_no_advisor_yet_and_one_without_a_name(boss):
    AcademicAdvisor.objects.create(advisor_id=SALEM, full_name=SALEM, email="a@x.test")
    typed = {"advisor_id": "7", "full_name": SALEM, "email": "b@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 200
    AcademicAdvisor.objects.create(advisor_id="8", full_name="null", email="c@x.test")
    named = {**typed, "advisor_id": "8", "full_name": AHMAD, "email": "c@x.test"}
    assert post(boss, "advisor_upsert", named).status_code == 200
    assert not PersonName.objects.filter(key="").exists()


def test_a_row_never_moves_to_another_person():
    row = teacher(SALEM)
    names.write_advisor("7", SALEM, "a@x.test", "CS", row.person)
    other = names.settle(
        [Incoming(SALEM)], ACCOUNT, source="portal", answers={names.name_key(SALEM): ANOTHER}
    ).people[names.name_key(SALEM)]
    names.write_advisor("7", SALEM, "a@x.test", "IS", other)
    assert AcademicAdvisor.objects.get().person == row.person
    with pytest.raises(names.NameUsed):
        names.teacher_of(other, full_name=SALEM)
    row.refresh_from_db()
    assert row.person != other


def test_a_page_with_a_second_teacher_of_one_name_gives_them_a_number():
    """The timetable finds a teacher by the full name, and a page cannot be changed."""
    row, key = teacher(SALEM), names.name_key(SALEM)
    for number in (2, 3):
        settled = names.settle(
            [Incoming(SALEM)], ACCOUNT, source="college_page", answers={key: ANOTHER}
        )
        second, made = names.teacher_of(settled.people[key])
        assert made and second.full_name == second.person.name == f"{SALEM} ({number})"
        assert second.normalised_name == normalise_instructor(second.full_name)
        assert names.teacher_of(second.person) == (second, False)
    row.refresh_from_db()
    assert (row.full_name, row.person.name) == (SALEM, SALEM)
    found = ask(SALEM)  # which of the three, the next time
    assert (found.status, found.why, len(found.candidates)) == (names.QUESTION, "several", 3)


# ── The portal and the advisors ──────────────────────────────────


def test_the_portals_name_finds_the_advisor_in_any_known_spelling():
    student(1, SALEM)
    seed()
    row = AcademicAdvisor.objects.get()
    assert stored_advisor_for_portal_name(SALEM_LONG) == row.advisor_id
    assert stored_advisor_for_portal_name(AHMAD) == AHMAD
    names.add_spelling(row.person, AHMAD, source="advisor_screen")
    assert stored_advisor_for_portal_name(AHMAD) == row.advisor_id


def test_a_spelling_of_the_teacher_screen_gives_no_students_by_itself(boss):
    student(1, SALEM)
    seed()
    post(boss, "instructors_create", {"full_name": SALEM, "department": "CS"})
    row = Instructor.objects.get()
    assert post(boss, "instructors_update", {"id": row.pk, "full_name": AHMAD}).status_code == 200
    assert stored_advisor_for_portal_name(AHMAD) == AHMAD
    student(2, AHMAD)
    assert f"{AHMAD} = {SALEM}" in seed(dry_run=True)  # the superuser sees whose name it is
    seed()
    advisor = AcademicAdvisor.objects.get()
    assert (advisor.full_name, User.objects.filter(is_superuser=False).count()) == (SALEM, 1)
    assert stored_advisor_for_portal_name(AHMAD) == advisor.advisor_id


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


def test_a_typed_answer_counts_only_for_an_open_question():
    who = teacher(SALEM, "F").person
    student(4100001, SALEM)
    for wrong in (
        {"same": [NOURA]},
        {"another": [NOURA]},
        {"same": [SALEM], "another": [SALEM]},
        {"same": [f"{SALEM}={who.pk + 1}"]},
    ):
        with pytest.raises(CommandError, match="No question is open|Say which person"):
            seed(**wrong)
    assert Student.objects.get().advisor_id == SALEM
    seed(same=[f"{SALEM_LONG}={who.pk}"])
    assert AcademicAdvisor.objects.get().person == who


def test_another_spelling_counts_for_a_name_nobody_has():
    known, other = teacher(SALEM).person, teacher(AHMAD).person

    def found(name: str, *spellings: str) -> tuple[str, int | None]:
        ((_, one),) = names.check([Incoming(name, spellings=spellings)], ADVISOR).items()
        return one.status, one.person_id

    assert found(SALEM, AHMAD) == (names.KNOWN, known.pk)
    assert found(NOURA, AHMAD) == (names.KNOWN, other.pk)
    assert found(NOURA, SALEM, AHMAD) == (names.QUESTION, None)
    # Somebody else has the name, but the other spelling is an advisor: nobody can tell.
    AcademicAdvisor.objects.create(
        advisor_id="7", full_name=AHMAD, email="a@x.test", department="CS", person=other
    )
    ((_, asked),) = names.check([Incoming(SALEM, spellings=(AHMAD,))], ADVISOR).items()
    assert (asked.status, asked.why, {who.person_id for who in asked.candidates}) == (
        names.QUESTION,
        "several",
        {known.pk, other.pk},
    )
    assert found(AHMAD, SALEM) == (names.KNOWN, other.pk)  # the advisor has the name itself
    assert found(NOURA, AHMAD) == (names.KNOWN, other.pk)
    # A name of nothing is nobody's, also where a row lost its own.
    Instructor.objects.filter(person=other).update(full_name="null")
    assert found(NOURA, "null", NO_NAME) == (names.NEW, None)


def test_two_spellings_on_the_students_are_one_advisor():
    student(1, SALEM)
    student(2, SALEM_LONG)
    seed()
    advisor = AcademicAdvisor.objects.get()
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {advisor.advisor_id}
    assert (Person.objects.count(), User.objects.count()) == (1, 1)


def test_what_the_superuser_writes_for_an_advisor_is_sure(boss):
    """The same spelling was known from the teacher screen only."""
    teacher_typed = {"full_name": SALEM, "department": "CS"}
    post(boss, "instructors_create", teacher_typed)
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    typed = {"advisor_id": "7", "full_name": f"{SALEM} X", "email": "a@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 200
    assert stored_advisor_for_portal_name(SALEM) == "7"
    row = Instructor.objects.get()
    post(boss, "instructors_update", {"id": row.pk, "full_name": AHMAD})
    assert stored_advisor_for_portal_name(AHMAD) == AHMAD
    assert post(boss, "advisor_upsert", {**typed, "full_name": AHMAD}).status_code == 200
    assert stored_advisor_for_portal_name(AHMAD) == "7"
    assert Person.objects.count() == 1


def test_two_names_of_one_teacher_are_one_advisor():
    row = teacher(AHMAD)
    names.add_spelling(row.person, SALEM, source=TEACHER_SCREEN)
    student(1, SALEM)
    student(2, AHMAD, program="IS")
    assert " 1 new account(s)" in seed(dry_run=True)
    seed()
    advisor = AcademicAdvisor.objects.get()
    assert stored_advisor_for_portal_name(SALEM) == advisor.advisor_id
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {advisor.advisor_id}
    assert (advisor.person, advisor.department) == (row.person, "CS,IS")
    assert (Person.objects.count(), User.objects.count()) == (1, 1)


def test_an_older_advisor_under_the_second_name_is_that_one_advisor():
    row = teacher(AHMAD)
    names.add_spelling(row.person, SALEM, source="college_page")
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    student(1, SALEM)
    student(2, AHMAD)
    seed()
    assert AcademicAdvisor.objects.get().person == row.person
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {"7"}


def test_two_answers_for_one_person_make_one_advisor():
    row = teacher(SALEM, side="F")
    names.add_spelling(row.person, AHMAD, source="college_page")
    student(1, SALEM)
    student(2, AHMAD, program="IS")
    seed(same=[SALEM])
    advisor = AcademicAdvisor.objects.get()
    assert (advisor.person, advisor.department) == (row.person, "CS")
    assert Student.objects.get(pk=2).advisor_id == AHMAD
    AcademicAdvisor.objects.all().delete()
    Student.objects.filter(pk=1).update(advisor_id=SALEM)
    seed(same=[SALEM, AHMAD])
    advisor = AcademicAdvisor.objects.get()
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {advisor.advisor_id}
    assert (advisor.person, advisor.department) == (row.person, "CS,IS")


@pytest.mark.parametrize("answer", ["none", "another"])
@pytest.mark.parametrize("side", ["M", "F"])
def test_an_answer_counts_only_for_the_name_it_was_given_for(roles_on, side, answer):
    """Two names of one teacher who has an account. Each is asked about, and what is said about
    the first decides nothing about the second."""
    row = teacher(SALEM)
    names.add_spelling(row.person, AHMAD, source="college_page")
    head = person("salem.g", role("head", department("CS")))
    Person.objects.filter(pk=row.person_id).update(user=head)
    first, second = sorted([SALEM, AHMAD])
    student(1, first)
    student(2, second, side=side)
    assert seed(dry_run=True).count("ASK:") == 2
    seed(same=[second], another=[first] if answer == "another" else [])
    mine = AcademicAdvisor.objects.get(person=row.person)
    head.userscope.refresh_from_db()
    assert head.userscope.advisor_id == mine.advisor_id == Student.objects.get(pk=2).advisor_id
    kept = Student.objects.get(pk=1).advisor_id
    if answer == "none":
        assert (kept, AcademicAdvisor.objects.count()) == (first, 1)
    else:
        somebody = AcademicAdvisor.objects.exclude(pk=mine.pk).get()
        assert (kept, somebody.full_name) == (somebody.advisor_id, first)
        assert somebody.person.user_id not in {None, head.pk}


@pytest.mark.parametrize("number", ["A002", SALEM])
def test_an_advisor_whose_number_has_letters_is_left_out(boss, number):
    """Students hold digits only: any other value on them is read as a name."""
    typed = {"advisor_id": number, "full_name": SALEM, "email": "a@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 200
    student(1, SALEM)
    student(2, AHMAD)
    assert f"Skipped {SALEM}: this advisor's number ['{number}']" in seed(dry_run=True)
    seed()
    assert Student.objects.get(pk=1).advisor_id == SALEM
    assert Student.objects.get(pk=2).advisor_id.isdigit()
    assert (AcademicAdvisor.objects.count(), Person.objects.count()) == (2, 2)


def test_an_answer_that_joins_two_spellings_asks_nothing_new(roles_on):
    """Each spelling is judged by its own students, in the run as in the preview."""
    row = teacher(SALEM)
    names.add_spelling(row.person, AHMAD, source="college_page")
    student(1, SALEM, side="")
    student(2, AHMAD, side="F")
    assert f"ASK: {AHMAD}" in seed(dry_run=True)
    seed(same=[AHMAD])
    advisor = AcademicAdvisor.objects.get()
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {advisor.advisor_id}
    assert advisor.person == row.person


def test_the_account_of_somebody_else_stays_theirs_when_an_older_row_gets_its_person(roles_on):
    """The link of the two is older than the row's person; nobody has said that they are one."""
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    user = person("ahmad.g", role("head", department("CS")))
    head = names.typed(AHMAD, ACCOUNT, source="account", by="the.boss")
    Person.objects.filter(pk=head.pk).update(user=user)
    writer.link_advisor(ACTOR, user.pk, "7")
    student(1, SALEM)
    student(2, AHMAD)
    seed(same=[AHMAD])
    head.refresh_from_db()
    assert (head.user, head.advisor.full_name) == (user, AHMAD)
    older = AcademicAdvisor.objects.get(advisor_id="7")
    assert older.person not in {None, head}
    assert User.objects.get(pk=user.pk).userscope.advisor_id == head.advisor.advisor_id


def test_a_second_sign_in_that_becomes_an_advisor_is_not_put_back(roles_on):
    """The account opened another advisor's students until now; the answer says whose it is."""
    first, second = "Alia Omar", "Basma Omar"
    helper = person("alia", role("head", department("CS")))
    known = names.typed(first, ACCOUNT, source="account", by="the.boss")
    Person.objects.filter(pk=known.pk).update(user=helper)
    student(1, second)
    seed()
    other = AcademicAdvisor.objects.get()
    roles = (role("head", department("CS")), role("advisor"))
    writer.set_roles(ACTOR, helper.pk, roles, advisor_id=other.pk)
    student(2, first)
    student(3, second)
    seed(same=[first])
    mine = AcademicAdvisor.objects.exclude(pk=other.pk).get()
    known.refresh_from_db()
    assert (known.user, known.advisor) == (helper, mine)
    assert UserScope.objects.get(user=helper).advisor_id == mine.pk
    assert Student.objects.get(pk=2).advisor_id == mine.pk
    assert Student.objects.get(pk=3).advisor_id == other.pk


def test_an_older_advisor_whose_roles_were_all_taken_keeps_the_account(roles_on):
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    user = person("salem.g", role("advisor"), advisor_id="7")
    writer.set_roles(ACTOR, user.pk, ())
    student(1, SALEM)
    accounts = User.objects.count()
    told = seed(dry_run=True)
    assert "keeps salem.g" in told and "no advisor role" not in told
    seed()
    assert (Student.objects.get().advisor_id, User.objects.count()) == ("7", accounts)
    assert AcademicAdvisor.objects.get().person.user == user


def test_an_older_account_that_stands_without_the_role_gets_no_second_one(roles_on):
    """As one could be left before an advisor's account always had the role."""
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    user = person("salem.g", role("advisor"), advisor_id="7")
    RoleAssignment.objects.filter(user=user).delete()
    student(1, SALEM)
    accounts = User.objects.count()
    assert "salem.g (no advisor role)" in seed(dry_run=True)
    seed()
    assert (Student.objects.get().advisor_id, User.objects.count()) == ("7", accounts)
    assert "salem.g is this person's account and has no advisor role" in seed(dry_run=True)


def test_an_answer_for_somebody_with_two_older_rows_waits_as_they_do():
    row = teacher(SALEM)
    for name in (AHMAD, NOURA):
        names.add_spelling(row.person, name, source="college_page")
    for number, name in (("7", SALEM), ("8", AHMAD)):
        AcademicAdvisor.objects.create(advisor_id=number, full_name=name, email=f"{number}@x.test")
    student(1, SALEM)
    student(2, AHMAD)
    student(3, NOURA, side="F")
    told = seed(same=[NOURA])
    assert f"Skipped {AHMAD} = {SALEM}: advisor rows ['7', '8'] share" in told
    assert f"Skipped {NOURA}: the same person as" in told
    on_students = Student.objects.order_by("pk").values_list("advisor_id", flat=True)
    assert (list(on_students), AcademicAdvisor.objects.count()) == ([SALEM, AHMAD, NOURA], 2)


def test_a_teacher_renamed_past_the_list_is_still_the_advisor_they_are():
    row = teacher(SALEM)
    AcademicAdvisor.objects.create(
        advisor_id="7", full_name=SALEM, email="a@x.test", person=row.person
    )
    Instructor.objects.filter(pk=row.pk).update(full_name=AHMAD)
    student(1, AHMAD)
    seed()
    assert (Student.objects.get().advisor_id, AcademicAdvisor.objects.count()) == ("7", 1)
    # A scrape, which nobody looks at, does not take the teacher screen's word for it.
    assert stored_advisor_for_portal_name(NOURA) == NOURA
    Instructor.objects.filter(pk=row.pk).update(full_name=NOURA)
    assert stored_advisor_for_portal_name(NOURA) == NOURA


def test_an_advisor_renamed_past_the_list_does_not_stop_the_seed():
    teacher(SALEM, side="F")
    student(1, AHMAD)
    seed()
    AcademicAdvisor.objects.update(full_name=SALEM)
    assert stored_advisor_for_portal_name(SALEM) == AcademicAdvisor.objects.get().advisor_id
    student(2, SALEM)
    student(3, AHMAD)
    assert "question" not in seed(dry_run=True)
    seed()
    advisor = AcademicAdvisor.objects.get()
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {advisor.advisor_id}
    assert (User.objects.count(), Person.objects.count()) == (1, 2)


def test_somebody_who_neither_teaches_nor_signs_in_is_not_called_a_teacher():
    student(1, SALEM)
    seed()
    AcademicAdvisor.objects.all().delete()
    User.objects.all().delete()
    student(2, SALEM)
    assert re.search(r"^ +\d+ +\d+ +known ", seed(dry_run=True), re.M)


def test_the_shared_password_is_hashed_once(monkeypatch, roles_on):
    from core.management.commands import seed_advisors

    make, made = seed_advisors.make_password, []
    monkeypatch.setattr(seed_advisors, "make_password", lambda text: made.append(1) or make(text))
    monkeypatch.setattr(writer, "make_password", None)
    student(1, SALEM)
    student(2, AHMAD)
    seed()
    accounts = User.objects.filter(is_superuser=False)
    assert (len(made), [one.check_password(PASSWORD) for one in accounts]) == (1, [True, True])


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
    typed = names.clean_name(SALEM_LONG)
    Instructor.objects.update(full_name=typed, normalised_name=normalise_instructor(typed))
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
    assert (question["why"], question["people"][0]["same_allowed"]) == ("department", True)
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
    own, _ = names.teacher_of(
        names.typed(AHMAD, TEACHER, source="teacher_screen", by="head.is"), department="IS"
    )
    for answer in ("", ANOTHER):
        renamed = {"id": own.pk, "full_name": SALEM, "person": answer}
        refused = post(head, "instructors_update", renamed)
        error = refused.json()["error"]
        assert (refused.status_code, error["code"]) == (409, "NAME_IN_USE")
        assert "details" not in error
    assert not own.person.names.filter(key=names.name_key(SALEM)).exists()


def test_a_name_of_marks_only_is_no_name(boss):
    for typed in (NO_NAME, "null", None):
        refused = post(boss, "instructors_create", {"full_name": typed, "department": "CS"})
        assert refused.status_code == 400
    advisor = {"advisor_id": "7", "full_name": NO_NAME, "email": "a@x.test", "department": "CS"}
    assert "required" in post(boss, "advisor_upsert", advisor).json()["error"]
    student(1, NO_NAME)
    assert "Skipped placeholder" in seed(dry_run=True)
    assert not Person.objects.exists()


def test_a_rename_takes_the_list_before_the_teachers_row(boss, monkeypatch):
    """A page of names holds the list and then needs the rows of its teachers."""
    row, hold, before = teacher(SALEM), names.hold_the_list, []

    def held() -> None:
        ran = connection.queries[captured.initial_queries :]
        before.append([one for one in ran if "instructors" in one["sql"]])
        hold()

    monkeypatch.setattr(names, "hold_the_list", held)
    with CaptureQueriesContext(connection) as captured:
        post(boss, "instructors_update", {"id": row.pk, "full_name": AHMAD})
    assert before[0] == []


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
    assert refused.status_code == 409
    assert [(who["id"], who["same_allowed"]) for who in question["people"]] == [
        (other.person_id, False)
    ]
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


def test_whoever_already_has_such_a_row_cannot_be_meant(boss):
    typed = {"full_name": SALEM, "email": "a@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", {**typed, "advisor_id": "7"}).status_code == 200
    double = {**typed, "advisor_id": "8", "email": "b@x.test"}
    assert post(boss, "advisor_upsert", {**double, "person": ANOTHER}).status_code == 200
    third = {**typed, "advisor_id": "9", "email": "c@x.test"}
    for person_id in ("", *map(str, Person.objects.values_list("pk", flat=True))):
        refused = post(boss, "advisor_upsert", {**third, "person": person_id})
        people = refused.json()["question"]["people"]
        assert [who["same_allowed"] for who in people] == [False, False]
    assert (Person.objects.count(), AcademicAdvisor.objects.count()) == (2, 2)


def test_of_two_people_only_the_one_who_does_not_teach_yet_can_be_the_new_teacher(boss):
    teaches = teacher(SALEM)
    advises = AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    key = names.name_key(SALEM)
    settled = names.settle([Incoming(SALEM)], ADVISOR, source="portal", answers={key: ANOTHER})
    advises.refresh_from_db()
    assert advises.person == settled.people[key] != teaches.person
    typed = {"full_name": SALEM_LONG, "department": "CS"}
    refused = post(boss, "instructors_create", typed)
    people = refused.json()["error"]["details"]["question"]["people"]
    assert [(who["id"], who["same_allowed"]) for who in people] == [
        (teaches.person_id, False),
        (advises.person_id, True),
    ]
    again = post(boss, "instructors_create", {**typed, "person": str(teaches.person_id)})
    assert (again.status_code, Instructor.objects.count()) == (409, 1)
    made = post(boss, "instructors_create", {**typed, "person": str(advises.person_id)})
    assert (made.status_code, advises.person.teacher.full_name) == (
        201,
        SALEM_LONG.replace("  ", " "),
    )


def test_saving_an_older_advisor_finds_the_teacher_and_the_login(boss):
    row = teacher(SALEM)
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    account = User.objects.create(username="old.login")
    UserScope.objects.create(user=account, advisor_id="7")
    typed = {"advisor_id": "7", "full_name": SALEM, "email": "a@x.test", "department": "CS"}
    assert post(boss, "advisor_upsert", typed).status_code == 200
    assert AcademicAdvisor.objects.get().person == row.person
    assert Person.objects.get().user == account


# ── Accounts ─────────────────────────────────────────────────────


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
    second = {**account, "username": "salem.2"}
    for answer in ("", str(advisor.person_id)):  # one account each
        refused = post(boss, "person_create", {**second, "person": answer})
        (who,) = refused.json()["question"]["people"]
        assert (refused.status_code, who["same_allowed"]) == (409, False)
    assert not User.objects.filter(username="salem.2").exists()
    assert Person.objects.get().user == user
    fresh = {**account, "name": AHMAD, "username": "ahmad.r"}
    assert post(boss, "person_create", fresh).json()["ok"] is True
    assert Person.objects.get(user__username="ahmad.r").name == AHMAD


def test_a_new_account_and_its_person_are_made_together_or_not_at_all(boss, roles_on, monkeypatch):
    student(1, SALEM)
    seed()
    User.objects.filter(is_superuser=False).delete()

    def busy(*_args: object) -> None:
        raise RoleChangeRefused("BUSY", "Try again.", "حاول مرة أخرى.")

    monkeypatch.setattr(writer, "link_advisor", busy)
    account = {"name": SALEM, "username": "salem.g", "first_password": PASSWORD}
    assert post(boss, "person_create", account).json()["code"] == "BUSY"
    assert not User.objects.filter(username="salem.g").exists()
    assert Person.objects.get().user is None


def test_an_account_somebody_has_gets_their_students_only_after_a_yes(roles_on):
    row = teacher(SALEM)
    head = person("salem.g", role("head", department("CS")))
    Person.objects.filter(pk=row.person_id).update(user=head)
    student(1, SALEM)
    accounts = User.objects.count()
    output = seed()
    assert ("ASK" in output, "(account)" in output) == (True, True)
    assert "are already here" not in output  # nobody has said so yet
    assert (Student.objects.get().advisor_id, AcademicAdvisor.objects.count()) == (SALEM, 0)
    seed(same=[SALEM])
    advisor = AcademicAdvisor.objects.get()
    assert (advisor.person, Student.objects.get().advisor_id) == (row.person, advisor.advisor_id)
    head.userscope.refresh_from_db()
    assert head.userscope.advisor_id == advisor.advisor_id
    assert {one.role for one in writer.specs_of(head.pk)} == {"head", "advisor"}
    assert User.objects.count() == accounts


def test_an_advisor_who_becomes_head_stays_the_advisor_of_the_next_students(roles_on):
    student(1, SALEM)
    seed()
    advisor = AcademicAdvisor.objects.get()
    user = advisor.person.user
    writer.set_roles(ACTOR, user.pk, [role("head", department("CS"))])
    accounts = User.objects.count()
    student(2, SALEM)
    told = seed(dry_run=True)
    assert f"keeps {user.username}" in told and "no advisor role" not in told
    seed()
    assert Student.objects.get(pk=2).advisor_id == advisor.advisor_id
    student(3, AHMAD)
    seed()
    assert User.objects.count() == accounts + 1  # the one of the new advisor
    # The new one is called the same as well: the account still has the number.
    new = AcademicAdvisor.objects.exclude(pk=advisor.pk).get()
    names.add_spelling(new.person, SALEM, source="advisor_screen")
    seed()
    assert User.objects.count() == accounts + 1
    assert {one.role for one in writer.specs_of(user.pk)} == {"head", "advisor"}
    assert UserScope.objects.get(user=user).advisor_id == advisor.advisor_id


def test_an_older_advisor_whose_name_has_an_account_gets_no_second_one(roles_on):
    row = teacher(SALEM)
    head = person("salem.g", role("head", department("CS")))
    Person.objects.filter(pk=row.person_id).update(user=head)
    AcademicAdvisor.objects.create(advisor_id="7", full_name=SALEM, email="a@x.test")
    accounts = User.objects.count()
    student(1, "7")
    assert "salem.g is this person's account and has no advisor role" in seed()
    student(2, SALEM)
    assert "keeps salem.g (no advisor role)" in seed()
    advisor = AcademicAdvisor.objects.get()
    assert (advisor.person, advisor.email) == (row.person, "a@x.test")
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {"7"}
    assert User.objects.count() == accounts
    assert {one.role for one in writer.specs_of(head.pk)} == {"head"}


def test_an_advisor_typed_for_somebody_with_an_account_gets_no_second_one(roles_on):
    """The row says whose number it is, also when another advisor has the name as well."""
    row, other = teacher(SALEM), teacher(AHMAD)
    head = person("salem.g", role("head", department("CS")))
    Person.objects.filter(pk=row.person_id).update(user=head)
    names.write_advisor("7", SALEM, "a@x.test", "CS", row.person)
    names.write_advisor("8", AHMAD, "b@x.test", "CS", other.person)
    names.add_spelling(other.person, SALEM, source="advisor_screen")
    accounts = User.objects.count()
    student(1, "7")
    assert "salem.g is this person's account and has no advisor role" in seed()
    assert User.objects.count() == accounts


def test_another_advisor_with_the_name_of_an_account_gets_their_own(roles_on):
    row = teacher(SALEM)
    head = person("salem.g", role("head", department("CS")))
    Person.objects.filter(pk=row.person_id).update(user=head)
    student(1, SALEM)
    seed(another=[SALEM])
    advisor = AcademicAdvisor.objects.get()
    assert advisor.person_id != row.person_id
    assert advisor.person.user_id not in {None, head.pk}
    assert {one.role for one in writer.specs_of(head.pk)} == {"head"}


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


def _advisor_and_deputy() -> tuple[Person, Person]:
    """Salem advises; Noura, a teacher with an account of her own, is linked to his number."""
    student(1, SALEM)
    seed()
    advisor, deputy = Person.objects.get(), teacher(NOURA).person
    Person.objects.filter(pk=deputy.pk).update(user=person("noura"))
    deputy.refresh_from_db()
    writer.link_advisor(ACTOR, deputy.user_id, advisor.advisor.advisor_id)
    return advisor, deputy


@pytest.mark.parametrize("goes", ["deleted", "linked to nobody", "linked to another"])
def test_the_next_account_of_an_advisor_is_theirs_when_the_first_goes(roles_on, goes):
    advisor, deputy = _advisor_and_deputy()
    first, number = advisor.user, advisor.advisor.advisor_id
    second, _third = (person(one, role("advisor"), advisor_id=number) for one in ("b", "c"))
    names.write_advisor("77", AHMAD, "a@x.test", "CS", names.new_person(AHMAD, source=ADVISOR))
    if goes == "deleted":
        writer.delete_account(ACTOR, first.pk)
    else:
        writer.link_advisor(ACTOR, first.pk, "77" if goes == "linked to another" else "")
    accounts = dict(Person.objects.values_list("pk", "user"))
    # Not the account of Noura, which is somebody's.
    assert (accounts[advisor.pk], accounts[deputy.pk]) == (second.pk, deputy.user_id)
    assert User.objects.filter(pk=first.pk, person__isnull=True).exists() == (
        goes == "linked to nobody"
    )


def test_the_account_with_the_number_is_theirs_when_the_one_without_it_is_deleted(roles_on):
    advisor = names.new_person(AHMAD, source=ADVISOR)
    names.write_advisor("77", AHMAD, "a@x.test", "CS", advisor)
    head = person("head", role("head", department("CS")))
    Person.objects.filter(pk=advisor.pk).update(user=head)
    other = person("ahmad", role("advisor"), advisor_id="77")
    assert Person.objects.get().user == head
    writer.delete_account(ACTOR, head.pk)
    assert Person.objects.get().user == other


def test_the_link_says_whose_the_account_of_a_teacher_is(roles_on):
    """Where the advisor has none; the teacher stays, with what they teach."""
    deputy = teacher(NOURA).person
    user = person("noura", role("advisor"))
    Person.objects.filter(pk=deputy.pk).update(user=user)
    advisor = names.new_person(AHMAD, source=ADVISOR)
    names.write_advisor("77", AHMAD, "a@x.test", "CS", advisor)
    writer.link_advisor(ACTOR, user.pk, "77")
    accounts = dict(Person.objects.values_list("pk", "user"))
    assert accounts == {deputy.pk: None, advisor.pk: user.pk}


def test_a_save_of_roles_does_not_change_whose_an_account_is(roles_on):
    advisor, deputy = _advisor_and_deputy()
    writer.delete_account(ACTOR, advisor.user_id)
    writer.set_roles(ACTOR, deputy.user_id, [role("head", department("CS"))])
    accounts = dict(Person.objects.values_list("pk", "user"))
    assert (accounts[advisor.pk], accounts[deputy.pk]) == (None, deputy.user_id)


def test_the_older_roles_do_not_change_it_either():
    """With the older roles each save, and each run of Seed Advisors, writes the link again."""
    first, second = (names.new_person(name, source=ADVISOR) for name in (AHMAD, SALEM))
    names.write_advisor("77", AHMAD, "a@x.test", "CS", first)
    names.write_advisor("78", SALEM, "b@x.test", "CS", second)
    user = User.objects.create_user("ahmad")
    set_user_scope(user.pk, advisor_id="77")
    UserScope.objects.filter(user=user).update(advisor_id="78")  # before the list
    set_user_scope(user.pk, advisor_id="78 ", departments="CS")
    assert dict(Person.objects.values_list("pk", "user")) == {first.pk: user.pk, second.pk: None}
    set_user_scope(user.pk, advisor_id="")
    assert not Person.objects.filter(user=user).exists()
    set_user_scope(user.pk, advisor_id="78")
    assert dict(Person.objects.values_list("pk", "user")) == {first.pk: None, second.pk: user.pk}


def test_the_people_page_shows_who_has_no_account(boss, roles_on, django_assert_num_queries):
    from core.services.access import people

    teacher(SALEM)
    teacher(AHMAD, side="F")
    page = boss.get(f"{reverse('user_management_page')}?state=person").content.decode()
    assert SALEM in page and AHMAD in page
    assert re.search(r'aria-current="page">Without an account <span[^>]*><bdi[^>]*>2<', page)
    assert (
        AHMAD
        not in boss.get(
            f"{reverse('user_management_page')}?state=person&q={SALEM[:4]}"
        ).content.decode()
    )
    both = list(people.without_account())
    for some in (both, both[:1]):
        # The open terms, advisors, teachers; students only for advisors.
        with django_assert_num_queries(3):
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
