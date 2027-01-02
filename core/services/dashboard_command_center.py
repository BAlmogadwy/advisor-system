from __future__ import annotations

from datetime import datetime
from typing import Any

from django.contrib.auth.models import User
from django.db.models import Count, F, Q
from django.db.models.functions import Trim, Upper
from django.utils import timezone

from core.models import (
    AcademicAdvisor,
    AuditLog,
    Course,
    DeliveryBoard,
    PlannerJob,
    Prerequisite,
    ProgrammeRequirement,
    ScenarioStudentMap,
    SectionPlacement,
    Student,
    TimetableRepairJob,
    TimetableScenario,
)
from core.services.access.catalogue import STUDENTS_VIEW, TIMETABLE_VIEW
from core.services.access.resolver import Access
from core.services.access.targets import scenario_areas
from core.services.audit import validate_hash_chain
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN
from core.services.timetable_online import OnlineCourseLookup, exclude_online_courses_for_board


def _student_scope_q(scope: dict[str, Any]) -> Q:
    access: Access | None = scope.get("access")
    if access is not None:
        return access.students(STUDENTS_VIEW)
    role = str(scope.get("role") or ROLE_ADVISOR)
    advisor_id = str(scope.get("advisor_id") or "").strip()
    departments = [
        str(item).strip().upper() for item in scope.get("departments", []) if str(item).strip()
    ]

    if role == ROLE_SUPER_ADMIN:
        return Q()
    if role == ROLE_GENERAL_ADVISOR and departments:
        return Q(program__in=departments)
    if role == ROLE_ADVISOR and advisor_id:
        return Q(advisor_id=advisor_id)
    return Q(pk__isnull=True)


def _program_breakdown(students_qs) -> list[dict[str, Any]]:
    rows = list(
        students_qs.exclude(program__isnull=True)
        .exclude(program="")
        .values("program")
        .annotate(count=Count("student_id"))
        .order_by("-count", "program")[:12]
    )
    return [
        {
            "program": str(row["program"]),
            "count": int(row["count"]),
            # Of the largest, for the length of its bar.
            "width": round(100 * int(row["count"]) / int(rows[0]["count"])),
        }
        for row in rows
    ]


def _own_timetables(scope: dict[str, Any]) -> list[int] | None:
    """The timetables the person may open in full; None is every one."""
    access = scope.get("access")
    if access is None or access.is_superuser:
        return None
    if not access.has(TIMETABLE_VIEW):
        return []
    return [pk for pk, area in scenario_areas().items() if access.covers(TIMETABLE_VIEW, area)]


def _latest_timetables(only: list[int] | None) -> list[dict[str, Any]]:
    """The three somebody worked on last, with how many sections each has placed."""
    scenarios = TimetableScenario.objects.all()
    if only is not None:
        scenarios = scenarios.filter(pk__in=only)
    return list(
        scenarios.annotate(sections=Count("boards__placements__term_section", distinct=True))
        .order_by("-updated_at", "-id")
        .values("id", "name", "status", "academic_year", "term", "sections")[:3]
    )


def _latest_timetable_snapshot(only: list[int] | None = None) -> dict[str, Any]:
    scenarios = TimetableScenario.objects.order_by("-updated_at", "-id")
    if only is not None:
        scenarios = scenarios.filter(pk__in=only)
    scenario = scenarios.first()
    if scenario is None:
        return {
            "has_scenario": False,
            "name": "No scenario",
            "scenario_id": "",
            "status": "",
            "boards": 0,
            "students": 0,
            "placements": 0,
            "unassigned_rooms": 0,
            "cross_board_clashes": 0,
            "cross_board_affected_students": 0,
            "split_url": "/timetable-workspace/",
            "graph_url": "/timetable-workspace/graph/",
        }

    boards_qs = DeliveryBoard.objects.filter(scenario=scenario)
    placements_qs = SectionPlacement.objects.filter(board__scenario=scenario)
    online_lookup = OnlineCourseLookup()
    unassigned_rooms = 0
    for board in boards_qs:
        no_room_qs = (
            SectionPlacement.objects.filter(board=board)
            .annotate(_room_norm=Upper(Trim(F("room"))))
            .filter(Q(room__isnull=True) | Q(_room_norm="") | Q(_room_norm="UNASSIGNED"))
        )
        unassigned_rooms += exclude_online_courses_for_board(
            no_room_qs,
            board,
            lookup=online_lookup,
        ).count()
    try:
        from core.services.timetable_workspace import (
            detect_cross_board_conflicts,
            summarize_cross_board_conflict_impact,
        )

        cross_board_impact = summarize_cross_board_conflict_impact(
            detect_cross_board_conflicts(int(scenario.id))
        )
        cross_board_clashes = cross_board_impact["conflict_pairs"]
        cross_board_affected_students = cross_board_impact["affected_students"]
    except Exception:
        cross_board_clashes = 0
        cross_board_affected_students = 0

    return {
        "has_scenario": True,
        "name": scenario.name,
        "scenario_id": scenario.id,
        "status": scenario.status,
        "year": scenario.academic_year,
        "term": scenario.term,
        "boards": boards_qs.count(),
        "students": ScenarioStudentMap.objects.filter(scenario=scenario).count(),
        "placements": placements_qs.count(),
        "unassigned_rooms": unassigned_rooms,
        "cross_board_clashes": cross_board_clashes,
        "cross_board_affected_students": cross_board_affected_students,
        "split_url": f"/timetable-workspace/split/?scenario={scenario.id}",
        "graph_url": f"/timetable-workspace/graph/?scenario={scenario.id}",
    }


