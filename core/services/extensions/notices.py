"""An e-mail that says: there is an answer. The same one for every extension.

The answer itself stands on the student's page, and their home page shows it too. So an e-mail that
never arrives loses nothing, and its text holds no name and nothing that anybody typed: only the
line of the home page, and the address of the page.

THE SITE SENDS A FEW HUNDRED E-MAILS A DAY, and the sign-in codes need them. So the notices have a
limit of their own, ``EXTENSIONS_EMAILS_A_DAY`` in any 24 hours, and 0 sends none. What finds no
room, or no mail service, waits for the next answer, or until somebody of the department opens
their list. The nearest last day goes first. After a week it is no news any more.
"""

from __future__ import annotations

import html
import logging
import secrets
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

from django.conf import settings
from django.db import connections, transaction
from django.db.models import F, QuerySet
from django.utils import timezone
from django.utils.html import strip_tags

from core.models import RateLimitBucket, ServiceRequest
from core.services.extensions import menu, switches
from core.services.extensions.requests import UNSEEN
from core.services.strict_limit import StrictLimit, take
from core.services.student_identity import student_email
from core.services.transactional_email import (
    SERVICE_NOTICE,
    EmailDeliveryError,
    send_transactional_email,
)

logger = logging.getLogger(__name__)

_NEWS = timedelta(days=7)
_DAY_SECONDS = 86_400
#: Why no e-mail left, besides the reasons of the mail service.
_NOTHING_NEW = "nothing_new"
#: These use a place of the day: the mail service was asked, and it counts what it is asked.
_ASKED = frozenset({"", "provider_rejected", "provider_unavailable"})
#: These are not tried again. After "provider_unavailable" nobody knows whether it arrived, and the
#: answer stands on the page: better none than two.
_OVER = frozenset({"", "invalid_message", "provider_unavailable"})
#: After these the next student's can leave. All others are about the service, not about one e-mail.
_GO_ON = frozenset({"", _NOTHING_NEW, "invalid_message"})
_HELD: ContextVar[bool] = ContextVar("service_notices_held", default=False)
#: One thread: they leave one after another, and the sign-in codes have threads of their own.
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="service-notice")


def on() -> bool:
    return switches.enabled() and settings.EXTENSIONS_EMAILS_A_DAY > 0


def announce() -> None:
    """Send what is due, once the change of this moment is kept, on a thread of its own: nobody
    waits for the mail service, and nothing that goes wrong there reaches a page."""
    if on() and not _HELD.get():
        transaction.on_commit(lambda: _POOL.submit(_in_pool), robust=True)


@contextmanager
def held() -> Iterator[None]:
    """Several answers in one press: they are told of after the last one, so a student who has two
    of them gets one e-mail."""
    before = _HELD.set(True)
    try:
        yield
    finally:
        _HELD.reset(before)
        announce()


def _in_pool() -> None:
    try:
        send_due()
    except Exception:  # noqa: BLE001 - the text of an error can hold an address
        logger.error("service notices: the run stopped, what is left waits")
    finally:
        # A thread of a pool has no end of a request that would close them.
        connections.close_all()


def due() -> QuerySet[ServiceRequest]:
    """The answers that a student has neither read nor been told of, the nearest last day first."""
    return ServiceRequest.objects.filter(
        UNSEEN, emailed_at=None, told_at__gt=timezone.now() - _NEWS
    ).order_by(F("due_on").asc(nulls_last=True), "told_at")


def send_due() -> int:
    """One e-mail to each student with something new, as far as the day has room."""
    sent = 0
    for student_id in dict.fromkeys(due().values_list("student_id", flat=True)):
        place = f"{SERVICE_NOTICE}{secrets.token_hex(16)}"
        of_the_day = StrictLimit(
            "day", SERVICE_NOTICE, settings.EXTENSIONS_EMAILS_A_DAY, _DAY_SECONDS
        )
        if take(place, [of_the_day], lock="service-notice") is not None:
            logger.warning("service notices: the limit of the day is reached, the rest waits")
            break
        why = _tell(student_id)
        if why not in _ASKED:
            RateLimitBucket.objects.filter(key=place).delete()
        if not why:
            sent += 1
        elif why not in _GO_ON:
            logger.warning("service notices: no e-mail leaves now (%s), the rest waits", why)
            break
    return sent


def _tell(student_id: int) -> str:
    """One e-mail for all that is new to this student: "" when it left, or why it did not. It is
    noted before it leaves, so of two threads that found the same answer only one sends it."""
    now = timezone.now()
    if not due().filter(student_id=student_id).order_by().update(emailed_at=now):
        return _NOTHING_NEW
    message = _message(student_id)
    if message is None:
        return _NOTHING_NEW
    try:
        send_transactional_email(student_email(student_id), *message)
    except EmailDeliveryError as failed:
        why = str(failed)
        if why not in _OVER:
            mine = ServiceRequest.objects.filter(student_id=student_id, emailed_at=now)
            mine.update(emailed_at=None)
        return why
    return ""


def _message(student_id: int) -> tuple[str, str] | None:
    """The subject and the text, in Arabic and then in English."""
    subjects, texts = [], []
    for language in ("ar", "en"):
        entries = menu.home_entries(student_id, language)
        if not entries:
            return None
        subjects.append(_plain(entries[0]["title"]))
        texts += [
            f"{_plain(one['title'])}\n{_plain(one['link'])}:\n{settings.PUBLIC_SITE_URL}{one['url']}"
            for one in entries
        ]
    return " / ".join(subjects), "\n\n".join(texts) + "\n"


def _plain(text: object) -> str:
    return " ".join(html.unescape(strip_tags(str(text))).split())


__all__ = ["announce", "due", "held", "on", "send_due"]
