"""DB Admin opens with a list (core.services.db_admin_list): what can be done with the data, what is
on file for each, and when it was last done. One opens in its place and has an address of its own.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AuditLog,
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    TermSection,
)
from core.services import db_admin_list, db_admin_ops
from core.services.academic_settings import save_defaults
from core.services.db_admin_list import ELSEWHERE, GROUPS, backup_size, last_said
from tests.test_timetable_request_student_views import Screen, see

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parents[1]
PAGE = "/db-admin/"
LANGUAGES = ("en", "ar")
EVERY = [one for _, group in GROUPS for one in group]
ON_THE_PAGE = [one.key for one in EVERY if one.key not in ELSEWHERE]


@pytest.fixture
def boss(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Client:
    monkeypatch.setattr(db_admin_ops, "BACKUP_DIR", tmp_path / "copies")
    client = Client()
    client.force_login(User.objects.create_superuser("dba-boss", password="x"))
    return client


def rows(shown: Screen) -> dict[str, tuple[str, ...]]:
    """Each row of the list by its key: its name, what is on file, when it was last done."""
    listed = shown.id("dbaList")
    assert listed is not None
    found = [row for row in listed.all("tr") if row.attrs.get("data-op")]
    return {
        str(row.attrs["data-op"]): tuple(
            " ".join(cell.text().split()) for cell in (*row.all("th"), *row.all("td")[:2])
        )
        for row in found
    }


def parts(shown: Screen) -> dict[str, bool]:
    """The part of each operation, and whether it is in sight."""
    return {
        str(one.attrs["id"]).removeprefix("panel-"): "hidden" not in one.attrs
        for one in shown.root.all("section")
        if "data-dba-op" in one.attrs
    }


def done(action: str, when: datetime, status: str = "success") -> None:
    AuditLog.objects.create(
        ts_utc=when.isoformat(), action=action, status=status, prev_hash="x", entry_hash="y"
    )


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_operation_has_a_row_and_opens_its_own_part(boss: Client, language: str) -> None:
    shown = see(PAGE, language, client=boss)
    assert {key: row[0] for key, row in rows(shown).items()} == {
        one.key: one.name[language == "ar"] for one in EVERY
    }
    assert parts(shown) == dict.fromkeys(ON_THE_PAGE, False)
    for one in EVERY:
        way = shown.id(f"dbaGo-{one.key}")
        assert way is not None
        if one.key in ELSEWHERE:
            assert way.attrs["href"] == reverse(ELSEWHERE[one.key])
            assert "data-panel" not in way.attrs, "the page's script must not open it here"
        else:
            assert (way.attrs["href"], way.attrs["data-panel"]) == (f"?open={one.key}", one.key)
    red = [row.attrs["data-op"] for row in shown.root.all("tr", class_="dba-deletes")]
    assert red == ["section-snapshot", "students", "catalog"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_an_address_opens_one_part_and_names_the_page_after_it(boss: Client, language: str) -> None:
    for one in EVERY:
        shown = see(f"{PAGE}?open={one.key}", language, client=boss)
        listed, back = shown.id("dbaList"), shown.id("dbaBack")
        assert listed is not None and back is not None
        if one.key in ELSEWHERE:
            assert "hidden" not in listed.attrs
            continue
        name = one.name[language == "ar"]
        assert parts(shown) == {key: key == one.key for key in ON_THE_PAGE}
        assert "hidden" in listed.attrs and "hidden" not in back.attrs
        assert shown.said("dbaName") == name
        assert name in shown.root.all("title")[0].text()
    shown = see(f"{PAGE}?open=nothing-like-it", language, client=boss)
    assert "hidden" not in shown.id("dbaList").attrs and "hidden" in shown.id("dbaBack").attrs
    assert not any(parts(shown).values())


def test_what_is_on_file_for_each(boss: Client) -> None:
    empty = rows(see(PAGE, client=boss))
    assert empty["plan"][1] == "0 programs, 0 courses"
    assert empty["sections"][1] == empty["section-snapshot"][1] == "No sections"
    save_defaults(1448, 2, 1448, 1)
    for program, code in (("AI", "AI101"), ("AI", "AI102"), ("CS", "CS101")):
        ProgrammeRequirement.objects.create(program=program, course_code=code)
    Prerequisite.objects.create(program="AI", course_code="AI102", prerequisite_course_code="AI101")
    Student.objects.create(student_id=4400001, program="AI", section="M")
    Course.objects.create(course_code="HIS101", is_external=True)
    Course.objects.create(course_code="CS101", is_external=False)
    for code in ("AI461", "AI463"):
        ElectiveCourse.objects.create(course_code=code, course_name=code, programme="AI")
    for term, label in (("1", "M1"), ("1", "M2"), ("2", "M1")):
        TermSection.objects.create(
            academic_year="1448", term=term, course_key="CS101", section=label
        )
    english = {key: row[1] for key, row in rows(see(PAGE, client=boss)).items()}
    assert english["plan"] == "2 programs, 3 courses"
    assert english["oracleplan"] == "3 courses, 1 prerequisite"
    assert english["sections"] == "Term 2, 1448 · Term 1, 1448"
    assert english["section-snapshot"] == "1 section, Term 2, 1448 · 2 sections, Term 1, 1448"
    assert english["externalcourses"] == "1 course", "a course of the college is not one of them"
    assert english["capacities"] == english["catalog"] == "2 programs"
    assert english["defaults"] == "Running Term 1 · planning Term 2, 1448"
    assert english["electives"] == "2 courses"
    assert english["students"] == "1 student"
    arabic = {key: row[1] for key, row in rows(see(PAGE, "ar", client=boss)).items()}
    assert arabic["plan"] == "البرامج: 2، المقررات: 3"
    assert arabic["section-snapshot"] == "الشعب: 1، الفصل 2، 1448 · الشعب: 2، الفصل 1، 1448"
    assert arabic["defaults"] == "الجاري: الفصل 1 · التخطيط: الفصل 2، 1448"
    save_defaults(1449, 1, 1448, 2)
    across = rows(see(PAGE, client=boss))["defaults"][1]
    assert across == "Running Term 2, 1448 · planning Term 1, 1449"


def test_a_large_number_is_written_with_commas() -> None:
    assert db_admin_list._counted(False, (1301, "section", "الشعب")) == "1,301 sections"
    assert db_admin_list._counted(True, (1301, "section", "الشعب")) == "الشعب: 1,301"


def test_when_each_was_last_done(boss: Client) -> None:
    now = timezone.now()
    done("db.delete_students", now)
    done("db.import_program_plan", datetime(2026, 2, 26, 9, 0, tzinfo=UTC))
    done("db.delete_program_catalog", now, status="deny")
    # Sections arrive in two ways. The later one counts.
    done("sections_import.insert", now - timedelta(days=400))
    done("sections_import.college_page", now)
    english, arabic = rows(see(PAGE, client=boss)), rows(see(PAGE, "ar", client=boss))
    today = f"{timezone.localtime(now):%H:%M}"
    assert english["students"][2] == english["sections"][2] == f"Today {today}"
    assert arabic["students"][2] == f"اليوم {today}"
    assert english["plan"][2].startswith("26 February")
    assert arabic["plan"][2].startswith("26 فبراير")
    assert english["catalog"][2] == "Never", "a refusal did nothing"
    assert arabic["legacy"][2] == "لم يُشغَّل بعد"


def test_an_old_run_is_said_by_its_day() -> None:
    assert last_said(None, arabic=False) == "Never"
    assert last_said(datetime(2020, 5, 3, 9, 0, tzinfo=UTC), arabic=False) == "3 May 2020"
    assert last_said(datetime(2020, 5, 3, 9, 0, tzinfo=UTC), arabic=True) == "3 مايو 2020"


def test_every_name_it_looks_for_is_written_by_some_other_code() -> None:
    """An operation that is logged under another name would say "Never" for ever."""
    written = "".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "core").rglob("*.py")
        if path.name != "db_admin_list.py"
    )
    for one in EVERY:
        for name in one.done:
            assert f'"{name}"' in written, name
        assert one.done or one.key == "maintenance", "the copies themselves say it"


def test_the_newest_copy_is_named_by_its_size_and_time(
    boss: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db_admin_ops, "_is_sqlite", lambda: True)
    assert rows(see(PAGE, client=boss))["maintenance"][1:] == ("No backup yet", "Never")
    folder = db_admin_ops.BACKUP_DIR
    folder.mkdir()
    for name, size, age in (
        ("db_old.sqlite3", 9, 3),
        ("db_new.sqlite3", 2, 0),
        ("other.sqlite3", 50, 0),
    ):
        copy = folder / name
        with copy.open("wb") as written:
            written.truncate(size * 1024**2)
        when = (timezone.now() - timedelta(days=age)).timestamp()
        os.utime(copy, (when, when))
    _, size, when = rows(see(PAGE, client=boss))["maintenance"]
    assert size == "Last backup: 2 MB"
    assert when.startswith("Today ")
    assert rows(see(PAGE, "ar", client=boss))["maintenance"][1] == "آخر نسخة: 2 ميجابايت"
    assert backup_size(10, arabic=False) == "Last backup: 1 MB"


def test_on_the_server_the_copy_is_that_of_the_night(
    boss: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db_admin_ops, "_is_sqlite", lambda: False)
    shown = see(PAGE, client=boss)
    assert rows(shown)["maintenance"][1:] == ("Every night at 02:00", "Never")
    assert shown.id("bNow") is None, "nobody can copy the database from there"
    monkeypatch.setattr(db_admin_list, "last_backup", timezone.now)
    assert rows(see(PAGE, client=boss))["maintenance"][2].startswith("Today ")
    assert rows(see(PAGE, "ar", client=boss))["maintenance"][1] == "كل ليلة عند الساعة 02:00"


def test_the_old_import_says_whether_its_files_are_there(
    boss: Client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    files = {name: tmp_path / name for name in ("DEFAULT_REQ_CSV", "DEFAULT_PRE_CSV")}
    for name, file in files.items():
        monkeypatch.setattr(db_admin_ops, name, file)
    files["DEFAULT_REQ_CSV"].write_text("x", encoding="utf-8")
    assert rows(see(PAGE, client=boss))["legacy"][1] == "No files on the server", "one is missing"
    files["DEFAULT_PRE_CSV"].write_text("x", encoding="utf-8")
    assert rows(see(PAGE, client=boss))["legacy"][1] == "Department files on the server"
