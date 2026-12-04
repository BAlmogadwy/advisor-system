"""seed_advisors after the 2026-12-03 re-scrape (owner decisions of that day).

- One sign-in per advisor: re-seeding after a new intake used to add a second
  account (``name_2``) for an advisor who already had one.
- Usernames use the first, second and last name parts, so two people who share
  their first two names no longer collide.
- The portal's placeholder ``null`` is not an advisor.
- New accounts share one first password and must set their own at first sign-in.
- Advisors that students already reach by id get the same one sign-in: that is
  production after a student-delta publish, which creates advisor rows but
  never accounts. ``--ask-password`` takes the first password at a hidden prompt.
"""

from __future__ import annotations

import getpass
import warnings
from io import StringIO

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import CommandError

from core.management.commands import seed_advisors as seed_command
from core.models import AcademicAdvisor, Student, UserScope
from core.services.rbac import ROLE_ADVISOR, ensure_role_groups, set_user_scope

pytestmark = pytest.mark.django_db

FIRST_PASSWORD = "SharedFirst!48213"
HARBI = "محمد عبدالله حمدي الحربي"
SAADI = "محمد عبدالله ضيف الله الصاعدي"


@pytest.fixture(autouse=True)
def _fast_test_passwords(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def _student(student_id: int, advisor: str, program: str = "AI") -> Student:
    return Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Seed Student",
        nationality="Saudi",
        status="Active",
        gpa=3.0,
        total_registered_credits=30,
        total_earned_credits=30,
        current_registered_credits=15,
        program=program,
        section="M",
        advisor_id=advisor,
    )


def _seed(**options: object) -> str:
    out = StringIO()
    call_command("seed_advisors", stdout=out, **options)
    return out.getvalue()


def test_seed_makes_one_flagged_account_per_advisor_and_skips_null() -> None:
    _student(4100001, HARBI)
    _student(4100002, SAADI, program="DS")
    _student(4100003, "null")

    output = _seed(password=FIRST_PASSWORD)

    harbi = AcademicAdvisor.objects.get(full_name=HARBI)
    saadi = AcademicAdvisor.objects.get(full_name=SAADI)
    assert not AcademicAdvisor.objects.filter(full_name__iexact="null").exists()
    assert Student.objects.get(student_id=4100001).advisor_id == harbi.advisor_id
    assert Student.objects.get(student_id=4100002).advisor_id == saadi.advisor_id
    assert Student.objects.get(student_id=4100003).advisor_id == "null"
    assert "Skipped placeholder value(s) ['null'] on 1 student(s)" in output

    scopes = {
        scope.user.username: scope
        for scope in UserScope.objects.select_related("user").filter(
            user__groups__name=ROLE_ADVISOR
        )
    }
    assert set(scopes) == {"mhmd_abdallh_alhrby", "mhmd_abdallh_alsaady"}
    assert scopes["mhmd_abdallh_alhrby"].advisor_id == harbi.advisor_id
    assert scopes["mhmd_abdallh_alsaady"].advisor_id == saadi.advisor_id
    for scope in scopes.values():
        assert scope.password_change_required is True
        assert scope.user.check_password(FIRST_PASSWORD)


def test_reseed_keeps_the_advisors_account_instead_of_adding_a_second() -> None:
    _student(4100001, HARBI)
    _seed(password=FIRST_PASSWORD)
    account = User.objects.get(username="mhmd_abdallh_alhrby")
    UserScope.objects.filter(user=account).update(password_change_required=False)
    advisor_id = Student.objects.get(student_id=4100001).advisor_id

    _student(4100004, HARBI, program="DS")  # a new intake, stored by name
    output = _seed(password=FIRST_PASSWORD)

    assert Student.objects.get(student_id=4100004).advisor_id == advisor_id
    assert list(User.objects.filter(groups__name=ROLE_ADVISOR)) == [account]
    scope = UserScope.objects.get(user=account)
    assert scope.advisor_id == advisor_id
    assert scope.departments == "AI;DS"
    assert scope.password_change_required is False
    assert "keeps mhmd_abdallh_alhrby" in output


def test_new_advisor_ids_skip_an_id_a_stale_account_still_holds() -> None:
    ensure_role_groups()
    stale = User.objects.create_user(username="stale_advisor", password=FIRST_PASSWORD)
    stale.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(stale.id, advisor_id="5")
    _student(4100001, HARBI)

    _seed(password=FIRST_PASSWORD)

    assert Student.objects.get(student_id=4100001).advisor_id == "6"
    assert UserScope.objects.get(user=stale).advisor_id == "5"
    assert UserScope.objects.get(user__username="mhmd_abdallh_alhrby").advisor_id == "6"


