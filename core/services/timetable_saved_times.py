"""Class times saved under a name (``TimeSlotTemplate``): who may change them, and their names.

Everyone who makes timetables sees every saved list and may use or copy it. A list is
changed or deleted by the person who saved it, or by who holds the college's settings;
the default one, which every new draft starts from, only by the latter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.contrib.auth import get_user_model
from django.db.models.functions import Lower

from core.models import TimeSlotTemplate
from core.services.access.catalogue import SETTINGS_COLLEGE
from core.services.access.resolver import access_of, enabled

MAX_NAME_LENGTH = 60
MAX_SAVED_TIMES = 100


@dataclass(frozen=True)
class NameProblem:
    message: str
    code: str
    status: int


def may_set_default_times(user: Any) -> bool:
    return not enabled() or access_of(user).has(SETTINGS_COLLEGE)


def may_change_times(user: Any, saved: TimeSlotTemplate) -> bool:
    if may_set_default_times(user):
        return True
    return not saved.is_default and bool(saved.created_by) and saved.created_by == user.username


def clean_times_name(value: Any, *, but: int | None = None) -> tuple[str, NameProblem | None]:
    """The name as it is stored: one line, single spaces. ``but``: the list that has it now."""
    name = " ".join(value.split()) if isinstance(value, str) else ""
    if not name:
        return "", NameProblem("name is required", "VALIDATION_NAME", 400)
    if len(name) > MAX_NAME_LENGTH:
        return "", NameProblem(
            f"name is longer than {MAX_NAME_LENGTH} characters", "NAME_TOO_LONG", 400
        )
    same = TimeSlotTemplate.objects.annotate(low=Lower("name")).filter(low=name.lower())
    if but is not None:
        same = same.exclude(id=but)
    if same.exists():
        return "", NameProblem("Another saved list has this name", "NAME_TAKEN", 409)
    return name, None


def names_of_savers(saved: list[TimeSlotTemplate]) -> dict[str, str]:
    """Username to the person's own name, for those who saved these lists."""
    usernames = {one.created_by for one in saved if one.created_by}
    people = get_user_model().objects.filter(username__in=usernames)
    return {person.username: person.get_full_name() or person.username for person in people}