def _moment(written: object) -> datetime | None:
    """When an entry was written, in the time of the college."""
    try:
        return timezone.localtime(datetime.fromisoformat(str(written)))
    except ValueError:
        return None


def _recent_audit_activity(role: str, username: str) -> list[dict[str, Any]]:
    """The last six audit entries this account may read.

    The audit page is for SUPER_ADMIN only, and the same rule holds here: every
    other role reads its own actions. Entries without a signed-in person have a
    blank name, and the alerts the system writes itself have the role SYSTEM:
    neither is anybody's own. Sign-ins are left out, so that changes stay in sight.
    """
    entries = AuditLog.objects.exclude(action__startswith="auth.")
    if role != ROLE_SUPER_ADMIN:
        entries = entries.exclude(actor_username="").exclude(actor_role="SYSTEM")
        entries = entries.filter(actor_username=username)
    rows = entries.order_by("-id")[:6]
    today = timezone.localdate()
    return [
        {
            "id": str(row.id),
            "at": (at := _moment(row.ts_utc)),
            "today": at is not None and at.date() == today,
            "actor": str(row.actor_username or "system"),
            "action": str(row.action or ""),
            "status": str(row.status or ""),
        }
        for row in rows
    ]


def build_dashboard_command_center(scope: dict[str, Any], *, username: str) -> dict[str, Any]:
    student_scope = _student_scope_q(scope)
    students_qs = Student.objects.filter(student_scope)
    total_students = students_qs.count()
    mapped_students = students_qs.exclude(advisor_id__isnull=True).exclude(advisor_id="").count()
    low_gpa = Q(gpa__isnull=False, gpa__lt=2.0)
    zero_load = Q(current_registered_credits__isnull=True) | Q(current_registered_credits__lte=0)
    final_term = Q(status=EXPECTED_GRADUATE_STATUS)
    low_gpa_students = students_qs.filter(low_gpa).count()
    zero_load_students = students_qs.filter(zero_load).count()
    near_graduation_students = students_qs.filter(total_earned_credits__gte=85).count()

    audit_chain = validate_hash_chain(limit=2000)
    own = _own_timetables(scope)
    latest_timetable = _latest_timetable_snapshot(own)
    of_own = Q() if own is None else Q(scenario_id__in=own)
    jobs, repair_jobs = (
        PlannerJob.objects.filter(of_own),
        TimetableRepairJob.objects.filter(of_own),
    )
    running_jobs = jobs.filter(
        status__in=[PlannerJob.STATUS_QUEUED, PlannerJob.STATUS_RUNNING]
    ).count()
    failed_jobs = jobs.filter(status=PlannerJob.STATUS_FAILED).count()
    running_repair_jobs = repair_jobs.filter(
        status__in=[TimetableRepairJob.STATUS_QUEUED, TimetableRepairJob.STATUS_RUNNING]
    ).count()
    failed_repair_jobs = repair_jobs.filter(status=TimetableRepairJob.STATUS_FAILED).count()

    urgent_count = (
        low_gpa_students
        + zero_load_students
        + int(latest_timetable["cross_board_clashes"])
        + (0 if audit_chain.get("ok") else 1)
    )

    return {
        "scope": {
            "role": str(scope.get("role") or ""),
            "advisor_id": str(scope.get("advisor_id") or ""),
            "departments": list(scope.get("departments") or []),
        },
        "kpis": {
            "students": total_students,
            "mapped_students": mapped_students,
            "unmapped_students": total_students - mapped_students,
            "low_gpa": low_gpa_students,
            "low_gpa_final": students_qs.filter(low_gpa & final_term).count(),
            "zero_load": zero_load_students,
            "attention": students_qs.filter(low_gpa | zero_load).count(),
            "final_term": students_qs.filter(final_term).count(),
            "near_graduation": near_graduation_students,
            "urgent": urgent_count,
        },
        "academic": {
            "programs": _program_breakdown(students_qs),
            "courses": Course.objects.count(),
            "requirements": ProgrammeRequirement.objects.count(),
            "prerequisites": Prerequisite.objects.count(),
        },
        "timetable": latest_timetable,
        "timetables": _latest_timetables(own),
        "operations": {
            # Of the whole college, so for whoever looks after the accounts.
            "advisors": AcademicAdvisor.objects.count() if own is None else None,
            "users": User.objects.count() if own is None else None,
            "scenarios": TimetableScenario.objects.count() if own is None else len(own),
            "running_jobs": running_jobs,
            "failed_jobs": failed_jobs,
            "running_repair_jobs": running_repair_jobs,
            "failed_repair_jobs": failed_repair_jobs,
        },
        "audit": {
            "ok": bool(audit_chain.get("ok")),
            "checked": int(audit_chain.get("checked") or 0),
            "part": bool(audit_chain.get("part")),
            "legacy_count": int(audit_chain.get("legacy_count") or 0),
            "hmac_count": int(audit_chain.get("hmac_count") or 0),
            "invalid_ids": audit_chain.get("invalid_ids") or [],
        },
        "recent_activity": _recent_audit_activity(str(scope.get("role") or ""), username),
    }
