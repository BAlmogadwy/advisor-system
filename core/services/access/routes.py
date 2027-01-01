"""What every address needs. An address that is not here is refused.

One entry per URL name, with the need to read (GET, HEAD, OPTIONS) and the need to
change (every other method). ``tests/test_access_routes.py`` fails when an address is
missing, so a new page cannot be opened by accident.

A need says which ability it takes and where it works:

* ``at``: ``targets`` finds the thing the request names; one role must cover it whole.
* ``partly``: a role that covers only a part of it may open the reduced view the page
  builds itself (``gate`` refuses the answer when the page did not).
* ``part``: a timetable of several departments may be looked at by whoever covers one of
  them whole. The answer names no student, or the page leaves them out then
  (``guards.sees_students``).
* ``each``: a sum over programmes; different roles may cover different ones.
* ``in_view``: the page checks the area itself (``guards``), for lists, students and
  teachers. A change is refused when the page recorded no check.
* none of these: the ability is enough, there is nothing of a department in it.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.services.access import catalogue as can
from core.services.access import targets
from core.services.access.targets import Finder


@dataclass(frozen=True)
class Need:
    ability: str = ""
    at: Finder | None = None
    partly: bool = False
    in_view: bool = False
    #: Reads a sum over several programmes: each covered by some role is enough.
    each: bool = False
    part: bool = False
    #: "" for an ability; else who may pass without one.
    who: str = ""


#: No sign-in needed: sign-in pages, health, the messaging services' calls.
PUBLIC = Need(who="public")
#: Any account that holds a role, on its own things: profile, sign-out, home page.
OWN = Need(who="own")
#: A student, on their own record; the page reads the number from the account.
STUDENT = Need(who="student")


def need(
    ability: str,
    at: Finder | None = None,
    *,
    partly: bool = False,
    in_view: bool = False,
    each: bool = False,
    part: bool = False,
) -> Need:
    return Need(ability, at, partly, in_view, each, part)


@dataclass(frozen=True)
class Route:
    read: Need | None = None
    change: Need | None = None


def _both(rule: Need) -> Route:
    return Route(rule, rule)


def _read(ability: str, at: Finder | None = None, **options: bool) -> Route:
    return Route(read=need(ability, at, **options))


def _post(ability: str, at: Finder | None = None, **options: bool) -> Route:
    return Route(change=need(ability, at, **options))


_PUBLIC = (
    "login logout set_language health whatsapp_webhook telegram_webhook telegram_card "
    "telegram_card_asset student_login student_otp_resend student_otp_verify "
    "letter_check letter_check_code admin:login admin:logout"
)
_OWN = (
    "dashboard profile_page profile_me profile_change_username profile_change_password "
    "student_home telegram_link_manage telegram_link_start telegram_link_confirm "
    "telegram_link_reauthenticate dev_student_advisor_v21_lab student_test_sign_in"
)
_STUDENT = (
    "student_advisor student_courses student_plan_map student_course_detail "
    "student_course_detail_page student_course_to_planner student_course_need "
    "student_course_need_back student_graduation "
    "student_timetable_feedback_list student_timetable_feedback_new "
    "student_timetable_feedback_detail student_timetable_feedback_reply "
    "student_timetable_feedback_follow_up student_timetable_feedback_confirm "
    "student_timetable_feedback_reopen student_timetable_feedback_withdraw "
    "student_timetable_feedback_withdraw_point advisor_conversation_list "
    "advisor_conversation_create advisor_conversation_messages advisor_conversation_send "
    "advisor_message_feedback advisor_escalation_create advisor_escalation_list "
    "advisor_escalation_detail planner_draft_create planner_draft_detail planner_draft_edit "
    "planner_draft_confirm_rebuild planner_draft_generate planner_draft_select "
    "planner_draft_send student_timetable_request_list student_timetable_request "
    "student_timetable_request_reply student_timetable_request_message "
    "student_timetable_request_confirm student_timetable_request_problem "
    "student_timetable_request_withdraw student_timetable_start student_planner_start "
    "student_planner_page student_training student_training_preview student_training_again "
    "student_training_cancel student_training_letter"
)
_REPORTS = (
    "report_summary student_plan_view export_student_plan_csv prerequisites_view "
    "export_prerequisites_xlsx program_plan_view recommendation_debug_view "
    "conflict_matrix_view export_conflict_matrix_xlsx course_eligibility_view "
    "missing_high_priority_view export_recommendation_debug_csv "
    "export_recommendation_debug_xlsx export_course_eligibility_csv "
    "export_missing_high_priority_xlsx export_students_by_advisor_csv export_student_csv "
    "export_aggregate_csv export_aggregate_xlsx"
)
_IMPORT = (
    "scrape_start scrape_source_summary scrape_status scrape_stop oracle_students_csv "
    "sections_import_page sections_import_preview sections_import_insert "
    "portal_helper portal_helper_read portal_helper_list portal_helper_download "
    "db_import_program_plan db_import_legacy_exact db_preview_oracle_plan "
    "db_import_oracle_plan"
)
_DATABASE = (
    "db_admin_page db_preview_delete_students db_preview_section_snapshot "
    "db_clear_section_snapshot db_delete_students db_preview_delete_program_catalog "
    "db_delete_program_catalog db_backup_snapshot db_integrity_report "
    "db_list_external_courses db_delete_external_courses db_programme_capacities "
    "db_save_programme_limits tw_repair_job_recover_stale"
)
_USERS = (
    "user_management_page person_create person_page person_preview person_save "
    "person_set_password person_set_active person_delete "
    "person_names person_search person_same person_apart "
    "users_list users_create users_update_role users_set_password "
    "users_set_active users_delete advisor_upsert "
    "seed_advisors seed_advisors_preview dev_role_switch"
)
#: Read by whoever sees the timetable. They name no student; the clashes of a board do,
#: only to who may see all of them (``guards.sees_students``).
_BOARD_READS = (
    "tw_board_summary tw_board_conflicts tw_board_capacity tw_board_unplaced "
    "tw_board_planned_slot_candidates"
)
_SCENARIO_READS = (
    "tw_scenario_quality tw_scenario_readiness tw_scenario_builder_actions "
    "tw_scenario_clean_room_assignments tw_scenario_safe_time_moves "
    "tw_scenario_move_suggestions tw_scenario_best_seating tw_scenario_departments"
)
#: How many students of which programme and term. The blockers name some of them, only to
#: who may see all of them.
_SCENARIO_COUNTS = "tw_scenario_plan_lens tw_scenario_student_groups tw_scenario_student_blockers"
_SCENARIO_CHANGES = (
    "tw_scenario_budget_meeting_pattern tw_scenario_copy tw_scenario_slots_update "
    "tw_scenario_publish tw_scenario_clean_room_assignments_apply tw_scenario_graph_sync "
    "tw_optimise_v2"
)
_PLACEMENT_CHANGES = (
    "tw_placement_move tw_placement_pattern_switch tw_placement_remove tw_placement_lock "
    "tw_placement_programme_preference tw_placement_student_outcome_candidates "
    "tw_placement_own_time tw_placement_own_time_preview"
)
#: Of the sections the body names.
_SECTION_CHANGES = (
    "tw_placement_create tw_section_lane tw_section_capacity tw_section_group tw_section_teacher"
)
_BODY_CHANGES = (
    "tw_board_create tw_repair_analyse tw_repair_simulate tw_repair_job_submit "
    "tw_repair_global_plan_create planner_job_submit"
)


def _named(names: str, route: Route) -> dict[str, Route]:
    return dict.fromkeys(names.split(), route)


ROUTES: dict[str, Route] = {
    **_named(_PUBLIC, _both(PUBLIC)),
    **_named(_OWN, _both(OWN)),
    **_named(_STUDENT, _both(STUDENT)),
    "settings_defaults": Route(OWN, need(can.SETTINGS_COLLEGE)),
    "registration_day": _both(need(can.SETTINGS_COLLEGE)),
    # ── Students, their plans and their advisors ──
    **_named(_REPORTS, _read(can.REPORTS_VIEW, in_view=True)),
    "recommend": _both(need(can.STUDENTS_VIEW, in_view=True)),
    "classify": _both(need(can.STUDENTS_VIEW)),
    "parse_and_classify": _both(need(can.STUDENTS_VIEW)),
    "advisors_list": _read(can.STUDENTS_VIEW, in_view=True),
    "students_by_advisor": _read(can.STUDENTS_VIEW, in_view=True),
    "advisor_portfolio_page": _read(can.STUDENTS_VIEW, in_view=True),
    "advisor_portfolio_student_graduation_page": _read(can.STUDENTS_VIEW, in_view=True),
    "advisor_portfolio_student_graduation_export_xlsx": _read(can.STUDENTS_VIEW, in_view=True),
    "advisor_portfolio_student_graduation": _read(can.STUDENTS_VIEW, in_view=True),
    "admin_graduation_planning_page": _read(can.STUDENTS_VIEW, in_view=True),
    "admin_graduation_student_page": _read(can.STUDENTS_VIEW, in_view=True),
    "admin_graduation_student_export_xlsx": _read(can.STUDENTS_VIEW, in_view=True),
    "group_availability_page": _read(can.STUDENTS_VIEW),
    "group_availability_compute": _post(can.STUDENTS_VIEW, in_view=True),
    "group_availability_export_xlsx": _both(need(can.STUDENTS_VIEW, in_view=True)),
    "section_moves": _read(can.STUDENTS_VIEW, in_view=True),
    "section_move": _read(can.STUDENTS_VIEW, in_view=True),
    "planner_page": _read(can.STUDENTS_VIEW),
    "planner_context": _both(need(can.STUDENTS_VIEW, in_view=True)),
    "planner_sections_catalog": _both(need(can.STUDENTS_VIEW, in_view=True)),
    "planner_build": _both(need(can.STUDENTS_VIEW, in_view=True)),
    "planner_graduation_projection": _both(need(can.STUDENTS_VIEW, in_view=True)),
    "planner_save_student_sections": _post(can.STUDENTS_ADVISE, in_view=True),
    "virtual_advisor_page": _read(can.STUDENTS_VIEW),
    "virtual_advisor_health": _read(can.STUDENTS_VIEW),
    "virtual_advisor_tool_preview": _both(need(can.STUDENTS_VIEW)),
    "virtual_advisor_chat": _post(can.STUDENTS_VIEW, in_view=True),
    # ── Questions, timetable feedback, timetable requests ──
    "advisor_inbox": _read(can.REQUESTS_VIEW, in_view=True),
    "advisor_inbox_case": _read(can.REQUESTS_VIEW, in_view=True),
    "advisor_inbox_case_action": _post(can.REQUESTS_ANSWER, in_view=True),
    "staff_timetable_feedback_queue": _read(can.REQUESTS_VIEW, in_view=True),
    "staff_timetable_feedback_guide": _read(can.REQUESTS_VIEW),
    "staff_timetable_feedback_bulk": _post(can.REQUESTS_ANSWER, in_view=True),
    "staff_timetable_feedback_report": _read(can.REQUESTS_VIEW, in_view=True),
    "staff_timetable_feedback_report_export": _read(can.REQUESTS_VIEW, in_view=True),
    "staff_timetable_feedback_case": _read(can.REQUESTS_VIEW, in_view=True),
    "staff_timetable_feedback_action": _post(can.REQUESTS_ANSWER, in_view=True),
    "staff_timetable_feedback_redact": _both(need(can.REQUESTS_ANSWER, in_view=True)),
    "staff_timetable_requests": _read(can.REQUESTS_VIEW, in_view=True),
    "staff_timetable_request": _read(can.REQUESTS_VIEW, in_view=True),
    "staff_timetable_request_action": _post(can.REQUESTS_ANSWER, in_view=True),
    "timetable_request_demand": _read(can.REQUESTS_VIEW, in_view=True),
    # ── Student services: which are on, and the training letters ──
    "extensions_page": _read(can.EXTENSIONS_VIEW, in_view=True),
    "extension_switch": _post(can.EXTENSIONS_SWITCH, in_view=True),
    "training_settings": _read(can.TRAINING_SETTINGS, in_view=True),
    # The signature is one of its parts: the page asks for letters.sign too.
    "training_settings_save": _post(can.TRAINING_SETTINGS, in_view=True),
    "training_settings_letter": _read(can.EXTENSIONS_VIEW, in_view=True),
    "training_settings_draft": _post(can.TRAINING_SETTINGS, in_view=True),
    "training_example": _read(can.EXTENSIONS_VIEW, in_view=True),
    "training_letters": _read(can.TRAINING_VIEW, in_view=True),
    "training_letters_approve": _post(can.TRAINING_HANDLE, in_view=True),
    "training_request": _read(can.TRAINING_VIEW, in_view=True),
    "training_request_action": _post(can.TRAINING_HANDLE, in_view=True),
    "training_letter_picture": _read(can.TRAINING_VIEW, in_view=True),
    "training_letter_file": _read(can.TRAINING_VIEW, in_view=True),
    # ── Term setup: each of its steps saves through the address of the screen it is from ──
    "term_setup_page": _read(can.SECTIONS_VIEW),
    "term_setup_state": _post(can.SECTIONS_VIEW, targets.section_plan, each=True),
    # ── Section planning ──
    "section_plan_page": _read(can.SECTIONS_VIEW),
    "section_plan_generate": _post(can.SECTIONS_VIEW, targets.section_plan, each=True),
    "section_plan_export": _post(can.SECTIONS_VIEW, targets.section_plan, each=True),
    "section_plan_export_rosters": _post(can.TIMETABLE_STUDENTS, targets.section_plan, each=True),
    "section_plan_courses": _read(can.SECTIONS_VIEW, in_view=True),
    "section_plan_save_limits": _post(can.SECTIONS_EDIT, in_view=True),
    "section_plan_meeting_patterns": _read(can.SECTIONS_VIEW, in_view=True),
    "section_plan_save_meeting_patterns": _post(can.SECTIONS_EDIT, in_view=True),
    # ── Class timetables ──
    "timetable_workspace_page": _read(can.TIMETABLE_VIEW),
    "timetable_workspace_split_page": _read(can.TIMETABLE_VIEW),
    "timetable_workspace_graph_page": _read(can.TIMETABLE_VIEW),
    "tw_graph_status": _read(can.TIMETABLE_VIEW),
    "tw_slot_templates_list": _read(can.TIMETABLE_VIEW),
    # Everyone who makes timetables saves times; the view keeps each person to their own.
    "tw_slot_template_create": _post(can.TIMETABLE_EDIT),
    "tw_slot_template_update": _post(can.TIMETABLE_EDIT),
    "tw_slot_template_delete": _post(can.TIMETABLE_EDIT),
    "tw_scenarios_list": _read(can.TIMETABLE_VIEW, in_view=True),
    "tw_scenario_create": _post(can.TIMETABLE_EDIT, targets.new_timetable),
    "tw_generate_workspace": _post(can.TIMETABLE_EDIT, targets.new_timetable),
    # A timetable covered only partly opens here alone, without a word about students.
    "timetable_part_page": _read(can.TIMETABLE_VIEW, targets.scenario, partly=True),
    "tw_scenario_detail": _read(can.TIMETABLE_VIEW, targets.scenario, part=True),
    "tw_boards_list": _read(can.TIMETABLE_VIEW, targets.scenario_in_query, part=True),
    "tw_board_detail": _read(can.TIMETABLE_VIEW, targets.board, part=True),
    "tw_scenario_budget": Route(
        need(can.TIMETABLE_VIEW, targets.scenario, part=True),
        need(can.TIMETABLE_EDIT, targets.more_sections),
    ),
    "tw_blocked_slots": Route(
        need(can.TIMETABLE_VIEW, targets.scenario), need(can.TIMETABLE_EDIT, targets.scenario)
    ),
    "tw_scenario_export": _read(can.TIMETABLE_EXPORT, targets.scenario, part=True),
    "tw_scenario_export_per_plan": _both(need(can.TIMETABLE_EXPORT, targets.scenario, part=True)),
    **_named(_SCENARIO_READS, _read(can.TIMETABLE_VIEW, targets.scenario, part=True)),
    **_named(_SCENARIO_COUNTS, _read(can.TIMETABLE_STUDENTS, targets.scenario, part=True)),
    # These hold student numbers.
    "tw_scenario_graph_summary": _read(can.TIMETABLE_VIEW, targets.scenario),
    "tw_scenario_graph_view": _read(can.TIMETABLE_STUDENTS, targets.scenario),
    **_named(_SCENARIO_CHANGES, _post(can.TIMETABLE_EDIT, targets.scenario)),
    "tw_scenario_safe_time_moves_apply": _post(can.TIMETABLE_EDIT, targets.scenario_and_body),
    **_named(_BOARD_READS, _read(can.TIMETABLE_VIEW, targets.board, part=True)),
    "tw_placement_slot_candidates": _read(can.TIMETABLE_VIEW, targets.placement, part=True),
    "tw_placement_room_candidates": _read(can.TIMETABLE_VIEW, targets.placement, part=True),
    "tw_placement_student_evidence": _read(can.TIMETABLE_STUDENTS, targets.placement),
    # The names to choose from, for whoever may change this section.
    "tw_section_teachers": _read(can.TIMETABLE_EDIT, targets.placed_section),
    **_named(_PLACEMENT_CHANGES, _post(can.TIMETABLE_EDIT, targets.placed_section)),
    **_named(_SECTION_CHANGES, _post(can.TIMETABLE_EDIT, targets.sections_in_body)),
    "tw_placement_create_planned": _post(can.TIMETABLE_EDIT, targets.planned_section),
    **_named(_BODY_CHANGES, _post(can.TIMETABLE_EDIT, targets.in_body)),
    "tw_repair_job_list": _read(can.TIMETABLE_VIEW, in_view=True),
    "tw_repair_job_poll": _read(can.TIMETABLE_VIEW, targets.repair_job),
    "tw_repair_job_result": _read(can.TIMETABLE_STUDENTS, targets.repair_job),
    "tw_repair_job_cancel": _post(can.TIMETABLE_EDIT, targets.repair_job),
    "tw_repair_job_retry": _post(can.TIMETABLE_EDIT, targets.repair_job),
    "tw_repair_global_plan_detail": _read(can.TIMETABLE_STUDENTS, targets.repair_plan),
    "tw_repair_global_plan_advance": _post(can.TIMETABLE_EDIT, targets.repair_plan),
    "tw_repair_global_plan_approve": _post(can.TIMETABLE_EDIT, targets.repair_plan),
    "tw_repair_global_plan_apply": _post(can.TIMETABLE_EDIT, targets.repair_plan),
    "tw_repair_global_plan_rollback": _post(can.TIMETABLE_EDIT, targets.repair_plan),
    "tw_repair_run_detail": _read(can.TIMETABLE_STUDENTS, targets.repair_run),
    "tw_repair_run_report": _read(can.TIMETABLE_STUDENTS, targets.repair_run),
    "tw_repair_candidate_detail": _read(can.TIMETABLE_STUDENTS, targets.repair_run),
    "tw_repair_candidate_approve": _post(can.TIMETABLE_EDIT, targets.repair_run),
    "tw_repair_candidate_apply": _post(can.TIMETABLE_EDIT, targets.repair_run),
    "tw_repair_run_rollback": _post(can.TIMETABLE_EDIT, targets.repair_run),
    "planner_job_poll": _read(can.TIMETABLE_VIEW, targets.planner_job, part=True),
    "planner_job_result": _read(can.TIMETABLE_STUDENTS, targets.planner_job),
    "planner_job_cancel": _post(can.TIMETABLE_EDIT, targets.planner_job),
    # ── Teachers ──
    "instructor_management_page": _read(can.TEACHERS_VIEW),
    "instructor_advisors": _read(can.TEACHERS_VIEW, in_view=True),
    "instructors_list": _read(can.TEACHERS_VIEW, in_view=True),
    "instructors_create": _post(can.TEACHERS_EDIT, in_view=True),
    "instructors_update": _post(can.TEACHERS_EDIT, in_view=True),
    "instructors_set_active": _post(can.TEACHERS_EDIT, in_view=True),
    "instructor_time_rules": _read(can.TEACHERS_VIEW, in_view=True),
    "instructor_time_rules_set": _post(can.TEACHERS_EDIT, in_view=True),
    "instructor_load_report": _read(can.TEACHERS_VIEW, in_view=True),
    "course_assignments": _read(can.TEACHERS_VIEW, in_view=True),
    "course_assignment_set": _post(can.TEACHERS_ASSIGN, in_view=True),
    "course_assignment_clear": _post(can.TEACHERS_ASSIGN, in_view=True),
    "course_assignment_bulk": _post(can.TEACHERS_ASSIGN, in_view=True),
    "course_assignment_reconcile": _post(can.DATABASE),
    # ── Electives ──
    "elective_catalogue_list": _read(can.ELECTIVES_VIEW),
    "elective_mapping_list": _read(can.ELECTIVES_VIEW),
    "elective_catalogue_import": _post(can.ELECTIVES_EDIT, targets.programme_in_body),
    "elective_mapping_set": _post(can.ELECTIVES_EDIT, targets.programme_and_side_in_body),
    # ── Exam timetables ──
    "exam_timetable_page": _read(can.EXAMS_VIEW),
    "exam_timetable_filters": _read(can.EXAMS_VIEW, in_view=True),
    "exam_timetable_preview_courses": _post(can.EXAMS_VIEW, targets.exam_scope),
    "exam_timetable_build": _post(can.EXAMS_EDIT, targets.exam_scope),
    "exam_timetable_draft_impact": _post(can.EXAMS_EDIT, targets.exam_scope),
    "exam_timetable_move_options": _post(can.EXAMS_EDIT, targets.exam_scope),
    "exam_timetable_job_active": _read(can.EXAMS_VIEW, in_view=True),
    "exam_timetable_job": _read(can.EXAMS_VIEW, targets.exam_job),
    "exam_timetable_job_result": _read(can.EXAMS_VIEW, targets.exam_job),
    "exam_timetable_job_cancel": _post(can.EXAMS_EDIT, targets.exam_job),
    "exam_timetable_job_seen": _post(can.EXAMS_EDIT, targets.exam_job),
    "exam_timetable_list": _read(can.EXAMS_VIEW, in_view=True),
    "exam_timetable_detail": _read(can.EXAMS_VIEW, targets.exam_run),
    "exam_read_page": _read(can.EXAMS_VIEW, in_view=True),
    "exam_read_run": _read(can.EXAMS_VIEW, targets.exam_run, partly=True),
    "exam_timetable_scope_courses": _read(can.EXAMS_VIEW, targets.exam_run),
    "exam_timetable_export": _read(can.EXAMS_VIEW, targets.exam_run),
    "exam_timetable_copy": _post(can.EXAMS_EDIT, targets.exam_run),
    "exam_timetable_delete": _post(can.EXAMS_DELETE, targets.exam_run),
    "exam_department_options": _read(can.EXAMS_VIEW, targets.exam_run, partly=True),
    "exam_department_export": _post(can.EXAMS_VIEW, targets.exam_run, partly=True),
    "exam_rosters_page": _read(can.EXAMS_ROSTERS),
    "exam_roster_index": _read(can.EXAMS_ROSTERS, targets.exam_run, partly=True),
    "exam_roster_detail": _post(can.EXAMS_ROSTERS, targets.exam_run, partly=True),
    "exam_roster_lookup": _post(can.EXAMS_ROSTERS, targets.exam_run, partly=True),
    "exam_student_export_preflight": _post(can.EXAMS_ROSTERS, targets.exam_run, partly=True),
    "exam_student_export": _post(can.EXAMS_ROSTERS, targets.exam_run, partly=True),
    # ── The superuser's own ──
    **_named(_IMPORT, _both(need(can.DATA_IMPORT))),
    **_named(_DATABASE, _both(need(can.DATABASE))),
    **_named(_USERS, _both(need(can.USERS_MANAGE))),
    "audit_explorer_page": _read(can.AUDIT_VIEW),
    "audit_explorer_api": _read(can.AUDIT_VIEW),
    "audit_export_csv": _read(can.AUDIT_VIEW),
}

_DJANGO_ADMIN = need(can.USERS_MANAGE)
_READS = frozenset({"GET", "HEAD", "OPTIONS"})


def need_of(view_name: str | None, method: str | None) -> Need | None:
    """What this address takes, or None: nobody may use it."""
    if not view_name:
        return None
    route = ROUTES.get(view_name)
    if route is None:
        # Django's own admin: its pages are not ours to list, its door is.
        return _DJANGO_ADMIN if view_name.startswith("admin:") else None
    wanted = route.read if (method or "").upper() in _READS else route.change
    # The wrong method: the page itself answers "method not allowed", to whoever
    # may use the page at all.
    return wanted or route.read or route.change
