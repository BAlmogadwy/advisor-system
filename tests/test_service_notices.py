"""The e-mail that tells a student of an answer: who gets one, when, and what stands in it."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import RateLimitBucket, ServiceRequest
from core.services import transactional_email
from core.services.extensions import notices, requests
from core.services.training import service
from core.services.training.setup import KEY
from core.services.transactional_email import SERVICE_NOTICE, EmailDeliveryError
from tests import training_kit as kit

pytestmark = pytest.mark.django_db

S = ServiceRequest.Status
SID, OTHER, NEWER = 4400001, 4400002, 4600003
PAGE = "https://letters.example.org/student/training/"


@pytest.fixture(autouse=True)
def _site(settings):
    settings.EXTENSIONS_ENABLED = True
    settings.ACCESS_ROLES_ENABLED = True
    settings.PUBLIC_SITE_URL = "https://letters.example.org"
    settings.EXTENSIONS_EMAILS_A_DAY = 20


@pytest.fixture
def mails(monkeypatch):
    """The mail service: what it took, in order, and what it says instead for a student's address
    ("*": for every one)."""
    service = SimpleNamespace(taken=[], says={})

    def send(to, subject, text):
        why = service.says.get(to.partition("@")[0]) or service.says.get("*")
        if why:
            raise EmailDeliveryError(why)
        service.taken.append(SimpleNamespace(to=to, subject=subject, text=text))
        return "an-id"

    monkeypatch.setattr(notices, "send_transactional_email", send)
    return service


@pytest.fixture
def head():
    user = kit.ready()
    kit.student(SID)
    kit.student(OTHER, section="M")
    return user


def answer(user, case, what: str = "approve"):
    actor = kit.actor(user)
    case.refresh_from_db()
    if what == "approve":
        service.approve(actor, case.reference, case.version, looked_up=False, site=kit.SITE)
    elif what == "withdraw":
        service.withdraw(actor, case.reference, case.version, reason="Issued twice")
    else:
        service.answer(
            actor, case.reference, case.version, status=what, code="organisation", note="Zeta"
        )
    case.refresh_from_db()
    return case


def taken(mails) -> list[str]:
    return [one.to.partition("@")[0] for one in mails.taken]


def places():
    """What is used of the day."""
    return RateLimitBucket.objects.filter(key__startswith=SERVICE_NOTICE)


# ── What it says, and to whom ───────────────────────────────────


@pytest.mark.parametrize(
    "steps, subject",
    [
        (["approve"], "خطاب التدريب جاهز / Your training letter is ready"),
        (
            [S.SENT_BACK],
            "طلب خطاب التدريب يحتاج إلى تصحيح / Your training letter needs a correction",
        ),
        ([S.REFUSED], "صدر الرد على طلب خطاب التدريب / Your training letter has an answer"),
        (["approve", "withdraw"], "سُحب خطاب تدريب / A training letter was withdrawn"),
    ],
)
def test_one_email_tells_of_the_answer_and_nothing_personal(head, mails, steps, subject):
    case = kit.send(SID, **kit.named("Zeta & Sons"))
    for step in steps:
        answer(head, case, step)
    assert notices.send_due() == 1 and notices.send_due() == 0
    (mail,) = mails.taken
    assert mail.to.startswith(f"{SID}@") and mail.subject == subject
    arabic, english = mail.text.strip().split("\n\n")
    assert arabic == f"{subject.partition(' / ')[0]}\nفتح خطابات التدريب:\n{PAGE}"
    assert english == f"{subject.partition(' / ')[2]}\nOpen training letters:\n{PAGE}"
    # No name, no number, and nothing that somebody typed.
    for word in ("SARA", "سارة", "Zeta", str(SID), case.reference, "&amp;"):
        assert word not in mail.subject + mail.text


def test_the_address_is_the_one_of_the_sign_in(head, mails):
    kit.student(NEWER)
    answer(head, kit.send(NEWER))
    notices.send_due()
    assert taken(mails) == [f"tu{NEWER}"]


def test_several_answers_are_one_email_and_a_new_one_is_another(head, mails):
    first, second = kit.send(SID), kit.send(SID, **kit.named())
    answer(head, first)
    answer(head, second, S.SENT_BACK)
    assert notices.send_due() == 1
    answer(head, first, "withdraw")
    assert notices.send_due() == 1
    assert taken(mails) == [str(SID)] * 2


def test_every_new_answer_to_one_request_is_told(head, mails):
    case = kit.send(SID, **kit.named())
    for what in (S.SENT_BACK, S.SENT_BACK, "approve", "withdraw"):
        answer(head, case, what)
        assert notices.send_due() == 1, what
        if case.status == S.SENT_BACK:
            service.send_again(SID, case.reference, case.version, kit.named())


def test_who_has_read_it_gets_none_and_old_news_are_none(head, mails):
    answer(head, kit.send(SID))
    requests.mark_seen(SID, KEY)
    old = answer(head, kit.send(OTHER))
    ServiceRequest.objects.filter(pk=old.pk).update(told_at=timezone.now() - timedelta(days=8))
    assert not notices.due().exists()
    assert notices.send_due() == 0 and mails.taken == []


def test_the_words_of_a_page_become_plain_text():
    line = 'Don&#x27;t  wait: <bdi dir="ltr">Zeta</bdi> &amp; Sons'
    assert notices._plain(line) == "Don't wait: Zeta & Sons"


# ── When it leaves ──────────────────────────────────────────────


@pytest.fixture
def pool(monkeypatch):
    """What was handed to the thread of the notices."""
    handed = []
    monkeypatch.setattr(notices, "_POOL", SimpleNamespace(submit=handed.append))
    return handed


def test_a_press_hands_it_over_once_the_answer_is_kept(
    head, pool, settings, django_capture_on_commit_callbacks
):
    client, case = kit.client(kit.member()), kit.send(SID)
    typed = {"version": case.version, "action": "approve"}
    with django_capture_on_commit_callbacks(execute=True) as kept:
        client.post(reverse("training_request_action", args=[case.reference]), typed)
        assert pool == []
    assert len(kept) == 1 and pool == [notices._in_pool]
    # Opening the list sends what could not leave before.
    with django_capture_on_commit_callbacks(execute=True):
        client.get(reverse("training_letters"))
    assert len(pool) == 2


def test_every_answer_is_told(head, pool, django_capture_on_commit_callbacks):
    case = kit.send(SID)
    for n, (one, what) in enumerate(
        [(case, "approve"), (case, "withdraw")]
        + [
            (kit.send(OTHER, **kit.named(f"Zeta {what}")), what)
            for what in (S.SENT_BACK, S.REFUSED)
        ]
    ):
        with django_capture_on_commit_callbacks(execute=True):
            answer(head, one, what)
        assert len(pool) == n + 1, what


def test_two_letters_in_one_press_are_one_email(
    head, pool, mails, django_capture_on_commit_callbacks
):
    cases = [kit.send(SID), kit.send(SID, **kit.named())]
    typed = {"sure": "1", "pick": [f"{one.reference}.{one.version}" for one in cases]}
    with django_capture_on_commit_callbacks(execute=True):
        kit.client(head).post(reverse("training_letters_approve"), typed)
    assert notices.due().count() == 2 and len(pool) == 1
    assert notices.send_due() == 1 and len(mails.taken) == 1
    # Also when the press breaks in the middle, and the next answer is told of as ever.
    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(ZeroDivisionError), notices.held():
            notices.announce()
            raise ZeroDivisionError
    assert len(pool) == 2
    with django_capture_on_commit_callbacks(execute=True):
        answer(head, cases[0], "withdraw")
    assert len(pool) == 3


@pytest.mark.parametrize("off", ["EXTENSIONS_EMAILS_A_DAY", "EXTENSIONS_ENABLED"])
def test_switched_off_nothing_leaves(head, pool, settings, off, django_capture_on_commit_callbacks):
    setattr(settings, off, 0)
    with django_capture_on_commit_callbacks(execute=True):
        for what in ("approve", "withdraw"):
            answer(head, ServiceRequest.objects.first() or kit.row(SID, "x", side="F"), what)
    assert pool == []


def test_a_letter_that_issues_itself_tells_nobody_who_is_at_the_page(
    pool, django_capture_on_commit_callbacks
):
    head = kit.ready(at_once="1")
    kit.student(SID)
    answer(head, kit.send(SID, **kit.named()))
    with django_capture_on_commit_callbacks(execute=True):
        assert kit.send(SID).status == S.APPROVED
    assert pool == []


def test_a_run_that_breaks_reaches_nobody(monkeypatch, caplog):
    closed = []
    monkeypatch.setattr(notices.connections, "close_all", lambda: closed.append(1))
    monkeypatch.setattr(notices, "send_due", lambda: 1 / 0)
    notices._in_pool()
    assert closed == [1] and "the run stopped" in caplog.text and "division" not in caplog.text


# ── The limit of the day, and a mail service that says no ───────


def test_a_full_day_keeps_the_rest_and_the_nearest_last_day_goes_first(head, mails, settings):
    settings.EXTENSIONS_EMAILS_A_DAY = 1
    kit.student(NEWER)
    answer(head, kit.send(SID))
    answer(head, kit.send(OTHER, **kit.named(due_on=kit.day(9).isoformat())))
    answer(head, kit.send(NEWER, **kit.named(due_on=kit.day(2).isoformat())))
    assert notices.send_due() == 1 and notices.send_due() == 0
    assert taken(mails) == [f"tu{NEWER}"]
    # A day later there is room again.
    for number in (OTHER, SID):
        day_ago = timezone.now() - timedelta(days=1, minutes=1)
        places().update(window_start=day_ago)
        assert notices.send_due() == 1 and taken(mails)[-1] == str(number)


@pytest.mark.parametrize(
    "why, used, later",
    [
        # The mail service was not even asked.
        ("provider_budget_exhausted", 0, [SID, OTHER]),
        ("configuration_missing", 0, [SID, OTHER]),
        # It said no: a wrong key, or too many. It counts that too.
        ("provider_rejected", 1, [SID, OTHER]),
        # It gave no reply, so the first one may have arrived.
        ("provider_unavailable", 1, [OTHER]),
    ],
)
def test_a_service_that_takes_nothing_is_asked_once(head, mails, caplog, why, used, later):
    answer(head, kit.send(SID))
    answer(head, kit.send(OTHER))
    asked = []
    mails.says = SimpleNamespace(get=lambda who: asked.append(who) or why)
    assert notices.send_due() == 0 and asked == [str(SID)]
    assert places().count() == used
    # The log says why, without a number.
    assert why in caplog.text and str(SID) not in caplog.text
    mails.says = {}
    assert notices.send_due() == len(later) and taken(mails) == [str(one) for one in later]


def test_an_address_that_cannot_be_right_stops_nobody_else_and_is_not_tried_again(head, mails):
    answer(head, kit.send(SID))
    answer(head, kit.send(OTHER))
    mails.says = {str(SID): "invalid_message"}
    assert notices.send_due() == 1 and taken(mails) == [str(OTHER)]
    assert places().count() == 1
    mails.says = {}
    assert notices.send_due() == 0


def test_a_wrong_key_there_costs_the_codes_no_more_than_the_limit(head, monkeypatch, settings):
    settings.EXTENSIONS_EMAILS_A_DAY = 2
    settings.STUDENT_OTP_EMAIL_PROVIDER = "brevo"
    settings.BREVO_API_KEY, settings.BREVO_FROM_EMAIL = "a-key", "site@letters.example.org"
    asked = []

    def refuse(to, *_, **__):
        asked.append(to)
        raise transactional_email._BrevoRejected

    monkeypatch.setattr(transactional_email, "_send_via_brevo", refuse)
    answer(head, kit.send(SID))
    answer(head, kit.send(OTHER))
    assert [notices.send_due() for _ in range(5)] == [0] * 5
    assert len(asked) == 2 and notices.due().count() == 2


@pytest.mark.parametrize(
    "a_day, site, says",
    [
        ("60", "", "needs PUBLIC_SITE_URL"),
        ("101", "https://letters.example.org", "between 0 and 100"),
        ("-1", "https://letters.example.org", "between 0 and 100"),
        ("60", "https://letters.example.org", ""),
    ],
)
def test_the_site_does_not_start_with_a_wrong_limit(a_day, site, says):
    done = subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=Path(__file__).parent.parent,
        env={**os.environ, "EXTENSIONS_EMAILS_A_DAY": a_day, "PUBLIC_SITE_URL": site},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode == 0) is (not says) and says in done.stderr


# ── The pages ───────────────────────────────────────────────────


def test_the_page_promises_an_email_only_where_one_is_sent(head, settings):
    student, page = kit.student_client(SID), reverse("student_training")
    promise = "An e-mail tells you when there is an answer."
    assert promise in kit.words(student.get(page), "trainingForm-new")
    case = kit.send(SID)
    assert promise in kit.words(student.get(page), case.reference)
    settings.EXTENSIONS_EMAILS_A_DAY = 0
    assert promise not in kit.words(student.get(page))
