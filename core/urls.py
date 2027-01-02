from collections.abc import Callable

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBase
from django.urls import path, re_path

from . import extension_views as extensions
from . import my_requests_views as my_requests
from . import section_move_views as section_moves
from . import staff_timetable_feedback_views as staff_feedback
from . import staff_timetable_request_views as staff_requests
from . import training_settings_views as training_settings
from . import training_staff_views as training_staff
from . import training_student_views as training_student
from .advisor_conversation_views import (
    conversation_create_view,
    conversation_list_view,
    conversation_messages_view,
    conversation_post_message_view,
    escalation_create_view,
    escalation_detail_view,
    escalation_list_view,
    message_feedback_view,
)
from .advisor_inbox_views import inbox_case_action_view, inbox_case_view, inbox_view
from .advisor_views import (
    advisor_upsert_view,
    advisors_list_view,
    seed_advisors_preview_view,
    seed_advisors_view,
    students_by_advisor_view,
)
from .api_views import classify_view, parse_and_classify_view, recommend_view
from .audit_views import audit_explorer_api, audit_explorer_page, audit_export_csv_view
from .auth_views import login_view, logout_view
from .authz import role_required
from .course_detail_views import (
    course_detail_page,
    course_detail_view,
    course_need_back_view,
    course_need_view,
    course_to_planner_view,
)
from .db_admin_views import (
    db_admin_page,
    db_backup_snapshot_view,
    db_clear_section_snapshot_view,
    db_delete_external_courses_view,
    db_delete_program_catalog_view,
    db_delete_students_view,
    db_import_legacy_exact_view,
    db_import_oracle_plan_view,
    db_import_program_plan_view,
    db_integrity_report_view,
    db_list_external_courses_view,
    db_preview_delete_program_catalog_view,
    db_preview_delete_students_view,
    db_preview_oracle_plan_view,
    db_preview_section_snapshot_view,
    db_programme_capacities_view,
    db_save_programme_limits_view,
    elective_catalogue_import_view,
    elective_catalogue_list_view,
    elective_mapping_list_view,
    elective_mapping_set_view,
)
from .dev_student_advisor_lab_views import dev_student_advisor_v21_lab_view
from .exam_department_views import exam_department_export_view, exam_department_options_view
from .exam_read_views import exam_read_page, exam_read_run
from .exam_roster_views import (
    exam_roster_detail_view,
    exam_roster_index_view,
    exam_roster_lookup_view,
    exam_rosters_page,
)
from .exam_student_export_views import (
    exam_student_export_preflight_view,
    exam_student_export_view,
)
from .exam_views import (
    exam_timetable_build_view,
    exam_timetable_copy_view,
    exam_timetable_delete_view,
    exam_timetable_detail_view,
    exam_timetable_draft_impact_view,
    exam_timetable_export_view,
    exam_timetable_filters_view,
    exam_timetable_job_active_view,
    exam_timetable_job_cancel_view,
    exam_timetable_job_result_view,
    exam_timetable_job_seen_view,
    exam_timetable_job_view,
    exam_timetable_list_view,
    exam_timetable_move_options_view,
    exam_timetable_page,
    exam_timetable_preview_courses_view,
    exam_timetable_scope_courses_view,
)
from .group_availability_views import (
    group_availability_compute_view,
    group_availability_export_xlsx_view,
    group_availability_page,
)
from .instructor_views import (
    course_assignment_reconcile_view,
    course_assignment_set_view,
    course_assignments_view,
    instructor_advisors_view,
    instructor_load_report_view,
    instructor_management_page,
    instructor_time_rules_set_view,
    instructor_time_rules_view,
    instructors_create_view,
    instructors_list_view,
    instructors_set_active_view,
    instructors_update_view,
)
from .letter_check_views import check_view
from .people_views import (
    person_apart,
    person_create,
    person_delete,
    person_names,
    person_page,
    person_preview,
    person_same,
    person_save,
    person_search,
    person_set_active,
    person_set_password,
)
from .planner_draft_views import (
    draft_confirm_rebuild_view,
    draft_create_view,
    draft_detail_view,
    draft_edit_view,
    draft_generate_view,
    draft_select_view,
    student_planner_page,
    student_timetable_start_view,
)
from .planner_job_views import (
    planner_job_cancel,
    planner_job_poll,
    planner_job_result,
    planner_job_submit,
)
from .planner_views import (
    planner_build_view,
    planner_context_view,
    planner_graduation_projection_view,
    planner_page,
    planner_save_student_sections_view,
    planner_sections_catalog_view,
)
from .portal_helper_views import (
    portal_helper_download_view,
    portal_helper_file_view,
    portal_helper_list_view,
    portal_helper_read_view,
    portal_helper_view,
)
from .portfolio_views import (
    admin_graduation_planning_page,
    admin_graduation_student_export_xlsx,
    admin_graduation_student_page,
    advisor_portfolio_page,
    advisor_portfolio_student_graduation_export_xlsx,
    advisor_portfolio_student_graduation_page,
    advisor_portfolio_student_graduation_view,
)
from .profile_views import (
    profile_change_password_view,
    profile_change_username_view,
    profile_me_view,
    profile_page,
)
from .registration_day_views import registration_day_view
from .report_views import (
    conflict_matrix_view,
    course_eligibility_view,
    export_aggregate_csv_view,
    export_aggregate_xlsx_view,
    export_conflict_matrix_xlsx_view,
    export_course_eligibility_csv_view,
    export_missing_high_priority_xlsx_view,
    export_prerequisites_xlsx_view,
    export_recommendation_debug_csv_view,
    export_recommendation_debug_xlsx_view,
    export_student_csv_view,
    export_student_plan_csv_view,
    export_students_by_advisor_csv_view,
    missing_high_priority_view,
    prerequisites_view,
    program_plan_view,
    recommendation_debug_view,
    report_summary_view,
    student_plan_view,
)
from .scrape_views import (
    oracle_students_csv_view,
    scrape_source_summary_view,
    scrape_start_view,
    scrape_status_view,
    scrape_stop_view,
)
from .section_plan_views import (
    section_plan_courses_view,
    section_plan_export_rosters_view,
    section_plan_export_view,
    section_plan_generate_view,
    section_plan_meeting_patterns_view,
    section_plan_page,
    section_plan_save_limits_view,
    section_plan_save_meeting_patterns_view,
)
from .sections_import_views import (
    sections_import_insert_view,
    sections_import_page,
    sections_import_preview_view,
)
from .services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN
from .settings_views import defaults_settings_view
from .student_auth_views import (
    student_advisor_view,
    student_courses_view,
    student_graduation_view,
    student_home_view,
    student_login_view,
    student_otp_resend_view,
    student_otp_verify_view,
    student_plan_map_view,
)
from .student_test_sign_in_views import student_test_sign_in_view
from .student_timetable_feedback_actions import (
    feedback_confirm_view,
    feedback_follow_up_view,
    feedback_reopen_view,
    feedback_reply_view,
    feedback_withdraw_point_view,
    feedback_withdraw_view,
)
from .student_timetable_feedback_views import (
    feedback_detail_view,
    feedback_new_view,
)
from .student_timetable_request_views import (
    request_confirm_view,
    request_message_view,
    request_problem_view,
    request_reply_view,
    request_send_view,
    request_view,
    request_withdraw_view,
)
from .term_setup_views import term_setup_page, term_setup_state_view
from .timetable_part_views import timetable_part_page
from .timetable_request_demand_views import demand_view
from .timetable_workspace_views import (
    timetable_workspace_graph_page,
    timetable_workspace_page,
    timetable_workspace_split_page,
    tw_blocked_slots_view,
    tw_board_capacity_view,
    tw_board_conflicts_view,
    tw_board_create_view,
    tw_board_detail_view,
    tw_board_planned_slot_candidates_view,
    tw_board_summary_view,
    tw_board_unplaced_view,
    tw_boards_list_view,
    tw_generate_workspace_view,
    tw_graph_status_view,
    tw_optimise_v2_view,
    tw_placement_create_planned_view,
    tw_placement_create_view,
    tw_placement_lock_view,
    tw_placement_move_view,
    tw_placement_own_time_preview_view,
    tw_placement_own_time_view,
    tw_placement_pattern_switch_view,
    tw_placement_programme_preference_view,
    tw_placement_remove_view,
    tw_placement_room_candidates_view,
    tw_placement_slot_candidates_view,
    tw_placement_student_evidence_view,
    tw_placement_student_outcome_candidates_view,
    tw_repair_analyse_view,
    tw_repair_candidate_apply_view,
    tw_repair_candidate_approve_view,
    tw_repair_candidate_detail_view,
    tw_repair_global_plan_advance_view,
    tw_repair_global_plan_apply_view,
    tw_repair_global_plan_approve_view,
    tw_repair_global_plan_create_view,
    tw_repair_global_plan_detail_view,
    tw_repair_global_plan_rollback_view,
    tw_repair_job_cancel_view,
    tw_repair_job_list_view,
    tw_repair_job_poll_view,
    tw_repair_job_recover_stale_view,
    tw_repair_job_result_view,
    tw_repair_job_retry_view,
    tw_repair_job_submit_view,
    tw_repair_run_detail_view,
    tw_repair_run_report_view,
    tw_repair_run_rollback_view,
    tw_repair_simulate_view,
    tw_scenario_best_seating_view,
    tw_scenario_budget_meeting_pattern_view,
    tw_scenario_budget_view,
    tw_scenario_builder_actions_view,
    tw_scenario_clean_room_assignments_apply_view,
    tw_scenario_clean_room_assignments_view,
    tw_scenario_copy_view,
    tw_scenario_create_view,
    tw_scenario_departments_view,
    tw_scenario_detail_view,
    tw_scenario_export_per_plan_view,
    tw_scenario_export_view,
    tw_scenario_graph_summary_view,
    tw_scenario_graph_sync_view,
    tw_scenario_graph_view_view,
    tw_scenario_move_suggestions_view,
    tw_scenario_plan_lens_view,
    tw_scenario_publish_view,
    tw_scenario_quality_view,
    tw_scenario_readiness_view,
    tw_scenario_safe_time_moves_apply_view,
    tw_scenario_safe_time_moves_view,
    tw_scenario_slots_update_view,
    tw_scenario_student_blockers_view,
    tw_scenario_student_groups_view,
    tw_scenarios_list_view,
    tw_section_capacity_view,
    tw_section_group_view,
    tw_section_lane_view,
    tw_section_teacher_view,
    tw_section_teachers_view,
    tw_slot_template_create_view,
    tw_slot_template_delete_view,
    tw_slot_template_update_view,
    tw_slot_templates_list_view,
)
from .user_admin_views import (
    user_management_page,
    users_create_view,
    users_delete_view,
    users_list_view,
    users_set_active_view,
    users_set_password_view,
    users_update_role_view,
)
from .views import dashboard, dev_role_switch_view, health
from .virtual_advisor_views import (
    virtual_advisor_chat_view,
    virtual_advisor_health_view,
    virtual_advisor_page,
    virtual_advisor_tool_preview_view,
)


