"""An export leaves no temporary file behind, whether it works or not."""

import json
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import ProgrammeRequirement, Student
from core.services import timetable_per_plan_export as per_plan
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.temp_files import save_to_temp
from tests.test_per_plan_export_grouping import _course, _scenario

pytestmark = pytest.mark.django_db


@pytest.fixture
def temporary(monkeypatch, tmp_path: Path) -> Path:
    """The one directory this test's temporary files may be made in."""
    folder = tmp_path / "temporary"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture
def client() -> Client:
    ensure_role_groups()
    user = User.objects.create(username="exporter")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    signed_in = Client()
    signed_in.force_login(user)
    return signed_in


def _workbook_of(response) -> zipfile.ZipFile:
    assert response.status_code == 200, response.content
    return zipfile.ZipFile(BytesIO(b"".join(response.streaming_content)))


@pytest.mark.parametrize(
    "path",
    [
        "/export/aggregate.xlsx?year=1448&semester=1",
        "/export/prerequisites.xlsx?program=AI",
        "/export/recommendation-debug.xlsx?year=1448&semester=1",
        "/export/course-eligibility.csv?course_code=CS111",
    ],
)
def test_a_report_export_removes_its_file(client, temporary, path) -> None:
    Student.objects.create(student_id=4450001, name="One", program="AI", section="M")
    ProgrammeRequirement.objects.create(program="AI", course_code="CS111", programme_term=1)

    assert _workbook_of(client.get(path)).namelist()

    assert list(temporary.iterdir()) == []


@pytest.mark.parametrize("path", ["export", "export-rosters"])
def test_a_section_plan_export_removes_its_file(client, temporary, path) -> None:
    response = client.post(
        f"/ops/section-planning/{path}/",
        json.dumps({"year": 1447, "semester": 1, "section": "F"}),
        content_type="application/json",
    )

    assert _workbook_of(response).namelist()
    assert list(temporary.iterdir()) == []


@pytest.mark.parametrize(
    ("address", "programs"),
    [("export.xlsx", "AI2"), ("export-per-plan", "AI2"), ("export-per-plan", "AI2,DS2")],
)
def test_a_timetable_export_removes_its_files(client, temporary, address, programs) -> None:
    scenario, [board] = _scenario(programs=programs)
    _course(board, "AI201", ("1", "SUN", "09:00"), programs=programs.split(","))

    response = client.get(f"/ops/tw/scenarios/{scenario.id}/{address}")

    assert _workbook_of(response).namelist()
    assert list(temporary.iterdir()) == []


def test_a_file_that_cannot_be_written_is_removed(temporary) -> None:
    def fail(path: str) -> None:
        Path(path).write_bytes(b"half")
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        save_to_temp(fail)

    assert list(temporary.iterdir()) == []


@pytest.mark.parametrize("failing", ["_build_program_workbook", "zipfile.ZipFile.write"])
def test_a_per_plan_export_that_fails_removes_what_it_made(monkeypatch, temporary, failing) -> None:
    scenario, [board] = _scenario()
    _course(board, "AI201", ("1", "SUN", "09:00"))
    if failing == "_build_program_workbook":
        real = per_plan._build_program_workbook
        built = []

        def second_fails(*args, **kwargs):
            if built:
                raise OSError("disk full")
            built.append(real(*args, **kwargs))
            return built[0]

        monkeypatch.setattr(per_plan, failing, second_fails)
    else:
        write = zipfile.ZipFile.write

        def fail(archive, filename, *args, **kwargs):
            # Only the bundling names ``arcname``; openpyxl writes with ``write`` too.
            if "arcname" in kwargs:
                raise OSError("disk full")
            return write(archive, filename, *args, **kwargs)

        monkeypatch.setattr(zipfile.ZipFile, "write", fail)

    with pytest.raises(OSError, match="disk full"):
        per_plan.export_scenario_per_plan(scenario.id)

    assert list(temporary.iterdir()) == []
