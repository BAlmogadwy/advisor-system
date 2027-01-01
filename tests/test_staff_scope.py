"""What one staff account may read, piece by piece: the filter, the reports, the
exports, the dashboard list, and an account without a role.

``test_every_route_scope.py`` asks the same of every route at once. Here each piece
is held to its own rule, so the test that fails names the piece that broke.
"""

from __future__ import annotations

import re
from io import BytesIO

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client, RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from core import report_views
from core.models import (
    Course,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    UserScope,
)
from core.services.audit import record_audit_event
from core.services.conflict_matrix import build_conflict_matrix_report
from core.services.debug_reporting import build_recommendation_debug_report
from core.services.eligibility import build_course_eligibility_report
from core.services.high_priority_missing import run_missing_high_priority_report
from core.services.policy import advisor_filter_for_request, students_of_advisor
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_NAMES,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
)

pytestmark = pytest.mark.django_db

PROGRAM, COURSE = "AI", "RT101"
MINE, THEIRS, NOBODYS = 4460801, 4460101, 4460102
PAGE = {"accept": "text/html,application/xhtml+xml"}


def _user(name: str, role: str | None = None, *, advisor_id: str = "", departments: str = ""):
    ensure_role_groups()
    user = User.objects.create_user(username=name)
    if role:
        user.groups.add(Group.objects.get(name=role))
    # Written directly: set_user_scope() trims, and the readers must not rely on it.
    UserScope.objects.create(user=user, advisor_id=advisor_id, departments=departments)
    return user


def _signed_in(user: User, **options) -> Client:
    client = Client(**options)
    client.force_login(user)
    return client


@pytest.fixture
def students() -> None:
    """One student of mine, one of another advisor, one without an advisor.

    All three may take COURSE and miss it, and three courses wait for it, so each
    of them stands in every report. Mine has the highest number: a limit applied
    before the scope would leave them out.
    """
    for code, term in ((COURSE, 1), ("NX201", 3), ("NX202", 5), ("NX203", 7), ("DN101", 1)):
        course = Course.objects.create(course_code=code, description=code, credit_hours=3)
        ProgrammeRequirement.objects.create(
            program=PROGRAM, course_code=code, course_name=code, programme_term=term, credit_hours=3
        )
        if code.startswith("NX"):
            Prerequisite.objects.create(
                program=PROGRAM, course_code=code, prerequisite_course_code=COURSE
            )
    for sid, advisor in ((MINE, "ADV-1"), (THEIRS, "ADV-2"), (NOBODYS, "")):
        Student.objects.create(
            student_id=sid,
            name=f"Student {sid}",
            program=PROGRAM,
            section="M",
            advisor_id=advisor,
            total_earned_credits=30,
        )
        StudentCourse.objects.create(student_id=sid, course=course, status="studying")


# ── the filter ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("role", "own_id", "expected"),
    [
        (ROLE_SUPER_ADMIN, "", None),
        (ROLE_GENERAL_ADVISOR, "ADV-1", None),
        (ROLE_ADVISOR, "ADV-1", "ADV-1"),
        (ROLE_ADVISOR, " ADV-1 ", "ADV-1"),
        (ROLE_ADVISOR, "", ""),
        (ROLE_ADVISOR, "   ", ""),
        (ROLE_STUDENT, "ADV-1", ""),
        (ROLE_EXAM_COMMITTEE, "ADV-1", ""),
    ],
)
def test_only_the_two_higher_roles_have_no_filter(role, own_id, expected) -> None:
    request = RequestFactory().get("/")
    request.user = _user("someone", role, advisor_id=own_id)

    assert advisor_filter_for_request(request) == expected


@pytest.mark.parametrize(
    ("advisor_id", "expected"),
    [
        (None, {MINE, THEIRS, NOBODYS}),
        ("ADV-1", {MINE}),
        (" ADV-1 ", {MINE}),
        # Never the students without an advisor, whose own field is blank too.
        ("", set()),
        ("   ", set()),
    ],
)
def test_every_report_holds_the_students_of_the_given_advisor(
    students, advisor_id, expected
) -> None:
    chosen = students_of_advisor(Student.objects.all(), advisor_id)
    assert set(chosen.values_list("student_id", flat=True)) == expected

    debug = build_recommendation_debug_report(1448, 1, program=PROGRAM, advisor_id=advisor_id)
    assert {item["student_id"] for item in debug["items"]} == expected

    conflicts = build_conflict_matrix_report(1448, 1, program=PROGRAM, advisor_id=advisor_id)
    assert conflicts["student_count"] == len(expected)

    # COURSE is open to all of them; NX201 waits for it, so they are its samples.
    may = build_course_eligibility_report(COURSE, program=PROGRAM, advisor_id=advisor_id)
    assert set(may["per_program"][0]["eligible_student_ids"]) == expected
    wait = build_course_eligibility_report(
        "NX201", program=PROGRAM, strict_passed_only=True, advisor_id=advisor_id
    )
    samples = wait["per_program"][0]["blocked_samples"]
    assert {sample["student_id"] for sample in samples} == expected
    assert may["total_students"] == wait["total_students"] == len(expected)

    missing = run_missing_high_priority_report(
        year=1448,
        semester=1,
        section=None,
        program=PROGRAM,
        join_year_prefixes=None,
        term_parity=0,
        discount=0.5,
        min_score=0.5,
        top_k_per_student=3,
        studying_counts_as_passed=True,
        advisor_id=advisor_id,
    )
    assert {item["student_id"] for item in missing["items"]} == expected


