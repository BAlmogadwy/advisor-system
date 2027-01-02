"""The page of the Chrome helper, on the site's side: who finds it, and what it keeps.

What the helper itself does in a browser is in test_portal_helper_browser.py.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import timedelta
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import F
from django.test import Client
from django.utils import timezone

from config.settings import _user_names
from core.models import (
    AuditLog,
    Course,
    ElectiveCourse,
    PortalFileReading,
    PortalReading,
    PortalResult,
    ProgrammeRequirement,
    RateLimitBucket,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
)
from core.portal_helper_views import HELPER
from core.services import portal_helper, section_snapshot_guard
from core.services.academic_settings import save_defaults
from core.services.access.resolver import is_named_superuser
from core.services.rbac import ROLE_GENERAL_ADVISOR
from core.services.section_snapshot_guard import section_snapshot_operation_guard
from tests.access_kit import department, person, role
from tests.electives_support import map_elective
from tests.imitation_portal import pages_of
from tests.test_scrape_student_response_validation import _confirmed_empty_timetable_html
from tests.timetable_request_support import staff_user

pytestmark = pytest.mark.django_db

PAGE = "/ops/portal-helper/"
READ = "/ops/portal-helper/read/"
LIST = "/ops/portal-helper/list/"
FILE = "/ops/portal-helper/file/"
DOWNLOAD = "/ops/portal-helper/download/"
SECTIONS = "/ops/sections-import/"
#: What a person opens, and what the page's script asks.
OPENED, ASKED = (PAGE, DOWNLOAD), (READ, LIST, FILE)
STUDENT = 4990101


def _a_backup(**ago: int) -> None:
    """The mark that the live site's caretaker leaves when it has made one. Without a fresh one
    nothing is stored on PostgreSQL, where these tests run too."""
    when = timezone.now() - timedelta(**ago)
    RateLimitBucket.objects.update_or_create(
        key="caretaker:backup", defaults={"window_start": when}
    )


@pytest.fixture(autouse=True)
def _it_is_on(db: None, settings: Any, tmp_path: Any, monkeypatch: Any) -> None:
    settings.PORTAL_HELPER_USERS = frozenset({"owner"})
    save_defaults(1448, 2, 1448, 1)
    _a_backup(hours=1)
    # A lock of its own: another run of the tests in this folder holds the usual one now and then.
    monkeypatch.setattr(section_snapshot_guard, "_LOCK_PATH", tmp_path / "import.lock")


@pytest.fixture
def owner() -> Client:
    client = Client()
    client.force_login(User.objects.create_superuser("owner", password="not-used-here"))
    return client


@pytest.fixture(autouse=True)
def student(db: None) -> Student:
    return Student.objects.create(
        student_id=STUDENT,
        registration_no=str(STUDENT),
        name="Name Before",
        status="ACTIVE",
        gpa=3.5,
        program="CS2",
        section="M",
    )


def _send(client: Client, language: str = "en", **body: object) -> tuple[int, dict[str, Any]]:
    answer = client.post(
        READ, json.dumps(body), content_type="application/json", HTTP_ACCEPT_LANGUAGE=language
    )
    return answer.status_code, answer.json()


def _asks(client: Client, address: str) -> int:
    return client.post(address, "{}", content_type="application/json").status_code


def _everything() -> dict[str, list[dict[str, Any]]]:
    """All that a scrape writes."""
    written = (Student, Course, StudentCourse, TermSection, TermSectionMeeting, StudentTermSection)
    return {one.__name__: list(one.objects.order_by("pk").values()) for one in written}


def _notes() -> list[tuple[str, dict[str, Any]]]:
    rows = AuditLog.objects.filter(action="portal_helper_read").order_by("pk")
    return [(row.status, json.loads(row.details_json)) for row in rows]


# ── who finds the page ──


@pytest.mark.parametrize("roles", [True, False], ids=["roles on", "roles off"])
def test_only_a_superuser_whom_the_setting_names_finds_it(
    owner: Client, settings: Any, roles: bool
) -> None:
    settings.ACCESS_ROLES_ENABLED = roles
    page = owner.get(PAGE)
    assert page.status_code == 200
    assert f'href="{PAGE}"' in page.content.decode()
    assert [owner.get(one).status_code for one in (LIST, FILE)] == [200, 200]
    # Another superuser, who may do everything else.
    other = Client()
    other.force_login(User.objects.create_superuser("other", password="not-used-here"))
    assert [other.get(one).status_code for one in OPENED] == [404, 404]
    assert [_asks(other, one) for one in ASKED] == [404, 404, 404]
    assert [other.get(one).status_code for one in (LIST, FILE)] == [404, 404]
    assert PAGE not in other.get("/db-admin/").content.decode()
    # And the name alone is not enough.
    User.objects.filter(username="owner").update(is_superuser=False)
    assert all(owner.get(one).status_code != 200 for one in OPENED)
    assert all(_asks(owner, one) in (403, 404) for one in ASKED)
    assert not PortalReading.objects.exists()


@pytest.mark.parametrize("roles", [True, False], ids=["roles on", "roles off"])
def test_who_has_much_to_do_here_and_is_no_superuser_does_not(settings: Any, roles: bool) -> None:
    settings.ACCESS_ROLES_ENABLED = roles
    settings.PORTAL_HELPER_USERS = frozenset({"head"})
    if roles:
        head = person("head", role("head", department("CS")))
    else:
        head = staff_user("head", ROLE_GENERAL_ADVISOR, departments="CS")
    client = Client()
    client.force_login(head)
    assert [client.get(one).status_code for one in OPENED] == [403, 403]
    assert [_asks(client, one) for one in ASKED] == [403, 403, 403]
    assert not PortalReading.objects.exists()


@pytest.mark.parametrize("roles", [True, False], ids=["roles on", "roles off"])
def test_a_name_in_a_setting_is_not_enough(settings: Any, roles: bool) -> None:
    settings.ACCESS_ROLES_ENABLED = roles
    user = User.objects.create_superuser("owner", password="not-used-here")
    assert is_named_superuser(user, {"owner"})
    assert not is_named_superuser(user, {"other"})
    # Every page asks for its menu: as long as nobody is named, nothing of whoever opens it.
    assert not is_named_superuser(object(), frozenset())
    for lost in ("is_superuser", "is_active"):
        User.objects.filter(pk=user.pk).update(is_superuser=True, is_active=True)
        User.objects.filter(pk=user.pk).update(**{lost: False})
        assert not is_named_superuser(User.objects.get(pk=user.pk), {"owner"}), lost


def test_it_is_off_unless_the_setting_names_somebody(owner: Client, settings: Any) -> None:
    settings.PORTAL_HELPER_USERS = frozenset()
    assert [owner.get(one).status_code for one in OPENED] == [404, 404]
    assert [_asks(owner, one) for one in ASKED] == [404, 404, 404]
    assert PAGE not in owner.get("/db-admin/").content.decode()
    assert not PortalReading.objects.exists()


def test_the_setting_is_off_by_default_and_takes_names_with_commas(monkeypatch: Any) -> None:
    monkeypatch.delenv("PORTAL_HELPER_USERS", raising=False)
    assert _user_names("PORTAL_HELPER_USERS") == frozenset()
    monkeypatch.setenv("PORTAL_HELPER_USERS", " owner, ,second ")
    assert _user_names("PORTAL_HELPER_USERS") == {"owner", "second"}


def test_whoever_is_not_signed_in_comes_to_the_form_and_then_to_the_page() -> None:
    User.objects.create_superuser("owner", password="not-used-here")
    client = Client()
    first = client.get(PAGE)
    assert (first.status_code, first["Location"]) == (302, f"/login/?next={PAGE}")
    then = client.post(first["Location"], {"username": "owner", "password": "not-used-here"})
    assert (then.status_code, then["Location"]) == (302, PAGE)
    # What the page's script asks is refused, and the page says so in its own words.
    assert [_asks(Client(), one) for one in ASKED] == [401, 401, 401]


# ── the page, and the helper to take with it ──


def _manifest() -> dict[str, Any]:
    return json.loads((HELPER / "manifest.json").read_text(encoding="utf-8"))


def test_the_helper_comes_as_a_zip_that_chrome_can_load_from(owner: Client) -> None:
    version = _manifest()["version"]
    assert f'data-version="{version}"' in owner.get(PAGE).content.decode()
    answer = owner.get(DOWNLOAD)
    assert answer["Content-Type"] == "application/zip"
    assert answer["Content-Disposition"] == 'attachment; filename="chrome-helper.zip"'
    with zipfile.ZipFile(io.BytesIO(answer.content)) as files:
        got = {one: files.read(one) for one in files.namelist()}
    # At the top, not in a folder: Chrome wants the folder that has manifest.json in it.
    assert got == {one.name: one.read_bytes() for one in HELPER.iterdir()}
    named = [_manifest()["background"]["service_worker"]]
    named += [file for one in _manifest()["content_scripts"] for file in one["js"]]
    assert {"manifest.json", *named} == set(got)


def test_the_helper_answers_two_pages_and_no_other() -> None:
    """Its two locks name the same addresses: where its script runs, and whom it answers."""
    portal, site = _manifest()["content_scripts"]
    assert portal["matches"] == ["https://eas.taibahu.edu.sa/TaibahReg/*"]
    homes = ("https://smartacademicadviser.online", "http://helper.localhost:8036")
    assert site["matches"] == [f"{one}{page}*" for one in homes for page in (PAGE, SECTIONS)]
    behind = (HELPER / "background.js").read_text(encoding="utf-8")
    assert f"const SITES = new Set(['{homes[0]}', '{homes[1]}']);" in behind
    assert f"const SITE_PAGES = ['{PAGE}', '{SECTIONS}'];" in behind


def test_chrome_takes_no_longer_description() -> None:
    assert len(_manifest()["description"]) <= 132


@pytest.mark.parametrize("roles", [True, False], ids=["roles on", "roles off"])
def test_the_lists_of_sections_are_fetched_by_the_same_people(
    owner: Client, settings: Any, roles: bool
) -> None:
    """Sections are imported by every superuser, and fetched only by those named."""
    settings.ACCESS_ROLES_ENABLED = roles
    there = owner.get(SECTIONS).content.decode()
    needs = f'data-version="{_manifest()["version"]}" data-terms="1448/2 1448/1"'
    for part in ('id="siPortal"', needs, 'id="siNext"', "js/sections-from-portal.js"):
        assert part in there, part
    other = Client()
    other.force_login(User.objects.create_superuser("other", password="not-used-here"))
    page = other.get(SECTIONS)
    assert page.status_code == 200
    there = page.content.decode()
    assert 'id="parseBtn"' in there
    for part in ("siPortal", "siNext", "portal-helper", "sections-from-portal.js"):
        assert part not in there, part


@pytest.mark.parametrize(
    ("language", "name", "behind", "next_term"),
    [
        ("en", "Read students from the portal", "hands them to this site", "1448/2 is not the"),
        (
            "ar",
            "قراءة الطلاب من البوابة",
            "ثم يرسلها إلى هذا الموقع",
            "<bdi>1448/2</bdi> فصل التخطيط",
        ),
    ],
    ids=["English", "Arabic"],
)
def test_the_page_speaks_both_languages(
    owner: Client, language: str, name: str, behind: str, next_term: str
) -> None:
    def page() -> str:
        return owner.get(PAGE, HTTP_ACCEPT_LANGUAGE=language).content.decode()

    there = page()
    assert f'<html lang="{language}"' in there
    assert name in there
    assert behind in there
    # What is still to be done before is said only while it is.
    assert 'id="phNext"' not in there
    save_defaults(1448, 1, 1448, 1)
    there = page()
    assert 'id="phNext"' in there
    assert next_term in there
    assert 'href="/ops/sections-import/"' in there
    assert 'href="/db-admin/?open=defaults"' in there


# ── looking, and saving ──


def test_looking_shows_what_is_new_and_keeps_nothing(owner: Client) -> None:
    before = _everything()
    status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT, "Name After"))
    assert (status, found["ok"], found["saved"], found["waits"]) == (200, True, False, "")
    assert _everything() == before
    assert found["student"] == {"id": str(STUDENT), "name": "Name After", "program": "CS2"}
    assert (found["term"], found["complete"], found["courses"]) == ("1448/1", True, 30)
    assert found["week"] == [
        {
            "course": "VX101",
            "name": "Validation Course 101",
            "section": "M7",
            "times": "Sunday 09:00–10:15 (B1 F1 R101)",
        }
    ]
    new = {(one["part"], one["what"]): (one["before"], one["after"]) for one in found["changes"]}
    assert new["The student", "Name"] == ("Name Before", "Name After")
    assert new["The student", "GPA"] == ("3.5", "3.75")
    assert new["The student", "Advisor"] == ("", "New Advisor")
    assert new["Courses", "VX101 Validation Course 101"] == (None, "Studying")
    assert new["Courses", "VX102 Validation Course 102"] == (None, "Passed · A · 90")
    assert new["Timetable of 1448/1", "VX101 M7"] == (None, "Sunday 09:00–10:15 (B1 F1 R101)")
    assert ("The student", "Status") in new and len(new) == len(found["changes"])


def test_saving_keeps_what_was_shown_and_then_nothing_is_new(owner: Client) -> None:
    pages = pages_of(STUDENT, "Name After")
    _status, shown = _send(owner, student=str(STUDENT), pages=pages)
    began = timezone.now()
    _status, kept = _send(owner, student=str(STUDENT), pages=pages, save=True)
    assert (kept["saved"], kept["changes"]) == (True, shown["changes"])
    read_at = Student.objects.get(pk=STUDENT).portal_read_at
    assert read_at and began <= read_at <= timezone.now()
    assert Student.objects.get(pk=STUDENT).name == "Name After"
    assert StudentTermSection.objects.get().term_section.section == "M7"
    _status, again = _send(owner, student=str(STUDENT), pages=pages)
    assert (again["ok"], again["changes"]) == (True, [])
    # Another room is new as well.
    pages["timetable"] = pages["timetable"].replace("R101", "R999")
    _status, moved = _send(owner, student=str(STUDENT), pages=pages)
    assert Student.objects.get(pk=STUDENT).portal_read_at == read_at, "a look is no reading"
    assert moved["changes"] == [
        {
            "part": "Timetable of 1448/1",
            "what": "VX101 M7",
            "before": "Sunday 09:00–10:15 (B1 F1 R101)",
            "after": "Sunday 09:00–10:15 (B1 F1 R999)",
        }
    ]


def test_in_arabic_it_says_the_same(owner: Client) -> None:
    pages = pages_of(STUDENT, "Name After")
    _status, found = _send(owner, language="ar", student=str(STUDENT), pages=pages)
    new = {(one["part"], one["what"]): (one["before"], one["after"]) for one in found["changes"]}
    # Numbers and Latin letters are kept together: the line around them runs the other way.
    at = "\u206609:00–10:15 (B1 F1 R101)\u2069"
    assert found["week"][0]["times"] == f"الأحد {at}"
    assert new["جدول الفصل \u20661448/1\u2069", "VX101 M7"] == (None, f"الأحد {at}")
    assert new["الطالب", "المعدل التراكمي"] == ("3.5", "3.75")
    assert new["الطالب", "المرشد الأكاديمي"] == ("", "New Advisor")
    assert new["المقررات", "VX101 Validation Course 101"] == (None, "قيد الدراسة")
    assert new["المقررات", "VX102 Validation Course 102"] == (None, "مجتاز · \u2066A · 90\u2069")
    _status, english = _send(owner, student=str(STUDENT), pages=pages)
    assert len(english["changes"]) == len(found["changes"])


@pytest.mark.parametrize("save", ["true", 1, None])
def test_only_a_plain_yes_saves(owner: Client, save: object) -> None:
    before = _everything()
    _status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=save)
    assert (found["ok"], found["saved"]) == (True, False)
    assert _everything() == before


@pytest.mark.parametrize(
    ("term", "named", "counted"),
    [(1, "الأول", ("Studying", "Studying")), (2, "الثاني", (None, "Not taken"))],
    ids=["running", "next"],
)
def test_an_elective_is_counted_for_its_row_as_after_every_scrape(
    owner: Client, term: int, named: str, counted: tuple[str | None, str]
) -> None:
    """Only the timetable of the running term says what is studied now."""
    ProgrammeRequirement.objects.create(
        program="CS2", course_code="CS1", programme_term=7, credit_hours=3
    )
    elective = ElectiveCourse.objects.create(
        course_code="CS403", course_name="Chosen Elective", programme="CS", credit_hours=3
    )
    map_elective(
        academic_year="1448", term=term, programme="CS", placeholder_code="CS1", elective=elective
    )
    pages = pages_of(STUDENT)
    row = "<td>A</td><td>90</td><td>3</td><td>130</td><td>VX</td>"
    assert row in pages["plan"]
    pages["plan"] = pages["plan"].replace(row, "<td></td><td></td><td>3</td><td>1</td><td>CS</td>")
    for old, new in (("<td>VX</td><td>101</td>", "<td>CS</td><td>403</td>"), ("الأول", named)):
        assert old in pages["timetable"]
        pages["timetable"] = pages["timetable"].replace(old, new)
    _status, found = _send(owner, student=str(STUDENT), pages=pages)
    assert found["term"] == f"1448/{term}"
    courses = {
        one["what"].split()[0]: one["after"] for one in found["changes"] if one["part"] == "Courses"
    }
    assert (courses.get("CS403"), courses["CS1"]) == counted


@pytest.mark.parametrize("planned", [2, 1], ids=["the next term is here", "one term only"])
def test_a_student_without_a_timetable_is_stored_as_by_a_scrape(
    owner: Client, planned: int
) -> None:
    """An empty page does not say of which term it is. With the next one here it may be that one's."""
    save_defaults(1448, planned, 1448, 1)
    _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=True)
    pages = {**pages_of(STUDENT, "Name After"), "timetable": _confirmed_empty_timetable_html()}
    status, found = _send(owner, student=str(STUDENT), pages=pages, save=True)
    assert (status, found["complete"], found["saved"], found["week"]) == (200, False, True, [])
    assert Student.objects.get(pk=STUDENT).name == "Name After"
    stays = planned == 2
    assert StudentTermSection.objects.exists() is stays
    said = {one["what"]: (one["before"], one["after"]) for one in found["changes"]}
    assert said["Name"] == ("Invented Student", "Name After")
    assert said.get("VX101 M7") == (None if stays else ("Sunday 09:00–10:15 (B1 F1 R101)", None))


