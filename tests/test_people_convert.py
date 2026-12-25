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
from core.services import people_names
from core.services.access import writer
from core.services.people_names import ACCOUNT, ADVISOR_SCREEN, TEACHER_SCREEN
from tests.access_kit import department, keep_superuser, person, role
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
        SectionInstructor.objects.create(course_key="CS111", section=f"{side}1", instructor=row)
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


@pytest.mark.parametrize("teaches", [False, True])
def test_whoever_signs_in_with_the_account_of_the_number_is_the_advisor(teaches):
    advisor("7", SAMI_LONG)
    user = account("sami", role("advisor"), link="7")
    known = people_names.new_person(SAMI, source=ACCOUNT)
    Person.objects.filter(pk=known.pk).update(user=user)
    if teaches:
        Instructor.objects.filter(pk=teacher(SAMI).pk).update(person=known)
    said = convert()
    one = Person.objects.get()
    assert (one.pk, one.user, one.advisor.pk) == (known.pk, user, "7")
    assert spellings(one) == [SAMI, SAMI_LONG]
    assert "now a new person 0, now joined with somebody who is there 1" in said


def test_an_account_that_older_code_linked_to_another_number_is_followed():
    first, second, third = (
        advisor(number, name) for number, name in zip("789", (SAMI, MONA, NOOR), strict=True)
    )
    one, two = (account(f"user{link}", role("advisor"), link=link) for link in "78")
    convert()

    def signs_in() -> list[str | None]:
        rows = (AcademicAdvisor.objects.get(pk=row.pk) for row in (first, second, third))
        return [row.person.user and row.person.user.username for row in rows]

    assert signs_in() == ["user7", "user8", None]
    older_link(one, "8")
    older_link(two, "7")
    before = without_the_list(everything())
    convert()
    assert signs_in() == ["user8", "user7", None]
    assert without_the_list(everything()) == before
    older_link(two, "9")
    convert()
    assert signs_in() == [None, "user7", "user8"]
    assert last_audit()["advisors"] == {"new": 0, "joined": 0, "asked": 0}
    # Linked to nobody it is still theirs, also when another account has the number.
    older_link(one, "")
    assert "All was done." in convert()
    older_link(two, "8")
    said = convert()
    assert signs_in() == [None, "user7", None]
    assert "NOBODY'S ACCOUNT: user8, linked to advisor no. 8\n" in said
    assert "with an account: 2 before, 1 now" in said


def test_a_second_account_that_older_code_linked_does_not_push_out_the_first():
    lower, theirs = account("a", role("advisor")), account("b", role("advisor"), link="7")
    advisor("7", SAMI)
    convert()
    older_link(lower, "7")
    assert "All was done." in convert()
    assert Person.objects.get().user == theirs


def test_a_head_who_advises_keeps_their_own_account():
    """Not linked to the number does not say that it is somebody else's."""
    head = account("head", role("head", department("CS")))
    known = people_names.new_person(SAMI, source=ACCOUNT)
    Person.objects.filter(pk=known.pk).update(user=head)
    advisor("7", SAMI)
    convert()
    assert "All was done." in convert()
    assert (Person.objects.get().user, person_of(AcademicAdvisor, SAMI)) == (head, known)


@pytest.mark.parametrize("beside_another", [False, True])
def test_an_account_that_older_code_moved_to_an_advisor_it_made(beside_another):
    advisor("7", SAMI)
    user = account("sami", role("advisor"), link="7")
    convert()
    advisor("8", MONA)
    if beside_another:
        older_link(account("deputy"), "8")
    older_link(user, "8")
    convert()
    assert person_of(AcademicAdvisor, SAMI).user is None
    assert person_of(AcademicAdvisor, MONA).user == user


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
