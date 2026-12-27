"""``people_convert``: the advisors and teachers who are older than the list of people.

One person each, joined by name, asked where something speaks against it, and nothing but the
list and the links to it is written. All names here are invented.
"""

from __future__ import annotations

import json
from io import StringIO
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from core.models import (
    AcademicAdvisor,
    AuditLog,
    CourseInstructor,
    Instructor,
    InstructorTimeRule,
    Person,
    SectionInstructor,
    Student,
    UserScope,
)
from core.services import people_names, people_repair
from core.services.access import writer
from core.services.people_names import ACCOUNT, ADVISOR_SCREEN, TEACHER_SCREEN
from tests.access_kit import ACTOR, department, keep_superuser, person, role
from tests.test_people_repair import everything, spellings, students

pytestmark = pytest.mark.django_db

SAMI, SAMI_SPACED, SAMI_LONG = "Sami Alpha", "Sami  Alpha", "Sami Omar Alpha"
MONA, NOOR = "Mona Beta", "Noor Gamma"


@pytest.fixture(autouse=True)
def _on(settings):
    settings.ACCESS_ROLES_ENABLED = True
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    keep_superuser()


def advisor(number: str, name: str, side: str = "", department: str = "CS") -> AcademicAdvisor:
    if side:
        students(number, 1, side)
    return AcademicAdvisor.objects.create(
        advisor_id=number, full_name=name, email=f"{number}@x.test", department=department
    )


def teacher(name: str, side: str = "", department: str = "CS") -> Instructor:
    row = Instructor.objects.create(
        full_name=name,
        normalised_name=people_names.normalise_instructor(name),
        department=department,
    )
    if side:
        SectionInstructor.objects.create(
            academic_year="1448", term="1", course_key="CS111", section=f"{side}1", instructor=row
        )
    return row


def account(username: str, *roles: Any, link: str = "") -> User:
    """As the older code left it: the list knows nothing about it."""
    user = person(username, *roles, advisor_id=link)
    Person.objects.filter(user=user).delete()
    return user


def older_link(user: User, number: str) -> None:
    """The older code links an account without a word to the list."""
    UserScope.objects.filter(user=user).update(advisor_id=number)


def convert(*answers: str) -> str:
    """Look first, which writes nothing, and then the real run."""
    said, before = look(*answers), everything()
    assert before == everything()
    out = StringIO()
    call_command("people_convert", "--apply", *answers, stdout=out)
    assert said.splitlines()[:-1] == out.getvalue().splitlines()[:-1]
    return out.getvalue()


def look(*answers: str) -> str:
    before, out = everything(), StringIO()
    call_command("people_convert", *answers, stdout=out)
    assert everything() == before
    assert "Nothing was written" in out.getvalue().splitlines()[-1]
    return out.getvalue()


def refused(text: str, *arguments: str) -> None:
    before = everything()
    with pytest.raises(CommandError, match=text):
        call_command("people_convert", *arguments, stdout=StringIO())
    assert everything() == before


def person_of(model: Any, name: str) -> Person:
    return model.objects.get(full_name=name).person


