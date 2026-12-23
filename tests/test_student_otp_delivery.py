"""Sign-in codes leave the request thread; the pages and their timing stay alike."""

import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from config import settings as project_settings
from core import student_auth_views
from core.models import RateLimitBucket, Student, StudentLoginOTP
from core.services import student_otp
from core.services.student_otp import CodeCheck

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SID = 4901234
UNKNOWN = 4999999
NOON = 1_800_000_000.0
pytestmark = pytest.mark.django_db


class _FakePool:
    """Keeps what it is handed until the test runs it."""

    def __init__(self) -> None:
        self.handed = []

    def submit(self, fn, *args):
        self.handed.append((fn, args))

    def run(self) -> None:
        waiting, self.handed = self.handed, []
        for fn, args in waiting:
            fn(*args)


@pytest.fixture
def student():
    Student.objects.create(student_id=SID, name="Test One", program="DS2", section="M")


@pytest.fixture
def pool(monkeypatch):
    fake = _FakePool()
    monkeypatch.setattr(student_otp, "_DELIVERY_POOL", fake)
    return fake


@pytest.fixture
def provider(monkeypatch):
    """The codes the email provider was asked to send, in order."""

    codes = []

    def send(to_email, subject, body):
        codes.append(re.search(r"\d{6}", body).group(0))
        return "test-message-id"

    monkeypatch.setattr(student_otp, "send_transactional_email", send)
    return codes


@pytest.fixture
def background(settings):
    settings.STUDENT_OTP_BACKGROUND_DELIVERY = True


@pytest.fixture
def clock(monkeypatch):
    """The views' clock. It moves only by the work that a registered number needs."""

    clock = SimpleNamespace(now=NOON, slept=[])

    def takes_time(work):
        def timed(*args, **kwargs):
            clock.now += 0.2
            return work(*args, **kwargs)

        return timed

    monkeypatch.setattr(student_auth_views, "_monotonic_now", lambda: clock.now)
    monkeypatch.setattr(student_auth_views, "_sleep_seconds", clock.slept.append)
    monkeypatch.setattr(student_auth_views, "_now_timestamp", lambda: clock.now)
    for name in ("issue_otp", "verify_otp"):
        work = getattr(student_auth_views, name)
        monkeypatch.setattr(student_auth_views, name, takes_time(work))
    return clock


def _old_code(code: str) -> StudentLoginOTP:
    now = timezone.now()
    old = StudentLoginOTP.objects.create(
        student_id=SID,
        code_hash=student_otp._hash(code),
        expires_at=now + timedelta(minutes=10),
        delivery_channel=student_otp.CHANNEL_SENDGRID,
        delivery_status=StudentLoginOTP.DeliveryStatus.ACCEPTED,
    )
    StudentLoginOTP.objects.update(created_at=now - timedelta(minutes=2))
    return old


def _sign_in(client, student_id=SID):
    return client.post(reverse("student_login"), {"student_id": str(student_id)})


def _resend(client):
    session = client.session
    session["otp_resend_available_at"] = 0
    session.save()
    return client.post(reverse("student_otp_resend"))


def _wrong_code(client):
    return client.post(reverse("student_otp_verify"), {"code": "000000"})


def _page(response, student_id) -> str:
    html = response.content.decode().replace(str(student_id), "ID")
    return re.sub(r'name="csrfmiddlewaretoken" value="[^"]+"', "csrf", html)


def test_production_sends_in_the_background_with_a_short_floor():
    assert project_settings.STUDENT_OTP_BACKGROUND_DELIVERY is True
    assert project_settings.STUDENT_OTP_BACKGROUND_FLOOR_SECONDS == 0.5
    assert project_settings.STUDENT_OTP_RESPONSE_FLOOR_SECONDS == 3.5