@pytest.mark.parametrize(
    ("number", "pages", "said"),
    [
        (4990102, pages_of(4990102), "not_ours"),
        (STUDENT, pages_of(4990102), "not requested student"),
        (
            STUDENT,
            {**pages_of(STUDENT), "timetable": pages_of(4990102)["timetable"]},
            "not requested student",
        ),
        (
            STUDENT,
            {
                **pages_of(STUDENT),
                "timetable": pages_of(STUDENT)["timetable"].replace("1448", "1447"),
            },
            "1447/1 is neither the running term (1448/1) nor the next (1448/2)",
        ),
        (STUDENT, {**pages_of(STUDENT), "plan": "<p>Another page</p>"}, "Study plan"),
        (STUDENT, {**pages_of(STUDENT), "timetable": "<p>Another page</p>"}, "imetable"),
    ],
    ids=["unknown", "anothers-plan", "anothers-week", "a-term-that-is-over", "no-plan", "no-week"],
)
def test_pages_that_must_not_be_used_are_refused(
    owner: Client, number: int, pages: dict[str, str], said: str
) -> None:
    before = _everything()
    status, found = _send(owner, student=str(number), pages=pages, save=True)
    assert (status, found["ok"], found["noted"]) == (400, False, True)
    assert said in found["error"]
    assert _everything() == before
    assert [(one, details["reason"]) for one, details in _notes()] == [("refused", found["error"])]


