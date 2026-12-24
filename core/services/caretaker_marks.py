"""What the site knows of the caretaker of its server (``ops/caretaker.py``).

Every night the caretaker copies the database and proves the copy by restoring it, and every
five minutes it looks at the server. It leaves two times in ``rate_limit_buckets``, the site's
table of times: the last look, and the newest proven backup. The site only reads them:

- nothing is deleted or replaced on DB Admin without a fresh backup (``fresh_backup``);
- ``/health/`` says when the looks have stopped (``looks``), and GitHub, which reads that page
  from outside, sends an email.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from functools import wraps
from typing import Any

from django.db import DatabaseError
from django.http import HttpRequest, JsonResponse
from django.http.response import HttpResponseBase
from django.utils import dateformat, timezone, translation

from core.models import RateLimitBucket
from core.services.audit import log_audit_event

#: The names of the marks begin with it. ``rate_limit.purge_expired`` keeps them.
PREFIX = "caretaker:"
#: One night, and two hours for it to run. The caretaker writes its own warning then, too.
FRESH = timedelta(hours=26)
#: The caretaker looks every five minutes; one look may last a quarter of an hour.
SILENT = timedelta(minutes=30)


class BackupMissing(Exception):
    """There is no fresh backup to go back to, so nothing was changed."""

    code = "backup_missing"

    def __init__(self, last: datetime | None) -> None:
        self.last = last
        super().__init__(self.said(arabic=False))

    def said(self, *, arabic: bool) -> str:
        when = day_and_time(self.last, arabic=arabic) if self.last else ""
        if arabic:
            last = f"آخر نسخة بتاريخ {when}" if when else "لم تُنشأ أي نسخة بعد"
            return (
                f"لا توجد نسخة احتياطية حديثة يمكن الرجوع إليها: {last}. لم يتغيّر شيء، ولا يمكن "
                "حذف شيء أو استبداله حتى تتوفر نسخة جديدة. ينشئ الخادم نسخة كل ليلة عند الساعة 02:00."
            )
        last = f"the last one is from {when}" if when else "none has been made yet"
        return (
            f"There is no fresh backup to go back to: {last}. Nothing was changed, and nothing "
            "can be deleted or replaced until there is a new one. The server makes one every "
            "night at 02:00."
        )


def day_and_time(when: datetime, *, arabic: bool) -> str:
    """ "25 December, 02:00", in the time of the university."""
    with translation.override("ar" if arabic else "en"):
        return dateformat.format(timezone.localtime(when), "j F، H:i" if arabic else "j F, H:i")


def _last(mark: str) -> datetime | None:
    found = RateLimitBucket.objects.filter(key=PREFIX + mark)
    return found.values_list("window_start", flat=True).first()


def last_backup() -> datetime | None:
    """When the newest proven backup was made."""
    return _last("backup")


def fresh_backup() -> datetime:
    """The same, for whoever is about to delete something: ``BackupMissing`` if it is too old."""
    last = last_backup()
    if last is None or timezone.now() - last > FRESH:
        raise BackupMissing(last)
    return last


def looks() -> str:
    """``ok``, ``silent`` when nobody has looked for a while, ``unknown`` when nobody ever did."""
    try:
        last = _last("watch")
    except DatabaseError:
        return "unknown"
    if last is None:
        return "unknown"
    return "ok" if timezone.now() - last < SILENT else "silent"


def needs_backup(
    action: str,
) -> Callable[[Callable[..., HttpResponseBase]], Callable[..., HttpResponseBase]]:
    """For a view that deletes or replaces data: without a fresh backup it says so (409).

    ``action`` is the view's own name in the audit log, where the refusal is noted.
    """

    def deco(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            try:
                return view(request, *args, **kwargs)
            except BackupMissing as missing:
                log_audit_event(
                    request,
                    action=action,
                    status="error",
                    details={"code": missing.code},
                    error_text=str(missing),
                )
                arabic = str(getattr(request, "LANGUAGE_CODE", "") or "").lower().startswith("ar")
                return JsonResponse(
                    {"ok": False, "error": missing.said(arabic=arabic), "code": missing.code},
                    status=409,
                )

        return wrapper

    return deco
