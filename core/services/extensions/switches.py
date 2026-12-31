"""On or off: for the whole site by EXTENSIONS_ENABLED, then for each department by itself.

Every department starts off. It can be switched on only when nothing is missing any more, and off
at any time. Off means that nothing new can be sent. What was sent stays in sight and can be
finished, and nothing is deleted.

``setup`` holds the values of one department in named parts, each saved by itself. The extension
reads them through its own checked form.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import Department, DepartmentExtension
from core.services.extensions.base import Extension, Refused
from core.services.extensions.people import Actor


def enabled() -> bool:
    """Whether the site has extensions at all."""
    return bool(settings.EXTENSIONS_ENABLED)


def row_of(extension: str, department: Department) -> DepartmentExtension:
    """How one extension stands in one department; a department that never touched it is off."""
    return DepartmentExtension.objects.filter(
        extension=extension, department=department
    ).first() or DepartmentExtension(extension=extension, department=department)


def on_in(programme: object) -> list[DepartmentExtension]:
    """The extensions that the department of a programme has switched on."""
    code = str(programme or "").strip().upper()
    if not enabled() or not code:
        return []
    return list(
        DepartmentExtension.objects.filter(
            is_on=True, department__programmes__code=code
        ).select_related("department")
    )


def _locked(extension: str, department: Department, version: int) -> DepartmentExtension:
    """The row under its lock, as the page showed it. Call it inside a transaction."""
    DepartmentExtension.objects.get_or_create(extension=extension, department=department)
    row = DepartmentExtension.objects.select_for_update().get(
        extension=extension, department=department
    )
    if row.version != version:
        raise Refused("CHANGED")
    return row


@transaction.atomic
def switch(
    actor: Actor, extension: Extension, department: Department, *, on: bool, version: int
) -> DepartmentExtension:
    """Switch it on or off. On asks first whether anything is still missing."""
    row = _locked(extension.key, department, version)
    if on and extension.missing(department):
        raise Refused("NOT_READY")
    if row.is_on != on:
        row.is_on = on
        row.switched_at = timezone.now()
        row.switched_by_id = actor.user_id
        row.switched_by_username = actor.username
        row.version += 1
        row.save()
    return row


@transaction.atomic
def save_part(
    extension: str,
    department: Department,
    part: str,
    read: Callable[[Mapping[str, Any]], dict[str, Any]],
    *,
    version: int,
) -> DepartmentExtension:
    """Save one named part of the settings. ``read`` checks what was typed, beside what the other
    parts hold now, and gives back what is kept."""
    row = _locked(extension, department, version)
    row.setup = {**row.setup, part: read(row.setup)}
    row.version += 1
    row.save()
    return row


__all__ = ["enabled", "on_in", "row_of", "save_part", "switch"]