def test_a_list_of_students_that_is_not_in_order_is_said(owner: Client) -> None:
    Student.objects.create(student_id=4990103, status="ACTIVE", program="CS2", section="")
    status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=True)
    assert (status, found["noted"]) == (400, True)
    assert "missing programme or invalid section" in found["error"]
    assert [one for one, _details in _notes()] == ["refused"]


def test_it_waits_for_no_other_import(owner: Client) -> None:
    before = _everything()
    with section_snapshot_operation_guard() as held:
        assert held
        status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=True)
    assert (status, found["error"]) == (400, "busy")
    assert _everything() == before


def test_a_reading_that_failed_is_noted_with_what_the_helper_said(owner: Client) -> None:
    before = _everything()
    report = [{"kind": "plan", "quick": "form_again", "trouble": "other"}]
    assert _send(owner, student=str(STUDENT), report=report) == (200, {"ok": True})
    assert _everything() == before
    [(status, details)] = _notes()
    assert status == "failed"
    assert (details["student_id"], json.loads(details["report"])) == (str(STUDENT), report)
    # However long it is, it stays a note.
    _send(owner, student=str(STUDENT), report=["x" * 100_000])
    assert len(_notes()[-1][1]["report"]) == 4000


# ── when nobody may be stored ──


def _with_result(letter: str, mark: str, student: int = STUDENT) -> dict[str, str]:
    """The pages of a student once the one course they are registered in has its result."""
    pages = pages_of(student, "Name After")
    none_yet = "<td></td><td></td><td>3</td><td>101</td><td>VX</td>"
    assert none_yet in pages["plan"]
    result = none_yet.replace("<td></td><td></td>", f"<td>{letter}</td><td>{mark}</td>")
    return {**pages, "plan": pages["plan"].replace(none_yet, result)}


