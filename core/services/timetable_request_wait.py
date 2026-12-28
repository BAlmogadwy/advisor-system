"""Since when a request waits on staff, and from which day on it is late.

ONE RULE, IN ONE PLACE. The page that adds the requests up, its list, the first page of whoever is
in charge and the sentence a student reads all ask this module, so a request is late for everybody
from the same day on.

THE CLOCK starts on the day a request comes to staff: when it is sent, and again with every step
that takes it from the student's turn to theirs. The student answers a question or sends the
request back, staff open it again to correct its answers, or pass it on while a question still
waits for the student. What a student adds unasked does not start it afresh, because whoever
reminds us must not wait the longer for it. Nor does passing it between the advisor and the
department: the student waits on. While a question waits for the student nobody is late, and
neither is anybody once it is answered.

WORKING DAYS, Sunday to Thursday. A request that came on a Monday is late from Thursday, and one
that came on a Tuesday from Sunday, after the weekend. The university's holidays are not known
here, so they count like other days.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from functools import lru_cache

from django.db.models import Exists, Max, OuterRef, Q, QuerySet
from django.utils import timezone

from core.models import TimetableRequest, TimetableRequestEvent

S = TimetableRequest.Status

#: A request is late from this working day on, after the day it came.
LONG_WAIT_DAYS = 3
#: Where the next step is staff's, and where it is the student's.
WITH_STAFF = frozenset({S.SUBMITTED, S.IN_REVIEW, S.FORWARDED})
_WITH_STUDENT = frozenset({S.NEEDS_INFORMATION, S.FINISHED})
#: `comes_to_staff`, for the database: a filter on the steps of the history.
_COMES_TO_STAFF = Q(from_value__in=sorted(_WITH_STUDENT), to_value__in=sorted(WITH_STAFF))
#: Friday and Saturday, as `date.weekday` counts them.
_WEEKEND = frozenset({4, 5})


def comes_to_staff(before: str, after: str) -> bool:
    """Whether the step from one status to the other brings a request to staff again."""
    return before in _WITH_STUDENT and after in WITH_STAFF


def _working_day(day: date, count: int, step: int = 1) -> date:
    """The ``count``-th working day after ``day``, or before it with a ``step`` of -1."""
    while count:
        day += timedelta(days=step)
        count -= day.weekday() not in _WEEKEND
    return day


def late_from(came: date) -> date:
    """The first day on which a request that came on ``came`` is late."""
    return _working_day(came, LONG_WAIT_DAYS)


@lru_cache(maxsize=4)
def _third_back(today: date) -> date:
    """The third working day counted back from ``today``, which is one of them where it is one."""
    return _working_day(today + timedelta(days=1), LONG_WAIT_DAYS, step=-1)


def _late_before(now: datetime) -> datetime:
    """What came before this moment, and still waits on staff, is late now."""
    third = _third_back(timezone.localdate(now))
    return timezone.make_aware(datetime(third.year, third.month, third.day))


def is_late(status: str, came: datetime, now: datetime) -> bool:
    """Whether a request in ``status`` that came to staff at ``came`` is late now."""
    return status in WITH_STAFF and came < _late_before(now)


def late_q(now: datetime) -> Q:
    """`is_late`, for the database: a filter on the requests."""
    before = _late_before(now)
    since = TimetableRequestEvent.objects.filter(
        _COMES_TO_STAFF, case=OuterRef("pk"), created_at__gte=before
    )
    return Q(status__in=sorted(WITH_STAFF), created_at__lt=before) & ~Q(Exists(since))


def came_again(cases: QuerySet[TimetableRequest]) -> dict[uuid.UUID, datetime]:
    """When those of ``cases`` that came to staff more than once last did. The others came when
    they were sent."""
    rows = TimetableRequestEvent.objects.filter(_COMES_TO_STAFF, case__in=cases)
    last = rows.order_by().values("case_id").annotate(at=Max("created_at"))
    return dict(last.values_list("case_id", "at"))


__all__ = [
    "LONG_WAIT_DAYS",
    "WITH_STAFF",
    "came_again",
    "comes_to_staff",
    "is_late",
    "late_from",
    "late_q",
]
