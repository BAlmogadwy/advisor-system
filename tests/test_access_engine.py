"""Who may do what, and where: the cases written by hand from the agreed plan.

They state what a person of each role may do, not what the catalogue says: if the
catalogue is changed by mistake, these turn red.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core.management.sql import emit_post_migrate_signal
from django.db import IntegrityError, transaction
from django.test import RequestFactory

from core.models import (
    AccessLock,
    Department,
    ExamRunArea,
    ExamTimetableRun,
    Programme,
    RoleArea,
    RoleAssignment,
    Student,
    UserScope,
)
from core.services.access import catalogue as can
from core.services.access import targets, writer
from core.services.access.resolver import pairs_of, resolve, today
from core.services.access.structure import after_migrate
from core.services.access.writer import RoleChangeRefused
from tests.access_kit import (
    ACTOR,
    college,
    department,
    exam_run,
    keep_superuser,
    person,
    programme,
    role,
    student,
    timetable,
)

pytestmark = pytest.mark.django_db

CS_MEN = pairs_of(["CS", "CS2"], "M")
CS_BOTH = pairs_of(["CS", "CS2"])
IS_MEN = pairs_of(["IS", "IS2"], "M")


# ── Each role, in the words of the plan ──────────────────────────

#: role: (may change, may only view, may do neither). One department, both sides.
PLAN = {
    "general_advisor": (
        {can.STUDENTS_ADVISE, can.REQUESTS_ANSWER},
        {
            can.STUDENTS_VIEW,
            can.REQUESTS_VIEW,
            can.REPORTS_VIEW,
            can.SECTIONS_VIEW,
            can.TIMETABLE_VIEW,
            can.TIMETABLE_EXPORT,
            can.TIMETABLE_STUDENTS,
            can.TEACHERS_VIEW,
            can.ELECTIVES_VIEW,
        },
    ),
    "timetable_committee": (
        {can.SECTIONS_EDIT, can.TIMETABLE_EDIT, can.TEACHERS_ASSIGN},
        {
            can.SECTIONS_VIEW,
            can.TIMETABLE_VIEW,
            can.TIMETABLE_EXPORT,
            can.TIMETABLE_STUDENTS,
            can.TEACHERS_VIEW,
            can.ELECTIVES_VIEW,
        },
    ),
    "exam_committee": ({can.EXAMS_EDIT}, {can.EXAMS_VIEW, can.EXAMS_ROSTERS}),
    "training_committee": ({can.TRAINING_HANDLE}, {can.TRAINING_VIEW}),
    "head": (
        {
            can.STUDENTS_ADVISE,
            can.REQUESTS_ANSWER,
            can.SECTIONS_EDIT,
            can.TIMETABLE_EDIT,
            can.TEACHERS_ASSIGN,
            can.TEACHERS_EDIT,
            can.ELECTIVES_EDIT,
            can.EXAMS_EDIT,
            can.EXAMS_DELETE,
            can.EXTENSIONS_SWITCH,
            can.LETTERS_SIGN,
            can.TRAINING_HANDLE,
            can.TRAINING_DECIDE,
            can.TRAINING_SETTINGS,
        },
        {
            can.STUDENTS_VIEW,
            can.REQUESTS_VIEW,
            can.REPORTS_VIEW,
            can.SECTIONS_VIEW,
            can.TIMETABLE_VIEW,
            can.TIMETABLE_EXPORT,
            can.TIMETABLE_STUDENTS,
            can.TEACHERS_VIEW,
            can.ELECTIVES_VIEW,
            can.EXAMS_VIEW,
            can.EXAMS_ROSTERS,
            can.EXTENSIONS_VIEW,
            can.TRAINING_VIEW,
        },
    ),
    "vice_dean": (
        {can.EXTENSIONS_SWITCH},
        {
            can.STUDENTS_VIEW,
            can.REQUESTS_VIEW,
            can.REPORTS_VIEW,
            can.SECTIONS_VIEW,
            can.TIMETABLE_VIEW,
            can.TIMETABLE_EXPORT,
            can.TIMETABLE_STUDENTS,
            can.TEACHERS_VIEW,
            can.ELECTIVES_VIEW,
            can.EXAMS_VIEW,
            can.EXAMS_ROSTERS,
            can.EXTENSIONS_VIEW,
            can.TRAINING_VIEW,
        },
    ),
}
SUPERUSER_ONLY = {
    can.SETTINGS_COLLEGE,
    can.DATA_IMPORT,
    can.DATABASE,
    can.USERS_MANAGE,
    can.AUDIT_VIEW,
}


@pytest.mark.parametrize("name", sorted(PLAN))
def test_a_department_role_does_what_the_plan_says_and_nothing_else(name):
    changes, views = PLAN[name]
    access = resolve(person("someone", role(name, department("CS"))))
    assert {ability for ability in can.ABILITIES if access.has(ability)} == changes | views
    for ability in changes | views:
        assert access.covers(ability, CS_BOTH), ability
        assert not access.covers(ability, IS_MEN), ability
        assert not access.touches(ability, IS_MEN), ability
        assert not access.covers(ability, CS_BOTH | IS_MEN), ability


def test_only_a_superuser_has_the_college_wide_tools():
    everyone = [role(name, college()) for name in PLAN] + [role("advisor")]
    access = resolve(person("holds-everything-else", *everyone))
    assert not any(access.has(ability) for ability in SUPERUSER_ONLY)
    superuser = resolve(person("second-superuser", role("superuser")))
    assert all(superuser.covers(ability, CS_BOTH | IS_MEN) for ability in can.ABILITIES)


def test_an_advisor_reaches_their_own_students_only():
    mine = student(1, "CS", "M", advisor_id="A1")
    other = student(2, "CS", "M", advisor_id="A2")
    nobodys = student(3, "CS", "M", advisor_id="")
    access = resolve(person("advisor", role("advisor"), advisor_id="A1"))
    seen = Student.objects.filter(access.students(can.STUDENTS_VIEW))
    assert [row.pk for row in seen] == [mine.pk]
    rows = {pk: Student.objects.filter(pk=pk).values().get() for pk in (1, 2, 3)}
    assert access.covers_student(can.STUDENTS_VIEW, rows[mine.pk])
    assert not access.covers_student(can.STUDENTS_VIEW, rows[other.pk])
    assert not access.covers_student(can.STUDENTS_VIEW, rows[nobodys.pk])
    assert not access.has(can.TIMETABLE_VIEW) and not access.has(can.EXAMS_VIEW)


def test_an_advisor_without_a_link_reaches_nobody():
    student(1, advisor_id="")
    access = resolve(person("unlinked", role("advisor")))
    assert not Student.objects.filter(access.students(can.STUDENTS_VIEW)).exists()
    assert not access.covers_student(
        can.STUDENTS_VIEW, {"program": "CS", "section": "M", "advisor_id": ""}
    )


# ── R1, R2: abilities add up, areas do not mix ───────────────────


def test_two_roles_add_up_and_their_areas_do_not_mix():
    access = resolve(
        person(
            "two-roles",
            role("timetable_committee", department("CS")),
            role("exam_committee", department("IS")),
        )
    )
    assert access.covers(can.TIMETABLE_EDIT, CS_MEN) and access.covers(can.EXAMS_EDIT, IS_MEN)
    assert not access.covers(can.TIMETABLE_EDIT, IS_MEN)
    assert not access.covers(can.EXAMS_EDIT, CS_MEN)


def test_cs_men_and_is_women_do_not_make_cs_women():
    access = resolve(
        person("pairs", role("timetable_committee", department("CS", "M"), department("IS", "F")))
    )
    assert access.covers(can.TIMETABLE_EDIT, pairs_of(["CS"], "M"))
    assert access.covers(can.TIMETABLE_EDIT, pairs_of(["IS"], "F"))
    assert not access.touches(can.TIMETABLE_EDIT, pairs_of(["CS"], "F"))
    assert not access.touches(can.TIMETABLE_EDIT, pairs_of(["IS"], "M"))
    student(1, "CS", "M")
    student(2, "CS", "F")
    student(3, "IS", "M")
    student(4, "IS", "F")
    seen = Student.objects.filter(access.students(can.TIMETABLE_STUDENTS))
    assert sorted(row.pk for row in seen) == [1, 4]


def test_two_roles_never_join_to_cover_one_timetable():
    """Head of CS men, timetable committee of CS women: neither may change both."""
    access = resolve(
        person(
            "halves",
            role("head", department("CS", "M")),
            role("timetable_committee", department("CS", "F")),
        )
    )
    assert access.covers(can.TIMETABLE_EDIT, pairs_of(["CS"], "M"))
    assert access.covers(can.TIMETABLE_EDIT, pairs_of(["CS"], "F"))
    assert not access.covers(can.TIMETABLE_EDIT, pairs_of(["CS"]))


def test_a_side_nobody_knows_needs_both_sides():
    men = resolve(person("men", role("head", department("CS", "M"))))
    both = resolve(person("both", role("head", department("CS"))))
    assert not men.covers(can.ELECTIVES_EDIT, pairs_of(["CS"], ""))
    assert men.touches(can.ELECTIVES_EDIT, pairs_of(["CS"], ""))
    assert both.covers(can.ELECTIVES_EDIT, pairs_of(["CS"], ""))


def test_whole_college_men_is_not_whole_college():
    access = resolve(person("college-men", role("exam_committee", college("M"))))
    assert access.covers(can.EXAMS_EDIT, frozenset({("*", "M"), ("CS", "M")}))
    assert not access.covers(can.EXAMS_EDIT, frozenset({("*", "M"), ("*", "F")}))
    assert access.programmes(can.EXAMS_EDIT) is None
    assert access.programmes(can.EXAMS_EDIT, both_sides=True) == frozenset()


def test_a_programme_role_is_narrower_than_its_department():
    access = resolve(person("one-plan", role("general_advisor", programme("CS2"))))
    assert access.covers(can.STUDENTS_VIEW, pairs_of(["CS2"]))
    assert not access.touches(can.STUDENTS_VIEW, pairs_of(["CS"]))


def test_a_department_role_reads_at_most_two_queries(django_assert_num_queries):
    user = person("quick", role("head", department("AIDS"), department("CS", "M")))
    with django_assert_num_queries(1):
        access = resolve(user)
    assert access.programmes(can.TIMETABLE_VIEW) == {"AI", "AI2", "DS", "DS2", "CS", "CS2"}


# ── R9: dates ────────────────────────────────────────────────────


def test_the_last_day_counts_and_the_day_after_does_not():
    user = person("ends-today", role("head", department("CS"), ends_on=today()))
    assert resolve(user).covers(can.TIMETABLE_EDIT, CS_MEN)
    RoleAssignment.objects.filter(user=user).update(ends_on=today() - timedelta(days=1))
    assert resolve(user).grants == () and resolve(user).kind == ""


def test_the_day_is_riyadhs(monkeypatch):
    from datetime import UTC, datetime

    from django.utils import timezone

    # 22:30 UTC on the last day is already the next day in Riyadh.
    monkeypatch.setattr(timezone, "now", lambda: datetime(2027, 1, 10, 22, 30, tzinfo=UTC))
    assert today().isoformat() == "2027-01-11"


def test_a_switched_off_account_has_nothing():
    user = person("left", role("head", department("CS")))
    writer.set_active(ACTOR, user.pk, False)
    assert resolve(User.objects.get(pk=user.pk)).grants == ()


# ── R4: the area of a thing comes from its contents ──────────────


def test_a_timetable_covers_its_programmes_and_its_side():
    keep_superuser()
    one = timetable("CS men", ["CS", "CS2"], "M")
    assert targets.scenario_areas([one.pk])[one.pk] == CS_MEN


@pytest.mark.parametrize(
    ("programs", "gender", "boards"),
    [
        ([], "M", ["CS"]),  # no programmes
        (["CS"], "", ["CS"]),  # no side
        (["CS"], "M", ["CS,IS"]),  # a board names a programme the label does not
        (["CS", "IS"], "M", ["CS,IS"]),  # two departments
        (["CS", "XX"], "M", ["CS"]),  # a programme nobody knows
        (["XX"], "M", ["XX"]),  # nothing but one
    ],
)
def test_a_timetable_that_cannot_say_is_the_superusers(programs, gender, boards):
    one = timetable("unclear", programs, gender, boards=boards)
    everywhere = resolve(person("whole-college", role("timetable_committee", college())))
    area = targets.scenario_areas([one.pk])[one.pk]
    assert area == frozenset()
    assert not everywhere.covers(can.TIMETABLE_VIEW, area)
    assert resolve(keep_superuser()).covers(can.TIMETABLE_EDIT, area)


def test_two_timetables_at_once_are_nobodys_while_one_of_them_cannot_say():
    """A request that names both: the clear one does not speak for the unclear one."""
    clear, unclear = timetable("CS men", ["CS"], "M"), timetable("unclear", ["CS"], "")

    def area_of(**names: int) -> frozenset:
        body = json.dumps(names)
        request = RequestFactory().post("/", body, content_type="application/json")
        return targets.in_body(request, {}).pairs

    assert area_of(scenario_id=clear.pk) == pairs_of(["CS"], "M")
    assert area_of(scenario_id=clear.pk, board_id=unclear.boards.get().pk) == frozenset()


def test_an_exam_run_keeps_its_programmes_and_sides_as_pairs():
    whole = exam_run("college", [], [])
    part = exam_run("CS men", ["CS", "CS2"], ["M"])
    broken = ExamTimetableRun.objects.create(label="old", result_json="{}")
    assert targets.exam_run_area(whole.pk) == {("*", "M"), ("*", "F")}
    assert targets.exam_run_area(part.pk) == CS_MEN
    assert targets.exam_run_area(broken.pk) == frozenset()
    committee = resolve(person("cs-exams", role("exam_committee", department("CS"))))
    assert committee.covers(can.EXAMS_EDIT, targets.exam_run_area(part.pk))
    assert not committee.covers(can.EXAMS_EDIT, targets.exam_run_area(whole.pk))
    assert committee.touches(can.EXAMS_VIEW, targets.exam_run_area(whole.pk))
    assert not committee.touches(can.EXAMS_VIEW, targets.exam_run_area(broken.pk))


# ── The one writer ───────────────────────────────────────────────


def _roles(user) -> list[str]:
    return [spec.words() for spec in writer.specs_of(user.pk)]


def test_an_edit_ends_the_old_role_and_keeps_its_areas_in_the_history():
    user = person("history", role("head", department("CS")))
    before = UserScope.objects.get(user=user).access_version
    writer.set_roles(ACTOR, user.pk, [role("head", department("IS", "F"))])
    assert _roles(user) == ["head [IS:F]"]
    ended = RoleAssignment.objects.get(user=user, ended_at__isnull=False)
    assert ended.ended_by_username == "tests"
    assert [area.department.code for area in ended.areas.all()] == ["CS"]
    assert UserScope.objects.get(user=user).access_version == before + 1


def test_saving_the_same_roles_changes_nothing():
    user = person("same", role("head", department("CS")))
    version = UserScope.objects.get(user=user).access_version
    change = writer.set_roles(ACTOR, user.pk, [role("head", department("CS"))])
    assert not change.changed
    assert RoleAssignment.objects.filter(user=user).count() == 1
    assert UserScope.objects.get(user=user).access_version == version


def test_a_stale_edit_is_refused():
    user = person("stale", role("head", department("CS")))
    seen = UserScope.objects.get(user=user).access_version
    writer.set_roles(ACTOR, user.pk, [role("head", department("IS"))], expected_version=seen)
    with pytest.raises(RoleChangeRefused) as refused:
        writer.set_roles(ACTOR, user.pk, [], expected_version=seen)
    assert refused.value.code == "CHANGED_MEANWHILE"
    assert _roles(user) == ["head [IS]"]


@pytest.mark.parametrize(
    ("specs", "code"),
    [
        ([role("head")], "AREA_MISSING"),
        ([role("dean", college())], "ROLE_UNKNOWN"),
        ([role("head", department("XX"))], "AREA_UNKNOWN"),
        ([role("head", department("CS", "X"))], "AREA_UNKNOWN"),
        ([role("head", department("CS")), role("head", department("IS"))], "ROLE_TWICE"),
        ([role("head", department("CS"), ends_on=today() - timedelta(days=1))], "ENDS_IN_PAST"),
    ],
)
def test_an_impossible_role_is_refused_and_nothing_changes(specs, code):
    user = person("kept", role("vice_dean", college()))
    with pytest.raises(RoleChangeRefused) as refused:
        writer.set_roles(ACTOR, user.pk, specs)
    assert refused.value.code == code
    assert _roles(user) == ["vice_dean [college]"]


def test_a_student_never_gets_a_staff_role():
    keep_superuser()
    user = User.objects.create_user(username="s1")
    UserScope.objects.create(user=user, student_id=4500001)
    with pytest.raises(RoleChangeRefused) as refused:
        writer.set_roles(ACTOR, user.pk, [role("advisor")])
    assert refused.value.code == "STUDENT_ACCOUNT"
    assert not RoleAssignment.objects.filter(user=user).exists()


def test_the_database_itself_keeps_students_and_staff_apart():
    user = person("staff", role("advisor"))
    with pytest.raises(IntegrityError), transaction.atomic():
        UserScope.objects.filter(user=user).update(student_id=4500001)


def test_rows_the_writer_never_makes_open_nothing():
    """Put into the database by hand: a role on an account that is not marked as staff,
    and an area on the role that has only a person's own students."""
    unmarked = person("unmarked", role("head", department("CS")))
    UserScope.objects.filter(user=unmarked).update(staff_account=False)
    assert (resolve(unmarked).kind, resolve(unmarked).grants) == ("", ())

    advisor = person("advisor", role("advisor"), advisor_id="77")
    RoleArea.objects.create(
        assignment=RoleAssignment.objects.get(user=advisor),
        kind="programme",
        programme=Programme.objects.get(code="CS"),
    )
    assert resolve(advisor).programmes(can.STUDENTS_VIEW) == frozenset()


