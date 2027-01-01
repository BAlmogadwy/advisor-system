from typing import Any

from django.contrib import admin, messages
from django.contrib.admin.actions import delete_selected
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import escape
from django.views.decorators.cache import never_cache

from core.auth_views import _safe_login_destination
from core.models import (
    AcademicAdvisor,
    AuditLog,
    Course,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    UserScope,
)
from core.services.programme_meeting_patterns import programme_pattern_label
from core.services.timetable_kept_teachers import keep_due
from core.services.timetable_meeting_shape import PROGRAMME_NOT_SET

#: The fields a weekly-meetings vote depends on: the course it names
#: (programme, code, name), whether it may vote (type) and the credit hours the
#: database requires of it (ck_pr_meeting_pattern_fits_credits).
VOTE_BOUND_FIELDS = ("program", "course_code", "course_name", "type", "credit_hours")
#: A count in Arabic text, in Arabic-Indic digits.
_ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def _is_arabic(request: HttpRequest) -> bool:
    return str(getattr(request, "LANGUAGE_CODE", "") or "").lower().startswith("ar")


def _holds_vote(obj: ProgrammeRequirement | None) -> bool:
    return obj is not None and (obj.meeting_pattern or PROGRAMME_NOT_SET) != PROGRAMME_NOT_SET


def _delete_selected_keeping_votes(
    modeladmin: "ProgrammeRequirementAdmin", request: HttpRequest, queryset: QuerySet[Any]
) -> Any:
    """Django's "Delete selected", minus the rows holding a weekly-meetings vote.

    Filtered before Django's own action runs, so its confirmation page, its
    admin log and its "Successfully deleted N" count only the rows it deletes.
    """
    held = queryset.exclude(meeting_pattern=PROGRAMME_NOT_SET)
    if held.exists():
        modeladmin.say_votes_kept(request, held)
        queryset = queryset.filter(meeting_pattern=PROGRAMME_NOT_SET)
        if not queryset.exists():
            return None
    return delete_selected(modeladmin, request, queryset)


@admin.register(ProgrammeRequirement)
class ProgrammeRequirementAdmin(admin.ModelAdmin):
    """A programme's study-plan rows, with its weekly-meetings votes protected.

    ``meeting_pattern`` (the programme's vote on how a 3-credit course meets
    each week) is written only by Section Planning, which previews and audits
    every change. Here it is read-only. A row holding a vote also keeps the
    fields the vote depends on, and cannot be deleted: a credit change would
    meet the database's CHECK as a server error, a rename would hand the vote
    to another course and a delete would lose it with no audit. Clearing the
    vote in Section Planning unlocks the row.

    ``max_capacity`` is not in the form: nothing reads it (``SectionLimit``).
    """

    exclude = ("max_capacity",)

    def get_readonly_fields(
        self, request: HttpRequest, obj: ProgrammeRequirement | None = None
    ) -> tuple[str, ...]:
        if _holds_vote(obj):
            return ("meeting_pattern", *VOTE_BOUND_FIELDS)
        return ("meeting_pattern",)

    def get_fieldsets(self, request: HttpRequest, obj: ProgrammeRequirement | None = None) -> Any:
        fieldsets = super().get_fieldsets(request, obj)
        if not _holds_vote(obj) or obj is None:
            return fieldsets
        arabic = _is_arabic(request)
        label = programme_pattern_label(obj.meeting_pattern, obj.credit_hours, arabic=arabic)
        if arabic:
            note = (
                f"لهذا المقرر لقاءات أسبوعية حدّدها برنامجه في تخطيط الشعب ({label}). "
                "البرنامج والرمز والاسم والنوع والساعات المعتمدة مقفلة هنا، ولا يمكن "
                "حذف الصف: امسح لقاءاته الأسبوعية في تخطيط الشعب أولاً."
            )
        else:
            note = (
                f"This course has weekly meetings set for its programme in Section Planning "
                f"({label}). Its programme, code, name, type and credit hours are locked "
                "here and the row cannot be deleted: clear its weekly meetings in Section "
                "Planning first."
            )
        # The admin prints a fieldset description unescaped, so escape it here.
        (name, options), *rest = fieldsets
        return [(name, {**options, "description": escape(note)}), *rest]

    def has_delete_permission(
        self, request: HttpRequest, obj: ProgrammeRequirement | None = None
    ) -> bool:
        if _holds_vote(obj):
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request: HttpRequest) -> dict[str, Any]:
        # Django has already kept "Delete selected" only for users allowed to
        # delete; this swaps in the version that leaves votes alone.
        actions = super().get_actions(request)
        if "delete_selected" in actions:
            _func, name, description = actions["delete_selected"]
            actions["delete_selected"] = (_delete_selected_keeping_votes, name, description)
        return actions

    def save_model(self, request: HttpRequest, obj: Any, form: Any, change: Any) -> None:
        keep_due()
        super().save_model(request, obj, form, change)

    def delete_model(self, request: HttpRequest, obj: Any) -> None:
        keep_due()
        super().delete_model(request, obj)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[Any]) -> None:
        # The bulk action already leaves these rows out; this covers a vote set
        # between its confirmation and the delete, and any other caller.
        held = queryset.exclude(meeting_pattern=PROGRAMME_NOT_SET)
        if held.exists():
            self.say_votes_kept(request, held)
            queryset = queryset.filter(meeting_pattern=PROGRAMME_NOT_SET)
        keep_due()
        super().delete_queryset(request, queryset)

    def say_votes_kept(self, request: HttpRequest, held: QuerySet[Any]) -> None:
        rows = [
            f"{program} {code}"
            for program, code in held.order_by("program", "course_code").values_list(
                "program", "course_code"
            )
        ]
        if _is_arabic(request):
            text = (
                f"لم يُحذف {str(len(rows)).translate(_ARABIC_DIGITS)} من الصفوف لأن لها "
                "لقاءات أسبوعية محددة في تخطيط الشعب: "
                f"{'، '.join(rows)}. امسح لقاءاتها الأسبوعية هناك أولاً."
            )
        else:
            text = (
                f"Kept {len(rows)} row(s) that have weekly meetings set in Section Planning: "
                f"{', '.join(rows)}. Clear their weekly meetings there first."
            )
        self.message_user(request, text, messages.WARNING)


