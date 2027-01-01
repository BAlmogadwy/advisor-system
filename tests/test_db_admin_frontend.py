"""Run the real DB Admin page script's panels in a DOM.

The page is rendered by its real view for a super admin (English, and Arabic
when it is asked for), then ``tests/frontend/db-admin-capacities.test.cjs``,
``db-admin-electives.test.cjs`` and ``db-admin-terms.test.cjs`` run
``static/js/page-db-admin.js`` unmodified in jsdom with scripted HTTP answers.
No browser, server or network is used, and any request the suite did not
expect fails it. Install the locked development dependencies with ``npm ci``
first.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import ElectiveCourse, StudentTermSection, TermSection, TermSectionMeeting
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from tests.electives_support import map_elective

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("language", ["en", "ar"])
def test_db_admin_panel_interactions(client: Client, tmp_path: Path, language: str) -> None:
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules/jsdom/package.json").is_file():
        pytest.skip("DB Admin DOM tests require Node.js and the locked npm ci dependencies")

    ensure_role_groups()
    user, _ = User.objects.get_or_create(username="dba-frontend")
    user.groups.clear()
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client.force_login(user)
    # What db-admin-terms.test.cjs reads in the page: two sections of the next term, one of
    # them with a time and a student, and two electives for the men, one for the women.
    save_defaults(1448, 1, 1448, 1)
    of_next_term = {"academic_year": "1448", "term": "2"}
    timed, _untimed = (
        TermSection.objects.create(course_key="CS301", section=label, **of_next_term)
        for label in ("M1", "M2")
    )
    TermSectionMeeting.objects.create(
        term_section=timed, day="SUN", start_time="08:00", end_time="09:15"
    )
    StudentTermSection.objects.create(
        student_id=1, term_section=timed, source="scraper_timetable", **of_next_term
    )
    for code, sides in (("CS411", "MF"), ("CS412", "M")):
        elective = ElectiveCourse.objects.create(course_code=code, course_name=code, programme="CS")
        map_elective(
            sides=sides, programme="CS", placeholder_code="CS1", elective=elective, **of_next_term
        )
    response = client.get("/db-admin/", HTTP_ACCEPT_LANGUAGE=language)
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert f'lang="{language}"' in html

    fixture = tmp_path / f"db-admin-{language}.html"
    fixture.write_text(html, encoding="utf-8")
    result = subprocess.run(
        [
            node,
            "--test",
            "tests/frontend/db-admin-capacities.test.cjs",
            "tests/frontend/db-admin-electives.test.cjs",
            "tests/frontend/db-admin-terms.test.cjs",
        ],
        cwd=ROOT,
        env={**os.environ, "DBA_TEST_HTML": str(fixture), "DBA_TEST_LANGUAGE": language},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
