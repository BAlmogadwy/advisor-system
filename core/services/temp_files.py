"""The temporary files of the exports: none stays behind, whether the export works or not."""

from __future__ import annotations

import contextlib
import tempfile
from collections.abc import Callable
from io import BytesIO
from pathlib import Path


def save_to_temp(save: Callable[[str], object], suffix: str = ".xlsx") -> Path:
    """A new temporary file written by ``save``; removed again when ``save`` fails."""
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        save(str(path))
    except BaseException:
        # A removal that fails must not hide why the file could not be written.
        with contextlib.suppress(OSError):
            path.unlink()
        raise
    return path


def read_and_remove(path: Path) -> BytesIO:
    """The file's content in memory, for a response; the file itself is removed."""
    try:
        return BytesIO(path.read_bytes())
    finally:
        path.unlink(missing_ok=True)
