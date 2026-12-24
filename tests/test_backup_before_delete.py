"""On the server DB Admin and the section import do nothing without a fresh backup.

``core/services/caretaker_marks.py`` reads two times that the caretaker of the server leaves
(``ops/caretaker.py``): its last look, and the newest backup that it could restore. Here the
site believes that it runs on the server (``server``), and the marks are left by the test.
"""

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection
from django.test import Client
from django.utils import timezone

from core import urls
from core.models import (
    AuditLog,
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    RateLimitBucket,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services import caretaker_marks, db_admin_ops, rate_limit
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.term_sections import preview_term_sections_from_csv
from ops import caretaker

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parents[1]
#: Two in the morning in Madinah.
NIGHT = datetime.fromisoformat("2026-12-24T23:00:03+00:00")
DATA: list[Any] = [
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
]
CSV = (
    "course_name,course_code,course_number,section,available_capacity,registered_count,day,"
    "start_time,end_time,building,floor_wing,room,instructor\n"
    "Programming II,CS,112,M1,40,12,SUN,09:00,10:15,B1,1,101,Dr Test\n"
)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    """What the marks are compared with. Everything else keeps the real time."""

    def at(when: datetime) -> None:
        hands = SimpleNamespace(now=lambda: when, localtime=timezone.localtime)
        monkeypatch.setattr(caretaker_marks, "timezone", hands)

    return at


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_admin_ops, "_is_sqlite", lambda: False)
    monkeypatch.setattr("core.services.scrape_ops.get_scrape_status", lambda: {"running": False})


def leave(mark: str, when: datetime) -> None:
    RateLimitBucket.objects.update_or_create(
        key=f"caretaker:{mark}", defaults={"window_start": when}
    )


@pytest.fixture
def admin(client: Client) -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username="backup-admin")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client.force_login(user)
    return client


@pytest.fixture
def world() -> None:
    """A student of AI with a course and a section, AI's plan, and a course from outside."""
    ElectiveCourse.objects.create(course_code="CS481", course_name="Old name", programme="AI")
    ProgrammeRequirement.objects.create(
        program="AI", course_code="CS112", course_name="Programming II", programme_term=2
    )
    Prerequisite.objects.create(program="AI", course_code="CS112", prerequisite_course_code="CS111")
    outside = Course.objects.create(course_code="HIS101", is_external=True)
    student = Student.objects.create(student_id=4610001, program="AI", section="M")
    StudentCourse.objects.create(student=student, course=outside, status="studying")
    section = TermSection.objects.create(
        source_tag="department",
        course_name="Programming I",
        course_code="CS",
        course_number="111",
        course_key="CS111",
        section="M1",
    )
    TermSectionProgram.objects.create(term_section=section, program="AI")
    TermSectionMeeting.objects.create(
        term_section=section, day="SUN", start_time="09:00", end_time="10:00", room="101"
    )
    StudentTermSection.objects.create(
        student_id=student.student_id, academic_year="1448", term="1", term_section=section
    )


def everything() -> dict[str, list[dict[str, Any]]]:
    return {model.__name__: list(model.objects.order_by("pk").values()) for model in DATA}


def post(client: Client, path: str, payload: dict[str, Any], **headers: Any) -> Any:
    return client.post(path, json.dumps(payload), content_type="application/json", **headers)


def clear_sections(client: Client, _tmp: Path, _patch: pytest.MonkeyPatch) -> dict[str, Any]:
    scope = {"program": "AI", "gender": "M", "all_programs": False}
    preview = post(client, "/ops/db/section-snapshot/preview/", scope).json()
    return {"preview_token": preview["preview_token"], "confirm": preview["confirmation_phrase"]}


def import_sections(client: Client, tmp: Path, patch: pytest.MonkeyPatch) -> dict[str, Any]:
    path = tmp / "sections.csv"
    path.write_text(CSV, encoding="utf-8")
    patch.setattr("core.db_admin_views.validate_import_path", lambda _raw: (path, None))
    preview = preview_term_sections_from_csv(str(path), default_programs=["AI"])
    return {
        "csv_path": "data/sections.csv",
        "default_programs": ["AI"],
        "confirm": "IMPORT 1",
        "preview_fingerprint": preview["preview_fingerprint"],
    }