def _in_an_elective(result: str) -> dict[str, str]:
    """The pages of the student in GS303, which is in no plan: its result stands at GSE1."""
    pages = pages_of(STUDENT, "Name After")
    none_yet = "<td></td><td></td><td>3</td><td>101</td><td>VX</td><td>Validation Course 101</td>"
    row = f"{result}<td>3</td><td>1</td><td>GSE</td><td>UNIVERSITY ELECTIVE COURSE I</td>"
    course = "<td>Validation Course 101</td><td>VX</td><td>101</td>"
    assert none_yet in pages["plan"] and course in pages["timetable"]
    return {
        "plan": pages["plan"].replace(none_yet, row),
        "timetable": pages["timetable"].replace(
            course, "<td>Ethics of Work</td><td>GS</td><td>303</td>"
        ),
    }


def _the_plan_has_gse1() -> None:
    """And only one term is on file."""
    save_defaults(1448, 1, 1448, 1)
    Course.objects.create(course_code="GS303", description="Ethics of Work", credit_hours=3)
    for code, kind in (("GSE1", "University Elective"), ("VX102", "Mandatory")):
        ProgrammeRequirement.objects.create(
            program="CS2", course_code=code, type=kind, programme_term=3, credit_hours=3
        )


_NO_WEEK = {"timetable": _confirmed_empty_timetable_html()}


@pytest.mark.parametrize("empty", [False, True], ids=["in the week", "the week is gone"])
def test_who_has_a_result_is_not_saved_until_the_next_term_is_planned(
    owner: Client, empty: bool
) -> None:
    """With only one term here a passed course would stay studied, and an empty page would take the
    student's week away."""
    save_defaults(1448, 1, 1448, 1)
    # Before the results it is an ordinary reading, though 29 courses of other terms are passed.
    assert _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=True)[0] == 200
    before = _everything()
    pages = {**_with_result("A", "95"), **(_NO_WEEK if empty else {})}
    status, found = _send(owner, student=str(STUDENT), pages=pages)
    assert (status, found["waits"], found["saved"]) == (200, "has_result", False)
    status, found = _send(owner, student=str(STUDENT), pages=pages, save=True)
    assert (status, found["error"], found["noted"]) == (400, "has_result", True)
    assert _everything() == before
    # One of all: the page names them, and the reading goes on with the others.
    _others(4990102)
    _begin(owner)
    before = _everything()
    assert _hand_in(owner, STUDENT, pages=pages)["state"] == "failed"
    assert _everything() == before
    assert _hand_in(owner, 4990102, pages=pages_of(4990102))["state"] == "read"
    standing = _standing(owner)
    assert (standing["left"], standing["again"]) == ([], [str(STUDENT)])
    assert [(one["id"], one["why"]) for one in standing["not_read"]] == [
        (str(STUDENT), "has_result")
    ]
    # The next term is planned.
    save_defaults(1448, 2, 1448, 1)
    assert _hand_in(owner, STUDENT, pages=pages)["state"] == "read"
    course = StudentCourse.objects.get(student_id=STUDENT, course__course_code="VX101")
    assert (course.status, course.grade) == ("passed", "A")
    assert StudentTermSection.objects.filter(student_id=STUDENT).exists()


