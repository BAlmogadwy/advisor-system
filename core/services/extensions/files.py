"""Small files kept in the database: the nightly copy of the database holds nothing else.

They are read by their own pages only, after the same check as the page they belong to. Later
they can move to a folder: nothing outside this module knows where the bytes are.
"""

from __future__ import annotations

import hashlib

from django.http import HttpResponse
from django.utils.http import content_disposition_header

from core.models import StoredFile

PDF = "application/pdf"
PNG = "image/png"


def keep(kind: str, content_type: str, content: bytes) -> StoredFile:
    return StoredFile.objects.create(
        kind=kind,
        content_type=content_type,
        sha256=hashlib.sha256(content).hexdigest(),
        size=len(content),
        content=content,
    )


def bytes_of(file: StoredFile) -> bytes:
    """PostgreSQL hands the column over as a view of memory, SQLite as bytes."""
    return bytes(file.content)


def answer(content: bytes, content_type: str, filename: str = "") -> HttpResponse:
    """A private file, shown in the browser. It is nobody else's: no cache keeps it, and the
    browser takes it for what it is and nothing more."""
    response = HttpResponse(content, content_type=content_type)
    if filename:
        response["Content-Disposition"] = content_disposition_header(False, filename) or "inline"
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


__all__ = ["PDF", "PNG", "answer", "bytes_of", "keep"]