def import_portal_file(client: Client, tmp: Path, patch: pytest.MonkeyPatch) -> dict[str, Any]:
    patch.setattr(settings, "BASE_DIR", tmp)
    token = "ab" * 16
    folder = tmp / "tmp" / "sections_import"
    folder.mkdir(parents=True)
    (folder / f"{token}.csv").write_text(CSV, encoding="utf-8")
    preview = preview_term_sections_from_csv(folder / f"{token}.csv", default_programs=["AI"])
    about = {
        "source_tag": "other",
        "default_programs": ["AI"],
        "preview_fingerprint": preview["preview_fingerprint"],
    }
    (folder / f"{token}.json").write_text(json.dumps(about), encoding="utf-8")
    return {"token": token, "default_programs": ["AI"], "confirmation": "IMPORT 1"}


def import_old_files(_client: Client, tmp: Path, patch: pytest.MonkeyPatch) -> dict[str, Any]:
    patch.setattr("core.db_admin_views.validate_import_path", lambda raw: (tmp / raw, None))
    (tmp / "plan.csv").write_text(
        "program,course_code,type,programme_term,credit_hours\nAI,CS112,Mandatory,3,4\n"
    )
    (tmp / "before.csv").write_text("program,course_code,prerequisite_course_code\n")
    return {"requirements_csv_path": "plan.csv", "prerequisites_csv_path": "before.csv"}


PLAN_ROW = {"code": "CS112", "en_name": "Programming II", "credits": 4, "level_number": 2}
PLAN_CSV = "course_code,programme_term,credit_hours\nCS112,3,4\n"
#: The name in the audit log, the address, and what the page sends there. Every one of them
#: takes something away or writes over what is there.
CALLS: dict[str, tuple[str, Any]] = {
    "db.delete_students": (
        "/ops/db/delete-students/",
        {"program": "AI", "section": "M", "confirm": "DELETE"},
    ),
    "db.delete_program_catalog": (
        "/ops/db/delete-program-catalog/",
        {"program": "AI", "confirm": "DELETE"},
    ),
    "db.delete_external_courses": ("/ops/db/delete-external-courses/", {"confirm": "DELETE"}),
    "db.import_program_plan": (
        "/ops/db/import-program-plan/",
        {"program": "AI", "csv_text": PLAN_CSV, "replace_existing": False},
    ),
    "db.import_program_plan, all of it": (
        "/ops/db/import-program-plan/",
        {"program": "AI", "csv_text": PLAN_CSV, "replace_existing": True},
    ),
    "db.import_legacy_exact": ("/ops/db/import-legacy-exact/", import_old_files),
    "elective.catalogue.import": (
        "/ops/electives/catalogue/import/",
        {"programme": "AI", "content": "CS481\tNew name"},
    ),
    "db.import_oracle_plan": (
        "/ops/db/import-oracle-plan/",
        {"program": "AI", "rows": [PLAN_ROW], "replace_existing": True},
    ),
    "db.section_snapshot.clear": ("/ops/db/section-snapshot/clear/", clear_sections),
    "db.import_term_sections": ("/ops/db/import-term-sections/", import_sections),
    "sections_import.insert": ("/ops/sections-import/insert/", import_portal_file),
}


