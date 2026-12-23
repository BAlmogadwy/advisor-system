"""Sign-in codes leave the request thread; the pages and their timing stay alike."""

import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from config import settings as project_settings
from core import student_auth_views
from core.models import Student, StudentLoginOTP
from core.services import student_otp

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SID = 4901234
UNKNOWN = 4999999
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
def frozen_clocks(monkeypatch):
    """A request that takes no time, and a record of what it then slept."""

    slept = []
    monkeypatch.setattr(student_auth_views, "_monotonic_now", lambda: 100.0)
    monkeypatch.setattr(student_auth_views, "_sleep_seconds", slept.append)
    monkeypatch.setattr(student_auth_views, "_now_timestamp", lambda: 1000.0)
    monkeypatch.setattr(student_auth_views, "_ip_throttled", lambda *args, **kwargs: False)
    return slept


def _old_code(code: str) -> None:
    now = timezone.now()
    StudentLoginOTP.objects.create(
        student_id=SID,
        code_hash=student_otp._hash(code),
        expires_at=now + timedelta(minutes=10),
        delivery_channel=student_otp.CHANNEL_SENDGRID,
        delivery_status=StudentLoginOTP.DeliveryStatus.ACCEPTED,
    )
    StudentLoginOTP.objects.update(created_at=now - timedelta(minutes=2))


def _sign_in(client, student_id=SID):
    return client.post(reverse("student_login"), {"student_id": str(student_id)})


def _resend(client):
    session = client.session
    session["otp_resend_available_at"] = 0
    session.save()
    return client.post(reverse("student_otp_resend"))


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
    frozen_clocks,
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
    _old_code("000001")

    with django_capture_on_commit_callbacks(execute=True):
        response = _sign_in(client) if ask == "sign_in" else _resend(client)

    assert response.status_code == 200 and response.context["step"] == "otp"
    assert provider == []
    assert len(pool.handed) == 1

    pool.run()

    [code] = provider
    assert StudentLoginOTP.objects.filter(consumed=False).count() == 1
    assert student_otp.verify_otp(SID, "000001") is (code == "000001")
    assert student_otp.verify_otp(SID, code) is True


@pytest.mark.parametrize(
    ("in_background", "floor"), [(True, 0.25), (False, 3.5)], ids=["background", "inline"]
)
@pytest.mark.parametrize("ask", ["sign_in", "resend"])
def test_registered_unknown_and_failed_sends_get_the_same_page_and_floor(
    ask,
    in_background,
    floor,
    student,
    pool,
    monkeypatch,
    frozen_clocks,
    settings,
    django_capture_on_commit_callbacks,
):
    settings.STUDENT_OTP_BACKGROUND_DELIVERY = in_background
    settings.STUDENT_OTP_BACKGROUND_FLOOR_SECONDS = 0.25
    settings.STUDENT_OTP_RESPONSE_FLOOR_SECONDS = 3.5
    settings.STUDENT_OTP_RESEND_DELAY_SECONDS = 1
    failing = []

    def send(*args, **kwargs):
        if failing:
            raise RuntimeError("provider is down")
        return "test-message-id"

    monkeypatch.setattr(student_otp, "send_transactional_email", send)
    pages = []
    for case, student_id in (("registered", SID), ("unknown", UNKNOWN), ("failed", SID)):
        StudentLoginOTP.objects.all().delete()
        failing[:] = [True] if case == "failed" else []
        client = Client()
        with django_capture_on_commit_callbacks(execute=True):
            response = _sign_in(client, student_id)
        if ask == "resend":
            StudentLoginOTP.objects.all().delete()
            frozen_clocks.clear()
            with django_capture_on_commit_callbacks(execute=True):
                response = _resend(client)
        assert response.status_code == 200
        assert frozen_clocks == [floor], case
        frozen_clocks.clear()
        pages.append(_page(response, student_id))
        pool.run()

    assert pages[0] == pages[1] == pages[2]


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
        student_otp.issue_otp(SID, channel=student_otp.CHANNEL_SENDGRID)

    [code] = provider
    assert student_otp.verify_otp(SID, code) is True


def test_with_background_delivery_off_the_request_sends_the_code_itself(student, pool, provider):
    response = _sign_in(Client())

    assert response.status_code == 200
    assert pool.handed == []
    [code] = provider
    assert student_otp.verify_otp(SID, code) is True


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
