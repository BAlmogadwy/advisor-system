"""The public page where whoever holds a letter can check it: what it says of each letter, what it
never says, and that it is open to everybody."""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import User
from django.test import Client

from core.models import OfficialLetter
from core.services import rate_limit
from core.services.extensions import letters
from core.services.password_change import SESSION_KEY
from core.services.training import service
from tests import access_kit
from tests import training_kit as kit

pytestmark = pytest.mark.django_db

SID = 4400001


@pytest.fixture(autouse=True)
def _site(settings):
    settings.EXTENSIONS_ENABLED = True
    settings.ACCESS_ROLES_ENABLED = True


@pytest.fixture
def letter():
    """One that the department really issued."""
    head = kit.ready()
    kit.student(SID)
    case = kit.send(**kit.named())
    return service.approve(
        kit.actor(head), case.reference, case.version, looked_up=False, site=kit.SITE
    )


def check(letter_code: str = "", language: str = "en", **asked: str):
    """The page of a code, or the empty page, which may be asked with ``code=`` as its form does."""
    address = f"/check/{letter_code}/" if letter_code else "/check/"
    return Client(headers={"accept-language": language}).get(address, asked)


def state(answer) -> str:
    found = re.search(r'id="checkResult"[^>]*data-state="(\w+)"', answer.content.decode())
    return found[1] if found else ""


def test_a_genuine_letter_says_what_stands_on_the_paper(letter):
    answer = check(letters.dashed(letter.check_code))
    assert (answer.status_code, state(answer)) == (200, "GENUINE")
    text = kit.words(answer)
    for words in (
        kit.NAME_AR,
        "SARA AHMED EXAMPLE",
        "شركة المثال",
        "Example IT Co.",
        letter.number,
        "Artificial Intelligence",
    ):
        assert words in text, words


def test_the_page_says_no_more_than_the_paper(letter):
    """No number of the student, nobody of the staff, no reason and no other letter."""
    page = check(letter.check_code).content.decode()
    for words in (str(SID), "head", "member", "108"):
        assert not re.search(rf"\b{words}\b", kit.words(check(letter.check_code))), words
    assert str(letter.pk) not in page and letter.file.sha256 not in page


@pytest.mark.parametrize("language, title", [("en", "genuine"), ("ar", "صحيح")])
def test_the_page_speaks_the_language_of_the_reader(letter, language, title):
    answer = check(letter.check_code, language)
    page = answer.content.decode()
    assert title in kit.words(answer).lower()
    assert f'<html lang="{language}"' in page
    other = "ar" if language == "en" else "en"
    # The other language is one press away, and wins over the browser's own.
    assert f"lang={other}" in page
    assert (
        f'<html lang="{other}"' in check(letter.check_code, language, lang=other).content.decode()
    )


def test_a_letter_that_is_over_or_withdrawn_says_so_first(letter):
    OfficialLetter.objects.update(valid_until=kit.day(-1))
    assert state(check(letter.check_code)) == "OVER"
    actor = kit.actor(User.objects.get(username="head"))
    case = letter.request
    case.refresh_from_db()
    service.withdraw(actor, case.reference, case.version, reason="A private reason.")
    answer = check(letter.check_code)
    assert (answer.status_code, state(answer)) == (200, "WITHDRAWN")
    assert "A private reason." not in kit.words(answer)


def test_a_code_that_no_letter_has_is_said_plainly(letter):
    typed = check(code="0000-0000-0000-0000", lang="en")
    assert typed["Location"] == "/check/0000-0000-0000-0000/?lang=en"
    answers = [
        check("0000-0000-0000-0000"),
        check("x"),
        # Words that are no code at all are answered where they were typed.
        check(code="x"),
        check(code="<script>alert(1)</script>"),
        check(code="0" * 500),
        # A letter that is two letters when it is read makes the longest code too long.
        check("\u0958" * 200),
        check(code="\u0958" * 200),
    ]
    for answer in answers:
        assert (answer.status_code, state(answer)) == (404, "NONE")
        assert "<script>alert" not in answer.content.decode()
        assert "SARA" not in kit.words(answer)
        assert "No such letter" in kit.words(answer)


def test_a_code_is_read_as_people_type_it(letter):
    kept = letter.check_code
    OfficialLetter.objects.update(check_code="0123456789ABCD10")
    typed = [
        "0123-4567-89AB-CD10",
        "0123456789abcd10",
        " o123 4567 89ab cdio ",
        "O123–4567—89AB_CDLO",
        "0123.4567.89AB.CD10",
    ]
    for code in typed:
        answer = check(code=code, lang="ar")
        assert answer.status_code == 302, code
        # The address that can be kept and sent on is always the same.
        assert answer["Location"] == "/check/0123-4567-89AB-CD10/?lang=ar"
        assert state(check(code.strip().replace(" ", "%20"))) == "GENUINE", code
    assert state(check(kept)) == "NONE"


def test_the_empty_page_asks_for_the_code(letter):
    answer = check()
    assert answer.status_code == 200 and state(answer) == ""
    assert 'id="checkCode"' in answer.content.decode()


def test_nobody_walks_through_the_codes(letter, monkeypatch):
    monkeypatch.setitem(rate_limit.LIMITS, rate_limit.LETTER_CHECK, (2, 600))
    answers = [check("0000-0000-0000-0000").status_code for _ in range(3)]
    assert answers == [404, 404, 429]
    answer = check(letter.check_code)
    assert answer.status_code == 429 and "SARA" not in kit.words(answer)
    assert "Too many tries" in kit.words(answer)
    assert check().status_code == 200, "the page itself stays"


def test_the_page_is_kept_by_nobody(letter):
    for answer in (check(), check(letter.check_code), check("x")):
        assert "no-store" in answer["Cache-Control"]
        assert answer["X-Robots-Tag"] == "noindex, nofollow"
        assert "sessionid" not in answer.cookies
    assert Client().post("/check/", {"code": letter.check_code}).status_code == 405


def test_whoever_is_signed_in_can_check_a_letter_too(letter, settings):
    """A rule about somebody's own account never stands between a letter and its reader."""
    nobody = User.objects.create_user("no-role")
    waits = access_kit.person("new", access_kit.role("training_committee", access_kit.college()))
    for old_rules in (False, True):
        settings.ACCESS_ROLES_ENABLED = not old_rules
        for user in (nobody, waits):
            client = kit.client(user)
            session = client.session
            session[SESSION_KEY] = True
            session.save()
            answer = client.get(f"/check/{letter.check_code}/")
            assert (answer.status_code, state(answer)) == (200, "GENUINE"), (user, old_rules)
    settings.ACCESS_ROLES_ENABLED = True
    assert state(kit.student_client(SID).get(f"/check/{letter.check_code}/")) == "GENUINE"


def test_the_page_goes_only_when_no_letter_was_ever_issued(letter, settings):
    settings.EXTENSIONS_ENABLED = False
    assert state(check(letter.check_code)) == "GENUINE"
    OfficialLetter.objects.all().delete()
    assert check().status_code == 404 and check("0000-0000-0000-0000").status_code == 404
    settings.EXTENSIONS_ENABLED = True
    assert check().status_code == 200