def test_once_three_have_one_nobody_is_saved(owner: Client) -> None:
    """Whoever has none yet may be one whose page is empty already, because they have not registered
    for the next term: that would take their week away."""
    save_defaults(1448, 1, 1448, 1)
    first, second, third, other, last = range(4990102, 4990107)
    _others(first, second, third, other, last)
    _begin(owner)
    # A look is enough, and one student twice is one.
    for _twice in range(2):
        looked = _send(owner, student=str(first), pages=_with_result("A", "95", first))
        assert (looked[0], looked[1]["waits"]) == (200, "has_result")
    done = _hand_in(owner, second, pages=_with_result("A", "95", second))
    assert done["state"] == "failed"
    assert _hand_in(owner, other, pages=pages_of(other))["state"] == "read"
    assert _send(owner, student=str(last), pages=pages_of(last))[1]["waits"] == ""
    before = _everything()
    status, done = _send(owner, student=str(third), pages=_with_result("A", "95", third), list=True)
    assert (status, done["ok"], done["error"]) == (400, False, "results_out")
    # From here on it is everybody: one of all, one alone, and another list.
    nobody_else = {"student": str(last), "pages": pages_of(last)}
    for more in ({"list": True}, {"save": True}):
        status, done = _send(owner, **nobody_else, **more)
        assert (status, done["error"]) == (400, "results_out")
    begun = owner.post(LIST)
    assert (begun.status_code, begun.json()["error"]) == (400, "results_out")
    looked = _send(owner, **nobody_else)
    assert (looked[0], looked[1]["saved"], looked[1]["waits"]) == (200, False, "results_out")
    assert _everything() == before
    # Nobody has lost their place on the list.
    standing = _standing(owner)
    assert (standing["left"], standing["read"]) == ([str(STUDENT), str(first), str(last)], 1)
    assert standing["again"] == [str(second), str(third)]
    # Of each it is said that theirs has come, and at the end that all have.
    assert {one["why"] for one in standing["not_read"]} == {"has_result"}
    # The next term is planned.
    save_defaults(1448, 2, 1448, 1)
    for number in (STUDENT, first, second, third, last):
        assert _hand_in(owner, number, pages=pages_of(number))["state"] == "read"


def test_results_of_an_older_term_stop_nobody(owner: Client) -> None:
    save_defaults(1448, 1, 1448, 1)
    numbers = (4990102, 4990103, 4990104)
    _others(*numbers)
    PortalResult.objects.bulk_create(
        PortalResult(term="1447/2", student_id=number) for number in numbers
    )
    status, found = _send(owner, student=str(STUDENT), pages=pages_of(STUDENT), save=True)
    assert (status, found["saved"], found["waits"]) == (200, True, "")


def test_a_result_of_a_student_who_was_never_read_in_this_term_counts_too(owner: Client) -> None:
    """Of them only the pages themselves say what they take."""
    save_defaults(1448, 1, 1448, 1)
    pages = _with_result("A", "95")
    assert _send(owner, student=str(STUDENT), pages=pages)[1]["waits"] == "has_result"
    assert _send(owner, student=str(STUDENT), pages=pages, save=True)[0] == 400
    assert not StudentCourse.objects.filter(student_id=STUDENT).exists()


@pytest.mark.parametrize("empty", [False, True], ids=["in the week", "the week is gone"])
def test_the_result_of_an_elective_stands_at_its_row_of_the_plan(
    owner: Client, empty: bool
) -> None:
    """216 students of 1448/1 had no other result when they were read (2027-01-02)."""
    _the_plan_has_gse1()
    none_yet, passed = "<td></td><td></td>", "<td>B+</td><td>88</td>"
    status, found = _send(owner, student=str(STUDENT), pages=_in_an_elective(none_yet), save=True)
    assert (status, found["saved"], found["waits"]) == (200, True, "")
    before = _everything()
    pages = {**_in_an_elective(passed), **(_NO_WEEK if empty else {})}
    assert _send(owner, student=str(STUDENT), pages=pages)[1]["waits"] == "has_result"
    status, found = _send(owner, student=str(STUDENT), pages=pages, save=True)
    assert (status, found["error"]) == (400, "has_result")
    assert _everything() == before


def test_a_record_of_an_older_term_makes_no_elective_a_result_of_this_one(owner: Client) -> None:
    """Nobody has read this student in the running term yet. GSE1 may have been passed in the term
    before, and GS303 be taken for the next row: that must not end the reading of all."""
    _the_plan_has_gse1()
    pages = _in_an_elective("<td>B+</td><td>88</td>")
    status, found = _send(owner, student=str(STUDENT), pages=pages, save=True)
    assert (status, found["saved"], found["waits"]) == (200, True, "")
    # And now that it is on file as passed, it is none of this term's.
    assert _send(owner, student=str(STUDENT), pages=pages)[1]["waits"] == ""


@pytest.mark.parametrize(("letter", "mark"), [("", "45"), ("F", "30"), ("IC", "20")])
def test_only_a_passed_course_of_this_term_says_that_results_are_out(
    owner: Client, letter: str, mark: str
) -> None:
    """One that is taken again shows the mark of the time before, and is no result."""
    save_defaults(1448, 1, 1448, 1)
    pages = _with_result(letter, mark)
    status, found = _send(owner, student=str(STUDENT), pages=pages, save=True)
    assert (status, found["saved"], found["waits"]) == (200, True, "")


def test_online_nothing_is_stored_without_a_backup_of_last_night(
    owner: Client, monkeypatch: Any
) -> None:
    monkeypatch.setattr(portal_helper, "backups_are_nightly", lambda: True)
    _begin(owner)
    _a_backup(hours=30)
    before = _everything()
    one = {"student": str(STUDENT), "pages": pages_of(STUDENT)}
    for body in ({**one, "save": True}, {**one, "list": True}):
        status, found = _send(owner, **body)
        assert (status, found["code"]) == (409, "backup_missing")
        assert "There is no fresh backup" in found["error"]
    assert "لا توجد نسخة احتياطية" in _send(owner, language="ar", **one, save=True)[1]["error"]
    # Nor does a list begin, which would forget the one that is there.
    answer = owner.post(LIST)
    assert (answer.status_code, answer.json()["code"]) == (409, "backup_missing")
    assert _everything() == before
    assert _standing(owner)["left"] == [str(STUDENT)]
    # Looking changes nothing.
    assert _send(owner, **one)[0] == 200
    _a_backup(hours=1)
    assert _hand_in(owner, STUDENT, pages=pages_of(STUDENT))["state"] == "read"


# ── all students, one after the other ──


def _others(*numbers: int, **different: str) -> None:
    for number in numbers:
        row = {"status": "ACTIVE", "program": "CS2", "section": "F", **different}
        Student.objects.create(student_id=number, name=f"Student {number}", **row)