def _by_roles(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
    """A page of the student services for the staff."""
    return login_required(role_required(ROLE_SUPER_ADMIN)(view), login_url="login")


def _own(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
    """A page of a student, who is always the one of the session."""
    return login_required(view, login_url="student_login")


urlpatterns = [
    path("login/", login_view, name="login"),
    path("logout/", logout_view, name="logout"),
    # Student OTP login (Uni ID -> email code); separate from advisor password login.
    path("student/login/", student_login_view, name="student_login"),
    path("student/login/resend/", student_otp_resend_view, name="student_otp_resend"),
    path("student/login/verify/", student_otp_verify_view, name="student_otp_verify"),
    path(
        "ops/dev/student-advisor-v21/",
        dev_student_advisor_v21_lab_view,
        name="dev_student_advisor_v21_lab",
    ),
    # Not found unless STUDENT_TEST_SIGN_IN_USERS names the account.
    path("ops/open-as-student/", student_test_sign_in_view, name="student_test_sign_in"),
    path(
        "student/",
        login_required(student_home_view, login_url="student_login"),
        name="student_home",
    ),
    path(
        "student/advisor/",
        login_required(student_advisor_view, login_url="student_login"),
        name="student_advisor",
    ),
    path(
        "student/courses/",
        login_required(student_courses_view, login_url="student_login"),
        name="student_courses",
    ),
    path(
        "student/plan-map/",
        login_required(student_plan_map_view, login_url="student_login"),
        name="student_plan_map",
    ),
    # ONE surface over one course: a real course, an elective placeholder, or a code
    # that is in no plan of theirs. The URL names a COURSE — never a student, so
    # there is no ownership to check after the query.
    path(
        "student/courses/<str:course_code>/detail/",
        login_required(course_detail_view, login_url="student_login"),
        name="student_course_detail",
    ),
    path(
        "student/courses/<str:course_code>/",
        login_required(course_detail_page, login_url="student_login"),
        name="student_course_detail_page",
    ),
    path(
        "student/courses/<str:course_code>/plan/",
        login_required(course_to_planner_view, login_url="student_login"),
        name="student_course_to_planner",
    ),
    path(
        "student/courses/<str:course_code>/need/",
        login_required(course_need_view, login_url="student_login"),
        name="student_course_need",
    ),
    path(
        "student/courses/<str:course_code>/need/back/",
        login_required(course_need_back_view, login_url="student_login"),
        name="student_course_need_back",
    ),
    path(
        "student/graduation/",
        login_required(student_graduation_view, login_url="student_login"),
        name="student_graduation",
    ),
    # Timetable feedback. Registered whatever the flags say, so templates can always
    # reverse them; each view answers 404 itself while TIMETABLE_FEEDBACK_ENABLED is
    # off. 'new/' comes before the reference, which would otherwise capture it.
    path(
        "student/timetable-feedback/",
        login_required(my_requests.feedback_moved_view, login_url="student_login"),
        name="student_timetable_feedback_list",
    ),
    path(
        "student/timetable-feedback/new/",
        login_required(feedback_new_view, login_url="student_login"),
        name="student_timetable_feedback_new",
    ),
    path(
        "student/timetable-feedback/<str:reference>/",
        login_required(feedback_detail_view, login_url="student_login"),
        name="student_timetable_feedback_detail",
    ),
    # The student's actions on one case: POSTs that redirect back to it. The two
    # withdrawals answer GET with a confirmation page first.
    path(
        "student/timetable-feedback/<str:reference>/reply/",
        login_required(feedback_reply_view, login_url="student_login"),
        name="student_timetable_feedback_reply",
    ),
    path(
        "student/timetable-feedback/<str:reference>/follow-up/",
        login_required(feedback_follow_up_view, login_url="student_login"),
        name="student_timetable_feedback_follow_up",
    ),
    path(
        "student/timetable-feedback/<str:reference>/confirm/",
        login_required(feedback_confirm_view, login_url="student_login"),
        name="student_timetable_feedback_confirm",
    ),
    path(
        "student/timetable-feedback/<str:reference>/reopen/",
        login_required(feedback_reopen_view, login_url="student_login"),
        name="student_timetable_feedback_reopen",
    ),
    path(
        "student/timetable-feedback/<str:reference>/withdraw/",
        login_required(feedback_withdraw_view, login_url="student_login"),
        name="student_timetable_feedback_withdraw",
    ),
    path(
        "student/timetable-feedback/<str:reference>/points/<str:point_id>/withdraw/",
        login_required(feedback_withdraw_point_view, login_url="student_login"),
        name="student_timetable_feedback_withdraw_point",
    ),
    # Durable conversations. Every one of these resolves the student from the
    # session and filters on it in the same query, so a conversation belonging to
    # someone else is not found rather than found-and-refused.
    path(
        "student/advisor/conversations/",
        login_required(conversation_list_view, login_url="student_login"),
        name="advisor_conversation_list",
    ),
    path(
        "student/advisor/conversations/new/",
        login_required(conversation_create_view, login_url="student_login"),
        name="advisor_conversation_create",
    ),
    path(
        "student/advisor/conversations/<str:conversation_id>/messages/",
        login_required(conversation_messages_view, login_url="student_login"),
        name="advisor_conversation_messages",
    ),
    path(
        "student/advisor/conversations/<str:conversation_id>/send/",
        login_required(conversation_post_message_view, login_url="student_login"),
        name="advisor_conversation_send",
    ),
    path(
        "student/advisor/messages/<str:message_id>/feedback/",
        login_required(message_feedback_view, login_url="student_login"),
        name="advisor_message_feedback",
    ),
    # A case is anchored to the turn that produced it: the adviser opens it with
    # the question, the answer and the sources already attached.
    path(
        "student/advisor/messages/<str:message_id>/escalations/",
        login_required(escalation_create_view, login_url="student_login"),
        name="advisor_escalation_create",
    ),
    path(
        "student/advisor/escalations/",
        login_required(escalation_list_view, login_url="student_login"),
        name="advisor_escalation_list",
    ),
    path(
        "student/advisor/escalations/<str:escalation_id>/",
        login_required(escalation_detail_view, login_url="student_login"),
        name="advisor_escalation_detail",
    ),
    # The student's planner. Deliberately NOT under `ops/planner/` — those are the
    # staff endpoints, which take a `student_id` from the payload and check scope
    # against it. These take no student id at all: the principal is the session,
    # and it is the same value that filters every query.
    path(
        "student/planner/drafts/",
        login_required(draft_create_view, login_url="student_login"),
        name="planner_draft_create",
    ),
    path(
        "student/planner/drafts/<str:draft_id>/",
        login_required(draft_detail_view, login_url="student_login"),
        name="planner_draft_detail",
    ),
    path(
        "student/planner/drafts/<str:draft_id>/edit/",
        login_required(draft_edit_view, login_url="student_login"),
        name="planner_draft_edit",
    ),
    path(
        "student/planner/drafts/<str:draft_id>/confirm-rebuild/",
        login_required(draft_confirm_rebuild_view, login_url="student_login"),
        name="planner_draft_confirm_rebuild",
    ),
    path(
        "student/planner/drafts/<str:draft_id>/generate/",
        login_required(draft_generate_view, login_url="student_login"),
        name="planner_draft_generate",
    ),
    path(
        "student/planner/drafts/<str:draft_id>/select/",
        login_required(draft_select_view, login_url="student_login"),
        name="planner_draft_select",
    ),
    # Send one of the timetables on screen to the student's advisor.
    path(
        "student/planner/drafts/<str:draft_id>/send/",
        login_required(request_send_view, login_url="student_login"),
        name="planner_draft_send",
    ),
    # What became of the ones sent. Registered whatever the switches say: each view
    # answers 404 itself while TIMETABLE_REQUESTS_ENABLED is off.
    path(
        "student/timetable-requests/",
        login_required(my_requests.timetables_moved_view, login_url="student_login"),
        name="student_timetable_request_list",
    ),
    path(
        "student/timetable-requests/<str:reference>/",
        login_required(request_view, login_url="student_login"),
        name="student_timetable_request",
    ),
    path(
        "student/timetable-requests/<str:reference>/reply/",
        login_required(request_reply_view, login_url="student_login"),
        name="student_timetable_request_reply",
    ),
    path(
        "student/timetable-requests/<str:reference>/message/",
        login_required(request_message_view, login_url="student_login"),
        name="student_timetable_request_message",
    ),
    path(
        "student/timetable-requests/<str:reference>/confirm/",
        login_required(request_confirm_view, login_url="student_login"),
        name="student_timetable_request_confirm",
    ),
    path(
        "student/timetable-requests/<str:reference>/problem/",
        login_required(request_problem_view, login_url="student_login"),
        name="student_timetable_request_problem",
    ),
    path(
        "student/timetable-requests/<str:reference>/withdraw/",
        login_required(request_withdraw_view, login_url="student_login"),
        name="student_timetable_request_withdraw",
    ),
    path(
        "student/timetable/",
        login_required(student_timetable_start_view, login_url="student_login"),
        name="student_timetable_start",
    ),
    # The planner's own address without a plan in it: the one a student types or keeps.
    path(
        "student/planner/",
        login_required(student_timetable_start_view, login_url="student_login"),
        name="student_planner_start",
    ),
    # The screen. Declared after the `drafts/…` routes so the literal segment wins;
    # they differ in length anyway, but order makes that independent of the pattern.
    path(
        "student/planner/<str:draft_id>/",
        login_required(student_planner_page, login_url="student_login"),
        name="student_planner_page",
    ),
    # The adviser side. `role_required` keeps students out; `visible_cases` decides
    # WHICH cases a member of staff may see, in the query rather than after it.
    path(
        "ops/advisor-cases/",
        login_required(role_required(ROLE_ADVISOR)(inbox_view), login_url="login"),
        name="advisor_inbox",
    ),
    path(
        "ops/advisor-cases/<str:reference>/",
        login_required(role_required(ROLE_ADVISOR)(inbox_case_view), login_url="login"),
        name="advisor_inbox_case",
    ),
    path(
        "ops/advisor-cases/<str:reference>/action/",
        login_required(role_required(ROLE_ADVISOR)(inbox_case_action_view), login_url="login"),
        name="advisor_inbox_case_action",
    ),
    # Timetable feedback, the staff side. Registered whatever the flags say, like the
    # student side; each view answers 404 itself while TIMETABLE_FEEDBACK_ENABLED is
    # off. `role_required` keeps students and the exam committee out, and
    # `timetable_feedback_staff.visible_to` decides WHICH cases, in the query. A
    # reference route matches only a reference, so guide/ and bulk/ never read as one.
    path(
        "ops/timetable-feedback/",
        login_required(role_required(ROLE_ADVISOR)(staff_feedback.queue_view), login_url="login"),
        name="staff_timetable_feedback_queue",
    ),
    path(
        "ops/timetable-feedback/guide/",
        login_required(role_required(ROLE_ADVISOR)(staff_feedback.guide_view), login_url="login"),
        name="staff_timetable_feedback_guide",
    ),
    path(
        "ops/timetable-feedback/bulk/",
        login_required(role_required(ROLE_ADVISOR)(staff_feedback.bulk_view), login_url="login"),
        name="staff_timetable_feedback_bulk",
    ),
    # What students ask, counted over the same scope as the queue.
    path(
        "ops/timetable-feedback/report/",
        login_required(role_required(ROLE_ADVISOR)(staff_feedback.report_view), login_url="login"),
        name="staff_timetable_feedback_report",
    ),
    # The same report, over the same scope, as a workbook.
    path(
        "ops/timetable-feedback/report/export/",
        login_required(
            role_required(ROLE_ADVISOR)(staff_feedback.report_export_view), login_url="login"
        ),
        name="staff_timetable_feedback_report_export",
    ),
    re_path(
        r"^ops/timetable-feedback/(?P<reference>TTF-[0-9]{4}-[0-9]{5,})/$",
        login_required(role_required(ROLE_ADVISOR)(staff_feedback.case_view), login_url="login"),
        name="staff_timetable_feedback_case",
    ),
    re_path(
        r"^ops/timetable-feedback/(?P<reference>TTF-[0-9]{4}-[0-9]{5,})/action/$",
        login_required(role_required(ROLE_ADVISOR)(staff_feedback.action_view), login_url="login"),
        name="staff_timetable_feedback_action",
    ),
    re_path(
        r"^ops/timetable-feedback/(?P<reference>TTF-[0-9]{4}-[0-9]{5,})/redact/$",
        login_required(role_required(ROLE_ADVISOR)(staff_feedback.redact_view), login_url="login"),
        name="staff_timetable_feedback_redact",
    ),
    # The timetables students send for registration, the staff side: the same rules, with
    # TIMETABLE_REQUESTS_ENABLED and `timetable_request_staff.visible_to`.
    path(
        "ops/timetable-requests/",
        login_required(role_required(ROLE_ADVISOR)(staff_requests.list_view), login_url="login"),
        name="staff_timetable_requests",
    ),
    re_path(
        r"^ops/timetable-requests/(?P<reference>TTR-[0-9]{4}-[0-9]{5,})/$",
        login_required(role_required(ROLE_ADVISOR)(staff_requests.request_view), login_url="login"),
        name="staff_timetable_request",
    ),
    re_path(
        r"^ops/timetable-requests/(?P<reference>TTR-[0-9]{4}-[0-9]{5,})/action/$",
        login_required(role_required(ROLE_ADVISOR)(staff_requests.action_view), login_url="login"),
        name="staff_timetable_request_action",
    ),
    # The same requests added up, for whoever is in charge of programmes: it only looks.
    path(
        "ops/timetable-demand/",
        login_required(role_required(ROLE_ADVISOR)(demand_view), login_url="login"),
        name="timetable_request_demand",
    ),
    # Who would be better off in another section. For a head of department and the system
    # administrator; both pages only look.
    path(
        "ops/section-moves/",
        login_required(
            role_required(ROLE_GENERAL_ADVISOR)(section_moves.list_view), login_url="login"
        ),
        name="section_moves",
    ),
    path(
        "ops/section-moves/<int:section_id>/",
        login_required(
            role_required(ROLE_GENERAL_ADVISOR)(section_moves.section_view), login_url="login"
        ),
        name="section_move",
    ),
    # ── Student services. Registered whatever the switches say: each view answers 404 itself
    # while EXTENSIONS_ENABLED is off. They go by the roles alone: while the older rules decide,
    # only the system administrator passes.
    path("check/", check_view, name="letter_check"),
    path("check/<str:code>/", check_view, name="letter_check_code"),
    path("ops/extensions/", _by_roles(extensions.services_view), name="extensions_page"),
    path(
        "ops/extensions/<slug:extension>/<slug:department>/switch/",
        _by_roles(extensions.switch_view),
        name="extension_switch",
    ),
    path(
        "ops/extensions/training/<slug:department>/",
        _by_roles(training_settings.settings_view),
        name="training_settings",
    ),
    path(
        "ops/extensions/training/<slug:department>/save/<slug:part>/",
        _by_roles(training_settings.save_view),
        name="training_settings_save",
    ),
    path(
        "ops/extensions/training/<slug:department>/letter/",
        _by_roles(training_settings.letter_view),
        name="training_settings_letter",
    ),
    path(
        "ops/extensions/training/<slug:department>/draft/",
        _by_roles(training_settings.draft_view),
        name="training_settings_draft",
    ),
    path(
        "ops/extensions/training/<slug:department>/as-student/",
        _by_roles(training_settings.example_view),
        name="training_example",
    ),
    # The training letters, for the department.
    path("ops/training/", _by_roles(training_staff.list_view), name="training_letters"),
    path(
        "ops/training/approve/",
        _by_roles(training_staff.approve_view),
        name="training_letters_approve",
    ),
    re_path(
        r"^ops/training/(?P<reference>TRN-[0-9]{4}-[0-9]{5,})/$",
        _by_roles(training_staff.case_view),
        name="training_request",
    ),
    re_path(
        r"^ops/training/(?P<reference>TRN-[0-9]{4}-[0-9]{5,})/do/$",
        _by_roles(training_staff.action_view),
        name="training_request_action",
    ),
    re_path(
        r"^ops/training/(?P<reference>TRN-[0-9]{4}-[0-9]{5,})/picture/$",
        _by_roles(training_staff.picture_view),
        name="training_letter_picture",
    ),
    re_path(
        r"^ops/training/(?P<reference>TRN-[0-9]{4}-[0-9]{5,})/letter/$",
        _by_roles(training_staff.file_view),
        name="training_letter_file",
    ),
    # Everything a student asked for, in one list, and the page of a question to the advisor.
    path(
        "student/requests/",
        login_required(my_requests.requests_view, login_url="student_login"),
        name="student_requests",
    ),
    re_path(
        r"^student/requests/(?P<reference>ADV-[0-9]{4}-[0-9]{5,})/$",
        login_required(my_requests.question_view, login_url="student_login"),
        name="student_question",
    ),
    # The training letters, for a student.
    path("student/training/", _own(training_student.page_view), name="student_training"),
    path(
        "student/training/letter/",
        _own(training_student.preview_view),
        name="student_training_preview",
    ),
    re_path(
        r"^student/training/(?P<reference>TRN-[0-9]{4}-[0-9]{5,})/again/$",
        _own(training_student.again_view),
        name="student_training_again",
    ),
    re_path(
        r"^student/training/(?P<reference>TRN-[0-9]{4}-[0-9]{5,})/cancel/$",
        _own(training_student.cancel_view),
        name="student_training_cancel",
    ),
    re_path(
        r"^student/training/(?P<reference>TRN-[0-9]{4}-[0-9]{5,})/letter/$",
        _own(training_student.letter_view),
        name="student_training_letter",
    ),
    path("", login_required(dashboard, login_url="login"), name="dashboard"),
    path("health/", health, name="health"),
    path("virtual-advisor/", virtual_advisor_page, name="virtual_advisor_page"),
    path(
        "ops/virtual-advisor/health/",
        virtual_advisor_health_view,
        name="virtual_advisor_health",
    ),
    path(
        "ops/virtual-advisor/tools/preview/",
        virtual_advisor_tool_preview_view,
        name="virtual_advisor_tool_preview",
    ),
    path("ops/virtual-advisor/chat/", virtual_advisor_chat_view, name="virtual_advisor_chat"),
    path("group-availability/", group_availability_page, name="group_availability_page"),
    path(
        "ops/group-availability/compute/",
        group_availability_compute_view,
        name="group_availability_compute",
    ),
    path(
        "ops/group-availability/export.xlsx",
        group_availability_export_xlsx_view,
        name="group_availability_export_xlsx",
    ),
    path("recommend/<int:student_id>/", recommend_view, name="recommend"),
    path("classify/", classify_view, name="classify"),
    path("parse-and-classify/", parse_and_classify_view, name="parse_and_classify"),
    path("report/summary/", report_summary_view, name="report_summary"),
    path("report/student-plan/", student_plan_view, name="student_plan_view"),
    path("export/student-plan.csv", export_student_plan_csv_view, name="export_student_plan_csv"),
    path("report/prerequisites/", prerequisites_view, name="prerequisites_view"),
    path(
        "export/prerequisites.xlsx",
        export_prerequisites_xlsx_view,
        name="export_prerequisites_xlsx",
    ),
    path("report/program-plan/", program_plan_view, name="program_plan_view"),
    path(
        "report/recommendation-debug/", recommendation_debug_view, name="recommendation_debug_view"
    ),
    path("report/conflict-matrix/", conflict_matrix_view, name="conflict_matrix_view"),
    path(
        "export/conflict-matrix.xlsx",
        export_conflict_matrix_xlsx_view,
        name="export_conflict_matrix_xlsx",
    ),
    path("report/course-eligibility/", course_eligibility_view, name="course_eligibility_view"),
    path(
        "report/missing-high-priority/",
        missing_high_priority_view,
        name="missing_high_priority_view",
    ),
    path(
        "export/recommendation-debug.csv",
        export_recommendation_debug_csv_view,
        name="export_recommendation_debug_csv",
    ),
    path(
        "export/recommendation-debug.xlsx",
        export_recommendation_debug_xlsx_view,
        name="export_recommendation_debug_xlsx",
    ),
    path(
        "export/course-eligibility.csv",
        export_course_eligibility_csv_view,
        name="export_course_eligibility_csv",
    ),
    path(
        "export/missing-high-priority.xlsx",
        export_missing_high_priority_xlsx_view,
        name="export_missing_high_priority_xlsx",
    ),
    path(
        "export/students-by-advisor.csv",
        export_students_by_advisor_csv_view,
        name="export_students_by_advisor_csv",
    ),
    path("export/student.csv", export_student_csv_view, name="export_student_csv"),
    path("export/aggregate.csv", export_aggregate_csv_view, name="export_aggregate_csv"),
    path("export/aggregate.xlsx", export_aggregate_xlsx_view, name="export_aggregate_xlsx"),
    path("report/advisors/", advisors_list_view, name="advisors_list"),
    path("report/students-by-advisor/", students_by_advisor_view, name="students_by_advisor"),
    path("ops/advisors/upsert/", advisor_upsert_view, name="advisor_upsert"),
    path("ops/advisors/seed/", seed_advisors_view, name="seed_advisors"),
    path(
        "ops/advisors/seed/preview/",
        seed_advisors_preview_view,
        name="seed_advisors_preview",
    ),
    # Elective catalogue & mapping
    path("ops/electives/catalogue/", elective_catalogue_list_view, name="elective_catalogue_list"),
    path(
        "ops/electives/catalogue/import/",
        elective_catalogue_import_view,
        name="elective_catalogue_import",
    ),
    path("ops/electives/mapping/", elective_mapping_list_view, name="elective_mapping_list"),
    path("ops/electives/mapping/set/", elective_mapping_set_view, name="elective_mapping_set"),
    path("ops/scrape/start/", scrape_start_view, name="scrape_start"),
    path(
        "ops/scrape/source-summary/",
        scrape_source_summary_view,
        name="scrape_source_summary",
    ),
    path("ops/scrape/status/", scrape_status_view, name="scrape_status"),
    path("ops/scrape/stop/", scrape_stop_view, name="scrape_stop"),
    path("ops/scrape/oracle-students-csv/", oracle_students_csv_view, name="oracle_students_csv"),
    path("db-admin/", db_admin_page, name="db_admin_page"),
    path("ops/sections-import/", sections_import_page, name="sections_import_page"),
    path(
        "ops/sections-import/preview/", sections_import_preview_view, name="sections_import_preview"
    ),
    path("ops/sections-import/insert/", sections_import_insert_view, name="sections_import_insert"),
    path("ops/portal-helper/", portal_helper_view, name="portal_helper"),
    path("ops/portal-helper/read/", portal_helper_read_view, name="portal_helper_read"),
    path("ops/portal-helper/list/", portal_helper_list_view, name="portal_helper_list"),
    path("ops/portal-helper/file/", portal_helper_file_view, name="portal_helper_file"),
    path("ops/portal-helper/download/", portal_helper_download_view, name="portal_helper_download"),
    path("planner/", planner_page, name="planner_page"),
    path("advisor-portfolio/", advisor_portfolio_page, name="advisor_portfolio_page"),
    path(
        "graduation-planning/",
        admin_graduation_planning_page,
        name="admin_graduation_planning_page",
    ),
    path(
        "graduation-planning/students/<int:student_id>/",
        admin_graduation_student_page,
        name="admin_graduation_student_page",
    ),
    path(
        "graduation-planning/students/<int:student_id>/export.xlsx",
        admin_graduation_student_export_xlsx,
        name="admin_graduation_student_export_xlsx",
    ),
    path(
        "advisor-portfolio/students/<int:student_id>/graduation/",
        advisor_portfolio_student_graduation_page,
        name="advisor_portfolio_student_graduation_page",
    ),
    path(
        "advisor-portfolio/students/<int:student_id>/graduation/export.xlsx",
        advisor_portfolio_student_graduation_export_xlsx,
        name="advisor_portfolio_student_graduation_export_xlsx",
    ),
    path(
        "api/advisor-portfolio/students/<int:student_id>/graduation/",
        advisor_portfolio_student_graduation_view,
        name="advisor_portfolio_student_graduation",
    ),
    path("ops/planner/context/", planner_context_view, name="planner_context"),
    path(
        "ops/planner/save-student-sections/",
        planner_save_student_sections_view,
        name="planner_save_student_sections",
    ),
    path(
        "ops/planner/sections-catalog/",
        planner_sections_catalog_view,
        name="planner_sections_catalog",
    ),
    path("ops/planner/build/", planner_build_view, name="planner_build"),
    path(
        "ops/planner/graduation-projection/",
        planner_graduation_projection_view,
        name="planner_graduation_projection",
    ),
    path("ops/term-setup/", term_setup_page, name="term_setup_page"),
    path("ops/term-setup/state/", term_setup_state_view, name="term_setup_state"),
    path("section-planning/", section_plan_page, name="section_plan_page"),
    path(
        "instructor-management/",
        instructor_management_page,
        name="instructor_management_page",
    ),
    path(
        "ops/section-planning/generate/",
        section_plan_generate_view,
        name="section_plan_generate",
    ),
    path(
        "ops/section-planning/export/",
        section_plan_export_view,
        name="section_plan_export",
    ),
    path(
        "ops/section-planning/export-rosters/",
        section_plan_export_rosters_view,
        name="section_plan_export_rosters",
    ),
    path(
        "ops/section-planning/courses/",
        section_plan_courses_view,
        name="section_plan_courses",
    ),
    path(
        "ops/section-planning/limits/",
        section_plan_save_limits_view,
        name="section_plan_save_limits",
    ),
    path(
        "ops/section-planning/meeting-patterns/",
        section_plan_meeting_patterns_view,
        name="section_plan_meeting_patterns",
    ),
    path(
        "ops/section-planning/meeting-patterns/save/",
        section_plan_save_meeting_patterns_view,
        name="section_plan_save_meeting_patterns",
    ),
    path("audit-explorer/", audit_explorer_page, name="audit_explorer_page"),
    path("ops/audit/explorer/", audit_explorer_api, name="audit_explorer_api"),
    path("ops/audit/export.csv", audit_export_csv_view, name="audit_export_csv"),
    path(
        "ops/db/preview-delete-students/",
        db_preview_delete_students_view,
        name="db_preview_delete_students",
    ),
    path(
        "ops/db/section-snapshot/preview/",
        db_preview_section_snapshot_view,
        name="db_preview_section_snapshot",
    ),
    path(
        "ops/db/section-snapshot/clear/",
        db_clear_section_snapshot_view,
        name="db_clear_section_snapshot",
    ),
    path("ops/db/delete-students/", db_delete_students_view, name="db_delete_students"),
    path(
        "ops/db/preview-delete-program-catalog/",
        db_preview_delete_program_catalog_view,
        name="db_preview_delete_program_catalog",
    ),
    path(
        "ops/db/delete-program-catalog/",
        db_delete_program_catalog_view,
        name="db_delete_program_catalog",
    ),
    path("ops/db/import-program-plan/", db_import_program_plan_view, name="db_import_program_plan"),
    path("ops/db/import-legacy-exact/", db_import_legacy_exact_view, name="db_import_legacy_exact"),
    path(
        "ops/db/preview-oracle-plan/",
        db_preview_oracle_plan_view,
        name="db_preview_oracle_plan",
    ),
    path(
        "ops/db/import-oracle-plan/",
        db_import_oracle_plan_view,
        name="db_import_oracle_plan",
    ),
    path("ops/db/backup-snapshot/", db_backup_snapshot_view, name="db_backup_snapshot"),
    path("ops/db/integrity-report/", db_integrity_report_view, name="db_integrity_report"),
    path(
        "ops/db/external-courses/", db_list_external_courses_view, name="db_list_external_courses"
    ),
    path(
        "ops/db/delete-external-courses/",
        db_delete_external_courses_view,
        name="db_delete_external_courses",
    ),
    path(
        "ops/db/programme-capacities/",
        db_programme_capacities_view,
        name="db_programme_capacities",
    ),
    path(
        "ops/db/programme-capacities/limits/",
        db_save_programme_limits_view,
        name="db_save_programme_limits",
    ),
    path("ops/settings/defaults/", defaults_settings_view, name="settings_defaults"),
    path(
        "ops/settings/registration-day/",
        login_required(role_required(ROLE_SUPER_ADMIN)(registration_day_view), login_url="login"),
        name="registration_day",
    ),
    path("ops/users/list/", users_list_view, name="users_list"),
    path("user-management/", user_management_page, name="user_management_page"),
    path("user-management/new/", person_create, name="person_create"),
    path("user-management/<int:user_id>/", person_page, name="person_page"),
    path("user-management/<int:user_id>/preview/", person_preview, name="person_preview"),
    path("user-management/<int:user_id>/save/", person_save, name="person_save"),
    path(
        "user-management/<int:user_id>/password/", person_set_password, name="person_set_password"
    ),
    path("user-management/<int:user_id>/active/", person_set_active, name="person_set_active"),
    path("user-management/<int:user_id>/delete/", person_delete, name="person_delete"),
    path("user-management/people/<int:person_id>/", person_names, name="person_names"),
    path("user-management/people/<int:person_id>/search/", person_search, name="person_search"),
    path("user-management/people/<int:person_id>/same/", person_same, name="person_same"),
    path("user-management/people/<int:person_id>/apart/", person_apart, name="person_apart"),
    path("ops/users/create/", users_create_view, name="users_create"),
    path("ops/users/update-role/", users_update_role_view, name="users_update_role"),
    path("ops/users/set-password/", users_set_password_view, name="users_set_password"),
    path("ops/users/set-active/", users_set_active_view, name="users_set_active"),
    path("ops/users/delete/", users_delete_view, name="users_delete"),
    path("profile/", profile_page, name="profile_page"),
    path("ops/profile/me/", profile_me_view, name="profile_me"),
    path(
        "ops/profile/change-username/", profile_change_username_view, name="profile_change_username"
    ),
    path(
        "ops/profile/change-password/", profile_change_password_view, name="profile_change_password"
    ),
    path("exam-timetable/", login_required(exam_timetable_page), name="exam_timetable_page"),
    path("exam-timetable/read/", exam_read_page, name="exam_read_page"),
    path("exam-timetable/read/<int:run_id>/", exam_read_run, name="exam_read_run"),
    # Student lists: routes carry the saved run id only - never a student.
    path(
        "exam-timetable/rosters/",
        login_required(exam_rosters_page),
        name="exam_rosters_page",
    ),
    path(
        "ops/exam-timetable/filters/",
        login_required(exam_timetable_filters_view),
        name="exam_timetable_filters",
    ),
    path(
        "ops/exam-timetable/preview-courses/",
        login_required(exam_timetable_preview_courses_view),
        name="exam_timetable_preview_courses",
    ),
    path(
        "ops/exam-timetable/build/",
        login_required(exam_timetable_build_view),
        name="exam_timetable_build",
    ),
    path(
        "ops/exam-timetable/draft-impact/",
        login_required(exam_timetable_draft_impact_view),
        name="exam_timetable_draft_impact",
    ),
    path(
        "ops/exam-timetable/move-options/",
        login_required(exam_timetable_move_options_view),
        name="exam_timetable_move_options",
    ),
    path(
        "ops/exam-timetable/jobs/active/",
        login_required(exam_timetable_job_active_view),
        name="exam_timetable_job_active",
    ),
    path(
        "ops/exam-timetable/jobs/<uuid:job_id>/",
        login_required(exam_timetable_job_view),
        name="exam_timetable_job",
    ),
    path(
        "ops/exam-timetable/jobs/<uuid:job_id>/result/",
        login_required(exam_timetable_job_result_view),
        name="exam_timetable_job_result",
    ),
    path(
        "ops/exam-timetable/jobs/<uuid:job_id>/cancel/",
        login_required(exam_timetable_job_cancel_view),
        name="exam_timetable_job_cancel",
    ),
    path(
        "ops/exam-timetable/jobs/<uuid:job_id>/seen/",
        login_required(exam_timetable_job_seen_view),
        name="exam_timetable_job_seen",
    ),
    path(
        "ops/exam-timetable/list/",
        login_required(exam_timetable_list_view),
        name="exam_timetable_list",
    ),
    # Read-only: every live course of a saved run's scope, its own marked.
    path(
        "ops/exam-timetable/<int:run_id>/scope-courses/",
        login_required(exam_timetable_scope_courses_view),
        name="exam_timetable_scope_courses",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/export.xlsx",
        login_required(exam_timetable_export_view),
        name="exam_timetable_export",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/departments/",
        login_required(exam_department_options_view),
        name="exam_department_options",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/departments/export/",
        login_required(exam_department_export_view),
        name="exam_department_export",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/students/export/preflight/",
        login_required(exam_student_export_preflight_view),
        name="exam_student_export_preflight",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/students/export/",
        login_required(exam_student_export_view),
        name="exam_student_export",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/rosters/index/",
        login_required(exam_roster_index_view),
        name="exam_roster_index",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/rosters/",
        login_required(exam_roster_detail_view),
        name="exam_roster_detail",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/rosters/lookup/",
        login_required(exam_roster_lookup_view),
        name="exam_roster_lookup",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/copy/",
        login_required(exam_timetable_copy_view),
        name="exam_timetable_copy",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/delete/",
        login_required(exam_timetable_delete_view),
        name="exam_timetable_delete",
    ),
    path(
        "ops/exam-timetable/<int:run_id>/",
        login_required(exam_timetable_detail_view),
        name="exam_timetable_detail",
    ),
    # ── Timetable Workspace ──
    path("timetable-workspace/", timetable_workspace_page, name="timetable_workspace_page"),
    path(
        "timetable-workspace/part/<int:scenario_id>/",
        timetable_part_page,
        name="timetable_part_page",
    ),
    path(
        "timetable-workspace/split/",
        timetable_workspace_split_page,
        name="timetable_workspace_split_page",
    ),
    path(
        "timetable-workspace/graph/",
        timetable_workspace_graph_page,
        name="timetable_workspace_graph_page",
    ),
    path("ops/tw/generate-workspace/", tw_generate_workspace_view, name="tw_generate_workspace"),
    path("ops/tw/graph/status/", tw_graph_status_view, name="tw_graph_status"),
    path(
        "ops/tw/scenarios/<int:scenario_id>/budget/",
        tw_scenario_budget_view,
        name="tw_scenario_budget",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/budget/meeting-pattern/",
        tw_scenario_budget_meeting_pattern_view,
        name="tw_scenario_budget_meeting_pattern",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/plan-lens/",
        tw_scenario_plan_lens_view,
        name="tw_scenario_plan_lens",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/student-groups/",
        tw_scenario_student_groups_view,
        name="tw_scenario_student_groups",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/departments/",
        tw_scenario_departments_view,
        name="tw_scenario_departments",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/export.xlsx",
        tw_scenario_export_view,
        name="tw_scenario_export",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/export-per-plan",
        tw_scenario_export_per_plan_view,
        name="tw_scenario_export_per_plan",
    ),
    path("ops/tw/scenarios/", tw_scenarios_list_view, name="tw_scenarios_list"),
    path("ops/tw/scenarios/create/", tw_scenario_create_view, name="tw_scenario_create"),
    path(
        "ops/tw/scenarios/<int:scenario_id>/copy/",
        tw_scenario_copy_view,
        name="tw_scenario_copy",
    ),
    path("ops/tw/scenarios/<int:scenario_id>/", tw_scenario_detail_view, name="tw_scenario_detail"),
    path(
        "ops/tw/scenarios/<int:scenario_id>/quality/",
        tw_scenario_quality_view,
        name="tw_scenario_quality",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/slots/update/",
        tw_scenario_slots_update_view,
        name="tw_scenario_slots_update",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/publish/",
        tw_scenario_publish_view,
        name="tw_scenario_publish",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/readiness/",
        tw_scenario_readiness_view,
        name="tw_scenario_readiness",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/builder-actions/",
        tw_scenario_builder_actions_view,
        name="tw_scenario_builder_actions",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/clean-room-assignments/",
        tw_scenario_clean_room_assignments_view,
        name="tw_scenario_clean_room_assignments",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/clean-room-assignments/apply/",
        tw_scenario_clean_room_assignments_apply_view,
        name="tw_scenario_clean_room_assignments_apply",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/safe-time-moves/",
        tw_scenario_safe_time_moves_view,
        name="tw_scenario_safe_time_moves",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/safe-time-moves/apply/",
        tw_scenario_safe_time_moves_apply_view,
        name="tw_scenario_safe_time_moves_apply",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/graph/summary/",
        tw_scenario_graph_summary_view,
        name="tw_scenario_graph_summary",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/graph/view/",
        tw_scenario_graph_view_view,
        name="tw_scenario_graph_view",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/graph/sync/",
        tw_scenario_graph_sync_view,
        name="tw_scenario_graph_sync",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/student-blockers/",
        tw_scenario_student_blockers_view,
        name="tw_scenario_student_blockers",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/move-suggestions/",
        tw_scenario_move_suggestions_view,
        name="tw_scenario_move_suggestions",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/best-seating/",
        tw_scenario_best_seating_view,
        name="tw_scenario_best_seating",
    ),
    path("ops/tw/boards/", tw_boards_list_view, name="tw_boards_list"),
    path("ops/tw/boards/create/", tw_board_create_view, name="tw_board_create"),
    path("ops/tw/boards/<int:board_id>/", tw_board_detail_view, name="tw_board_detail"),
    path("ops/tw/boards/<int:board_id>/summary/", tw_board_summary_view, name="tw_board_summary"),
    path(
        "ops/tw/boards/<int:board_id>/conflicts/",
        tw_board_conflicts_view,
        name="tw_board_conflicts",
    ),
    path(
        "ops/tw/boards/<int:board_id>/capacity/",
        tw_board_capacity_view,
        name="tw_board_capacity",
    ),
    path(
        "ops/tw/boards/<int:board_id>/unplaced/",
        tw_board_unplaced_view,
        name="tw_board_unplaced",
    ),
    path(
        "ops/tw/boards/<int:board_id>/planned-slot-candidates/",
        tw_board_planned_slot_candidates_view,
        name="tw_board_planned_slot_candidates",
    ),
    path("ops/tw/placements/create/", tw_placement_create_view, name="tw_placement_create"),
    path(
        "ops/tw/placements/create-planned/",
        tw_placement_create_planned_view,
        name="tw_placement_create_planned",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/move/",
        tw_placement_move_view,
        name="tw_placement_move",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/switch-pattern/",
        tw_placement_pattern_switch_view,
        name="tw_placement_pattern_switch",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/slot-candidates/",
        tw_placement_slot_candidates_view,
        name="tw_placement_slot_candidates",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/student-outcome-candidates/",
        tw_placement_student_outcome_candidates_view,
        name="tw_placement_student_outcome_candidates",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/room-candidates/",
        tw_placement_room_candidates_view,
        name="tw_placement_room_candidates",
    ),
    path(
        "ops/tw/repair/analyse/",
        tw_repair_analyse_view,
        name="tw_repair_analyse",
    ),
    path(
        "ops/tw/repair/simulate/",
        tw_repair_simulate_view,
        name="tw_repair_simulate",
    ),
    path(
        "ops/tw/repair/jobs/",
        tw_repair_job_submit_view,
        name="tw_repair_job_submit",
    ),
    path(
        "ops/tw/repair/jobs/recover-stale/",
        tw_repair_job_recover_stale_view,
        name="tw_repair_job_recover_stale",
    ),
    path(
        "ops/tw/repair/jobs/list/",
        tw_repair_job_list_view,
        name="tw_repair_job_list",
    ),
    path(
        "ops/tw/repair/jobs/<uuid:job_id>/",
        tw_repair_job_poll_view,
        name="tw_repair_job_poll",
    ),
    path(
        "ops/tw/repair/jobs/<uuid:job_id>/result/",
        tw_repair_job_result_view,
        name="tw_repair_job_result",
    ),
    path(
        "ops/tw/repair/jobs/<uuid:job_id>/cancel/",
        tw_repair_job_cancel_view,
        name="tw_repair_job_cancel",
    ),
    path(
        "ops/tw/repair/jobs/<uuid:job_id>/retry/",
        tw_repair_job_retry_view,
        name="tw_repair_job_retry",
    ),
    path(
        "ops/tw/repair/global-plans/",
        tw_repair_global_plan_create_view,
        name="tw_repair_global_plan_create",
    ),
    path(
        "ops/tw/repair/global-plans/<uuid:plan_id>/",
        tw_repair_global_plan_detail_view,
        name="tw_repair_global_plan_detail",
    ),
    path(
        "ops/tw/repair/global-plans/<uuid:plan_id>/advance/",
        tw_repair_global_plan_advance_view,
        name="tw_repair_global_plan_advance",
    ),
    path(
        "ops/tw/repair/global-plans/<uuid:plan_id>/approve/",
        tw_repair_global_plan_approve_view,
        name="tw_repair_global_plan_approve",
    ),
    path(
        "ops/tw/repair/global-plans/<uuid:plan_id>/apply/",
        tw_repair_global_plan_apply_view,
        name="tw_repair_global_plan_apply",
    ),
    path(
        "ops/tw/repair/global-plans/<uuid:plan_id>/rollback/",
        tw_repair_global_plan_rollback_view,
        name="tw_repair_global_plan_rollback",
    ),
    path(
        "ops/tw/repair/runs/<uuid:run_id>/",
        tw_repair_run_detail_view,
        name="tw_repair_run_detail",
    ),
    path(
        "ops/tw/repair/runs/<uuid:run_id>/report/",
        tw_repair_run_report_view,
        name="tw_repair_run_report",
    ),
    path(
        "ops/tw/repair/runs/<uuid:run_id>/candidates/<str:candidate_id>/",
        tw_repair_candidate_detail_view,
        name="tw_repair_candidate_detail",
    ),
    path(
        "ops/tw/repair/runs/<uuid:run_id>/candidates/<str:candidate_id>/approve/",
        tw_repair_candidate_approve_view,
        name="tw_repair_candidate_approve",
    ),
    path(
        "ops/tw/repair/runs/<uuid:run_id>/candidates/<str:candidate_id>/apply/",
        tw_repair_candidate_apply_view,
        name="tw_repair_candidate_apply",
    ),
    path(
        "ops/tw/repair/runs/<uuid:run_id>/rollback/",
        tw_repair_run_rollback_view,
        name="tw_repair_run_rollback",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/student-evidence/",
        tw_placement_student_evidence_view,
        name="tw_placement_student_evidence",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/remove/",
        tw_placement_remove_view,
        name="tw_placement_remove",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/lock/",
        tw_placement_lock_view,
        name="tw_placement_lock",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/own-time/",
        tw_placement_own_time_view,
        name="tw_placement_own_time",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/own-time/preview/",
        tw_placement_own_time_preview_view,
        name="tw_placement_own_time_preview",
    ),
    path(
        "ops/tw/placements/<int:placement_id>/programme-preference/",
        tw_placement_programme_preference_view,
        name="tw_placement_programme_preference",
    ),
    # Programme lanes by hand: display only (owner 2026-12-01).
    path(
        "ops/tw/section-lane/",
        tw_section_lane_view,
        name="tw_section_lane",
    ),
    # A real engine input: the most students seating puts in one section.
    path(
        "ops/tw/section-capacity/",
        tw_section_capacity_view,
        name="tw_section_capacity",
    ),
    # Who teaches one section, in a timetable that keeps its teachers.
    path(
        "ops/tw/placements/<int:placement_id>/teachers/",
        tw_section_teachers_view,
        name="tw_section_teachers",
    ),
    path(
        "ops/tw/section-teacher/",
        tw_section_teacher_view,
        name="tw_section_teacher",
    ),
    path(
        "ops/tw/section-group/",
        tw_section_group_view,
        name="tw_section_group",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/blocked-slots/",
        tw_blocked_slots_view,
        name="tw_blocked_slots",
    ),
    # ── Instructor roster + course-level assignment ──
    path("ops/instructors/advisors/", instructor_advisors_view, name="instructor_advisors"),
    path("ops/instructors/list/", instructors_list_view, name="instructors_list"),
    path("ops/instructors/create/", instructors_create_view, name="instructors_create"),
    path("ops/instructors/update/", instructors_update_view, name="instructors_update"),
    path("ops/instructors/set-active/", instructors_set_active_view, name="instructors_set_active"),
    path(
        "ops/instructors/time-rules/",
        instructor_time_rules_view,
        name="instructor_time_rules",
    ),
    path(
        "ops/instructors/time-rules/set/",
        instructor_time_rules_set_view,
        name="instructor_time_rules_set",
    ),
    path(
        "ops/instructors/course-assignments/",
        course_assignments_view,
        name="course_assignments",
    ),
    path(
        "ops/instructors/course-assignments/set/",
        course_assignment_set_view,
        name="course_assignment_set",
    ),
    path(
        "ops/instructors/course-assignments/reconcile/",
        course_assignment_reconcile_view,
        name="course_assignment_reconcile",
    ),
    path(
        "ops/instructors/load-report/", instructor_load_report_view, name="instructor_load_report"
    ),
    path("ops/tw/slot-templates/", tw_slot_templates_list_view, name="tw_slot_templates_list"),
    path(
        "ops/tw/slot-templates/create/",
        tw_slot_template_create_view,
        name="tw_slot_template_create",
    ),
    path(
        "ops/tw/slot-templates/<int:template_id>/update/",
        tw_slot_template_update_view,
        name="tw_slot_template_update",
    ),
    path(
        "ops/tw/slot-templates/<int:template_id>/delete/",
        tw_slot_template_delete_view,
        name="tw_slot_template_delete",
    ),
    path(
        "ops/tw/scenarios/<int:scenario_id>/optimise-v2/",
        tw_optimise_v2_view,
        name="tw_optimise_v2",
    ),
    # Dev role switch — guarded inside the view itself (requires DEBUG + env var)
    path("ops/dev/switch-role/", dev_role_switch_view, name="dev_role_switch"),
    # PR7 async planner endpoints (flag-gated inside the views)
    path("planner-jobs/", planner_job_submit, name="planner_job_submit"),
    path("planner-jobs/<uuid:job_id>/", planner_job_poll, name="planner_job_poll"),
    path(
        "planner-jobs/<uuid:job_id>/result/",
        planner_job_result,
        name="planner_job_result",
    ),
    path(
        "planner-jobs/<uuid:job_id>/cancel/",
        planner_job_cancel,
        name="planner_job_cancel",
    ),
]