def test_a_name_two_advisor_rows_share_is_skipped() -> None:
    for advisor_id in ("1", "2"):
        AcademicAdvisor.objects.create(
            advisor_id=advisor_id,
            full_name=HARBI,
            email=f"a{advisor_id}@example.test",
            department="AI",
        )
    _student(4100001, HARBI)

    output = _seed(password=FIRST_PASSWORD)

    assert "share this name; merge them first" in output
    assert Student.objects.get(student_id=4100001).advisor_id == HARBI
    assert not User.objects.filter(groups__name=ROLE_ADVISOR).exists()


def test_dry_run_writes_nothing_and_prints_no_password() -> None:
    _student(4100001, HARBI)
    Group.objects.all().delete()  # a dry run must not even create the role groups

    output = _seed(dry_run=True)

    assert "Dry run -- no changes made." in output
    assert "password" not in output.lower()
    assert not Group.objects.exists()
    assert not User.objects.exists()
    assert not AcademicAdvisor.objects.exists()
    assert Student.objects.get(student_id=4100001).advisor_id == HARBI


# --- advisors that students already reach by id (production after a delta publish)


def _advisor_row(advisor_id: str, full_name: str, department: str = "AI") -> AcademicAdvisor:
    return AcademicAdvisor.objects.create(
        advisor_id=advisor_id,
        full_name=full_name,
        email=f"advisor{advisor_id}@placeholder.local",
        department=department,
    )


def _advisor_scopes() -> dict[str, UserScope]:
    return {
        scope.user.username: scope
        for scope in UserScope.objects.select_related("user").filter(
            user__groups__name=ROLE_ADVISOR
        )
    }


def test_published_advisors_get_one_flagged_sign_in_each() -> None:
    _advisor_row("1", HARBI)
    _advisor_row("2", SAADI, department="DS")
    _advisor_row("5", "عبدالله محمد الزهراني")  # no student: no sign-in
    _student(4100001, "1")
    _student(4100002, "1", program="DS")
    _student(4100003, "2", program="DS")

    output = _seed(password=FIRST_PASSWORD)

    scopes = _advisor_scopes()
    assert set(scopes) == {"mhmd_abdallh_alhrby", "mhmd_abdallh_alsaady"}
    harbi, saadi = scopes["mhmd_abdallh_alhrby"], scopes["mhmd_abdallh_alsaady"]
    assert (harbi.advisor_id, harbi.departments) == ("1", "AI;DS")
    assert (saadi.advisor_id, saadi.departments) == ("2", "DS")
    for scope in scopes.values():
        assert scope.password_change_required is True
        assert scope.user.check_password(FIRST_PASSWORD)
    # The rows and the students stay as the publish wrote them.
    assert list(
        AcademicAdvisor.objects.order_by("advisor_id").values_list(
            "advisor_id", "email", "department"
        )
    ) == [
        ("1", "advisor1@placeholder.local", "AI"),
        ("2", "advisor2@placeholder.local", "DS"),
        ("5", "advisor5@placeholder.local", "AI"),
    ]
    assert sorted(Student.objects.values_list("advisor_id", flat=True)) == ["1", "1", "2"]
    assert "Done: 2 advisor account(s) created" in output

    assert "Nothing to do." in _seed(password=FIRST_PASSWORD)
    assert len(_advisor_scopes()) == 2


def test_a_numbered_advisor_with_a_sign_in_keeps_it_even_when_inactive() -> None:
    _advisor_row("1", HARBI)
    _student(4100001, "1")
    ensure_role_groups()
    account = User.objects.create_user(
        username="harbi_old", password=FIRST_PASSWORD, is_active=False
    )
    account.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(account.id, advisor_id="1")

    output = _seed(password=FIRST_PASSWORD)

    assert "Nothing to do." in output
    assert list(User.objects.filter(groups__name=ROLE_ADVISOR)) == [account]