def _begin(client: Client) -> dict[str, Any]:
    return client.post(LIST).json()


def _standing(client: Client) -> dict[str, Any]:
    return client.get(LIST).json()


def _hand_in(client: Client, number: int, **more: object) -> dict[str, Any]:
    _status, done = _send(client, student=str(number), list=True, **more)
    return done


def test_the_list_has_everybody_that_a_scrape_reads_and_begins_anew(owner: Client) -> None:
    nobody = {"total": 0, "read": 0, "new": 0, "refused": 0, "failed": 0}
    nothing = {"ok": True, **nobody, "left": [], "again": [], "not_read": [], "new_advisors": 0}
    assert _standing(owner) == nothing
    _others(4990102)
    _others(4990103, status="GRADUATED")
    _others(4990104, program="LAW")
    numbers = [str(STUDENT), "4990102"]
    assert _begin(owner) == {**nothing, "total": 2, "left": numbers}
    _hand_in(owner, STUDENT, pages=pages_of(STUDENT))
    _others(4990105)
    # The portal names an advisor whom the site does not know, and gives them no number.
    assert _standing(owner)["new_advisors"] == 1
    Student.objects.filter(pk=STUDENT).update(advisor_id="7")
    assert _standing(owner)["new_advisors"] == 0
    # Who came later is on the next one.
    assert _standing(owner)["left"] == ["4990102"]
    assert _begin(owner)["left"] == [*numbers, "4990105"]
    begun = AuditLog.objects.filter(action="portal_helper_list").order_by("pk")
    assert [json.loads(one.details_json)["students"] for one in begun] == [2, 3]


def test_a_list_cannot_begin_while_the_students_are_not_in_order(owner: Client) -> None:
    _begin(owner)
    _others(4990103, section="")
    answer = owner.post(LIST)
    assert answer.status_code == 400
    assert "missing programme or invalid section" in answer.json()["error"]
    assert _standing(owner)["left"] == [str(STUDENT)]


def test_each_is_stored_at_once_and_counted(owner: Client) -> None:
    _others(4990102)
    _begin(owner)
    done = _hand_in(owner, STUDENT, pages=pages_of(STUDENT, "Name After"), report=[{"ms": 5}])
    assert done == {
        "ok": True,
        "state": "read",
        **{"total": 2, "read": 1, "new": 1, "refused": 0, "failed": 0},
    }
    assert Student.objects.get(pk=STUDENT).name == "Name After"
    assert StudentTermSection.objects.get().student_id == STUDENT
    assert _standing(owner)["left"] == ["4990102"]
    row = PortalReading.objects.get(pk=STUDENT)
    assert (json.loads(row.report), row.read_at is not None) == ([{"ms": 5}], True)
    # Once more, when the answer to the first time was lost: they still had something new.
    again = _hand_in(owner, STUDENT, pages=pages_of(STUDENT, "Name After"))
    assert (again["read"], again["new"]) == (1, 1)
    # Thousands would fill the log.
    assert _notes() == []


def _over(student: int) -> dict[str, str]:
    """The timetable is of a term before the running one."""
    pages = pages_of(student)
    return {**pages, "timetable": pages["timetable"].replace("1448", "1447")}


def _in_another_programme() -> None:
    for number in range(401, 405):
        ProgrammeRequirement.objects.create(
            program="CS2", course_code=f"ZZ{number}", programme_term=1, credit_hours=3
        )


@pytest.mark.parametrize(
    ("change", "sent", "said"),
    [
        (None, {"why": "no_student"}, "no_student"),
        (None, {"pages": _over(STUDENT)}, "1447/1 is neither the running term"),
        (_in_another_programme, {"pages": pages_of(STUDENT)}, "does not match CSV programme CS2"),
        (
            lambda: Student.objects.filter(pk=STUDENT).update(status="GRADUATED"),
            {"pages": pages_of(STUDENT)},
            "not_ours",
        ),
    ],
    ids=["unknown-there", "a-term-that-is-over", "another-programme", "not-read-any-more"],
)
def test_what_would_be_the_same_again_is_refused_and_not_asked_again(
    owner: Client, change: Any, sent: dict[str, Any], said: str
) -> None:
    _others(4990102)
    _begin(owner)
    if change:
        change()
    before = _everything()
    done = _hand_in(owner, STUDENT, **sent)
    assert (done["state"], done["refused"], done["failed"]) == ("refused", 1, 0)
    assert _everything() == before
    found = _standing(owner)
    assert (found["left"], found["again"]) == (["4990102"], [])
    (row,) = found["not_read"]
    assert said in row.pop("why")
    assert row == {"id": str(STUDENT), "name": "Name Before", "program": "CS2"}


@pytest.mark.parametrize(
    ("pages", "said"),
    [
        ({"plan": "<p>Another page</p>"}, "Study plan"),
        ({"timetable": "<p>Another page</p>"}, "imetable"),
        ({"plan": pages_of(4990102)["plan"]}, "not requested student"),
        ({"timetable": pages_of(4990102)["timetable"]}, "not requested student"),
        (
            {"timetable": pages_of(STUDENT)["timetable"].replace("الأول", "")},
            "year or term could not be parsed",
        ),
    ],
    ids=["no-plan", "no-week", "anothers-plan", "anothers-week", "half-a-term"],
)
def test_pages_that_are_not_whole_are_asked_for_again_as_by_a_scrape(
    owner: Client, pages: dict[str, str], said: str
) -> None:
    _begin(owner)
    before = _everything()
    done = _hand_in(owner, STUDENT, pages={**pages_of(STUDENT), **pages})
    assert (done["state"], done["refused"], done["failed"]) == ("failed", 0, 1)
    assert _everything() == before
    found = _standing(owner)
    assert (found["left"], found["again"]) == ([], [str(STUDENT)])
    assert said in found["not_read"][0]["why"]
    assert _hand_in(owner, STUDENT, pages=pages_of(STUDENT))["state"] == "read"


def test_what_is_wrong_on_the_site_refuses_nobody(owner: Client) -> None:
    """Or everybody would be refused one after the other, and nobody asked again."""
    _begin(owner)
    _others(4990103, section="")
    assert _hand_in(owner, STUDENT, pages=pages_of(STUDENT))["state"] == "failed"
    assert "missing programme or invalid section" in _standing(owner)["not_read"][0]["why"]


