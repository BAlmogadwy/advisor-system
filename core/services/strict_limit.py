"""Limits that people are told about: an exact count and the exact time to wait.

``rate_limit.consume`` keeps one row per budget and estimates how much of the window
before still counts. That is enough for a budget nobody reads. A sign-in page says
"try again in 4 minutes", so here every accepted request is one dated row, and the
rows themselves say when the next request fits.

All limits are checked before anything is written. A refused request leaves nothing
behind: it cannot use up another limit, and asking again does not make anybody wait
longer.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.models import RateLimitBucket
from core.services.rate_limit import purge_expired

_ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


@dataclass(frozen=True)
class StrictLimit:
    """At most ``most`` accepted requests whose key starts with ``prefix`` in any ``seconds``."""

    name: str
    prefix: str
    most: int
    seconds: int


@dataclass(frozen=True)
class Refusal:
    """``name`` of the full limit, and the seconds after which the same request fits."""

    name: str
    wait: int


def take(key: str, limits: Sequence[StrictLimit], *, lock: str) -> Refusal | None:
    """Write the dated row ``key`` and return None, or say which limit is full.

    ``key`` has to be new, so callers end it with a random part. Whoever keeps the key
    can take that one request back later, and nobody else's.

    When several limits are full, the one that lasts longest is named: the time given
    is then the time after which the request really succeeds.

    Requests with the same ``lock`` are decided one after another, so requests that
    arrive together cannot pass a limit together. A limit that spans several locks can
    be exceeded by the requests that are being decided at that moment.
    """
    if any(limit.most < 1 or limit.seconds < 1 for limit in limits):
        raise ValueError("a strict limit needs a positive size and window")

    refusal: Refusal | None = None
    with transaction.atomic():
        _, first_use = RateLimitBucket.objects.update_or_create(
            key=f"lock:{lock}", defaults={"window_start": timezone.now()}
        )
        # Read after the lock: this request may have waited for others.
        now = timezone.now()
        for limit in limits:
            counted = RateLimitBucket.objects.filter(
                key__startswith=limit.prefix,
                window_start__gt=now - timedelta(seconds=limit.seconds),
            )
            # The limit is full while this row still counts. There is none below the limit.
            leaves_last = counted.order_by("-window_start").values_list("window_start", flat=True)
            for started in leaves_last[limit.most - 1 : limit.most]:
                left = limit.seconds - (now - started).total_seconds()
                wait = max(1, math.ceil(left))
                if refusal is None or wait > refusal.wait:
                    refusal = Refusal(limit.name, wait)
        if refusal is None:
            RateLimitBucket.objects.create(key=key, window_start=now)
    if first_use:
        # Only a new lock makes the table grow for good, so that request clears old rows.
        purge_expired()
    return refusal


def wait_text(seconds: int, *, arabic: bool) -> str:
    """The waiting time in words, rounded up: minutes, and hours beyond 90 minutes."""
    amount = max(1, math.ceil(seconds / 60))
    unit, one, two, few, many = "minute", "دقيقة واحدة", "دقيقتين", "دقائق", "دقيقة"
    if amount > 90:
        amount = math.ceil(amount / 60)
        unit, one, two, few, many = "hour", "ساعة واحدة", "ساعتين", "ساعات", "ساعة"
    if not arabic:
        return f"{amount} {unit}" if amount == 1 else f"{amount} {unit}s"
    if amount == 1:
        return one
    if amount == 2:
        return two
    return f"{str(amount).translate(_ARABIC_DIGITS)} {few if amount <= 10 else many}"