# ── the views ────────────────────────────────────────────────────

SERVICES = (
    "build_recommendation_debug_report",
    "build_conflict_matrix_report",
    "export_conflict_matrix_xlsx",
    "build_course_eligibility_report",
    "run_missing_high_priority_report",
    "export_missing_high_priority_xlsx",
)
REPORTS = (
    "recommendation_debug_view",
    "export_recommendation_debug_csv",
    "export_recommendation_debug_xlsx",
    "conflict_matrix_view",
    "export_conflict_matrix_xlsx",
    "course_eligibility_view",
    "export_course_eligibility_csv",
    "missing_high_priority_view",
    "export_missing_high_priority_xlsx",
)


def _report(client: Client, name: str, **filters):
    asked = {"year": 1448, "semester": 1, "program": PROGRAM, "course_code": COURSE, **filters}
    response = client.get(reverse(name), asked)
    assert response.status_code == 200, name
    return response


@pytest.mark.parametrize(
    ("role", "expected"),
    [(ROLE_SUPER_ADMIN, None), (ROLE_GENERAL_ADVISOR, None), (ROLE_ADVISOR, "ADV-1")],
)
def test_every_report_is_always_told_whose_students_it_holds(
    students, monkeypatch, role, expected
) -> None:
    """For every role, so that a view that forgets to say it fails here."""
    told = []

    def listen(service):
        def heard(*args, **kwargs):
            told.append(kwargs["advisor_id"])
            return service(*args, **kwargs)

        return heard

    for name in SERVICES:
        monkeypatch.setattr(report_views, name, listen(getattr(report_views, name)))
    client = _signed_in(_user("reader", role, advisor_id="ADV-1", departments=PROGRAM))

    for name in REPORTS:
        _report(client, name)

    assert told == [expected] * len(REPORTS)


@pytest.mark.parametrize("name", ["recommendation_debug_view", "missing_high_priority_view"])
def test_a_selection_without_an_own_student_is_an_answer_without_rows(students, name) -> None:
    """The page reads ``items``, and calls an answer that has none a failure."""
    client = _signed_in(_user("reader", ROLE_ADVISOR, advisor_id="ADV-1"))

    answer = _report(client, name, join_years=THEIRS).json()

    assert (answer["count"], answer["items"]) == (0, [])


# ── the exports ──────────────────────────────────────────────────


def _sheet(response, title: str) -> list[tuple]:
    workbook = load_workbook(BytesIO(b"".join(response.streaming_content)))
    return list(workbook[title].iter_rows(values_only=True))


def test_two_exports_at_the_same_time_keep_their_own_answers(students) -> None:
    """The second one is asked for before the first one is read."""
    client = _signed_in(_user("boss", ROLE_SUPER_ADMIN))

    first = _report(client, "export_missing_high_priority_xlsx", join_years=MINE)
    second = _report(client, "export_missing_high_priority_xlsx", join_years=THEIRS)
    assert [row[0] for row in _sheet(second, "Flagged Students")] == ["student_id", THEIRS]
    assert [row[0] for row in _sheet(first, "Flagged Students")] == ["student_id", MINE]

    first = _report(client, "export_conflict_matrix_xlsx")
    second = _report(client, "export_conflict_matrix_xlsx", join_years=MINE)
    assert ("Students", 1) in _sheet(second, "Summary")
    assert ("Students", 3) in _sheet(first, "Summary")


def test_an_export_leaves_no_file_behind(students) -> None:
    folder = settings.BASE_DIR / "runtime"
    files = [
        folder / "conflict_matrix.xlsx",
        folder / "flagged_students_missing_high_priority.xlsx",
    ]

    def written() -> list[int | None]:
        return [path.stat().st_mtime_ns if path.exists() else None for path in files]

    before = written()
    client = _signed_in(_user("boss", ROLE_SUPER_ADMIN))
    _report(client, "export_conflict_matrix_xlsx")
    _report(client, "export_missing_high_priority_xlsx")

    assert written() == before


# ── the dashboard ────────────────────────────────────────────────


def _acted(name: str, role: str, action: str) -> None:
    record_audit_event(
        actor_username=name,
        actor_role=role,
        action=action,
        endpoint="/x/",
        method="GET",
        status="success",
    )


