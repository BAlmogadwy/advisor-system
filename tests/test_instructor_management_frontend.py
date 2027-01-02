"""The instructors page in a DOM (tests/frontend/instructor-management.test.cjs).

The page is rendered by its real view, in English and in Arabic, once for somebody who
may do everything there and once for somebody who sees two departments and edits nobody's
record; the suite then runs the page's own scripts unmodified, with scripted answers of the
server.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client

from core.models import RoleAssignment
from tests.access_kit import person, programme, role
from tests.teachers_support import a_plan_for_every_programme

ROOT = Path(__file__).resolve().parents[1]
PAGE = "/instructor-management/"


def _page(user: User, language: str) -> str:
    client = Client()
    client.force_login(user)
    response = client.get(PAGE, HTTP_ACCEPT_LANGUAGE=language)
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert f'lang="{language}"' in html
    return html


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "ar"])
def test_instructor_management_page_interactions(tmp_path: Path, settings, language: str) -> None:
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules/jsdom/package.json").is_file():
        pytest.skip(
            "Instructor management DOM tests require Node.js and the locked npm ci dependencies"
        )
    a_plan_for_every_programme()
    everything = User.objects.create_superuser("im-frontend", "im-frontend@example.test", None)
    whole = tmp_path / "all.html"
    whole.write_text(_page(everything, language), encoding="utf-8")

    settings.ACCESS_ROLES_ENABLED = True
    looks = person(
        "im-looks", role(RoleAssignment.Role.GENERAL_ADVISOR, programme("AI"), programme("CS"))
    )
    only = tmp_path / "looks.html"
    only.write_text(_page(looks, language), encoding="utf-8")

    result = subprocess.run(
        [node, "--test", "tests/frontend/instructor-management.test.cjs"],
        cwd=ROOT,
        env={
            **os.environ,
            "IM_TEST_HTML": str(whole),
            "IM_TEST_LOOKS_HTML": str(only),
            "IM_TEST_LANGUAGE": language,
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