def _a_minute_passes() -> None:
    """Two answers can come within one tick of a computer's clock."""
    PortalReading.objects.update(read_at=F("read_at") - timedelta(minutes=1))


def test_who_failed_is_asked_again_the_longest_ago_first(owner: Client) -> None:
    _others(4990102, 4990103)
    _begin(owner)
    done = _hand_in(owner, 4990102, why="slow", report=[{"trouble": "slow"}])
    assert (done["state"], done["failed"]) == ("failed", 1)
    _a_minute_passes()
    _hand_in(owner, STUDENT, why="slow")
    _a_minute_passes()
    found = _standing(owner)
    assert (found["left"], found["again"]) == (["4990103"], ["4990102", str(STUDENT)])
    assert [(one["id"], one["why"]) for one in found["not_read"]] == [
        (str(STUDENT), "slow"),
        ("4990102", "slow"),
    ]
    # Once more in vain, and the other one is before them.
    _hand_in(owner, 4990102, why="slow")
    assert _standing(owner)["again"] == [str(STUDENT), "4990102"]
    done = _hand_in(owner, STUDENT, pages=pages_of(STUDENT))
    assert (done["state"], done["read"], done["failed"]) == ("read", 1, 1)
    assert PortalReading.objects.get(pk=STUDENT).why == ""
    assert _standing(owner)["again"] == ["4990102"]


@pytest.mark.parametrize("breaks", ["the student", "the row"])
def test_one_who_cannot_be_stored_does_not_stand_in_the_way(
    owner: Client, monkeypatch: Any, breaks: str
) -> None:
    """And nothing of them is kept: the row and the student change together, or not at all."""
    _others(4990102)
    _begin(owner)
    before = _everything()
    with monkeypatch.context() as broken:
        if breaks == "the student":
            last = "resolve_elective_placeholders"
            broken.setattr(portal_helper, last, lambda *a, **k: 1 / 0)
        else:
            save = PortalReading.save
            broken.setattr(
                PortalReading,
                "save",
                lambda row: 1 / 0 if row.state == PortalReading.State.READ else save(row),
            )
        done = _hand_in(owner, STUDENT, pages=pages_of(STUDENT, "Name After"))
    assert (done["ok"], done["state"], done["failed"]) == (True, "failed", 1)
    assert _everything() == before
    row = PortalReading.objects.get(pk=STUDENT)
    assert (row.why, row.changes) == ("not_stored", 0)
    assert row.report.startswith("ZeroDivisionError")
    assert _hand_in(owner, 4990102, pages=pages_of(4990102))["read"] == 1
    assert _standing(owner)["again"] == [str(STUDENT)]


@pytest.mark.parametrize("number", ["4990109", "12", "x", ""])
def test_only_who_is_on_the_list_is_handed_in(owner: Client, number: str) -> None:
    _begin(owner)
    before = _everything()
    for more in ({"pages": pages_of(STUDENT)}, {"why": "slow"}):
        status, done = _send(owner, student=number, list=True, **more)
        assert (status, done["ok"]) == (400, False)
        assert done["error"] == "not_listed"
    assert _everything() == before
    assert _standing(owner)["left"] == [str(STUDENT)]


def test_while_something_else_is_read_in_the_student_waits(owner: Client) -> None:
    _begin(owner)
    before = _everything()
    with section_snapshot_operation_guard() as held:
        assert held
        done = _hand_in(owner, STUDENT, pages=pages_of(STUDENT))
    assert done["state"] == "failed"
    assert _everything() == before
    found = _standing(owner)
    assert (found["again"], found["not_read"][0]["why"]) == ([str(STUDENT)], "busy")


# ── the students of a file ──


def _bring(
    client: Client, *lines: str, name: str = "students.csv", language: str = "en", **more: str
) -> tuple[int, dict[str, Any]]:
    """Hands in a file with these lines. With ``begin="true"`` its reading begins."""
    raw = "\n".join(("student_id,program,section", *lines)).encode()
    answer = client.post(
        FILE, {"file": SimpleUploadedFile(name, raw), **more}, HTTP_ACCEPT_LANGUAGE=language
    )
    return answer.status_code, answer.json()


def _standing_of_file(client: Client) -> dict[str, Any]:
    return client.get(FILE).json()


def _of_file(client: Client, number: int, **more: object) -> dict[str, Any]:
    _status, done = _send(client, student=str(number), list="file", **more)
    return done


def test_a_file_says_whom_it_has_before_anything_begins(owner: Client) -> None:
    _others(4990102)
    lines = (f"{STUDENT},CS2,M", "4990102,CS2,M", "4990109,CS2,F")
    status, found = _bring(owner, *lines)
    assert (status, found) == (200, {"ok": True, "students": 3, "new": 1, "moved": 1})
    assert not PortalFileReading.objects.exists()
    assert not AuditLog.objects.filter(action="portal_helper_file").exists()


def test_its_list_stands_beside_the_list_of_all(owner: Client) -> None:
    nobody = {"total": 0, "read": 0, "new": 0, "refused": 0, "failed": 0}
    nothing = {"ok": True, **nobody, "left": [], "again": [], "not_read": [], "new_advisors": 0}
    assert _standing_of_file(owner) == {**nothing, "file": ""}
    _others(4990102)
    _begin(owner)
    both = [str(STUDENT), "4990102"]
    lines = (f"{STUDENT},CS2,M", "4990102,CS2,F")
    _status, begun = _bring(owner, *lines, begin="true")
    assert begun == {**nothing, "file": "students.csv", "total": 2, "left": both}
    done = _of_file(owner, STUDENT, pages=pages_of(STUDENT, "Name After"), report=[{"ms": 5}])
    assert done == {
        "ok": True,
        "state": "read",
        **{"total": 2, "read": 1, "new": 1, "refused": 0, "failed": 0},
    }
    assert json.loads(PortalFileReading.objects.get(pk=STUDENT).report) == [{"ms": 5}]
    assert _of_file(owner, 4990102, why="slow")["state"] == "failed"
    # The list of all knows nothing of it, nor the other way round.
    assert (_standing(owner)["left"], _standing(owner)["total"]) == (both, 2)
    assert _hand_in(owner, 4990102, pages=pages_of(4990102))["read"] == 1
    found = _standing_of_file(owner)
    assert (found["left"], found["again"], found["read"]) == ([], ["4990102"], 1)
    assert _begin(owner)["left"] == both
    assert _standing_of_file(owner)["again"] == ["4990102"]
    # Another file takes the place of this one.
    _status, begun = _bring(owner, "4990102,CS2,F", name="x" * 120, begin="true")
    assert (begun["file"], begun["left"]) == ("x" * 100, ["4990102"])
    assert _standing(owner)["left"] == both
    notes = AuditLog.objects.filter(action="portal_helper_file").order_by("pk")
    assert [json.loads(one.details_json)["students"] for one in notes] == [2, 1]
    # A file may be called after a student.
    assert not any(name in one.details_json for one in notes for name in ("students.csv", "xxx"))


