"""Run the student planner's real scripts in a DOM, on replies the real server gives.

The page is rendered by its view, and the drafts it reads come from the endpoints it calls, in
English and in Arabic: a field renamed on one side fails here. Then
``tests/frontend/student-planner.test.cjs`` runs ``static/js/page-student-planner.js`` and
``static/js/plan-week.js`` unmodified in jsdom. What a server cannot be asked for (a lost
connection, two windows, an expired plan) is scripted there. No browser, server or network is
used. Install the locked development dependencies with ``npm ci`` first.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.urls import reverse

from tests import student_planner_support as sp

ROOT = Path(__file__).resolve().parents[1]
FORECAST_SID, EMPTY_SID = 4777003, 4777004


def _node() -> str:
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules/jsdom/package.json").is_file():
        pytest.skip("Student planner DOM tests require Node.js and the locked npm ci dependencies")
    return node


def _run(suite: str, env: dict[str, str] | None = None) -> None:
    result = subprocess.run(
        [_node(), "--test", suite],
        cwd=ROOT,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


class _Student:
    """One student's page, asked for in one language."""

    def __init__(self, sid: int, language: str) -> None:
        self.client = sp.student_client(sid, headers={"accept-language": language})
        self.page_url = self.client.get(reverse("student_planner_start")).url
        self.draft_id = self.page_url.rstrip("/").split("/")[-1]

    def html(self) -> str:
        return self.client.get(self.page_url).content.decode("utf-8")

    def read(self) -> dict:
        return self.client.get(reverse("planner_draft_detail", args=[self.draft_id])).json()

    def build(self, *add: str, any_section=(), drop=()) -> dict:
        for name, payload in (
            (
                "planner_draft_edit",
                {
                    "course_codes": list(add),
                    "fixed_sections": {},
                    "open_courses": list(any_section),
                    "dropped_courses": list(drop),
                },
            ),
            ("planner_draft_generate", {}),
        ):
            response = self.client.post(
                reverse(name, args=[self.draft_id]),
                data=json.dumps(payload),
                content_type="application/json",
            )
            assert response.status_code == 200, response.content
        return response.json()


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_page_as_a_student_uses_it(tmp_path: Path, language: str) -> None:
    _node()
    world = sp.build_world()
    sp.add_student(FORECAST_SID)
    sp.add_student(EMPTY_SID)
    for key in sp.HELD:
        sp.hold(world.sections[key], sid=FORECAST_SID, source=sp.FORECAST)

    student, forecast = _Student(sp.SID, language), _Student(FORECAST_SID, language)
    html = student.html()
    assert f'lang="{language}"' in html
    replies = {
        "start": student.read(),
        "built": student.build("SP211", "SP212", any_section=["SP202"]),
        "none": student.build("SP212"),
        "dropped": student.build("SP212", drop=["SP202"]),
        "expected": forecast.read(),
        "expected_built": forecast.build("SP211"),
        "empty": _Student(EMPTY_SID, language).read(),
    }
    page, data = tmp_path / "page.html", tmp_path / "replies.json"
    page.write_text(html, encoding="utf-8")
    data.write_text(json.dumps(replies, ensure_ascii=False), encoding="utf-8")
    _run(
        "tests/frontend/student-planner.test.cjs",
        {"STP_HTML": str(page), "STP_REPLIES": str(data), "STP_LANGUAGE": language},
    )


def test_the_week_both_sides_of_a_plan_are_drawn_with() -> None:
    _run("tests/frontend/plan-week.test.cjs")
