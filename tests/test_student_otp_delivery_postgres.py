"""The real delivery pool, with a provider that does not answer, on PostgreSQL.

A pool thread uses its own database connection, which in-memory SQLite cannot
share. CI runs this in the PostgreSQL job with ``REQUIRE_POSTGRES_TESTS=1``,
where a skip is a failure.
"""

from __future__ import annotations

import os
import re
import threading

import pytest
from django.db import connection, connections
from django.test import Client
from django.urls import reverse

from core.models import Student, StudentLoginOTP
from core.services import student_otp

SID = 4901234
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _postgresql_only():
    if connection.vendor == "postgresql":
        return
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
        pytest.fail(f"PostgreSQL was required, but Django is using {connection.vendor!r}.")
    pytest.skip("A pool thread needs a database it can share.")


def test_a_sign_in_is_answered_while_the_provider_is_blocked(settings, monkeypatch):
    settings.STUDENT_OTP_BACKGROUND_DELIVERY = True
    Student.objects.create(student_id=SID, name="Test One", program="DS2", section="M")
    release, delivered = threading.Event(), threading.Event()
    codes, threads, left_open = [], [], []
    deliver = student_otp._deliver_in_pool

    def send(to_email, subject, body):
        threads.append(threading.current_thread().name)
        codes.append(re.search(r"\d{6}", body).group(0))
        assert release.wait(30), "the test never released the provider"
        return "test-message-id"

    def deliver_and_report(task):
        deliver(task)
        left_open.append(connections["default"].connection is not None)
        delivered.set()

    monkeypatch.setattr(student_otp, "send_transactional_email", send)
    monkeypatch.setattr(student_otp, "_deliver_in_pool", deliver_and_report)

    try:
        response = Client().post(reverse("student_login"), {"student_id": str(SID)})

        assert response.status_code == 200 and response.context["step"] == "otp"
        assert not delivered.is_set()
        pending = StudentLoginOTP.objects.get(student_id=SID)
        assert pending.delivery_status == StudentLoginOTP.DeliveryStatus.PENDING
        assert pending.consumed is True
    finally:
        release.set()

    assert delivered.wait(30)
    [code] = codes
    assert threads[0].startswith("otp-email")
    assert left_open == [False]
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    assert student_otp.verify_otp(SID, wrong) is False
    assert student_otp.verify_otp(SID, code) is True