@pytest.mark.parametrize("role", [ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN])
def test_the_dashboard_lists_the_activity_the_reader_may_see(role) -> None:
    """Everyone's for a SUPER_ADMIN, as on the audit page; their own for the others.

    The reader's one action is older than six of other people: the rule comes
    before the limit of six.
    """
    # The reader has the very name the system writes its own alerts under.
    reader = _user("system", role, advisor_id="ADV-1", departments=PROGRAM)
    _acted("system", role, "mine")
    for number in range(6):
        _acted("somebody-else", ROLE_ADVISOR, f"theirs-{number}")
    _acted("", "", "signed-out")
    _acted("system", "SYSTEM", "security.alert")

    page = _signed_in(reader).get(reverse("dashboard"))

    shown = [item["action"] for item in page.context["command_center"]["recent_activity"]]
    text = page.content.decode()
    if role == ROLE_SUPER_ADMIN:
        assert shown == ["security.alert", "signed-out"] + [f"theirs-{n}" for n in (5, 4, 3, 2)]
        assert "somebody-else" in text
    else:
        assert shown == ["mine"]
        assert "somebody-else" not in text


# ── an account without a role ────────────────────────────────────

ENGLISH = "Your account has no role yet. Please contact the administrator."
ARABIC = "لم يُحدَّد لحسابك دور بعد. يُرجى التواصل مع مدير النظام."


@pytest.mark.parametrize(
    ("language", "button"), [("en", "Sign out"), ("ar", "تسجيل الخروج")], ids=["en", "ar"]
)
def test_without_a_role_a_page_says_so_and_offers_to_sign_out(language, button) -> None:
    client = _signed_in(_user("new"), enforce_csrf_checks=True)

    page = client.get(reverse("dashboard"), headers={**PAGE, "accept-language": language})

    assert page.status_code == 403
    text = page.content.decode()
    assert f'<html lang="{language}"' in text
    assert ENGLISH in text and ARABIC in text and button in text
    # The page's own form, with its own token, signs the account out.
    token = re.search(r'name="csrfmiddlewaretoken" value="(\w+)"', text)
    action = re.search(r'<form method="post" action="([^"]+)"', text)
    assert token and action
    client.post(action[1], {"csrfmiddlewaretoken": token[1]})
    assert "_auth_user_id" not in client.session


def test_without_a_role_any_other_request_gets_json() -> None:
    client = _signed_in(_user("new"))

    for response in (
        client.get(reverse("dashboard")),
        client.get(reverse("profile_me"), headers={"accept": "application/json"}),
        client.post(reverse("group_availability_compute"), headers=PAGE),
    ):
        assert response.status_code == 403
        assert response.json() == {"error": ENGLISH}


def test_without_a_role_the_language_can_still_be_chosen() -> None:
    client = _signed_in(_user("new"))

    chosen = client.post(reverse("set_language"), {"language": "ar", "next": "/"})
    page = client.get(reverse("dashboard"), headers=PAGE)

    assert chosen.status_code == 302
    assert page.status_code == 403
    assert '<html lang="ar"' in page.content.decode()


def test_without_a_role_a_first_password_opens_nothing_either() -> None:
    user = _user("new")
    UserScope.objects.filter(user=user).update(password_change_required=True)
    client = _signed_in(user)

    page = client.get(reverse("dashboard"), headers=PAGE, follow=True)

    assert page.status_code == 403
    assert ENGLISH in page.content.decode()
    assert client.get(reverse("profile_me")).status_code == 403
    assert client.post(reverse("profile_change_password")).status_code == 403


@pytest.mark.parametrize("role", ROLE_NAMES)
def test_the_account_works_as_soon_as_it_has_a_role(role) -> None:
    user = _user("new", advisor_id="ADV-1", departments=PROGRAM)
    client = _signed_in(user)
    assert client.get(reverse("profile_me")).status_code == 403

    user.groups.add(Group.objects.get(name=role))

    assert client.get(reverse("profile_me")).status_code == 200


def test_a_superuser_needs_no_group() -> None:
    client = _signed_in(User.objects.create_superuser(username="root"))

    assert client.get(reverse("dashboard"), headers=PAGE).status_code == 200


@pytest.mark.parametrize("role", [*ROLE_NAMES, "superuser"])
def test_the_check_costs_an_account_with_a_role_no_query(role) -> None:
    """The role is read from the database once for all the middleware, and not at
    all for a superuser. ``health`` asks for no role itself."""
    if role == "superuser":
        user = User.objects.create_superuser(username="root")
    else:
        user = _user("someone", role)
    client = _signed_in(user)

    with CaptureQueriesContext(connection) as asked:
        client.get(reverse("health"))

    roles_read = [q for q in asked.captured_queries if "auth_user_groups" in q["sql"]]
    assert len(roles_read) == (0 if role == "superuser" else 1)
