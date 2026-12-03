"""Every scrape takes the portal's current advisor (owner 2026-12-03).

The scraper used to write a student's advisor only while the field was blank,
so a reassignment at the university never arrived; refreshing advisors took a
wipe. The portal also prints the literal text ``null`` for a student with no
advisor, which became an advisor called "null".
"""

from __future__ import annotations

import pytest

from core.management.commands.scrape_students import _process_student
from core.models import AcademicAdvisor, Student
from core.services.advisors import stored_advisor_for_portal_name
from core.services.student_delta import advisor_identity
from core.services.student_parser import parse_timetable_info
from tests.test_scrape_student_course_transitions import (
    _STUDENT_ID,
    _seed_existing_course,
    _study_html,
    _timetable_html,
)

PORTAL_ADVISOR_ROW = "<tr><th>المرشد الاكاديمي</th><td>Transition Advisor</td></tr>"


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("null", ""),
        (" NULL ", ""),
        ("None", ""),
        ("-", ""),
        ("", ""),
        ("محمد   عبدالله الحربي", "محمد عبدالله الحربي"),
    ],
)
def test_parser_reports_the_advisor_row_with_placeholders_as_no_advisor(
    cell: str, expected: str
) -> None:
    html = f'<table class="forumline"><tr><th>المرشد الاكاديمي</th><td>{cell}</td></tr></table>'

    assert parse_timetable_info(html)["advisor_name"] == expected


def test_parser_reports_nothing_for_a_page_without_the_advisor_row() -> None:
    html = '<table class="forumline"><tr><th>مجموع الوحدات المسجلة</th><td>3</td></tr></table>'

    assert "advisor_name" not in parse_timetable_info(html)


@pytest.mark.django_db
def test_portal_name_resolves_to_the_advisor_id_the_name_or_no_advisor() -> None:
    AcademicAdvisor.objects.create(
        advisor_id="7", full_name="محمد عبدالله الحربي", email="a7@example.test", department="AI"
    )

    # A reassignment to a known advisor stores that advisor's id.
    assert stored_advisor_for_portal_name("محمد  عبدالله الحربي", current="3") == "7"
    # An unknown advisor is stored by name until seed_advisors creates it.
    assert stored_advisor_for_portal_name("سارة علي", current="7") == "سارة علي"
    # The portal's placeholder clears the advisor.
    assert stored_advisor_for_portal_name("null", current="7") == ""

    AcademicAdvisor.objects.create(
        advisor_id="8", full_name="محمد عبدالله الحربي", email="a8@example.test", department="AI"
    )
    # Two advisor rows share the name: never a guess, the stored value stays.
    assert stored_advisor_for_portal_name("محمد عبدالله الحربي", current="8") == "8"
    assert stored_advisor_for_portal_name("محمد عبدالله الحربي", current="3") == "3"

    # Only numbered advisors count: seed_advisors and the delta read any other
    # Student.advisor_id value as a name.
    AcademicAdvisor.objects.create(
        advisor_id="A9", full_name="سارة علي", email="a9@example.test", department="AI"
    )
    assert stored_advisor_for_portal_name("سارة علي", current="") == "سارة علي"


@pytest.mark.django_db
def test_rescrape_moves_a_student_to_the_portals_advisor() -> None:
    _seed_existing_course()  # the student is stored with advisor 7001
    AcademicAdvisor.objects.create(
        advisor_id="12", full_name="Transition Advisor", email="a12@example.test", department="AI"
    )

    result = _process_student(
        str(_STUDENT_ID),
        _study_html(target_letter="A", target_mark="90"),
        _timetable_html(register_target=True),
        program="AI",
        section="M",
    )

    assert Student.objects.get(student_id=_STUDENT_ID).advisor_id == "12"
    assert result["advisor_changed"] is True
    assert result["advisor_unseeded"] is False


@pytest.mark.django_db
def test_rescrape_stores_an_unknown_advisor_by_name_and_clears_null() -> None:
    _seed_existing_course()

    result = _process_student(
        str(_STUDENT_ID),
        _study_html(target_letter="A", target_mark="90"),
        _timetable_html(register_target=True),
        program="AI",
        section="M",
    )
    assert Student.objects.get(student_id=_STUDENT_ID).advisor_id == "Transition Advisor"
    assert result["advisor_unseeded"] is True

    _process_student(
        str(_STUDENT_ID),
        _study_html(target_letter="A", target_mark="90"),
        _timetable_html(register_target=True).replace(
            PORTAL_ADVISOR_ROW, "<tr><th>المرشد الاكاديمي</th><td>null</td></tr>"
        ),
        program="AI",
        section="M",
    )
    assert Student.objects.get(student_id=_STUDENT_ID).advisor_id == ""


@pytest.mark.django_db
def test_page_without_the_advisor_row_keeps_the_stored_advisor() -> None:
    _seed_existing_course()
    timetable = _timetable_html(register_target=True)
    assert PORTAL_ADVISOR_ROW in timetable

    result = _process_student(
        str(_STUDENT_ID),
        _study_html(target_letter="A", target_mark="90"),
        timetable.replace(PORTAL_ADVISOR_ROW, ""),
        program="AI",
        section="M",
    )

    assert Student.objects.get(student_id=_STUDENT_ID).advisor_id == "7001"
    assert result["advisor_changed"] is False


def test_student_delta_never_publishes_a_placeholder_as_an_advisor() -> None:
    assert advisor_identity("null", {}) == ""
    assert advisor_identity(" NULL ", {}) == ""
    # Real names travel byte for byte: production matches advisors by exact name.
    assert advisor_identity("Dr  Y", {}) == "Dr  Y"
