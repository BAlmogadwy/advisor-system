"""The question "is it the same person?" on the pages, in both languages
(tests/frontend/name-question.test.cjs)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_question_about_a_name(language: str, settings, tmp_path: Path) -> None:
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules/jsdom/package.json").is_file():
        pytest.skip("the page tests need Node.js and the locked npm ci dependencies")
    settings.ACCESS_ROLES_ENABLED = True
    client = Client()
    client.force_login(User.objects.create_superuser("the.boss", password="x"))
    for name, address in (
        ("sections-import", reverse("sections_import_page")),
        ("people", reverse("user_management_page")),
    ):
        answer = client.get(address, HTTP_ACCEPT_LANGUAGE=language)
        assert answer.status_code == 200
        (tmp_path / f"{name}.html").write_text(answer.content.decode(), encoding="utf-8")
    result = subprocess.run(
        [node, "--test", "tests/frontend/name-question.test.cjs"],
        cwd=ROOT,
        env={
            **os.environ,
            "NAMES_TEST_PAGES": str(tmp_path),
            "NAMES_TEST_LANGUAGE": language,
            "NAMES_TEST_CREATE_URL": reverse("person_create"),
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
