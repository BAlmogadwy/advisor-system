"""Fair use of the adviser: one question at a time, and a day's limit.

A student has one question being answered at a time, so holds at most one of
the shared places. A day has a limit per student and one for everybody. A
refusal costs nothing, and the student is told which of them refused.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from unittest import mock

import pytest
from django.conf import settings
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from core.models import AdvisorConversation, AdvisorMessage, RateLimitBucket, Student
from core.services import advisor_turn, rate_limit
from core.services.advisor_principal import AdvisorPrincipal
from core.services.llm_backend import LLMUnavailable
from core.services.rate_limit import GENERATION, GENERATION_DAILY, GENERATION_DAILY_ALL
from core.services.rbac import ROLE_STUDENT, ensure_role_groups

pytestmark = pytest.mark.django_db

MINE = 9001001
OTHERS = (9001002, 9001003, 9001004)
ADVISER = "core.services.student_advisor_v2.answer_student_advisor"
STILL = "Your previous question is still being answered. Wait for the answer, then ask again."
COMMON = (
    "The assistant has answered as many questions as one day allows. "
    "Please try again later, or write to your academic advisor."
)


def _answer(**_kwargs):
    return {
        "ok": True,
        "answer": "Answer.",
        "model": "stub",
        "citations": [],
        "agent": {"loop_used": True, "policy_grounding": "not_consulted"},
    }


def _conversation(student_id: int = MINE) -> AdvisorConversation:
    Student.objects.get_or_create(
        student_id=student_id,
        defaults={"name": "Invented Student", "program": "CS", "section": "M"},
    )
    return AdvisorConversation.objects.create(student_id=student_id)


def _ask(conversation, question="A question", key=""):
    return advisor_turn.run_advisor_turn(
        principal=AdvisorPrincipal(role=ROLE_STUDENT, student_id=conversation.student_id),
        conversation=conversation,
        question=question,
        idempotency_key=key,
    )


def _login(client, student_id: int = MINE):
    from core.services import student_otp

    ensure_role_groups()
    client.force_login(student_otp.provision_student_user(student_id))


def _send(client, conversation, text="A question", key="", language="en"):
    return client.post(
        reverse("advisor_conversation_send", args=[str(conversation.id)]),
        data=json.dumps({"message": text, "idempotency_key": key}),
        content_type="application/json",
        headers={"accept-language": language},
    )


def _spent() -> dict[str, int]:
    return dict(RateLimitBucket.objects.values_list("key", "count"))


def _charged(student_id: int = MINE) -> tuple[int, int, int]:
    """(ten minutes, own day, everybody's day)."""
    spent = _spent()
    return (
        spent.get(f"{GENERATION}:{student_id}", 0),
        spent.get(f"{GENERATION_DAILY}:{student_id}", 0),
        spent.get(f"{GENERATION_DAILY_ALL}:all", 0),
    )


def _fill(budget: str, who, count: int) -> None:
    RateLimitBucket.objects.create(key=f"{budget}:{who}", window_start=timezone.now(), count=count)


@contextmanager
def _answering(conversation):
    """A real thread whose question is inside the model until the block ends."""
    inside, release, done = threading.Event(), threading.Event(), []

    def adviser(**kwargs):
        if threading.current_thread().name == "slow-question":
            inside.set()
            assert release.wait(30)
        return _answer()

    def run():
        try:
            done.append(_ask(conversation, "The slow question", key="slow"))
        finally:
            connection.close()

    with mock.patch(ADVISER, side_effect=adviser) as model:
        thread = threading.Thread(target=run, name="slow-question")
        thread.start()
        try:
            assert inside.wait(30)
            yield model
        finally:
            release.set()
            thread.join(30)
    assert [r.outcome for r in done] == [advisor_turn.CREATED]


# ── one question at a time ───────────────────────────────────────


@pytest.mark.django_db(transaction=True)
def test_a_second_question_is_refused_at_once_and_another_student_gets_a_place():
    first, second_tab = _conversation(), _conversation()
    others = [_conversation(student) for student in OTHERS]
    with _answering(first) as model:
        for _tab in range(2):
            with pytest.raises(advisor_turn.StudentStillAnswering):
                _ask(second_tab, "Another question")
        assert model.call_count == 1
        assert not second_tab.messages.exists()
        assert _charged() == (1, 1, 1)
        # The two other places are still free for two other students...
        assert _ask(others[0]).outcome == advisor_turn.CREATED
        with _answering(others[1]):
            assert _ask(others[0]).outcome == advisor_turn.CREATED
    # ...and after the end the first student asks again.
    with mock.patch(ADVISER, side_effect=_answer):
        assert _ask(second_tab).outcome == advisor_turn.CREATED


@pytest.mark.parametrize(
    "error", [RuntimeError("boom"), ValueError("no record"), KeyboardInterrupt]
)
def test_a_failed_answer_lets_the_student_ask_again(error):
    conversation = _conversation()
    with mock.patch(ADVISER, side_effect=error):
        if error is KeyboardInterrupt:
            with pytest.raises(KeyboardInterrupt):
                _ask(conversation)
        else:
            _ask(conversation)
    assert not advisor_turn.is_answering(MINE)
    with mock.patch(ADVISER, side_effect=_answer):
        assert _ask(conversation).outcome == advisor_turn.CREATED


def test_the_page_is_told_the_previous_question_is_still_being_answered(client):
    conversation = _conversation()
    _login(client)
    advisor_turn._take_place(MINE)
    try:
        english = _send(client, conversation)
        arabic = _send(client, conversation, language="ar")
        # The page creates a conversation on its way to asking: not for this one.
        create = client.post(
            reverse("advisor_conversation_create"), data="{}", content_type="application/json"
        )
    finally:
        advisor_turn._leave_place(MINE)
    for response in (english, arabic, create):
        assert response.status_code == 503
        assert response["Retry-After"] == "15"
        assert response.json()["code"] == "STILL_ANSWERING"
    assert english.json()["error"] == STILL
    assert arabic.json()["error"] == advisor_turn.StudentStillAnswering.arabic
    assert AdvisorConversation.objects.count() == 1
    assert not AdvisorMessage.objects.exists()
    assert _spent() == {}


def test_a_stored_answer_is_served_and_a_failed_one_keeps_its_retry():
    conversation = _conversation()
    with mock.patch(ADVISER, side_effect=_answer):
        _ask(conversation, "Answered", key="answered")
    with mock.patch(ADVISER, side_effect=RuntimeError("boom")):
        _ask(conversation, "Failed", key="failed")
    before = _charged()
    advisor_turn._take_place(MINE)
    try:
        assert _ask(conversation, "Answered", key="answered").outcome == advisor_turn.REPLAYED
        with pytest.raises(advisor_turn.StudentStillAnswering):
            _ask(conversation, "Failed", key="failed")
    finally:
        advisor_turn._leave_place(MINE)
    failed = conversation.messages.get(idempotency_key="failed")
    assert failed.status == AdvisorMessage.STATUS_FAILED
    assert _charged() == before


def test_a_retry_refused_by_a_limit_stays_retryable():
    conversation = _conversation()
    with mock.patch(ADVISER, side_effect=RuntimeError("boom")):
        _ask(conversation, key="failed")
    RateLimitBucket.objects.filter(key=f"{GENERATION_DAILY}:{MINE}").update(count=40)
    assert _ask(conversation, key="failed").outcome == advisor_turn.RATE_LIMITED
    assert conversation.messages.get().status == AdvisorMessage.STATUS_FAILED


# ── a day's limit ────────────────────────────────────────────────


def test_the_41st_question_of_a_day_is_refused_without_calling_the_model(client):
    conversation = _conversation()
    _login(client)
    with (
        mock.patch.dict(rate_limit.LIMITS, {GENERATION: (1000, 600)}),
        mock.patch(ADVISER, side_effect=_answer) as model,
    ):
        for number in range(40):
            assert _ask(conversation, f"Question {number}").outcome == advisor_turn.CREATED
        english = _send(client, conversation, "One more")
        arabic = _send(client, conversation, "One more", language="ar")
        assert model.call_count == 40
        # Somebody else's day is their own.
        assert _ask(_conversation(OTHERS[0])).outcome == advisor_turn.CREATED
    assert english.status_code == arabic.status_code == 429
    assert english["Retry-After"] == str(english.json()["retry_after"])
    assert english.json()["code"] == "DAILY_LIMIT"
    assert english.json()["error"] == (
        "You have asked as many questions as one day allows (40). "
        "You can ask again in about 24 hours."
    )
    assert "(40)" in arabic.json()["error"] and "24" in arabic.json()["error"]
    assert "الحد اليومي" in arabic.json()["error"]
    assert conversation.messages.filter(role=AdvisorMessage.ROLE_STUDENT).count() == 40


def test_the_day_of_everybody_together_ends_at_3000(client):
    conversation = _conversation()
    _login(client)
    _fill(GENERATION_DAILY_ALL, "all", 3000)
    with mock.patch(ADVISER, side_effect=_answer) as model:
        english = _send(client, conversation)
        arabic = _send(client, conversation, language="ar")
    model.assert_not_called()
    assert english.status_code == 429
    assert english.json()["code"] == "DAILY_LIMIT_ALL"
    assert english.json()["error"] == COMMON
    assert arabic.json()["error"] == advisor_turn.day_limit_texts("DAILY_LIMIT_ALL", 60)[0]
    assert _charged() == (0, 0, 3000)


@pytest.mark.parametrize(
    ("budget", "who", "full", "code", "left"),
    [
        (GENERATION_DAILY, MINE, 40, "DAILY_LIMIT", (0, 40, 0)),
        (GENERATION_DAILY_ALL, "all", 3000, "DAILY_LIMIT_ALL", (0, 0, 3000)),
        (GENERATION, MINE, 6, "", (6, 0, 0)),
    ],
)
def test_a_refusal_by_one_budget_leaves_the_others_uncharged(budget, who, full, code, left):
    conversation = _conversation()
    _fill(budget, who, full)
    result = _ask(conversation)
    assert (result.outcome, result.code) == (advisor_turn.RATE_LIMITED, code)
    assert _charged() == left


@pytest.mark.parametrize("error", [LLMUnavailable("down"), ValueError("no record")])
def test_a_question_that_could_not_be_answered_goes_back_to_every_budget(error):
    conversation = _conversation()
    with mock.patch(ADVISER, side_effect=error):
        _ask(conversation)
    assert _charged() == (0, 0, 0)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("7", 7), ("", 40), ("forty", 40), ("0", 40), ("-3", 40), ("2.5", 40)],
)
def test_a_day_limit_can_be_changed_and_a_wrong_value_keeps_the_default(settings, value, expected):
    settings.ADVISOR_DAILY_QUESTIONS = value
    settings.ADVISOR_DAILY_QUESTIONS_ALL = value
    assert rate_limit.limit_of(GENERATION_DAILY) == (expected, 86_400)
    assert rate_limit.limit_of(GENERATION_DAILY_ALL)[0] == (7 if value == "7" else 3000)


