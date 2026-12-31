"""How many sign-in codes may be asked for, decided before the student number is looked up.

Every accepted request is one dated row, for a number that exists and for one that does
not, so nothing a visitor sees can depend on whether a number is registered:

    student_code:<network>:<number>:<random>

The network and the number are keyed hashes. A row counts for its number and for the day
of the whole site, because an email was sent, and for its network as long as its code is
unused. Typing the code correctly renames the row to
``student_code:used:<network>:<number>:<random>``.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from collections.abc import Iterable
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone

from core.models import RateLimitBucket
from core.services.client_address import client_network_key
from core.services.strict_limit import Refusal, StrictLimit, take
from core.services.student_otp import _lock_student, provider_is_down
from core.services.transactional_email import SERVICE_NOTICE, daily_submission_limit

logger = logging.getLogger(__name__)

_DAY_SECONDS = 86_400
#: Used codes that one number on one network gets back in a day. Signing in again and
#: again must not use up the emails of everybody else.
_GIVEN_BACK_A_DAY = 10


def _number_key(student_id: int) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"student-code-number\0{student_id}".encode(),
        hashlib.sha256,
    ).hexdigest()[:32]


def _rows_of_the_day(prefix: str) -> QuerySet[RateLimitBucket]:
    since = timezone.now() - timedelta(seconds=_DAY_SECONDS)
    return RateLimitBucket.objects.filter(key__startswith=prefix, window_start__gt=since)


def reserve_code(request: HttpRequest, student_id: int, *, resend_delay: int) -> str | Refusal:
    """The key of the row for one more code, or why none can be sent.

    The refusals are ``paused``, ``too_soon``, ``number``, ``network`` and ``day``. This
    does not know whether the number exists, and neither may the page that shows them.
    """
    if provider_is_down():
        # Nobody knows how long that lasts, so the page gives no time.
        return Refusal("paused", 0)

    network = client_network_key(request)[:32]
    number = _number_key(student_id)
    unused = f"student_code:{network}:"
    this_number = f"{unused}{number}:"
    this_number_used = f"student_code:used:{network}:{number}:"
    key = f"{this_number}{secrets.token_hex(16)}"
    # A used code was sent as well, so it still counts for its number. ``take`` counts one
    # prefix and these rows have two, so it gets the one row that fills the limit, which
    # is full as long as that row counts. The row is read before the lock: of requests
    # that arrive together, ``too_soon`` lets only one through.
    most, window = settings.STUDENT_OTP_MAX_SENDS, settings.STUDENT_OTP_SEND_WINDOW_SECONDS
    sent = _rows_of_the_day(this_number) | _rows_of_the_day(this_number_used)
    day = max(1, daily_submission_limit() - _rows_of_the_day(SERVICE_NOTICE).count())
    # A campus where many people sign in keeps room for those whose email never comes.
    # A network where nobody signs in stops at a fifth of the day.
    used = _rows_of_the_day(f"student_code:used:{network}:").count()
    refusal = take(
        key,
        [
            StrictLimit("too_soon", this_number, 1, resend_delay),
            StrictLimit("too_soon", this_number_used, 1, resend_delay),
            *(
                StrictLimit("number", row.key, 1, window)
                for row in sent.order_by("-window_start")[most - 1 : most]
            ),
            StrictLimit("network", unused, max(1, day // 5, used), _DAY_SECONDS),
            StrictLimit("day", "student_code:", day, _DAY_SECONDS),
        ],
        lock=f"student_code:{network}",
    )
    if refusal is None:
        return key
    if refusal.name == "network":
        _warn_once_a_day(network)
    return refusal


def _warn_once_a_day(network: str) -> None:
    warning = f"student_code_warning:{network}"
    once = StrictLimit("once", f"{warning}:", 1, _DAY_SECONDS)
    if take(f"{warning}:{secrets.token_hex(16)}", [once], lock=warning) is None:
        logger.warning(
            "Sign-in codes: network %s is full of unused codes and gets no new ones. "
            "See 'Limits on student sign-in codes' in RELEASE_RUNBOOK.md.",
            network,
        )


def give_back(student_id: int, keys: Iterable[str]) -> None:
    """Take the rows of one browser off its network: their code was typed correctly.

    They keep their time and still count for their number and for the day. ``keys`` are the
    ones that this browser got from ``reserve_code``, so nobody gets places back for
    another's sign-in.
    """
    with transaction.atomic():
        # Two sign-ins of one student at the same moment must not both take the last place.
        _lock_student(student_id)
        for key in keys:
            _, network, number, random = key.split(":")
            used = f"student_code:used:{network}:{number}:"
            if _rows_of_the_day(used).count() < _GIVEN_BACK_A_DAY:
                RateLimitBucket.objects.filter(key=key).update(key=f"{used}{random}")
