"""What a student's next point of feedback would do: the open case it would go into, and whether the
service would take it.

A page offers "add another point" or "send" only where the answer is yes, and says why otherwise, so
that nobody writes a point that is then refused.
"""

from __future__ import annotations

from django.utils import timezone

from core.models import TIMETABLE_FEEDBACK_TERMINAL_STATUSES, TimetableFeedback
from core.services import timetable_feedback as feedback
from core.services import timetable_feedback_copy as copy
from core.services import timetable_feedback_workflow as workflow


def open_case_for(student_id: int, academic_year: object, term: object) -> TimetableFeedback | None:
    """The student's open case for that term: the one a new point is offered to."""
    return (
        TimetableFeedback.objects.filter(
            student_id=student_id, academic_year=str(academic_year), term=str(term)
        )
        .exclude(status__in=TIMETABLE_FEEDBACK_TERMINAL_STATUSES)
        .order_by("-created_at")
        .first()
    )


def _settled(case: TimetableFeedback) -> bool:
    """An answer past its reopen window. The next point does not join it: the
    service closes it and opens a new case."""
    return case.status == TimetableFeedback.Status.ANSWERED and workflow.answer_window_passed(
        case, timezone.now()
    )


def next_point(
    open_case: TimetableFeedback | None, student_id: int, academic_year: object, term: object
) -> tuple[bool, str]:
    """``(joins_open_case, refusal)`` for the student's next point in that term.

    The point joins the open case unless that case is settled, and a full case
    refuses it. Otherwise it opens a new case, under the cap and the cool-down,
    which are asked of the service itself. ``refusal`` is the service's code, or
    "". Rate limits are not foreseen: they guard against floods, and their own
    refusal says how long to wait."""
    if open_case is not None and not _settled(open_case):
        live = open_case.points.filter(withdrawn_at__isnull=True).count()
        return True, ("TOO_MANY_POINTS" if live >= feedback.MAX_LIVE_POINTS else "")
    refused = feedback.new_case_refusal(student_id, str(academic_year), str(term))
    return False, (refused.code if refused is not None else "")


def why_not(refusal: str, language: str, open_case: TimetableFeedback | None) -> object:
    """The sentence a page shows where its send button would be, or ""."""
    if not refusal:
        return ""
    if refusal == "TOO_MANY_POINTS" and open_case is not None:
        # "This feedback is full" would not say which, on a page that lists them.
        return copy.text(
            "case_full",
            language,
            reference=copy.bdi(open_case.reference),
            max=copy.bdi(feedback.MAX_LIVE_POINTS),
        )
    return copy.refusal(refusal, language)


__all__ = ["next_point", "open_case_for", "why_not"]