def test_the_environment_names_are_read():
    """A fresh process: the settings read the environment once, at start."""
    program = (
        "import django; django.setup()\n"
        "from core.services import rate_limit as r\n"
        "print(r.limit_of(r.GENERATION_DAILY)[0], r.limit_of(r.GENERATION_DAILY_ALL)[0])"
    )
    env = os.environ | {
        "DJANGO_SETTINGS_MODULE": "config.settings",
        "DJANGO_SECRET_KEY": "test-only",
        "DJANGO_DEBUG": "true",
        "ADVISOR_DAILY_QUESTIONS": "7",
        "ADVISOR_DAILY_QUESTIONS_ALL": "9",
    }
    done = subprocess.run(
        [sys.executable, "-c", program],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    assert done.stdout.split()[-2:] == ["7", "9"]


def test_the_wait_is_the_real_one_when_yesterdays_questions_are_sliding_out():
    """40 asked yesterday, one today: the next place opens in minutes, not tomorrow."""
    start = timezone.now()
    RateLimitBucket.objects.create(
        key=f"{GENERATION_DAILY}:{MINE}", window_start=start, count=1, previous_count=40
    )
    refused = rate_limit.consume(GENERATION_DAILY, MINE, now=start)
    assert not refused.allowed
    assert 2000 < refused.retry_after < 2400
    later = start + timezone.timedelta(seconds=refused.retry_after)
    assert rate_limit.consume(GENERATION_DAILY, MINE, now=later).allowed
    assert "about 1 hour." in advisor_turn.day_limit_texts("DAILY_LIMIT", refused.retry_after)[1]


@pytest.mark.parametrize(
    ("hours", "said"),
    [
        (1, "بعد نحو ساعة."),
        (2, "بعد نحو ساعتين."),
        (3, "بعد نحو 3 ساعات."),
        (10, "بعد نحو 10 ساعات."),
        (11, "بعد نحو 11 ساعة."),
        (24, "بعد نحو 24 ساعة."),
    ],
)
def test_the_arabic_wait_is_said_as_people_say_it(hours, said):
    arabic, _english = advisor_turn.day_limit_texts("DAILY_LIMIT", hours * 3600)
    assert arabic.endswith(said), ascii(arabic)


@pytest.mark.parametrize("code", ["DAILY_LIMIT", "DAILY_LIMIT_ALL"])
def test_telegram_says_the_same_words(code):
    from telegram_gateway.bot import _render_outcome

    result = advisor_turn.TurnResult(outcome=advisor_turn.RATE_LIMITED, retry_after=7200, code=code)
    arabic, english = advisor_turn.day_limit_texts(code, 7200)
    assert _render_outcome(result) == [f"{arabic}\n{english}"]