def test_the_database_refuses_an_area_of_the_wrong_shape():
    user = person("shape", role("head", department("CS")))
    assignment = RoleAssignment.objects.get(user=user)
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleArea.objects.create(assignment=assignment, kind="college", department_id=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleArea.objects.create(assignment=assignment, kind="programme")


# ── Emptied tables ───────────────────────────────────────────────


def test_departments_and_locks_come_back_after_the_tables_were_emptied():
    """As a flush and the import of a release do: without them nobody could get a role."""
    Department.objects.filter(code="CS").update(name="Computing")
    kept = Department.objects.get(code="CS")
    Programme.objects.all().delete()
    Department.objects.exclude(pk=kept.pk).delete()
    AccessLock.objects.all().delete()

    emit_post_migrate_signal(verbosity=0, interactive=False, db="default")

    assert (Department.objects.count(), Programme.objects.count()) == (5, 12)
    assert Department.objects.get(pk=kept.pk).name == "Computing"
    user = User.objects.create_user(username="later")
    writer.set_roles(writer.SERVER, user.pk, [role("head", department("CS"))])
    assert resolve(User.objects.get(pk=user.pk)).covers(can.STUDENTS_VIEW, {("CS", "M")})


def test_nothing_is_added_before_these_tables_exist():
    class Older:
        def get_model(self, app: str, name: str):
            raise LookupError(name)

    after_migrate(apps=Older())


# ── R11: one superuser always stays ──────────────────────────────


def _only_superuser() -> User:
    from core.services.access.structure import ensure_structure

    ensure_structure()
    user = User.objects.create_user(username="only")
    writer.restore_superuser(user.pk)
    return User.objects.get(pk=user.pk)


@pytest.mark.parametrize("change", ["end", "date", "off", "delete"])
def test_the_last_superuser_cannot_be_lost(change):
    only = _only_superuser()
    with pytest.raises(RoleChangeRefused) as refused:
        if change == "end":
            writer.set_roles(ACTOR, only.pk, [role("advisor")])
        elif change == "date":
            writer.set_roles(ACTOR, only.pk, [role("superuser", ends_on=today())])
        elif change == "off":
            writer.set_active(ACTOR, only.pk, False)
        else:
            writer.delete_account(ACTOR, only.pk)
    assert refused.value.code == "LAST_SUPERUSER"
    kept = User.objects.get(username="only")
    assert kept.is_active and resolve(kept).is_superuser


@pytest.mark.parametrize("wanted", [[], [role("superuser", ends_on=today())]])
def test_the_preview_already_says_that_the_last_superuser_stays(wanted):
    only = _only_superuser()
    with pytest.raises(RoleChangeRefused) as refused:
        writer.review(only.pk, wanted)
    assert refused.value.code == "LAST_SUPERUSER"
    person_beside(only)
    assert writer.review(only.pk, wanted).needs_password


def test_a_site_without_a_superuser_still_gives_other_people_their_roles():
    """Nothing is lost there; the way back is the server command."""
    from core.services.access.structure import ensure_structure

    ensure_structure()
    user, until = User.objects.create_user(username="advisor"), role("superuser", ends_on=today())
    for wanted in ([role("advisor")], [until]):
        assert writer.review(user.pk, wanted).after
        writer.set_roles(writer.SERVER, user.pk, wanted, advisor_id="77")
        assert not writer.permanent_superusers()
        assert resolve(User.objects.get(pk=user.pk)).has(can.STUDENTS_VIEW)


def test_two_superusers_cannot_remove_each_other():
    first = _only_superuser()
    second = person_beside(first)
    writer.set_roles(ACTOR, first.pk, [])
    with pytest.raises(RoleChangeRefused):
        writer.set_roles(ACTOR, second.pk, [])


def person_beside(first: User) -> User:
    second = User.objects.create_user(username="second")
    writer.set_roles(ACTOR, second.pk, [role("superuser")])
    return second


# ── A programme moved to another department ──────────────────────


def test_moving_a_programme_moves_the_access_with_it():
    cs, is_head = (
        person("cs-head", role("head", department("CS"))),
        person("is-head", role("head", department("IS"))),
    )
    old = timetable("CS2 women", ["CS2"], "F")
    affected = writer.move_programme(ACTOR, "CS2", "IS")
    assert affected == ["cs-head", "is-head"]
    area = targets.scenario_areas([old.pk])[old.pk]
    assert not resolve(cs).covers(can.TIMETABLE_VIEW, area)
    assert resolve(is_head).covers(can.TIMETABLE_EDIT, area)


def test_every_new_run_has_its_area_and_it_follows_the_contents():
    run = exam_run("one", ["IS"], ["F"])
    assert set(ExamRunArea.objects.values_list("run_id", "programme", "side")) == {
        (run.pk, "IS", "F")
    }
    run.result_json = '{"enrollment_scope": {"programs": ["CS"], "sections": ["M"]}}'
    run.save(update_fields=["result_json"])
    assert targets.exam_run_area(run.pk) == {("CS", "M")}
