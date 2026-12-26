"""Printing for commands."""

from __future__ import annotations

from typing import Any


def console_safe(text: str, stream: Any) -> str:
    """Make ``text`` writable to ``stream``.

    The registrar's files have Arabic names and the Windows console defaults to
    cp1252, so printing a path would raise ``UnicodeEncodeError`` and abort an
    otherwise valid import.  Degrade the display instead of failing the run.
    """
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return text.encode(encoding, errors="replace").decode(encoding, errors="replace")
    except LookupError:
        # The stream names a codec that does not exist, so it cannot be used for
        # the fallback either.  Drop to ASCII rather than re-raising the same
        # error the guard was written to absorb.
        return text.encode("ascii", errors="replace").decode("ascii")
    return text