@pytest.mark.parametrize("ask", ["sign_in", "resend"])
def test_the_request_is_answered_before_the_provider_is_called_and_then_the_code_works(
    ask,
    student,
    pool,
    provider,
    background,
    clock,
    settings,
    django_capture_on_commit_callbacks,
):
    settings.STUDENT_OTP_RESEND_DELAY_SECONDS = 1
    client = Client()
    if ask == "resend":
        with django_capture_on_commit_callbacks(execute=True):
            _sign_in(client)
        pool.handed.clear()
        StudentLoginOTP.objects.all().delete()
        RateLimitBucket.objects.all().delete()
    old = _old_code("000001")

    with django_capture_on_commit_callbacks(execute=True):
        response = _sign_in(client) if ask == "sign_in" else _resend(client)

    assert response.status_code == 200 and response.context["step"] == "otp"
    assert provider == []
    assert len(pool.handed) == 1

    pool.run()

    [code] = provider
    # The new code works in the browser that asked, and an earlier one is left alone.
    assert set(StudentLoginOTP.objects.filter(consumed=False)) == {
        old,
        StudentLoginOTP.objects.latest("created_at"),
    }
    signed_in = client.post(reverse("student_otp_verify"), {"code": code})
    assert signed_in.status_code == 302 and signed_in.headers["Location"] == "/student/"
    old.refresh_from_db()
    assert (old.consumed, old.attempts) == (False, 0)


@pytest.mark.parametrize(
    ("in_background", "floor"), [(True, 0.25), (False, 3.5)], ids=["background", "inline"]
)
@pytest.mark.parametrize("ask", ["sign_in", "resend", "wrong_code"])
def test_registered_unknown_and_failed_sends_get_the_same_page_and_floor(
    ask,
    in_background,
    floor,
    student,
    pool,
    monkeypatch,
    clock,
    settings,
    django_capture_on_commit_callbacks,
):
    settings.STUDENT_OTP_BACKGROUND_DELIVERY = in_background
    settings.STUDENT_OTP_BACKGROUND_FLOOR_SECONDS = 0.25
    settings.STUDENT_OTP_RESPONSE_FLOOR_SECONDS = 3.5
    settings.STUDENT_OTP_RESEND_DELAY_SECONDS = 50
    failing = []

    def send(*args, **kwargs):
        if failing:
            raise RuntimeError("provider is down")
        return "test-message-id"

    monkeypatch.setattr(student_otp, "send_transactional_email", send)
    pages = []
    for case, student_id in (("registered", SID), ("unknown", UNKNOWN), ("failed", SID)):
        StudentLoginOTP.objects.all().delete()
        RateLimitBucket.objects.all().delete()
        failing[:] = [True] if case == "failed" else []
        client = Client()
        clock.now = started = NOON
        clock.slept.clear()
        with django_capture_on_commit_callbacks(execute=True):
            response = _sign_in(client, student_id)
        if ask != "sign_in":
            StudentLoginOTP.objects.all().delete()
            RateLimitBucket.objects.all().delete()
            clock.now = started = NOON + 10.9
            clock.slept.clear()
            with django_capture_on_commit_callbacks(execute=True):
                response = _resend(client) if ask == "resend" else _wrong_code(client)
        assert response.status_code == 200
        assert clock.now - started + sum(clock.slept) == pytest.approx(floor, abs=0.001), case
        assert (clock.now > started) is (student_id == SID)
        if ask != "wrong_code":
            # From the answer on, so the code just stored is old enough by then.
            assert response.context["resend_seconds"] == 50
            opens_at = response.context["resend_deadline_ms"] / 1000
            assert opens_at - started == pytest.approx(floor + 50, abs=0.002)
        else:
            # 39.1 s are left of the first countdown, and 38.9 after the work.
            assert response.context["resend_seconds"] == 40
        pages.append(_page(response, student_id))
        pool.run()

    assert pages[0] == pages[1] == pages[2]


def test_a_number_typed_again_prints_the_time_of_the_first_request_for_every_number(
    student, provider, clock, settings
):
    settings.STUDENT_OTP_RESPONSE_FLOOR_SECONDS = 3.5
    pages = []
    for student_id in (SID, UNKNOWN):
        client = Client()
        clock.now = NOON
        _sign_in(client, student_id)
        clock.now = NOON + 10.9
        response = _sign_in(client, student_id)
        # The work that only a registered number needs took 0.2 s, and the page does not say so.
        assert response.context["resend_deadline_ms"] / 1000 == NOON + 3.5 + 50
        pages.append(_page(response, student_id))

    assert pages[0] == pages[1]
    assert len(provider) == 1


