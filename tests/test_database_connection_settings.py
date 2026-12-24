"""A kept database connection is checked before it is used again."""

import os
import subprocess
import sys
from pathlib import Path


def test_a_database_url_connection_is_health_checked() -> None:
    code = (
        "from config import settings as s; d = s.DATABASES['default']; "
        "print(d['CONN_MAX_AGE'], d['CONN_HEALTH_CHECKS'])"
    )
    env = {**os.environ, "DATABASE_URL": "postgres://user:secret@127.0.0.1:5432/nowhere"}

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.split() == ["600", "True"]
