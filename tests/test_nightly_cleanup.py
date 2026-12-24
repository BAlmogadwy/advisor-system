"""``nightly_cleanup`` runs every clean-up, also after one of them failed."""

from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.sessions.models import Session
from django.core.management import CommandError, call_command
from django.utils import timezone

from core.management.commands import nightly_cleanup
from core.models import RateLimitBucket

pytestmark = pytest.mark.django_db

NAMES = [
    "purge_planner_drafts",
    "purge_student_login_otps",
    "purge_rate_limit_buckets",
    "purge_telegram_tokens",
    "clearsessions",
]


def _old_rows() -> None:
    long_ago = timezone.now() - timedelta(days=30)
    RateLimitBucket.objects.create(key="old:1", window_start=long_ago)
    Session.objects.create(session_key="old", session_data="", expire_date=long_ago)


def test_every_clean_up_runs_and_deletes() -> None:
    _old_rows()
    out = StringIO()

    call_command("nightly_cleanup", stdout=out)

    assert [line.split(":")[0] for line in out.getvalue().splitlines()] == NAMES
    assert "Would delete" not in out.getvalue()
    assert not RateLimitBucket.objects.filter(key="old:1").exists()
    assert not Session.objects.exists()


def test_a_failed_step_does_not_stop_the_others(monkeypatch) -> None:
    _old_rows()
    real = nightly_cleanup.call_command

    def fail_first(name, *args, **kwargs):
        if name == NAMES[0]:
            raise RuntimeError("broken")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(nightly_cleanup, "call_command", fail_first)
    out = StringIO()

    with pytest.raises(CommandError, match=NAMES[0]):
        call_command("nightly_cleanup", stdout=out)

    assert f"{NAMES[0]}: FAILED (RuntimeError)" in out.getvalue()
    assert len(out.getvalue().splitlines()) == len(NAMES)
    assert not Session.objects.exists()
