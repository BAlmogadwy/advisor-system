"""The existing tests with the roles switched on: ``ACCESS_ROLES_SWEEP=1 pytest ...``.

An account a test made the old way (a group and a department text) is read as the role
it would be converted to, so thousands of older checks also run through the gate, the
write guard and the new queries. A former general advisor counts as a head of
department, and works in every timetable as before: these tests' timetables name no
programme. What the new rules refuse on purpose is listed in ``KNOWN``, with the reason.
"""

from __future__ import annotations

import os
import re

from core.services.access import catalogue as can
from core.services.access import exam_area, resolver, targets, write_guard
from core.services.access.resolver import SIDES, Access, Grant, pairs_of
from core.services.access.targets import codes_of

ON = os.environ.get("ACCESS_ROLES_SWEEP") == "1"

#: The tests of the roles themselves switch them on and off where they need it.
_OWN = re.compile(r"tests/test_(?:access_\w+|people_pages)\.py")

#: What is different on purpose with the roles on: the reason, and the tests (a pattern
#: of their ids). They run and may fail; any other failure of the sweep is a mistake.
KNOWN: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "a refusal has a new reason, code or page: no role, not this ability, outside the area",
        (
            r"test_staff_scope\.py::test_without_a_role_any_other_request_gets_json",
            r"test_timetable_board_arrangement\.py::test_refusals_write_nothing",
            r"test_timetable_section_capacity\.py::test_the_endpoint_refuses_and_writes_nothing",
            r"test_tw_meeting_pattern\.py::test_the_endpoint_is_for_advisors",
            r"test_timetable_workspace_page_scope\.py::test_explicit_scenario_preserves_login",
            r"test_advisor_roster_scope\.py::test_a_general_adviser_with_no_departments",
            r"test_instructor_department_scope\.py::test_head_cannot_change_another_departments",
            r"test_portfolio_browser\.py::.*test_the_403_from_the_advisor_list_is_surfaced",
            r"test_exam_committee_access\.py::test_policy_guards_deny_stale_advisor_scope",
            r"test_password_limits\.py::test_whoever_may_not_use_the_admin_ends_on_a_normal_page",
        ),
    ),
    (
        "the pages open to everybody (sign-in, health) and the current year and term are not "
        "closed to the committee; its home page leads to the exam timetables",
        (
            r"test_exam_committee_access\.py::test_committee_direct_requests_outside_allowlist"
            r".*(admin:login|health|student_home|student_login|student_otp_verify"
            r"|get-settings_defaults)",
            r"test_exam_committee_access\.py::test_committee_password_login_always_lands",
            r"test_exam_committee_access\.py::test_dashboard_redirects_only_get",
        ),
    ),
    (
        "the sign-in pages are open to an account without a role too; that nothing else is, "
        "test_access_routes.py::test_without_a_role_every_address_is_closed proves",
        (r"test_every_route_scope\.py::test_an_account_without_a_role_is_refused_on_every",),
    ),
    (
        "a role is given on the people page only; the older form and the switch for "
        "developers are closed",
        (
            r"test_user_admin\.py::test_super_admin_user_management_crud",
            r"test_password_limits\.py::test_a_new_password_works_at_once.*_on_the_user_page",
            r"test_exam_committee_access\.py::test_(only_superadmin_can_create|superadmin_can_create)",
            r"test_exam_committee_access\.py::test_dev_switch_guard_denies_committee",
            r"test_dev_role_switch\.py::test_dev_role_switch_changes_scope_in_debug",
            r"test_user_admin_list_and_roles\.py::test_the_last_active_administrator_keeps",
            r"test_user_admin_list_and_roles\.py::test_a_django_superuser_is_not_given",
            r"test_user_admin_list_and_roles\.py::test_an_administrator_can_be_set_to",
            r"test_user_admin_list_and_roles\.py::test_a_role_change_locks_the_active",
            r"test_user_admin_list_and_roles\.py::test_a_role_below_administrator_takes",
            r"test_user_admin_list_and_roles\.py::test_becoming_an_administrator_leaves",
            r"test_design_contrast_browser\.py::.*test_every_page_paints_its_tokens",
        ),
    ),
    (
        "a role is more than the name of one group: pages and the audit log get its new name",
        (
            r"test_exam_committee_access\.py::test_role_precedence_keeps_committee_isolated",
            r"test_exam_committee_access\.py::test_committee_group_is_seeded",
            r"test_exam_committee_frontend\.py::test_sidebar_permission_context",
            r"test_portfolio_(premium_)?browser\.py::.*test_(the_role_constants|a_department_head)",
            r"test_db_admin_programme_limits\.py::test_every_change_is_audited",
            r"test_exam_student_export_endpoint\.py::test_download_is_audited_first",
            r"test_exam_roster_endpoints\.py::test_each_scope_load_writes_one_row",
            r"test_sign_in_records\.py::test_sign_in_and_sign_out_each_leave_one_row",
            r"test_sign_in_records\.py::test_failed_tries_name_only_accounts_that_exist",
            r"test_sign_in_records\.py::test_a_row_about_another_account_names_the_actor",
        ),
    ),
    (
        "the older list of accounts, which no page asks for then, reads each one's roles",
        (r"test_user_admin_list_and_roles\.py::test_users_list_queries_do_not_grow",),
    ),
    (
        "a refused read of the exam lists is written down",
        (r"test_exam_roster_endpoints\.py::test_other_roles_are_refused_before_any_list",),
    ),
    (
        "a job writes in the name of the person who started it; these name nobody",
        (
            r"test_timetable_run_seed_boundaries\.py::test_all_worker_paths_bind_and_restore",
            r"test_timetable_run_seed_boundaries\.py::test_cancel_before_start_and_publish",
            r"test_timetable_run_seed_boundaries\.py::test_explicit_replay_seed_is_retained",
            r"test_timetable_run_seed_boundaries\.py::test_legacy_job_without_seed_keeps",
            r"test_timetable_run_seed_boundaries\.py::test_new_jobs_draw_once_each",
            r"test_timetable_repair_foundation\.py::test_repair_(analysis|simulation)_job_(runs_as|reuses)",
            r"test_timetable_repair_foundation\.py::test_repair_analysis_job_does_not_reuse_stale",
            r"test_timetable_repair_foundation\.py::test_repair_job_(recover_stale|retry_creates)",
            r"test_timetable_repair_foundation\.py::test_repair_worker_requeues_stale",
            r"test_planner_rebuild_crash\.py::test_(rebuild_preserves|unrelated_inserts)",
            r"test_planner_job_subprocess\.py::test_(the_command_runs|with_the_setting_off)",
            r"test_planner_job_running_cancel\.py::test_failed_(finalisation|terminal_write)",
            r"test_planner_job_running_cancel\.py::test_terminal_success_rejects_late_cancel",
            r"test_v2_async_runner\.py::test_planner_job_v2",
            r"test_pr7_async_planner\.py::.*test_(full_rebuild_deletes|submit_runs_and_succeeds)",
            r"test_programme_meeting_pattern_engines\.py::test_the_planner_job_hands",
            r"test_scheduler_snapshot\.py::test_the_generate_button_withholds",
            r"test_section_programme_storage\.py::test_a_planner_job_never_loses",
        ),
    ),
    (
        "the area is read from the contents: up to three reads more",
        (
            r"test_tw_slot_verdict\.py::test_v10_without_verdict_the_json",
            r"test_tw_room_audit\.py::test_s[12]_",
            r"test_tw_scenario_seating\.py::test_(sq1|sq5b)_",
            r"test_tw_teacher_rules_display\.py::test_previews_answer_the_recorded_oracle",
            r"test_exam_jobs_contract\.py::test_a_poll_never_loads_the_board",
        ),
    ),
    (
        "a role is no longer read from the groups: one read less",
        (r"test_staff_scope\.py::test_the_check_costs_an_account_with_a_role_no_query\[[A-Z]",),
    ),
    (
        "whose students a report holds is a filter, no longer the text of one advisor id",
        (
            r"test_staff_scope\.py::test_only_the_two_higher_roles_have_no_filter\[[^S]",
            r"test_staff_scope\.py::test_only_the_two_higher_roles_have_no_filter\[STUDENT",
            r"test_staff_scope\.py::test_every_report_is_always_told\w+\[(ADVISOR|GENERAL)",
        ),
    ),
    (
        "the pages about moving a student say who is not named by the roles, not by the "
        "programmes of the account; test_access_moves.py has the new words, by side too",
        (
            r"test_section_moves_pages\.py::test_a_head_reads_the_names_of_their_own_students",
            r"test_section_moves_pages\.py::test_a_section_with_none_of_their_students_names",
            r"test_section_moves_pages\.py::test_a_student_who_is_not_theirs_is_answered_like",
            r"test_section_moves_pages\.py::test_a_number_that_cannot_be_one_is_said_in_the",
        ),
    ),
    (
        "a general advisor without a programme has no role over anybody: the pages about "
        "moving a student are closed, no longer open and empty",
        (r"test_section_moves_pages\.py::test_a_head_without_a_programme_is_told_why",),
    ),
    (
        "a general advisor works in their own programmes; without any they see nobody",
        (
            r"test_group_availability\.py::test_a_head_of_department_still_finds_everyone",
            r"test_group_availability\.py::test_(compute|export)_endpoint_(parses|returns)",
            r"test_group_availability_browser\.py::.*test_(editing_ids|partial_coverage|tabs_and_busy)",
            r"test_advisor_principal_and_evidence\.py::test_staff_scope_never_carries",
            r"test_advisor_inbox_sidebar\.py::test_the_link_is_offered",
        ),
    ),
    (
        "a head of department works in the exam timetables of the department",
        (r"test_exam_committee_access\.py::test_existing_non_superadmin_roles.*GENERAL",),
    ),
    (
        "the graduation page shows whoever may view students their own ones",
        (r"test_admin_graduation_planning\.py::test_every_admin_graduation_route.*landing",),
    ),
    (
        "a teacher shared by departments is changed only by who covers them all",
        (r"test_instructor_department_scope\.py::test_(head_roster|shared_teacher)",),
    ),
    (
        "the settings of the whole college are the superuser's",
        (r"test_academic_settings\.py::test_settings_permissions",),
    ),
    (
        "an account that is a student's and staff's at once, or a student's without a "
        "student, opens nothing",
        (
            r"test_student_login\.py::test_unlinked_student_gets_terminal_page",
            r"test_timetable_feedback_student_views\.py::test_a_student_account_not_linked",
            r"test_timetable_request_student_views\.py::test_only_a_signed_in_student",
            r"test_planner_graduation_endpoint\.py::test_requires_the_building_advisor",
        ),
    ),
    (
        "a student's account is known by its student, not by a group: to close it, switch it off",
        (r"test_telegram_account_lifecycle\.py::test_removing_student_group",),
    ),
    (
        "an answer in the department's name is a role's, also when the person has an advisor id",
        (
            r"test_the_student_reads_their_advisor_only_\w+\[department_with_id",
            r"test_the_student_reads_your_advisor_only_\w+\[elsewhere-head_with_id",
        ),
    ),
    (
        "read once for each request: these tests ask again with the same person object",
        (r"test_timetable_request_staff\.py::test_what_a_head_of_department_began",),
    ),
    (
        "an advisor's account from before is converted first; these are not",
        (
            r"test_seed_advisors_view\.py::test_a_seed_without_new_sign_ins_needs_no_password",
            r"test_seed_advisors\.py::test_(reseed_keeps|published_advisors|a_numbered_advisor)",
            r"test_seed_advisors\.py::test_(one_run_never_gives|a_renamed_kept_account)",
        ),
    ),
    (
        "an address that is not in the table is refused; this test makes one of its own",
        (r"test_error_pages\.py::test_the_pages_open_in_the_language.*boom",),
    ),
)