def test_an_advisor_id_without_a_usable_row_is_reported_not_signed_in() -> None:
    _student(4100001, "7")  # no advisor row carries 7
    _advisor_row("8", "null")
    _student(4100002, "8")
    _advisor_row("9", HARBI)
    _advisor_row("10", HARBI)
    _student(4100003, "9")
    _advisor_row("11", SAADI)
    _student(4100004, "11")

    output = _seed(password=FIRST_PASSWORD)

    assert "Skipped advisor id 7 on 1 student(s): no advisor row carries it." in output
    assert "Skipped advisor id 8 on 1 student(s): its advisor row has no usable name." in output
    assert (
        "Skipped advisor id 9 on 1 student(s): advisor rows ['10', '9'] share its name; "
        "merge them first." in output
    )
    assert set(_advisor_scopes()) == {"mhmd_abdallh_alsaady"}


def test_one_run_never_gives_an_advisor_two_sign_ins() -> None:
    _advisor_row("3", HARBI)
    _student(4100001, "3")
    _student(4100002, HARBI, program="DS")  # a new intake, stored by name

    output = _seed(password=FIRST_PASSWORD)

    scopes = _advisor_scopes()
    assert set(scopes) == {"mhmd_abdallh_alhrby"}
    assert (
        scopes["mhmd_abdallh_alhrby"].advisor_id,
        scopes["mhmd_abdallh_alhrby"].departments,
    ) == (
        "3",
        "AI;DS",
    )
    assert sorted(Student.objects.values_list("advisor_id", flat=True)) == ["3", "3"]
    assert "Done: 1 advisor account(s) created" in output


def test_dry_run_previews_published_advisors_without_writing() -> None:
    _advisor_row("1", HARBI)
    _student(4100001, "1")
    Group.objects.all().delete()

    output = _seed(dry_run=True)

    assert "Advisor ids on students with no sign-in yet (1):" in output
    assert "mhmd_abdallh_alhrby" in output
    assert "Dry run -- no changes made." in output
    assert "password" not in output.lower()
    assert not Group.objects.exists()
    assert not User.objects.exists()


def _typed(monkeypatch: pytest.MonkeyPatch, *answers: str, terminal: bool = True) -> list[str]:
    """Answer the hidden prompt with *answers*, one per call; returns the prompts shown."""
    prompts: list[str] = []
    replies = iter(answers)

    def fake_getpass(prompt: str = "") -> str:
        prompts.append(prompt)
        return next(replies)

    monkeypatch.setattr(seed_command.getpass, "getpass", fake_getpass)
    monkeypatch.setattr(seed_command, "_stdin_is_terminal", lambda: terminal)
    return prompts


def test_ask_password_takes_the_password_typed_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    _advisor_row("1", HARBI)
    _student(4100001, "1")
    prompts = _typed(monkeypatch, FIRST_PASSWORD, FIRST_PASSWORD)

    output = _seed(ask_password=True)

    assert len(prompts) == 2
    assert User.objects.get(username="mhmd_abdallh_alhrby").check_password(FIRST_PASSWORD)
    assert FIRST_PASSWORD not in output


@pytest.mark.parametrize(
    ("options", "answers", "terminal", "message"),
    [
        ({"ask_password": True}, (FIRST_PASSWORD, "Different!48213"), True, "two passwords differ"),
        ({"ask_password": True}, ("",), True, "No password was typed"),
        ({"ask_password": True}, (), False, "needs an interactive terminal"),
        ({"ask_password": True}, ("12345678", "12345678"), True, "breaks the password rules"),
        ({"password": "12345678"}, (), True, "breaks the password rules"),
        ({"ask_password": True, "password": FIRST_PASSWORD}, (), True, "not both"),
    ],
)
def test_a_refused_first_password_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    options: dict[str, object],
    answers: tuple[str, ...],
    terminal: bool,
    message: str,
) -> None:
    _advisor_row("1", HARBI)
    _student(4100001, "1")
    _student(4100002, SAADI)
    Group.objects.all().delete()  # the refusal must come before the first write
    _typed(monkeypatch, *answers, terminal=terminal)

    with pytest.raises(CommandError, match=message):
        _seed(**options)

    assert not Group.objects.exists()
    assert not User.objects.exists()
    assert not AcademicAdvisor.objects.filter(full_name=SAADI).exists()
    assert Student.objects.get(student_id=4100002).advisor_id == SAADI


