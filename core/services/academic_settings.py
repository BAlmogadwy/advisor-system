"""Database-backed academic terms used by the planner, adviser and settings page."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from core.models import AcademicSettings

if TYPE_CHECKING:
    from core.services.timetable_kept_teachers import Settled


def load_defaults() -> dict[str, int]:
    # The migration seeds the singleton. An explicitly flushed database starts fresh.
    row, _ = AcademicSettings.objects.get_or_create(pk=1)
    return {
        "academic_year": row.academic_year,
        "term": row.term,
        "currentYear": row.current_year,
        "currentTerm": row.current_term,
    }


def save_defaults(academic_year: int, term: int, current_year: int, current_term: int) -> Settled:
    """Move the two terms. The timetables of a term that is finished with this keep their
    teachers from now on: the answer says which (``timetable_kept_teachers``)."""
    from core.services.timetable_kept_teachers import Settled, keep_due, settle

    # Those that were finished before keep what was stored for them, not what the list says now.
    earlier = keep_due()
    with transaction.atomic():
        AcademicSettings.objects.update_or_create(
            pk=1,
            defaults={
                "academic_year": academic_year,
                "term": term,
                "current_year": current_year,
                "current_term": current_term,
            },
        )
        now = settle()
    return Settled(sorted(earlier.kept + now.kept), now.following)