def sweeps(nodeid: str) -> bool:
    """Whether this test runs through the new roles now."""
    return ON and not _OWN.search(nodeid)


def known(nodeid: str) -> str:
    """Why this test may fail with the roles on, or nothing."""
    return next(
        (why for why, patterns in KNOWN if any(re.search(one, nodeid) for one in patterns)), ""
    )


class _Anywhere(Grant):
    """Works on every timetable, also on one that names no programme."""

    def covers(self, wanted) -> bool:
        return True

    touches = covers


_EVERY_TIMETABLE = frozenset(
    ability for ability in can.ABILITIES if ability.split(".")[0] in {"timetable", "sections"}
)
_COLLEGE = pairs_of([resolver.ANY_PROGRAMME])
_resolve, _accounts = resolver.resolve, resolver.advisor_accounts
_area_of, _job_area = exam_area.area_of, targets.exam_job_area


def _from_old_group(user, scope) -> Access:
    groups = set(user.groups.values_list("name", flat=True))
    advisor_id = str(scope.advisor_id or "").strip() if scope else ""
    own = ""
    if "SUPER_ADMIN" in groups:
        role, grants = "staff", (Grant("superuser", can.ABILITIES, everything=True),)
    elif "STUDENT" in groups and scope is not None and scope.student_id is not None:
        return Access(user.pk, "student", (), "", int(scope.student_id), 0)
    elif "EXAM_COMMITTEE" in groups:
        abilities = can.BUNDLES["exam_committee"]
        role, grants = "staff", (Grant("exam_committee", abilities, college_sides=SIDES),)
    elif "GENERAL_ACADEMIC_ADVISOR" in groups:
        codes = codes_of(str(scope.departments or "").replace(";", ",")) if scope else ()
        head = Grant("head", can.BUNDLES["head"] - _EVERY_TIMETABLE, pairs=pairs_of(codes))
        every = _Anywhere("timetable_committee", _EVERY_TIMETABLE, college_sides=SIDES)
        role, grants = "staff", (head, every)
    elif "ADVISOR" in groups:
        own = advisor_id
        grants = (Grant("advisor", can.BUNDLES["advisor"], advisor_id=advisor_id),)
        role = "staff"
    else:
        return resolver.NOBODY
    return Access(user.pk, role, grants, own, None, 0)