def test_a_queued_code_is_sent_after_a_newer_one_was_asked_for_and_still_works(
    student, pool, provider, background, django_capture_on_commit_callbacks
):
    asked_for = []
    for _ in range(2):
        with django_capture_on_commit_callbacks(execute=True):
            asked_for.append(student_otp.issue_otp(SID, channel=student_otp.CHANNEL_SENDGRID))
    assert len(pool.handed) == 2

    pool.run()

    first_code, _ = provider
    assert student_otp.verify_otp(SID, first_code, asked_for) is CodeCheck.RIGHT


def test_a_queued_code_that_a_sign_in_made_useless_is_not_sent(
    student, pool, provider, background, django_capture_on_commit_callbacks
):
    asked_for = []
    for _ in range(2):
        with django_capture_on_commit_callbacks(execute=True):
            asked_for.append(student_otp.issue_otp(SID, channel=student_otp.CHANNEL_SENDGRID))
    first, second = pool.handed
    pool.handed = [first]
    pool.run()
    [code] = provider

    assert student_otp.verify_otp(SID, code, asked_for) is CodeCheck.RIGHT
    pool.handed = [second]
    pool.run()

    assert provider == [code]


def test_nothing_is_handed_over_before_commit_or_after_a_rollback(
    student, pool, provider, background, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        with pytest.raises(LookupError), transaction.atomic():
            student_otp.issue_otp(SID, channel=student_otp.CHANNEL_SENDGRID)
            assert pool.handed == []
            raise LookupError("the surrounding work fails")

    assert callbacks == [] and pool.handed == [] and provider == []
    assert not StudentLoginOTP.objects.exists()


def test_the_code_is_sent_anyway_when_the_pool_refuses_it(
    student, monkeypatch, provider, background, django_capture_on_commit_callbacks
):
    class _Stopping:
        def submit(self, fn, *args):
            raise RuntimeError("cannot schedule new futures after interpreter shutdown")

    monkeypatch.setattr(student_otp, "_DELIVERY_POOL", _Stopping())

    with django_capture_on_commit_callbacks(execute=True):
        otp_id = student_otp.issue_otp(SID, channel=student_otp.CHANNEL_SENDGRID)

    [code] = provider
    assert student_otp.verify_otp(SID, code, [otp_id]) is CodeCheck.RIGHT


def test_with_background_delivery_off_the_request_sends_the_code_itself(student, pool, provider):
    response = _sign_in(Client())

    assert response.status_code == 200
    assert pool.handed == []
    [code] = provider
    otp_id = StudentLoginOTP.objects.get().pk
    assert student_otp.verify_otp(SID, code, [otp_id]) is CodeCheck.RIGHT


_STOPPING_SERVER = """
import os, sys, time, django
django.setup()
from core.services import student_otp
from core.services.job_runtime import shutting_down

def send(number):
    def task():
        while not shutting_down():
            time.sleep(0.01)
        time.sleep(0.5)  # the provider call, still running as the interpreter exits
        # A file each: appends to one file from several threads can be lost.
        open(os.path.join(sys.argv[1], str(number)), "w").close()
    return task

for number in range(20):  # more than the pool has threads, so some are still queued
    student_otp._hand_over(send(number))
"""


def test_codes_handed_over_just_before_the_server_stops_are_still_sent(tmp_path):
    env = os.environ | {
        "DJANGO_SETTINGS_MODULE": "config.settings",
        "DJANGO_DEBUG": "true",
        "DJANGO_SECRET_KEY": "ci-only-stopping-server",
    }

    completed = subprocess.run(  # noqa: S603 - fixed interpreter and fixed script.
        [sys.executable, "-c", _STOPPING_SERVER, str(tmp_path)],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert completed.returncode == 0, completed.stderr
    sent = sorted(int(path.name) for path in tmp_path.iterdir())
    assert sent == list(range(20)), completed.stderr
