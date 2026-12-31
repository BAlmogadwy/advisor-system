"""The signature, the stamp and the paper of a department.

A signature belongs to one account and is put here by that person. It works from its first to its
last day, and only while the person may still sign for the student's programme and side. That is
asked at every letter, so when somebody else becomes the head nothing has to be switched off.

One is current at a time. A new one ends the one before, which stays with the letters it signed.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from django.db import transaction
from django.utils import timezone

from core.models import Department, DepartmentPaper, DepartmentSignature, StoredFile
from core.services.access.catalogue import LETTERS_SIGN
from core.services.access.resolver import Pair, resolve
from core.services.extensions import files, pictures, texts
from core.services.extensions.base import Refused
from core.services.extensions.people import Actor, pairs_of_department

#: Why a department has no signature that works now.
NONE, NOT_YET, ENDED, OWNER_LEFT = "NONE", "NOT_YET", "ENDED", "OWNER_LEFT"


def current(department: Department) -> DepartmentSignature | None:
    return (
        DepartmentSignature.objects.filter(department=department, ended_at__isnull=True)
        .select_related("owner", "signature", "stamp")
        .first()
    )


def _alone(department: Department) -> None:
    """One change at a time: a second one waits here, and then finds what the first one did."""
    list(Department.objects.select_for_update(no_key=True).filter(pk=department.pk))


def why_not(
    found: DepartmentSignature | None, pairs: Iterable[Pair], day: date | None = None
) -> str:
    """Why this signature cannot stand under a letter for these programmes today, or ''."""
    day = day or timezone.localdate()
    if found is None:
        return NONE
    if day < found.starts_on:
        return NOT_YET
    if day > found.ends_on:
        return ENDED
    if found.owner is None or not resolve(found.owner).covers(LETTERS_SIGN, pairs):
        return OWNER_LEFT
    return ""


def usable(department: Department, pairs: Iterable[Pair]) -> DepartmentSignature:
    """The signature for a letter that is issued now, or a refusal."""
    found = current(department)
    why = why_not(found, pairs)
    if found is None or why:
        raise Refused("NO_SIGNATURE", why=why)
    return found


def state_of(department: Department) -> tuple[DepartmentSignature | None, str]:
    """The current signature and why it does not work for the whole department, if so."""
    found = current(department)
    return found, why_not(found, pairs_of_department(department))


@transaction.atomic
def save(
    actor: Actor,
    department: Department,
    *,
    name: str,
    title: str,
    starts_on: date | None,
    ends_on: date | None,
    signature: bytes | None,
    stamp: bytes | None,
) -> DepartmentSignature:
    """The person's own signature for this department. A picture that is left out stays the one
    this person gave before."""
    _alone(department)
    before = current(department)
    mine = before if before is not None and before.owner_id == actor.user_id else None
    wrong: dict[str, str] = {}
    kept: dict[str, StoredFile | None] = {
        "signature": mine.signature if mine else None,
        "stamp": mine.stamp if mine else None,
    }
    words = {}
    for field, typed, most in (("name", name, 120), ("title", title, 160)):
        try:
            words[field] = texts.line(typed, most=most)
            if not texts.says_something(words[field]):
                wrong[field] = "NEEDED"
        except Refused as refused:
            wrong[field] = refused.code
    if starts_on is None:
        wrong["starts_on"] = "NEEDED"
    if ends_on is None:
        wrong["ends_on"] = "NEEDED"
    elif starts_on is not None and ends_on < starts_on:
        wrong["ends_on"] = "ENDS_BEFORE_START"
    elif ends_on < timezone.localdate():
        wrong["ends_on"] = "DAY_PAST"
    for field, content in (("signature", signature), ("stamp", stamp)):
        if content is None:
            continue
        try:
            kept[field] = pictures.keep_ink(field, content)
        except Refused as refused:
            wrong[field] = refused.code
    if kept["signature"] is None and "signature" not in wrong:
        wrong["signature"] = "FILE_NEEDED"
    if wrong:
        raise Refused("CHECK_FIELDS", status=400, fields=wrong)
    assert starts_on and ends_on and kept["signature"]  # nosec B101 - checked above
    _end(before, actor)
    return DepartmentSignature.objects.create(
        department=department,
        owner_id=actor.user_id,
        owner_username=actor.username,
        name=words["name"],
        title=words["title"],
        signature=kept["signature"],
        stamp=kept["stamp"],
        starts_on=starts_on,
        ends_on=ends_on,
    )


def _end(found: DepartmentSignature | None, actor: Actor) -> None:
    if found is not None:
        DepartmentSignature.objects.filter(pk=found.pk, ended_at__isnull=True).update(
            ended_at=timezone.now(), ended_by_username=actor.username
        )


@transaction.atomic
def end(actor: Actor, department: Department) -> None:
    """Stop the current signature now. Letters that were issued keep it."""
    _alone(department)
    _end(current(department), actor)


# ── The department's paper ──────────────────────────────────────


def paper_of(department: Department) -> DepartmentPaper | None:
    return (
        DepartmentPaper.objects.filter(department=department, ended_at__isnull=True)
        .select_related("file")
        .first()
    )


@transaction.atomic
def save_paper(actor: Actor, department: Department, content: bytes) -> DepartmentPaper:
    """A new paper, with the room that was found on it."""
    found = pictures.paper(content)
    _alone(department)
    end_paper(actor, department)
    return DepartmentPaper.objects.create(
        department=department,
        file=files.keep(StoredFile.Kind.PAPER, found.content_type, found.content),
        top_mm=found.top_mm,
        bottom_mm=found.bottom_mm,
        created_by_username=actor.username,
    )


@transaction.atomic
def set_room(actor: Actor, department: Department, top_mm: int, bottom_mm: int) -> None:
    """Where the letter begins and ends on the paper, moved by hand."""
    height = pictures.A4_MM[1]
    if not (10 <= top_mm <= 120 and 8 <= bottom_mm <= 120):
        raise Refused("ROOM_OUT_OF_RANGE", status=400)
    if height - top_mm - bottom_mm < pictures.MIN_ROOM_MM - 10:
        raise Refused("PAPER_NO_ROOM", status=400, least=pictures.MIN_ROOM_MM)
    DepartmentPaper.objects.filter(department=department, ended_at__isnull=True).update(
        top_mm=top_mm, bottom_mm=bottom_mm
    )


@transaction.atomic
def end_paper(actor: Actor, department: Department) -> None:
    DepartmentPaper.objects.filter(department=department, ended_at__isnull=True).update(
        ended_at=timezone.now(), ended_by_username=actor.username
    )


__all__ = [
    "ENDED",
    "NONE",
    "NOT_YET",
    "OWNER_LEFT",
    "current",
    "end",
    "end_paper",
    "paper_of",
    "save",
    "save_paper",
    "set_room",
    "state_of",
    "usable",
    "why_not",
]