def test_ask_password_refuses_a_terminal_that_would_echo_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _advisor_row("1", HARBI)
    _student(4100001, "1")

    def echoing_getpass(prompt: str = "") -> str:
        # What getpass does when it cannot control the terminal: warn, then echo.
        warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning, stacklevel=2)
        return FIRST_PASSWORD

    monkeypatch.setattr(seed_command.getpass, "getpass", echoing_getpass)
    monkeypatch.setattr(seed_command, "_stdin_is_terminal", lambda: True)

    with pytest.raises(CommandError, match="cannot hide the password"):
        _seed(ask_password=True)

    assert not User.objects.exists()


# --- the dashboard button's confirm: expect_preview (2026-12-04)


def _preview() -> seed_command.Command:
    command = seed_command.Command()
    call_command(command, dry_run=True, stdout=StringIO(), no_color=True)
    return command


def _written() -> tuple:
    return (
        sorted(User.objects.values_list("username", flat=True)),
        sorted(AcademicAdvisor.objects.values_list("advisor_id", "full_name", "department")),
        sorted(Student.objects.values_list("student_id", "advisor_id")),
    )


def test_the_preview_fingerprint_changes_exactly_when_the_preview_does() -> None:
    _student(4100001, HARBI)
    _student(4100002, SAADI)

    first = _preview()
    same = _preview()
    Student.objects.filter(student_id=4100002).update(program="DS")  # the Dept column changes
    changed = _preview()

    assert first.preview_fingerprint == same.preview_fingerprint
    assert len(first.preview_fingerprint) == 64
    assert changed.preview_fingerprint != first.preview_fingerprint
    assert first.new_accounts == changed.new_accounts == 2


def test_a_seed_whose_preview_changed_writes_nothing() -> None:
    _student(4100001, HARBI)
    stale = _preview().preview_fingerprint
    _student(4100002, SAADI)
    before = _written()

    with pytest.raises(seed_command.StalePreviewError, match="changed after the preview"):
        _seed(expect_preview=stale, password=FIRST_PASSWORD)

    assert _written() == before


@pytest.mark.parametrize("advisor_now", ["", "1"], ids=["no-advisors-left", "nothing-left-to-do"])
def test_a_previewed_seed_with_nothing_left_to_do_is_refused(advisor_now: str) -> None:
    _student(4100001, HARBI)
    fingerprint = _preview().preview_fingerprint
    # Before the confirm: the advisor is cleared, or seeded elsewhere (a numbered
    # advisor with a sign-in), so a run now would print another preview.
    if advisor_now:
        _advisor_row(advisor_now, HARBI)
        set_user_scope(
            User.objects.create_user(username="harbi").id, advisor_id=advisor_now, departments="AI"
        )
        ensure_role_groups()
        User.objects.get(username="harbi").groups.add(Group.objects.get(name=ROLE_ADVISOR))
    Student.objects.update(advisor_id=advisor_now)
    before = _written()

    with pytest.raises(seed_command.StalePreviewError):
        _seed(expect_preview=fingerprint, password=FIRST_PASSWORD)

    assert _written() == before


def test_a_previewed_seed_takes_its_password_from_the_page_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _student(4100001, HARBI)
    fingerprint = _preview().preview_fingerprint
    monkeypatch.setenv("SEED_ADVISOR_PASSWORD", FIRST_PASSWORD)
    before = _written()

    with pytest.raises(CommandError, match="Type the shared first password"):
        _seed(expect_preview=fingerprint)
    assert _written() == before

    output = _seed(expect_preview=fingerprint, password=FIRST_PASSWORD)
    account = User.objects.get(groups__name=ROLE_ADVISOR)
    assert account.check_password(FIRST_PASSWORD)
    assert "Generated random password" not in output


def test_a_renamed_kept_account_makes_the_preview_stale() -> None:
    # The scraper stored the name of an advisor who has a row and a sign-in: the
    # preview reads "keeps <username>", so renaming that account changes it.
    _advisor_row("1", HARBI)
    _student(4100001, HARBI)
    ensure_role_groups()
    account = User.objects.create_user(username="harbi_old")
    account.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(account.id, advisor_id="1", departments="AI")
    fingerprint = _preview().preview_fingerprint
    User.objects.filter(pk=account.pk).update(username="harbi_new")
    before = _written()

    with pytest.raises(seed_command.StalePreviewError):
        _seed(expect_preview=fingerprint)

    assert _written() == before


def test_expect_preview_is_not_a_command_line_option() -> None:
    _student(4100001, HARBI)

    with pytest.raises(CommandError, match="unrecognized arguments"):
        call_command("seed_advisors", "--expect-preview", "0" * 64, stdout=StringIO())
