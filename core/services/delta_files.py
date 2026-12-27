"""Write a restricted export file and its SHA-256 sidecar, sidecar first.

The commands that carry student records and timetables to the live site write
files with student identifiers. Each file is written to a temporary name,
flushed to disk, and moved into place; the sidecar is published first and the
file itself last, so its presence is the commit marker: a failed sidecar replace
can never leave a new file beside a stale or missing digest. An exclusive lock
file stops two exports racing for the same destination.

What such a file is made from is read here too: a baseline in one read-only view
of the live database, the other side from a frozen copy.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.db import connection, transaction

from core.services.timetable_delta import same_file, validate_frozen_snapshot


class DeltaFileError(RuntimeError):
    """Raised when an export file cannot be written safely."""


def sidecar_path(output_path: Path) -> Path:
    return output_path.with_name(f"{output_path.name}.sha256")


def lock_path(output_path: Path) -> Path:
    return output_path.with_name(f".{output_path.name}.export.lock")


def configured_live_sqlite_path() -> Path | None:
    """The configured SQLite database file, or None for any other database."""

    database = settings.DATABASES.get("default") or {}
    if database.get("ENGINE") != "django.db.backends.sqlite3":
        return None
    name = str(database.get("NAME") or "")
    if not name or name == ":memory:":
        return None
    if name.startswith("file:"):
        parsed = urlsplit(name)
        if "mode=memory" in parsed.query:
            return None
        raw_path = unquote(parsed.path)
        if os.name == "nt" and raw_path.startswith("/") and len(raw_path) > 2:
            raw_path = raw_path[1:]
        return Path(raw_path).expanduser().resolve() if raw_path else None
    return Path(name).expanduser().resolve()


def frozen_copy(path: Path) -> Path:
    """The SQLite copy an export reads: never the live local database, which goes on changing."""

    copy = validate_frozen_snapshot(path)
    live_database = configured_live_sqlite_path()
    if live_database is not None and live_database.exists() and same_file(copy, live_database):
        raise DeltaFileError(
            "Export from a separate frozen SQLite copy, not the live local database."
        )
    return copy


@contextmanager
def read_only_view() -> Iterator[None]:
    """One view of the live database for every query of a baseline; nothing is written in it."""

    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield


def _same_resolved_path(left: Path, right: Path) -> bool:
    if left == right:
        return True
    if left.exists() and right.exists():
        return same_file(left, right)
    return False


def refuse_protected_destinations(output_path: Path, protected: Iterable[Path]) -> None:
    """Refuse an output that would overwrite an input or the live SQLite file."""

    guarded = list(protected)
    live_database = configured_live_sqlite_path()
    if live_database is not None:
        guarded.append(live_database)
    for candidate in (output_path, sidecar_path(output_path), lock_path(output_path)):
        if any(_same_resolved_path(candidate, path) for path in guarded):
            raise DeltaFileError(
                "The output, its SHA-256 sidecar and its lock file must not overwrite an "
                "input file or the configured live SQLite database."
            )


def _write_temporary(directory: Path, prefix: str, payload: bytes) -> Path:
    with tempfile.NamedTemporaryFile(
        prefix=prefix,
        suffix=".tmp",
        dir=directory,
        delete=False,
    ) as handle:
        path = Path(handle.name)
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    return path


def write_file_with_sidecar(
    output_path: Path,
    payload: bytes,
    digest: str,
    *,
    force: bool,
    label: str,
) -> Path:
    """Publish ``payload`` at ``output_path`` and ``digest`` in its sidecar.

    Returns the sidecar path. Without ``force`` an existing file or sidecar is
    left untouched and the write is refused.
    """

    output_path.parent.mkdir(parents=True, exist_ok=True)
    sidecar = sidecar_path(output_path)
    lock = lock_path(output_path)
    try:
        lock_fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise DeltaFileError(
            f"Another {label} export is writing to this destination. If none is running, "
            f"an interrupted export left {lock.name} behind: delete it and retry."
        ) from exc

    temporary: list[Path] = []
    try:
        os.close(lock_fd)
        if not force and (output_path.exists() or sidecar.exists()):
            raise DeltaFileError(
                f"The {label} file already exists; pass --force to replace it and its sidecar."
            )
        output_tmp = _write_temporary(output_path.parent, f".{output_path.name}.", payload)
        temporary.append(output_tmp)
        sidecar_tmp = _write_temporary(
            output_path.parent, f".{sidecar.name}.", f"{digest}\n".encode("ascii")
        )
        temporary.append(sidecar_tmp)

        os.replace(sidecar_tmp, sidecar)
        temporary.remove(sidecar_tmp)
        # The file itself goes last: its presence is the commit marker.
        os.replace(output_tmp, output_path)
        temporary.remove(output_tmp)
        try:
            os.chmod(output_path, 0o600)
            os.chmod(sidecar, 0o600)
        except OSError:
            # Windows ACLs, rather than POSIX mode bits, control the final access.
            pass
    finally:
        for path in temporary:
            path.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)
    return sidecar