def send(
    action: str, client: Client, tmp: Path, patch: pytest.MonkeyPatch, **headers: Any
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """The answer, and all the data before and after."""
    address, payload = CALLS[action]
    if callable(payload):
        payload = payload(client, tmp, patch)
    before = everything()
    return post(client, address, payload, **headers), before, everything()


@pytest.mark.parametrize("action", CALLS)
def test_without_a_fresh_backup_nothing_changes(
    action: str,
    admin: Client,
    world: None,
    server: None,
    clock: Callable[[datetime], None],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    leave("backup", NIGHT)
    clock(NIGHT + timedelta(hours=26, minutes=1))

    answer, before, after = send(action, admin, tmp_path, monkeypatch)

    assert after == before and all(before.values())
    assert answer.status_code == 409
    assert answer.json() == {
        "ok": False,
        "code": "backup_missing",
        "error": "There is no fresh backup to go back to: the last one is from 25 December, "
        "02:00. Nothing was changed. Deleting and importing here has to wait for a new one; the "
        "server makes one every night at 02:00.",
    }
    noted = AuditLog.objects.get(action=action.split(",")[0])
    assert (noted.status, noted.actor_username) == ("error", "backup-admin")
    admin = User.objects.get(username="backup-admin")
    assert json.loads(noted.details_json) == {"actor_user_id": admin.pk, "code": "backup_missing"}
    assert noted.error_text == answer.json()["error"]


@pytest.mark.parametrize("action", CALLS)
def test_with_a_fresh_backup_everything_works_and_names_it(
    action: str,
    admin: Client,
    world: None,
    server: None,
    clock: Callable[[datetime], None],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    leave("backup", NIGHT)
    clock(NIGHT + timedelta(hours=25, minutes=59))

    answer, before, after = send(action, admin, tmp_path, monkeypatch)

    assert answer.status_code == 200, answer.content
    assert after != before
    assert answer.json()["backup"] == {
        "ok": True,
        "backup_made": {"en": "25 December, 02:00", "ar": "25 ديسمبر، 02:00"},
    }


def test_the_refusal_speaks_arabic_and_the_audit_log_english(
    admin: Client, world: None, server: None
) -> None:
    address, payload = CALLS["db.delete_students"]
    answer = post(admin, address, payload, HTTP_ACCEPT_LANGUAGE="ar")
    assert answer.status_code == 409 and Student.objects.count() == 1
    assert answer.json()["error"] == (
        "لا توجد نسخة احتياطية حديثة يمكن الرجوع إليها: لم تُنشأ أي نسخة بعد. لم يتغيّر شيء. الحذف "
        "والاستيراد هنا متوقفان حتى تتوفر نسخة جديدة، والخادم ينشئ نسخة كل ليلة عند الساعة 02:00."
    )
    noted = AuditLog.objects.get(action="db.delete_students").error_text
    assert noted.startswith("There is no fresh backup to go back to: none has been made yet.")
    said = caretaker_marks.BackupMissing(NIGHT).said(arabic=True)
    assert "آخر نسخة بتاريخ 25 ديسمبر، 02:00." in said


def test_every_call_that_deletes_or_imports_is_here() -> None:
    """A new one has to ask for the backup, too: then it belongs in ``CALLS``."""
    paths = {str(one.pattern) for one in urls.urlpatterns}
    changing = re.compile(
        r"ops/(db|electives|sections-import)/(?!.*preview).*(clear|delete|import|insert)"
    )
    assert {f"/{one}" for one in paths if changing.match(one)} == {to for to, _ in CALLS.values()}


def test_the_command_line_is_refused_too(world: None, server: None, tmp_path: Path) -> None:
    path = tmp_path / "sections.csv"
    path.write_text(CSV, encoding="utf-8")
    before = everything()
    with pytest.raises(CommandError, match="There is no fresh backup to go back to"):
        call_command("import_term_sections", csv=str(path), default_programs=["AI"])
    assert everything() == before


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "The last backup is from 25 December, 02:00. It was proven by restoring it."),
        ("ar", "آخر نسخة احتياطية بتاريخ 25 ديسمبر، 02:00، وقد جرى التحقق منها باستعادتها."),
    ],
)
def test_the_button_shows_the_last_backup(
    language: str,
    expected: str,
    admin: Client,
    server: None,
    clock: Callable[[datetime], None],
) -> None:
    clock(NIGHT + timedelta(hours=1))
    refused = post(admin, "/ops/db/backup-snapshot/", {}, HTTP_ACCEPT_LANGUAGE=language)
    assert (refused.status_code, refused.json()["code"]) == (409, "backup_missing")
    leave("backup", NIGHT)
    shown = post(admin, "/ops/db/backup-snapshot/", {}, HTTP_ACCEPT_LANGUAGE=language)
    assert shown.json()["message"] == expected


