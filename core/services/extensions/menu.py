"""The extensions in the menus, and on the home page of a student.

A new extension stands in both as soon as it is in the registry.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Count
from django.urls import reverse

from core.models import ServiceRequest, Student
from core.services.access.resolver import Access
from core.services.extensions import requests, switches
from core.services.extensions.base import Extension
from core.services.extensions.registry import EXTENSIONS


def _link(extension: Extension, page: str, waiting: int, language: str) -> dict[str, Any]:
    return {
        "key": extension.key,
        "name": extension.name[language == "ar"],
        "url": reverse(page),
        "icon": extension.icon,
        "waiting": waiting,
    }


def of_staff(access: Access, language: str) -> list[dict[str, Any]]:
    """The lists a member of staff may open, with how many requests they could answer now."""
    return [
        _link(one, one.staff_page, requests.waiting_for(access, one), language)
        for one in EXTENSIONS.values()
        if access.has(one.view)
    ]


def of_student(student_id: int, language: str) -> list[dict[str, Any]]:
    """The services of a student's programme that are on, and those they once used, with how many
    answers they have not read. Three queries, whatever the number of services."""
    programme = str(
        Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
        or ""
    )
    programme = programme.strip().upper()
    offered = {
        row.extension
        for row in switches.on_in(programme)
        if row.extension in EXTENSIONS and programme in EXTENSIONS[row.extension].programmes(row)
    }
    used = dict(
        ServiceRequest.objects.filter(student_id=student_id)
        .values("extension")
        .annotate(new=Count("pk", filter=requests.UNSEEN))
        .values_list("extension", "new")
    )
    return [
        _link(one, one.student_page, used.get(key, 0), language)
        for key, one in EXTENSIONS.items()
        if key in offered or key in used
    ]


def home_entries(student_id: int, language: str) -> list[dict[str, Any]]:
    """What the student has not read yet, one line for each service."""
    if not switches.enabled():
        return []
    found = ((one.key, one.home(student_id, language)) for one in EXTENSIONS.values())
    return [{**entry, "place": key} for key, entry in found if entry]


__all__ = ["home_entries", "of_staff", "of_student"]