def resolve(user) -> Access:
    found = _resolve(user)
    if found.kind or not getattr(user, "is_authenticated", False) or not user.is_active:
        return found
    scope = resolver.UserScope.objects.filter(user_id=user.pk).first()
    if scope is not None and scope.staff_account:
        return found
    return _from_old_group(user, scope)


def advisor_accounts():
    old = resolver.UserScope.objects.filter(
        user__is_active=True, user__is_superuser=False, user__groups__name="ADVISOR"
    ).exclude(
        user__groups__name__in=[
            "SUPER_ADMIN",
            "GENERAL_ACADEMIC_ADVISOR",
            "EXAM_COMMITTEE",
            "STUDENT",
        ]
    )
    ids = [*old.values_list("pk", flat=True), *_accounts().values_list("pk", flat=True)]
    return resolver.UserScope.objects.filter(pk__in=ids)


def switch_on(settings, monkeypatch) -> None:
    from core.services import exam_jobs, timetable_feedback_staff

    settings.ACCESS_ROLES_ENABLED = True
    monkeypatch.setattr(resolver, "resolve", resolve)
    monkeypatch.setattr(write_guard, "resolve", resolve)
    monkeypatch.setattr(resolver, "advisor_accounts", advisor_accounts)
    # The old tests' exam timetables and jobs seldom say for whom they are.
    monkeypatch.setattr(exam_area, "area_of", lambda result: _area_of(result) or _COLLEGE)
    for module in (targets, exam_jobs):
        monkeypatch.setattr(
            module, "exam_job_area", lambda area, run_id: _job_area(area, run_id) or _COLLEGE
        )
    monkeypatch.setattr(timetable_feedback_staff, "advisor_accounts", advisor_accounts)
