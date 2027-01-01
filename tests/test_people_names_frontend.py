"""The pages that ask about a person, in both languages: "is it the same person?"
(tests/frontend/name-question.test.cjs), one person's names
(tests/frontend/person-names.test.cjs) and roles (tests/frontend/person-roles.test.cjs)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.services import people_names
from tests.access_kit import department, role
from tests.test_people_repair import account, advisor, entry, students, teacher

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.django_db


def run(suite: str, pages: dict[str, str], language: str, folder: Path, **told: str) -> None:
    """Run ``suite`` on ``pages`` as their real views render them for the superuser."""
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules/jsdom/package.json").is_file():
        pytest.skip("the page tests need Node.js and the locked npm ci dependencies")
    client = Client()
    client.force_login(User.objects.create_superuser("the.boss", password="x"))
    for name, address in pages.items():
        answer = client.get(address, HTTP_ACCEPT_LANGUAGE=language)
        assert answer.status_code == 200
        (folder / f"{name}.html").write_text(answer.content.decode(), encoding="utf-8")
    result = subprocess.run(
        [node, "--test", f"tests/frontend/{suite}.test.cjs"],
        cwd=ROOT,
        env={
            **os.environ,
            "NAMES_TEST_PAGES": str(folder),
            "NAMES_TEST_LANGUAGE": language,
            **told,
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_question_about_a_name(language: str, settings, tmp_path: Path) -> None:
    settings.ACCESS_ROLES_ENABLED = True
    pages = {
        "sections-import": reverse("sections_import_page"),
        "people": reverse("user_management_page"),
    }
    create = reverse("person_create")
    run("name-question", pages, language, tmp_path, NAMES_TEST_CREATE_URL=create)


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_names_of_one_person(language: str, settings, tmp_path: Path) -> None:
    """An advisor, a teacher and an account in one entry, and somebody with nearly its name."""
    settings.ACCESS_ROLES_ENABLED = True
    one = advisor("7", "أحمد فهد")
    teacher("أحمد فهد سعد", of=one)
    account("ahmad", role("head", department("CS")), of=one)
    for name, source in (("أحمد فهد سعد", "college_page"), ("A. Fahad", "account")):
        people_names.add_spelling(one, name, source=source)
    alike = entry("احمد فهد").name
    pages = {"person-names": reverse("person_names", args=[one.pk])}
    run("person-names", pages, language, tmp_path, NAMES_TEST_ALIKE=alike)


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_roles_of_one_person(language: str, settings, tmp_path: Path) -> None:
    """A head who is an advisor of two students, and one who is nobody's advisor."""
    settings.ACCESS_ROLES_ENABLED = True
    theirs = advisor("7", "سامي علي")
    students("7", 2)
    linked = account("sami", role("head", department("CS")), link="7", of=theirs)
    nobodys = account("mona", role("head", department("CS")))
    advisor("9", "منى عمر")
    pages = {
        "person-linked": reverse("person_page", args=[linked.pk]),
        "person-nobody": reverse("person_page", args=[nobodys.pk]),
    }
    run("person-roles", pages, language, tmp_path, NAMES_TEST_ALIKE="منى عمر")