@pytest.mark.parametrize(
    ("language", "here", "there"),
    [
        ("en", "Create DB Snapshot", "Show the last backup"),
        ("ar", "إنشاء لقطة قاعدة البيانات", "عرض آخر نسخة احتياطية"),
    ],
)
def test_the_page_promises_only_what_it_can_do(
    language: str, here: str, there: str, admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    def page() -> str:
        return admin.get("/db-admin/", HTTP_ACCEPT_LANGUAGE=language).content.decode("utf-8")

    for a_file, said, not_said in ((True, here, there), (False, there, here)):
        monkeypatch.setattr(db_admin_ops, "_is_sqlite", lambda a_file=a_file: a_file)
        shown = page()
        assert said in shown and not_said not in shown


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_pages_say_why_and_name_the_backup(
    language: str, admin: Client, world: None, tmp_path: Path
) -> None:
    """Runs tests/frontend/backup-refused.test.cjs (jsdom) on both pages as their views render
    them; needs Node.js and the locked npm dependencies."""
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules/jsdom/package.json").is_file():
        pytest.skip("the page tests need Node.js and the locked npm ci dependencies")
    for name, address in (("db-admin", "/db-admin/"), ("sections-import", "/ops/sections-import/")):
        answer = admin.get(address, HTTP_ACCEPT_LANGUAGE=language)
        assert answer.status_code == 200
        html = answer.content.decode("utf-8")
        assert f'lang="{language}"' in html
        (tmp_path / f"{name}.html").write_text(html, encoding="utf-8")
    result = subprocess.run(
        [node, "--test", "tests/frontend/backup-refused.test.cjs"],
        cwd=ROOT,
        env={**os.environ, "BACKUP_TEST_PAGES": str(tmp_path), "BACKUP_TEST_LANGUAGE": language},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_integrity_report_says_who_has_read_the_data(server: None) -> None:
    def said() -> str:
        return str(db_admin_ops.run_integrity_checks()["integrity_check"])

    assert said() == "not checked: there is no proven backup yet"
    leave("backup", NIGHT)
    assert said() == "every row was read and restored by the backup of 25 December, 02:00"


def test_the_health_page_says_when_nobody_looks_any_more(
    client: Client, clock: Callable[[datetime], None]
) -> None:
    def health() -> Any:
        answer = client.get("/health/")
        assert answer.status_code == 200
        return answer.json()

    assert health() == {"status": "ok", "caretaker": "unknown"}
    leave("watch", NIGHT)
    clock(NIGHT + timedelta(minutes=29))
    assert health() == {"status": "ok", "caretaker": "ok"}
    clock(NIGHT + timedelta(minutes=30))
    assert health() == {"status": "ok", "caretaker": "silent"}


def test_a_mark_that_cannot_be_read_does_not_make_the_site_ill(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_mark: str) -> None:
        raise DatabaseError("no such table")

    monkeypatch.setattr(caretaker_marks, "_last", broken)
    answer = client.get("/health/")
    assert answer.status_code == 200
    assert answer.json() == {"status": "ok", "caretaker": "unknown"}


def test_the_clean_up_of_old_counters_keeps_the_marks() -> None:
    old = timezone.now() - timedelta(days=30)
    leave("watch", old)
    leave("backup", old)
    RateLimitBucket.objects.create(key="planner_edit:4610001", window_start=old)
    assert rate_limit.purge_expired() == 1
    assert caretaker_marks.last_backup() == old and caretaker_marks.looks() == "silent"


def test_the_site_reads_what_the_caretaker_writes(clock: Callable[[datetime], None]) -> None:
    """Its own SQL, twice: it leaves a mark for the first time, and moves it later."""
    for when in (NIGHT, NIGHT + timedelta(days=1)):
        clock(when + timedelta(minutes=5))
        said = caretaker.written(when)
        with connection.cursor() as cursor:
            cursor.execute(caretaker.marks_sql({"watch": said, "backup": said}))
        assert caretaker_marks.fresh_backup() == when
        assert caretaker_marks.looks() == "ok"
    assert RateLimitBucket.objects.count() == 2
    assert caretaker_marks.FRESH == timedelta(hours=caretaker.BACKUP_HOURS)