def test_who_is_not_on_the_site_yet_is_added(owner: Client) -> None:
    new = 4990109
    # Alone they are nobody whom the site reads.
    assert _send(owner, student=str(new), pages=pages_of(new))[1]["error"] == "not_ours"
    _bring(owner, f"{new},CS2,F", begin="true")
    done = _of_file(owner, new, pages=pages_of(new, "New Name"))
    assert (done["state"], done["read"], done["new"]) == ("read", 1, 1)
    added = Student.objects.get(pk=new)
    assert (added.name, added.program, added.section) == ("New Name", "CS2", "F")
    assert added.portal_read_at
    assert StudentCourse.objects.filter(student_id=new, status="passed").exists()
    assert StudentTermSection.objects.get(student_id=new).term_section.section == "M7"
    # And from now on they are one of all.
    assert str(new) in _begin(owner)["left"]


def test_the_file_says_the_program_and_the_section(owner: Client) -> None:
    """Also of somebody whom the reading of all leaves out."""
    _others(4990102, program="CS", section="F", status="GRADUATED")
    _bring(owner, "4990102,cs2,m", begin="true")
    assert _of_file(owner, 4990102, pages=pages_of(4990102))["state"] == "read"
    moved = Student.objects.get(pk=4990102)
    assert (moved.program, moved.section) == ("CS2", "M")


def test_who_was_not_read_is_named_as_far_as_the_site_knows_them(owner: Client) -> None:
    _in_another_programme()
    _bring(owner, f"{STUDENT},CS,M", "4990108,CS2,F", "4990109,CS2,F", begin="true")
    before = _everything()
    _of_file(owner, STUDENT, why="no_student")
    _of_file(owner, 4990108, why="slow")
    _of_file(owner, 4990109, pages=pages_of(4990109))
    assert _everything() == before
    first, second, third = sorted(_standing_of_file(owner)["not_read"], key=lambda one: one["id"])
    # The program is the one that they were asked for with.
    assert first == {
        "id": str(STUDENT),
        "name": "Name Before",
        "program": "CS",
        "why": "no_student",
    }
    assert second == {"id": "4990108", "name": "", "program": "CS2", "why": "slow"}
    assert "does not match CSV programme CS2" in third["why"]


def test_results_that_are_out_stop_a_file_too(owner: Client) -> None:
    """Also when the site does not have those who show them."""
    save_defaults(1448, 1, 1448, 1)
    numbers = (4990107, 4990108, 4990109)
    _bring(owner, *(f"{one},CS2,F" for one in numbers), f"{STUDENT},CS2,M", begin="true")
    before = _everything()
    for number in numbers[:2]:
        done = _of_file(owner, number, pages=_with_result("A", "95", number))
        assert (done["ok"], done["state"]) == (True, "failed")
    done = _of_file(owner, numbers[2], pages=_with_result("A", "95", numbers[2]))
    assert (done["ok"], done["error"]) == (False, "results_out")
    assert PortalResult.objects.count() == 3
    assert _everything() == before
    found = _standing_of_file(owner)
    assert {one["why"] for one in found["not_read"]} == {"has_result"}
    assert found["left"] == [str(STUDENT)]
    # Looking at a file changes nothing, and no other list begins.
    assert _bring(owner, f"{STUDENT},CS2,M")[0] == 200
    status, begun = _bring(owner, f"{STUDENT},CS2,M", begin="true")
    assert (status, begun["error"]) == (400, "results_out")
    assert _standing_of_file(owner) == found
    # The next term is planned.
    save_defaults(1448, 2, 1448, 1)
    assert _of_file(owner, numbers[0], pages=pages_of(numbers[0]))["state"] == "read"


def test_online_no_file_begins_without_a_backup_of_last_night(
    owner: Client, monkeypatch: Any
) -> None:
    monkeypatch.setattr(portal_helper, "backups_are_nightly", lambda: True)
    _bring(owner, f"{STUDENT},CS2,M", begin="true")
    _a_backup(hours=30)
    status, begun = _bring(owner, "4990109,CS2,F", begin="true")
    assert (status, begun["code"]) == (409, "backup_missing")
    status, done = _send(owner, student=str(STUDENT), list="file", pages=pages_of(STUDENT))
    assert (status, done["code"]) == (409, "backup_missing")
    assert _standing_of_file(owner)["left"] == [str(STUDENT)]
    assert _bring(owner, "4990109,CS2,F")[0] == 200


@pytest.mark.parametrize("begin", ["", "true"], ids=["looking", "beginning"])
def test_a_file_that_cannot_be_used_says_why_and_changes_nothing(owner: Client, begin: str) -> None:
    _bring(owner, f"{STUDENT},CS2,M", begin="true")
    wrong = (f"{STUDENT},CS2,M", "4990102,CS2,")
    status, found = _bring(owner, *wrong, begin=begin)
    assert (status, found["error"]) == (400, "Line 3: the section has to be M or F.")
    status, found = _bring(owner, *wrong, begin=begin, language="ar")
    assert (status, found["error"]) == (400, "السطر 3: يجب أن يكون الشطر M أو F.")
    # Nor does a request without any.
    answer = owner.post(FILE, {"begin": begin})
    assert answer.status_code == 400
    assert "has to name the columns" in answer.json()["error"]
    assert _standing_of_file(owner)["left"] == [str(STUDENT)]


@pytest.mark.parametrize("number", ["4990102", "12", "x", ""])
def test_only_who_is_in_the_file_is_handed_in_for_it(owner: Client, number: str) -> None:
    """Also somebody who is on the list of all."""
    _others(4990102)
    _begin(owner)
    _bring(owner, f"{STUDENT},CS2,M", begin="true")
    before = _everything()
    status, done = _send(owner, student=number, list="file", pages=pages_of(STUDENT))
    assert (status, done["error"]) == (400, "not_listed")
    assert _everything() == before