@admin.register(AcademicAdvisor, UserScope)
class OnlyShown(admin.ModelAdmin):
    """An advisor's record, and the number that links an account to it.

    Who somebody is comes from the list of people. A change here would go past that list, the
    roles and the audit trail, so there is none: no new row, no change, no delete, and so no
    delete of an account that has a row here.
    """

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def get_fieldsets(self, request: HttpRequest, obj: Any = None) -> Any:
        if _is_arabic(request):
            note = "للعرض فقط. التغيير من صفحة «الحسابات والأدوار» أو «إدارة المرشدين»."
        else:
            note = "Only shown. Change it under People and Roles or Advisor Admin."
        (name, options), *rest = super().get_fieldsets(request, obj)
        return [(name, {**options, "description": note}), *rest]


@admin.register(TermSection)
class TermSectionAdmin(admin.ModelAdmin):
    """The real sections of two terms carry one label: the list says of which term each is."""

    list_display = ("course_key", "section", "academic_year", "term", "scenario")
    list_filter = ("academic_year", "term")
    search_fields = ("course_key", "section")


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    """Who advises a student is what the university's portal says: shown, never changed here."""

    readonly_fields = ("advisor_id",)


admin.site.register(Course)
admin.site.register(StudentCourse)
admin.site.register(Prerequisite)
admin.site.register(TermSectionMeeting)
admin.site.register(StudentTermSection)
admin.site.register(AuditLog)


@never_cache
def _sign_in_on_the_login_page(request: HttpRequest) -> HttpResponse:
    """``/admin/login/`` never looks at a password: ``/login/`` does, with its limits."""
    destination = _safe_login_destination(request) or reverse("admin:index")
    if admin.site.has_permission(request):
        return redirect(destination)
    if request.user.is_authenticated:
        # Not to /login/: it sends whoever is signed in back to the destination.
        return redirect("dashboard")
    return redirect(reverse("login", query={"next": destination}))


def _change_password_on_the_profile_page(request: HttpRequest) -> HttpResponse:
    """The profile page asks for the current password, with the same limits."""
    return redirect("profile_page")


admin.site.login = _sign_in_on_the_login_page  # type: ignore[method-assign, assignment]
admin.site.password_change = _change_password_on_the_profile_page  # type: ignore[method-assign, assignment]