def without_the_list(tables: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Everything but the list, the links to it and the audit log."""
    ours = ("core.Person", "core.PersonName", "core.AuditLog")
    linked = ("core.AcademicAdvisor", "core.Instructor")
    return {
        table: [{**row, "person_id": None} for row in rows] if table in linked else rows
        for table, rows in tables.items()
        if table not in ours
    }


def last_audit() -> dict[str, Any]:
    return json.loads(AuditLog.objects.filter(action="people.convert").latest("pk").details_json)


# ── The old rows ─────────────────────────────────────────────────


def test_every_advisor_and_every_teacher_gets_a_person_and_nothing_else_changes():
    advisor("7", SAMI, "M")
    sami = account("sami", role("advisor"), link="7")
    advisor("10", MONA)
    row = teacher(SAMI_SPACED, "M")
    CourseInstructor.objects.create(program="CS", course_code="CS111", section="M", instructor=row)
    InstructorTimeRule.objects.create(
        instructor=row, kind="unavailable", day_mask=1, start_minute=0, end_minute=600
    )
    teacher(NOOR, "F")
    account("head", role("head", department("CS")))
    before = without_the_list(everything())

    said = convert()

    assert without_the_list(everything()) == before
    one = person_of(AcademicAdvisor, SAMI)
    assert (one.teacher.full_name, one.user, one.name) == (SAMI_SPACED, sami, SAMI)
    assert [(name.spelling, name.source) for name in one.names.all()] == [(SAMI, ADVISOR_SCREEN)]
    noor = person_of(Instructor, NOOR)
    assert [(name.spelling, name.source) for name in noor.names.all()] == [(NOOR, TEACHER_SCREEN)]
    assert (noor.user_id, person_of(AcademicAdvisor, MONA).user_id) == (None, None)
    assert Person.objects.count() == 3
    assert "advisors: 2 in all; now a new person 2, now joined with somebody who is" in said
    assert "teachers: 2 in all; now a new person 1, now joined with somebody who is there 1" in said
    assert "people: 0 before, 3 now; with an account: 0 before, 1 now" in said
    # Whom the list does not know yet.
    assert "NOBODY'S ACCOUNT: head\n" in said and "NOBODY'S ACCOUNT: the-superuser\n" in said
    assert "NOBODY'S ACCOUNT: sami" not in said
    assert last_audit() == {
        "advisors": {"new": 2, "joined": 0, "asked": 0},
        "teachers": {"new": 1, "joined": 1, "asked": 0},
    }


def test_a_second_run_changes_nothing():
    advisor("7", SAMI)
    account("sami", role("advisor"), link="7")
    teacher(MONA)
    convert()
    before = everything()
    assert "All was done." in convert()
    assert everything() == before


def test_a_row_made_by_older_code_meanwhile_gets_its_person():
    teacher(MONA)
    convert()
    advisor("7", MONA)
    account("mona", role("advisor"), link="7")
    convert()
    one = Person.objects.get()
    assert (one.advisor.pk, one.teacher.full_name, one.user.username) == ("7", MONA, "mona")


def test_a_name_that_only_a_record_had_becomes_known():
    """Older code gave the teacher this name, and then made an advisor with it."""
    row = teacher(SAMI)
    convert()
    Instructor.objects.filter(pk=row.pk).update(full_name=MONA)
    advisor("8", MONA)
    assert "now joined with somebody who is there 1" in convert()
    assert spellings(Person.objects.get()) == [MONA, SAMI]


def test_a_row_that_names_nobody_stays_out():
    advisor("7", "null")
    advisor(SAMI, SAMI)  # the name as its number
    row = teacher(" - ")
    said = convert()
    assert not Person.objects.exists()
    for line in ("advisor 7: null", f"advisor {SAMI}: {SAMI}", f"teacher {row.pk}:  - "):
        assert f"LEFT OUT: {line}\n" in said


# ── A question ───────────────────────────────────────────────────


def test_a_question_about_an_advisor_says_whom_they_have():
    teacher(SAMI, "F")
    convert()
    advisor("7", SAMI, "M", "IS,AI")
    assert (
        f"ASK: {SAMI} - the name is already here (side): {SAMI}: Teacher (1 section), F, CS. "
        "This one: an advisor, M, AI, IS. The same person?\n"
    ) in look()


def test_nothing_is_written_before_every_question_has_its_answer():
    advisor("7", SAMI, "M")
    teacher(SAMI, "F")
    advisor("8", MONA, department="IS")
    teacher(MONA)
    said = look()
    assert look() == said
    here = "the name is already here"
    assert (
        f"ASK: {SAMI} - {here} (side): {SAMI}: Advisor no. 7 (1 student), M, CS. "
        "This one: a teacher, F, CS. The same person?\n"
    ) in said
    assert (
        f"ASK: {MONA} - {here} (department): {MONA}: Advisor no. 8 (0 students), side unknown, IS. "
        "This one: a teacher, side unknown, CS. The same person?\n"
    ) in said
    assert "to be asked 2" in said and "LEFT OUT" not in said
    refused("Answer every ASK line first", "--apply")
    refused("Answer every ASK line first", "--apply", "--same", SAMI)
    convert("--same", SAMI_SPACED, "--another", MONA)
    assert person_of(Instructor, SAMI) == person_of(AcademicAdvisor, SAMI)
    assert person_of(Instructor, MONA) != person_of(AcademicAdvisor, MONA)
    assert Person.objects.count() == 3
    assert (last_audit()["same"], last_audit()["another"]) == ([SAMI_SPACED], [MONA])


def test_an_answer_nobody_asked_for_is_refused():
    advisor("7", SAMI, "M")
    teacher(SAMI, "F")
    refused(f"No question is open about this name: {MONA}", "--same", SAMI, "--same", MONA)
    refused("No question is open about this name: null", "--same", SAMI, "--another", "null")
    refused(f"Both answers are given for {SAMI}", "--same", SAMI, "--another", SAMI)
    convert("--same", SAMI)
    refused(f"No question is open about this name: {SAMI}", "--apply", "--same", SAMI)


def test_the_same_person_cannot_be_said_where_two_have_the_name():
    for number in ("7", "8"):
        advisor(number, SAMI)
    teacher(SAMI)
    assert "the name is already here (several)" in look()
    refused("Several people have the name Sami Alpha", "--same", SAMI)
    said = convert("--another", SAMI)
    assert Person.objects.count() == 3
    assert (
        f"ONE NAME, OR NEARLY: {SAMI}: Advisor no. 7 (0 students) | "
        f"{SAMI}: Advisor no. 8 (0 students) | {SAMI}: Teacher (0 sections)\n"
    ) in said


@pytest.mark.parametrize("there", ["teacher", "advisor"])
def test_which_of_two_with_one_name_is_meant_is_asked(there):
    """Not simply the first of them."""
    first, second = (teacher, advisor) if there == "teacher" else (advisor, teacher)
    arguments = {teacher: [(SAMI,), (SAMI_SPACED,)], advisor: [("7", SAMI), ("9", SAMI)]}
    first(*arguments[first][0])
    convert()
    for one in arguments[second]:
        second(*one)
    assert look().count(f"ASK: {SAMI}") == 2
    refused("Several people have the name", "--same", SAMI)
    convert("--another", SAMI)
    assert Person.objects.count() == 3
    # One of the three can be meant by a new one, and that is still a question.
    advisor("10", SAMI)
    assert "the name is already here (several)" in look()
    refused("Several people have the name", "--same", SAMI)


def test_people_with_nearly_one_name_are_told():
    advisor("7", "أحمد الراشد")
    teacher("احمد راشد")
    teacher(MONA)
    said = convert()
    assert Person.objects.count() == 3
    assert said.count("ONE NAME, OR NEARLY") == 1
    assert "احمد راشد: Teacher (0 sections)" in said


# ── The accounts ─────────────────────────────────────────────────


def signs_in(*names: str) -> list[str | None]:
    """The username each of these advisors has."""
    users = [person_of(AcademicAdvisor, name).user for name in names]
    return [user and user.username for user in users]


@pytest.mark.parametrize("teaches", [False, True])
def test_two_names_are_not_one_person_because_of_an_account(teaches):
    """Mona may only stand in for Sami."""
    advisor("7", SAMI)
    mona = people_names.new_person(MONA, source=ACCOUNT)
    Person.objects.filter(pk=mona.pk).update(user=account("mona", link="7"))
    if teaches:
        Instructor.objects.filter(pk=teacher(MONA).pk).update(person=mona)
    said = convert()
    assert (signs_in(SAMI), Person.objects.get(user__username="mona")) == ([None], mona)
    assert (spellings(mona), hasattr(mona, "advisor")) == ([MONA], False)
    what = "Teacher (0 sections), " if teaches else ""
    assert (
        "A DEPUTY'S ACCOUNT? mona, linked to advisor no. 7, is of Mona Beta: "
        f"{what}Account mona\n" in said
    )


def test_an_account_that_older_code_linked_to_another_advisor_is_told():
    advisor("7", SAMI)
    advisor("8", MONA)
    sami, mona = (account(f"user{link}", role("advisor"), link=link) for link in "78")
    assert "A DEPUTY'S ACCOUNT?" not in convert()
    older_link(sami, "8")
    older_link(mona, "7")
    said = convert()
    assert "All was done." in said
    assert signs_in(SAMI, MONA) == ["user7", "user8"]
    assert "A DEPUTY'S ACCOUNT? user7, linked to advisor no. 8, is of Sami Alpha: Advisor" in said
    assert "A DEPUTY'S ACCOUNT? user8, linked to advisor no. 7, is of Mona Beta: Advisor" in said
    # What the runbook says about it: take the links away, save, and set them again.
    for number in ("", "8"):
        writer.link_advisor(ACTOR, sami.pk, number)
    for number in ("", "7"):
        writer.link_advisor(ACTOR, mona.pk, number)
    assert signs_in(SAMI, MONA) == ["user8", "user7"]
    assert "A DEPUTY'S ACCOUNT?" not in convert()


def test_an_account_that_older_code_made_is_its_advisors():
    advisor("7", SAMI)
    convert()
    older_link(account("sami", role("advisor")), "7")
    said = convert()
    assert signs_in(SAMI) == ["sami"]
    assert "with an account: 0 before, 1 now" in said
    assert last_audit()["advisors"] == {"new": 0, "joined": 0, "asked": 0}


@pytest.mark.parametrize("teaches", [False, True])
def test_a_deputy_keeps_their_account_when_the_advisors_own_is_deleted(teaches):
    advisor("7", SAMI)
    if teaches:
        teacher(MONA)
    own = account("sami", role("advisor"), link="7")
    convert()
    deputy = account("mona", role("advisor"))
    mona = Person.objects.filter(name=MONA).first() or people_names.new_person(MONA, source=ACCOUNT)
    Person.objects.filter(pk=mona.pk).update(user=deputy)
    writer.link_advisor(ACTOR, deputy.pk, "7")
    writer.delete_account(ACTOR, own.pk, confirmed=True)
    assert "All was done." in convert()
    assert (signs_in(SAMI), Person.objects.get(user=deputy)) == ([None], mona)
    assert not people_names.advisor_ids_named(MONA)


def test_a_deputy_who_becomes_an_advisor_keeps_their_account():
    advisor("7", SAMI)
    account("sami", role("advisor"), link="7")
    convert()
    deputy = account("mona", role("advisor"), link="7")
    mona = people_names.new_person(MONA, source=ACCOUNT)
    Person.objects.filter(pk=mona.pk).update(user=deputy)
    people_names.write_advisor("8", MONA, "8@x.test", "CS", mona)
    assert "All was done." in convert()
    assert signs_in(SAMI, MONA) == ["sami", "mona"]


def test_a_second_account_that_older_code_linked_does_not_push_out_the_first():
    lower, theirs = account("a", role("advisor")), account("b", role("advisor"), link="7")
    advisor("7", SAMI)
    convert()
    older_link(lower, "7")
    assert "All was done." in convert()
    assert Person.objects.get().user == theirs


def test_an_account_that_older_code_only_unlinked_is_told():
    advisor("7", SAMI)
    first = account("first", role("advisor"), link="7")
    convert()
    head = people_names.new_person(MONA, source=ACCOUNT)
    Person.objects.filter(pk=head.pk).update(user=account("advises.nobody"))
    older_link(first, "")
    older_link(account("second", role("advisor")), "7")
    said = convert()
    assert signs_in(SAMI) == ["first"]
    assert "NOT LINKED TO THE NUMBER: first, is of Sami Alpha: Advisor no. 7" in said
    assert said.count("NOT LINKED TO THE NUMBER") == 1
    assert "NOBODY'S ACCOUNT: second, linked to advisor no. 7\n" in said
    # What the runbook says about it.
    for number in ("7", ""):
        writer.link_advisor(ACTOR, first.pk, number)
    assert signs_in(SAMI) == ["second"]
    assert "NOT LINKED TO THE NUMBER" not in convert()


def test_a_head_who_advises_keeps_their_own_account():
    """Not linked to the number does not say that it is somebody else's."""
    head = account("head", role("head", department("CS")))
    known = people_names.new_person(SAMI, source=ACCOUNT)
    Person.objects.filter(pk=known.pk).update(user=head)
    advisor("7", SAMI)
    convert()
    said = convert()
    assert "All was done." in said and "A DEPUTY'S ACCOUNT?" not in said
    assert "NOT LINKED TO THE NUMBER: head, is of Sami Alpha: Advisor no. 7" in said
    assert (Person.objects.get().user, person_of(AcademicAdvisor, SAMI)) == (head, known)


@pytest.mark.parametrize("beside_another", [False, True])
def test_an_account_that_older_code_moved_to_an_advisor_it_made(beside_another):
    advisor("7", SAMI)
    user = account("sami", role("advisor"), link="7")
    convert()
    advisor("8", MONA)
    if beside_another:
        older_link(account("nobodys"), "8")
    older_link(user, "8")
    assert "A DEPUTY'S ACCOUNT? sami, linked to advisor no. 8, is of Sami Alpha" in convert()
    assert signs_in(SAMI, MONA) == ["sami", "nobodys" if beside_another else None]


def test_the_switched_off_account_of_a_deputy_is_not_given_to_the_advisor():
    advisor("7", SAMI)
    convert()
    mona, noor = (people_names.new_person(name, source=ACCOUNT) for name in (MONA, NOOR))
    for username, one in (("mona", mona), ("noor", noor)):
        Person.objects.filter(pk=one.pk).update(user=account(username, role("advisor")))
    older_link(User.objects.get(username="noor"), "7")
    told = people_repair.same(ACTOR, mona.pk, noor.pk)
    people_repair.same(ACTOR, mona.pk, noor.pk, seen=told.seen, confirmed=True)
    assert "All was done." in convert()
    assert (signs_in(SAMI), Person.objects.get(pk=mona.pk).user.username) == ([None], "mona")


def test_the_first_account_of_the_number_counts_also_when_only_the_second_is_on_the_list():
    advisor("7", SAMI)
    first, second = account("sami"), account("deputy")
    for user in (first, second):
        older_link(user, "7")
    deputy = people_names.new_person(MONA, source=ACCOUNT)
    Person.objects.filter(pk=deputy.pk).update(user=second)
    convert()
    deputy.refresh_from_db()
    assert (person_of(AcademicAdvisor, SAMI).user, deputy.user) == (first, second)
    assert (spellings(deputy), hasattr(deputy, "advisor")) == ([MONA], False)


@pytest.mark.parametrize("later", [False, True])
def test_of_two_accounts_with_one_number_the_first_is_the_advisors(later):
    advisor("7", SAMI)
    if later:
        convert()
    first = account("first")
    older_link(first, "7")
    older_link(account("second"), "7")
    older_link(account("astray"), "99")
    said = convert()
    assert Person.objects.get().user == first
    assert "NOBODY'S ACCOUNT: second, linked to advisor no. 7\n" in said
    assert "NOBODY'S ACCOUNT: astray, linked to advisor no. 99\n" in said


# ── What keeps it safe ───────────────────────────────────────────


@pytest.mark.parametrize(
    "write",
    [
        lambda: Student.objects.update(advisor_id="8"),
        lambda: AcademicAdvisor.objects.update(department="IS"),
        lambda: Instructor.objects.all().delete(),
        lambda: connection.cursor().execute('DELETE FROM "person_names" WHERE id > 0'),
        lambda: User.objects.create(username="somebody"),
        lambda: connection.cursor().execute("with one as (select 1) update people set name = ''"),
    ],
)
def test_a_write_to_anything_else_undoes_all(write, monkeypatch):
    advisor("7", SAMI, "M")
    teacher(MONA)
    account("sami", role("advisor"), link="7")
    monkeypatch.setattr(people_names, "link_account", lambda *_args: write())
    refused("Undone: it was about to do something else", "--apply")


def test_it_waits_for_nobody_for_long(monkeypatch):
    def busy(*_args: Any, **_options: Any) -> None:
        raise writer.RoleChangeRefused("BUSY", "Other work is changing the same records.", "")

    monkeypatch.setattr(writer, "alone", busy)
    refused("Other work is changing the same records", "--apply")
