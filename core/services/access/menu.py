"""Which links the menu draws: one flag for each group of pages, from the abilities the
pages themselves take (``routes``)."""

from __future__ import annotations

from core.services.access import catalogue as can
from core.services.access.resolver import Access


def flags(access: Access) -> dict[str, bool]:
    """While the roles decide. The older rules' own flags are in ``sidebar_context``."""
    reports = access.has_area(can.REPORTS_VIEW)
    students = access.has(can.STUDENTS_VIEW)
    timetabling = {
        can.STUDENTS_VIEW,
        can.TIMETABLE_VIEW,
        can.SECTIONS_VIEW,
        can.TEACHERS_VIEW,
        can.EXAMS_VIEW,
    }
    return {
        #: The menu goes by the flags below, not by the older single role.
        "roles_decide": True,
        "nav_students": students,
        "nav_timetabling": any(access.has(ability) for ability in timetabling),
        "nav_batch": reports,
        # These two are panels of the dashboard, which opens for whoever sees students.
        "nav_plans": students and access.has(can.REPORTS_VIEW),
        "nav_eligibility": reports,
        "nav_planner": students,
        "nav_timetables": access.has(can.TIMETABLE_VIEW),
        "nav_sections": access.has(can.SECTIONS_VIEW),
        "nav_availability": access.has_area(can.STUDENTS_VIEW),
        "nav_teachers": access.has(can.TEACHERS_VIEW),
        "nav_conflicts": reports,
        "can_exam_timetable": access.has(can.EXAMS_VIEW),
        "can_delete_exam_timetable": access.has(can.EXAMS_DELETE),
        "can_view_portfolio": students,
        "can_graduation_planning": access.has_area(can.STUDENTS_VIEW),
        "nav_reports": reports,
        "nav_audit": access.has(can.AUDIT_VIEW),
        "nav_import": access.has(can.DATA_IMPORT),
        "can_admin_advisors": access.has(can.USERS_MANAGE),
        "can_db_admin": access.has(can.DATABASE),
        "can_set_registration_day": access.has(can.SETTINGS_COLLEGE),
    }
