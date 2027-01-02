import uuid
from typing import Any

from django.conf import settings
from django.db import models, transaction
from django.db.models import F
from django.db.models.functions import Cast, Concat, Lower, Now, Trim, Upper
from django.utils import timezone


def _term_of_real_rows_only() -> models.Q:
    """A real section, or the teacher link of one, names its term; a timetable's own does not."""
    return models.Q(scenario__isnull=True, term__in=("1", "2", "3")) & ~models.Q(
        academic_year=""
    ) | models.Q(scenario__isnull=False, academic_year="", term="")


class AcademicSettings(models.Model):
    """One installation-wide planning term and current term, shared by all workers."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    academic_year = models.PositiveSmallIntegerField(default=1448)
    term = models.PositiveSmallIntegerField(default=1)
    current_year = models.PositiveSmallIntegerField(default=1448)
    current_term = models.PositiveSmallIntegerField(default=1)
    #: The last day to change registration, and the term it is for, as "1448/2". Of any other
    #: term it says nothing (core.services.registration_day).
    registration_last_day = models.DateField(null=True, blank=True)
    registration_last_day_term = models.CharField(
        max_length=8, blank=True, default="", db_default=""
    )

    class Meta:
        db_table = "academic_settings"
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="academic_settings_singleton"),
            models.CheckConstraint(
                condition=models.Q(
                    academic_year__range=(1400, 1600), current_year__range=(1400, 1600)
                ),
                name="academic_settings_valid_years",
            ),
            models.CheckConstraint(
                condition=models.Q(term__lte=3, current_term__lte=3),
                name="academic_settings_valid_terms",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    registration_last_day__isnull=True, registration_last_day_term=""
                )
                | (
                    models.Q(registration_last_day__isnull=False)
                    & ~models.Q(registration_last_day_term="")
                ),
                name="academic_settings_day_has_term",
            ),
        ]

    def __str__(self) -> str:
        return f"Academic settings (planning {self.academic_year}/{self.term})"


class Student(models.Model):
    student_id = models.IntegerField(primary_key=True)
    registration_no = models.TextField(blank=True, default="")
    name = models.TextField(blank=True, default="")
    nationality = models.TextField(blank=True, default="")
    status = models.TextField(blank=True, default="")
    gpa = models.FloatField(null=True, blank=True)
    total_registered_credits = models.IntegerField(null=True, default=0)
    total_earned_credits = models.IntegerField(null=True, default=0)
    current_registered_credits = models.IntegerField(null=True, default=0)
    program = models.TextField(null=True, blank=True)  # noqa: DJ001
    section = models.TextField(blank=True, default="")
    advisor_id = models.TextField(blank=True, default="")
    # When the study plan and the timetable were last read from the portal, on whichever computer.
    # A transfer between the local copy and the live site never puts an older reading in the place
    # of a newer one (student_delta, timetable_delta, import_release_seed). NULL: never noted.
    portal_read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "students"
        indexes = [
            models.Index(fields=["program"], name="idx_students_program"),
            models.Index(fields=["advisor_id"], name="idx_students_advisor_id"),
            models.Index(fields=["section"], name="idx_students_section"),
        ]

    def __str__(self) -> str:
        return f"Student({self.student_id})"


class Course(models.Model):
    course_id = models.AutoField(primary_key=True)
    course_code = models.TextField(unique=True)
    department = models.TextField(blank=True, default="")
    description = models.TextField(blank=True, default="")
    credit_hours = models.IntegerField(null=True, default=0)
    is_external = models.BooleanField(default=False)

    class Meta:
        db_table = "courses"

    def __str__(self) -> str:
        return self.course_code


class StudentCourse(models.Model):
    class Status(models.TextChoices):
        PASSED = "passed", "Passed"
        STUDYING = "studying", "Studying"
        FAILED = "failed", "Failed"
        NOT_TAKEN = "not_taken", "Not taken"

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name="student_courses",
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="student_courses",
    )
    programme_term = models.IntegerField(null=True, blank=True)
    status = models.TextField(choices=Status.choices, default=Status.NOT_TAKEN)
    grade = models.TextField(blank=True, default="")
    mark = models.FloatField(null=True, blank=True)
    actual_term = models.TextField(blank=True, default="")

    class Meta:
        db_table = "student_courses"
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course"],
                name="uq_student_courses_student_course",
            ),
        ]
        indexes = [
            models.Index(fields=["student", "status"], name="idx_sc_student_status"),
            models.Index(fields=["course", "status"], name="idx_sc_course_status"),
        ]

    def __str__(self) -> str:
        return f"SC({self.student_id}->{self.course_id})"


class ProgrammeRequirement(models.Model):
    program = models.TextField()
    course_code = models.TextField()
    course_name = models.TextField(blank=True, default="")
    type = models.TextField(blank=True, default="")
    programme_term = models.IntegerField(null=True, blank=True)
    credit_hours = models.IntegerField(null=True, blank=True)
    is_online = models.BooleanField(default=False)
    # The one limit for men and women together, before each side had its own (``SectionLimit``,
    # ADR-036). Nothing reads or writes it any more; it goes with the release after that one.
    max_capacity = models.IntegerField(null=True, blank=True)
    # The programme's vote on how this course meets each week (owner,
    # 2026-11-10: set per programme, both campuses alike): "" not set (the
    # programme abstains), "standard" (the credit hours' pattern, chosen) or
    # "2x100". A new scenario copies the programmes' agreed value into its
    # budget (core/services/timetable_meeting_shape.py). Written only through
    # Section Planning's audited editor; the importers keep it (db_admin_ops).
    meeting_pattern = models.CharField(max_length=16, blank=True, default="", db_default="")

    class Meta:
        db_table = "programme_requirements"
        constraints = [
            models.UniqueConstraint(
                fields=["program", "course_code"],
                name="uq_programme_requirements_program_code",
            ),
            # A vote exists only where the choice does: a 3-credit course. NULL
            # credit hours would make `credit_hours = 3` UNKNOWN, which a CHECK
            # accepts, hence the explicit IS NOT NULL.
            models.CheckConstraint(
                condition=models.Q(meeting_pattern="")
                | models.Q(
                    meeting_pattern__in=["standard", "2x100"],
                    credit_hours__isnull=False,
                    credit_hours=3,
                ),
                name="ck_pr_meeting_pattern_fits_credits",
                violation_error_message=(
                    "Weekly meetings can be set only for a 3-credit course; clear them "
                    "in Section Planning before changing this row's credit hours."
                ),
            ),
        ]
        indexes = [
            models.Index(fields=["program"], name="idx_pr_program"),
            models.Index(fields=["program", "programme_term"], name="idx_pr_program_term"),
        ]

    def __str__(self) -> str:
        return f"Req({self.program}/{self.course_code})"


class SectionLimit(models.Model):
    """The most students a section of a course may have: what a programme says for one side.

    AI plans CS211 with 30 men a section and with 35 women. Without a row the size follows from
    the kind of course and its hours. Read and written only by ``core.services.section_limits``,
    where every reader names the side.
    """

    #: The programme and the code as the study plan has them, or the code of an elective that
    #: fills one of the plan's slots.
    programme = models.TextField()
    course_code = models.TextField()
    #: The students it is for.
    side = models.CharField(max_length=1, choices=[("M", "Men"), ("F", "Women")])
    max_students = models.PositiveSmallIntegerField()

    class Meta:
        db_table = "section_limits"
        constraints = [
            models.UniqueConstraint(
                fields=["programme", "course_code", "side"], name="uq_section_limit"
            ),
            models.CheckConstraint(
                condition=models.Q(side__in=["M", "F"]), name="ck_section_limit_side"
            ),
            models.CheckConstraint(
                condition=models.Q(max_students__gte=1, max_students__lte=500),
                name="ck_section_limit_1_to_500",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.programme} {self.course_code} {self.side}: {self.max_students}"


class Prerequisite(models.Model):
    program = models.TextField()
    course_code = models.TextField()
    prerequisite_course_code = models.TextField()

    class Meta:
        db_table = "prerequisites"
        constraints = [
            models.UniqueConstraint(
                fields=["program", "course_code", "prerequisite_course_code"],
                name="uq_prerequisites_program_course_prereq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["program", "course_code"],
                name="idx_prereq_program_code",
            ),
            models.Index(
                fields=["prerequisite_course_code", "program"],
                name="idx_prereq_prereq_program",
            ),
        ]

    def __str__(self) -> str:
        return f"Prereq({self.course_code}->{self.prerequisite_course_code})"


class ExamCapacityField(models.IntegerField):
    """A room's exam seats: a room written without them starts at its ``capacity``.

    ``None`` stands for "not given" until the row is written. Every write the
    ORM makes asks the field for its value through ``pre_save`` - ``save()``,
    ``create()``, ``update_or_create()`` and ``bulk_create()`` alike - and
    ``None`` becomes the room's capacity there, as migration 0072 started every
    room that existed then. A given value is kept as given, 0 included: 0 is a
    room no exam seats anyone in. Rows loaded raw (a fixture, the release seed)
    keep the value they carry.
    """

    def pre_save(self, model_instance: models.Model, add: bool) -> Any:
        value = getattr(model_instance, self.attname)
        if value is None:
            value = model_instance.capacity  # type: ignore[attr-defined]
            setattr(model_instance, self.attname, value)
        return value


class Room(models.Model):
    """Department room inventory."""

    SECTION_MALE = "M"
    SECTION_FEMALE = "F"
    SECTION_CHOICES = [
        (SECTION_MALE, "Male"),
        (SECTION_FEMALE, "Female"),
    ]

    room_code = models.TextField()
    wing = models.TextField(blank=True, default="")
    building = models.TextField(blank=True, default="")
    floor = models.IntegerField(null=True, blank=True)
    room_type = models.TextField(blank=True, default="lecture")
    # Seats for teaching: lecture timetabling, the planner and section sizing.
    capacity = models.IntegerField(default=0)
    # Seats for an exam sitting: every exam path seats by this, never by
    # ``capacity`` (``core.services.exam_room_inventory``). Not given, it
    # starts at ``capacity`` (ExamCapacityField).
    exam_capacity = ExamCapacityField(default=None, blank=True)
    department = models.TextField(blank=True, default="")
    section = models.CharField(max_length=1, choices=SECTION_CHOICES, default=SECTION_MALE)

    class Meta:
        db_table = "rooms"
        indexes = [
            models.Index(fields=["department"], name="idx_room_department"),
            models.Index(fields=["section"], name="idx_room_section"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["room_code", "section"],
                name="uniq_room_code_section",
            ),
        ]

    def __str__(self) -> str:
        return f"Room({self.room_code}/{self.department}/{self.capacity})"


class ElectiveCourse(models.Model):
    """Permanent catalogue of elective courses offered by a department.

    Each row represents one real course (e.g. AI461 "Data Mining") that can
    fill an elective placeholder slot (AI1, AI2) in the degree plan.
    """

    course_code = models.TextField()
    course_name = models.TextField()
    programme = models.TextField()
    category = models.TextField(blank=True, default="")
    credit_hours = models.IntegerField(default=3)
    prerequisites_csv = models.TextField(blank=True, default="")

    class Meta:
        db_table = "elective_courses"
        constraints = [
            models.UniqueConstraint(
                fields=["programme", "course_code"],
                name="uq_elective_programme_code",
            ),
        ]
        indexes = [
            models.Index(fields=["programme"], name="idx_elective_programme"),
        ]

    def __str__(self) -> str:
        return f"Elective({self.programme}/{self.course_code})"


class TermElective(models.Model):
    """A real course the department offers for an elective of the plan, in one term, to one side.

    AI461 and AI462 for AI1 of the men in 1448/1: they take one of the two for their first
    elective. The women have a list of their own, mostly with other courses. Read and written
    only by ``core.services.term_electives``, where every reader names the side.
    """

    academic_year = models.TextField()
    term = models.PositiveSmallIntegerField()
    #: The students it is for.
    side = models.CharField(max_length=1, choices=[("M", "Men"), ("F", "Women")])
    programme = models.TextField()
    #: The elective's code in the plan: AI1, DS2.
    placeholder_code = models.TextField()
    # No way back from the course to its rows: it would have both sides in it.
    elective = models.ForeignKey(ElectiveCourse, on_delete=models.CASCADE, related_name="+")

    class Meta:
        db_table = "term_electives"
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "academic_year",
                    "term",
                    "side",
                    "programme",
                    "placeholder_code",
                    "elective",
                ],
                name="uq_term_elective",
            ),
            models.CheckConstraint(
                condition=models.Q(side__in=["M", "F"]), name="ck_term_elective_side"
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.placeholder_code}->{self.elective.course_code} "
            f"{self.academic_year}/{self.term} {self.side}"
        )


class ElectiveTermMapping(models.Model):
    """What ``TermElective`` was before each side had its own list.

    Nothing reads or writes it any more. It stays as it was for one release, so that going back
    to the program before is a change of code alone; the release after removes it.
    """

    academic_year = models.TextField()
    term = models.IntegerField()
    programme = models.TextField()
    placeholder_code = models.TextField()
    elective = models.ForeignKey(
        ElectiveCourse, on_delete=models.CASCADE, related_name="term_mappings"
    )

    class Meta:
        db_table = "elective_term_mappings"
        constraints = [
            models.UniqueConstraint(
                fields=["academic_year", "term", "programme", "placeholder_code", "elective"],
                name="uq_elective_mapping",
            ),
        ]
        indexes = [
            models.Index(
                fields=["academic_year", "term", "programme"],
                name="idx_etm_year_term_prog",
            ),
        ]

    def __str__(self) -> str:
        return f"Map({self.placeholder_code}->{self.elective.course_code} {self.academic_year}T{self.term})"


class ElectiveMappingScope(models.Model):
    """Stable transaction lock of a programme's electives in a term, for both sides' lists,
    including before the first course is mapped."""

    academic_year = models.TextField()
    term = models.PositiveSmallIntegerField()
    programme = models.TextField()

    class Meta:
        db_table = "elective_mapping_scopes"
        constraints = [
            models.UniqueConstraint(
                fields=["academic_year", "term", "programme"], name="uq_elective_mapping_scope"
            )
        ]

    def __str__(self) -> str:
        return f"Elective mappings: {self.programme} {self.academic_year}/{self.term}"


class Person(models.Model):
    """One real person: the single list of everybody the system knows by name.

    ``AcademicAdvisor`` and ``Instructor`` hold the details of a person who advises or
    teaches, and ``user`` the account of one who signs in. This row gives no access: that
    comes from the roles and from ``UserScope.advisor_id``. Rows are made only by
    ``core.services.people_names``.
    """

    name = models.TextField()
    name_en = models.TextField(blank=True, default="")
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="person",
        null=True,
        blank=True,
    )
    created_from = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "people"

    def __str__(self) -> str:
        return f"Person({self.pk})"


class PersonName(models.Model):
    """One spelling of a person's name. A name that comes in is compared with ``key``.

    Two people may share a spelling, so ``key`` alone is not unique.
    """

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="names")
    key = models.TextField()
    spelling = models.TextField()
    source = models.CharField(max_length=32)
    #: The username of whoever agreed that this spelling is this person; "" = the system.
    confirmed_by = models.CharField(max_length=150, blank=True, default="")
    confirmed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "person_names"
        constraints = [
            models.UniqueConstraint(fields=["person", "key"], name="uq_person_name_key"),
            models.CheckConstraint(condition=~models.Q(key=""), name="ck_person_name_key"),
        ]
        indexes = [models.Index(fields=["key"], name="idx_person_names_key")]

    def __str__(self) -> str:
        return f"PersonName({self.pk}->{self.person_id})"


class AcademicAdvisor(models.Model):
    advisor_id = models.TextField(primary_key=True)
    full_name = models.TextField()
    email = models.TextField(unique=True)
    department = models.TextField()
    created_at = models.TextField(blank=True, default="")
    #: Empty only on rows older than the list of people.
    person = models.OneToOneField(
        Person,
        on_delete=models.PROTECT,
        related_name="advisor",
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "academic_advisors"

    def __str__(self) -> str:
        return f"Advisor({self.advisor_id})"


class Instructor(models.Model):
    """A global teaching staff member, reused across scenarios and terms.

    Identity is global (a person is the same human everywhere); the
    *assignment* of who teaches what is scenario-independent and lives on the
    ``CourseTeacher`` name (course + side). ``normalised_name``
    is the strip+casefold of ``full_name`` (via ``normalise_instructor``) — the
    dedupe target and the join key against the legacy free-text instructor name.
    """

    full_name = models.TextField()
    normalised_name = models.TextField()
    full_name_ar = models.TextField(blank=True, default="")
    email = models.TextField(blank=True, default="")
    employee_no = models.TextField(blank=True, default="")
    department = models.TextField(blank=True, default="")
    # The most credit hours a week this teacher may hold in one timetable, every
    # section counted; blank: no limit of their own. The one-teacher engine never
    # gives more (``section_teacher_assignment``); a pinned section is kept.
    max_weekly_hours = models.IntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    #: Empty only on rows older than the list of people.
    person = models.OneToOneField(
        Person,
        on_delete=models.PROTECT,
        related_name="teacher",
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "instructors"
        constraints = [
            models.UniqueConstraint(
                fields=["normalised_name"],
                name="ux_instructors_normalised_name",
            ),
            models.UniqueConstraint(
                fields=["email"],
                condition=models.Q(email__gt=""),
                name="ux_instructors_email_present",
            ),
        ]
        indexes = [
            models.Index(fields=["department"], name="idx_instructors_dept"),
            models.Index(fields=["is_active"], name="idx_instructors_active"),
        ]

    def __str__(self) -> str:
        return f"Instructor({self.pk}/{self.full_name})"


class CourseTeacher(models.Model):
    """One name on the list of who may teach a course: one list for the men and one for the
    women, for every term.

    The department that teaches the course names its teachers, once, whichever department's
    students sit in the sections. Read and written only by ``core.services.course_teachers``.
    Who *does* teach a section is a ``SectionInstructor``.
    """

    #: Code and name (``course_identity.one_course``): CS112 is two courses.
    course_key = models.TextField()
    side = models.CharField(max_length=1, choices=[("M", "Men"), ("F", "Women")])
    #: The code of the department whose students it is for: each has a list of its own for a
    #: course of another college. Empty for a course of our departments.
    students_of = models.CharField(max_length=16, blank=True, default="")
    instructor = models.ForeignKey(Instructor, on_delete=models.PROTECT, related_name="named_for")
    #: The order they were named in. The first, 0, is the main one.
    place = models.PositiveSmallIntegerField()
    #: The most sections of the course they may have in one timetable. Empty: the general rule
    #: (``section_teacher_assignment`` D10).
    max_sections = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        db_table = "course_teachers"
        constraints = [
            models.UniqueConstraint(
                fields=["course_key", "side", "students_of", "instructor"],
                name="uq_course_teacher",
            ),
            models.UniqueConstraint(
                fields=["course_key", "side", "students_of", "place"],
                name="uq_course_teacher_place",
            ),
            models.CheckConstraint(
                condition=models.Q(side__in=["M", "F"]), name="ck_course_teacher_side"
            ),
            models.CheckConstraint(
                condition=models.Q(max_sections__isnull=True)
                | models.Q(max_sections__gte=1, max_sections__lte=99),
                name="ck_course_teacher_1_to_99",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.course_key} {self.side}: {self.instructor_id}"


class CourseInstructor(models.Model):
    """What ``CourseTeacher`` was while each programme had lists of its own.

    Nothing reads or writes it any more. It stays as it was for one release, so that going back
    to the program before is a change of code alone; the release after removes it.
    """

    program = models.TextField()
    course_code = models.TextField()  # normalised on write (normalize_course_code)
    section = models.CharField(max_length=1, choices=[("M", "Male"), ("F", "Female")])
    instructor = models.ForeignKey(
        Instructor,
        on_delete=models.PROTECT,
        related_name="course_links",
    )
    role = models.TextField(default="primary")  # primary | co | lab
    max_sections = models.PositiveSmallIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "course_instructors"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(max_sections__isnull=True)
                | models.Q(max_sections__gte=1, max_sections__lte=99),
                name="ck_course_instructor_max_sections",
            ),
            models.UniqueConstraint(
                fields=["program", "course_code", "section", "instructor"],
                name="ux_course_instructor_unique",
            ),
            models.UniqueConstraint(
                fields=["program", "course_code", "section"],
                condition=models.Q(role="primary"),
                name="ux_course_instructor_one_primary",
            ),
        ]
        indexes = [
            models.Index(fields=["program", "course_code", "section"], name="idx_ci_lookup"),
            models.Index(fields=["instructor"], name="idx_ci_instructor"),
        ]

    def __str__(self) -> str:
        return f"CourseInstructor({self.program}/{self.course_code}/{self.section}->{self.instructor_id})"


class SectionInstructor(models.Model):
    """Who *does* teach one section, as opposed to who *may* teach the course.

    ``CourseTeacher`` records eligibility at course granularity and cannot say
    which of CS113's thirty-one sections a person holds — the live report names
    eight different people across them.  The registrar publishes that decision per
    section (``facultySectionsAvilableSeats.do`` — استاذ المادة against الشعبة), and
    this table stores it.

    **Keyed by natural identity, deliberately not by a ``TermSection`` FK.**  Four
    operations delete section rows out from under an assignment:
    ``scheduler.bridge`` on every ``plan()`` run, and ``db_admin_ops`` for the
    section-snapshot clear and for external courses (93 of the 855 live sections),
    plus the scenario cascade.  A FK would make an assignment a casualty of any of
    them, which is what made the 2026-06 ``SectionInstructor`` (migration 0034,
    dropped in 0035 with no data migration) fragile.
    ``(academic_year, term, course_key, section)`` is owned by the registrar, is already
    the key ``ux_term_sections_real`` enforces, and survives all four.  A row may
    therefore describe a section that does not exist yet; resolution is a join,
    never a dependency.

    The release-seed import is NOT in that list and no key can survive it:
    ``_flush_target_database`` truncates every table in the target before loading.
    This table is therefore carried in the signed ``ALLOWED_MODELS`` profile and
    reloaded from the seed, so a rebuild replaces it rather than dropping it.  Only
    the global (``scenario`` NULL) rows are exported — see below.

    ``scenario`` NULL means a registrar/global section — the only kind the importer
    writes.  Scenario-scoped rows are supported for symmetry with ``TermSection``
    but carry the caveat that a generated section's label is positional
    (``S{index}``, recomputed from demand each build), so it is not a stable
    identity.

    With ``TIMETABLE_ONE_TEACHER_PER_SECTION`` off this table changes no
    behaviour: nothing reads it into the planner, and nothing here writes
    ``TermSectionMeeting.instructor``.  With it on, the scenario rows ARE the
    one-teacher map (``core/services/section_teacher_assignment.py``), told
    apart by ``source``:

    - ``engine`` — the engine's own pick; rewritten by its runs, restored by a
      rollback, never kept when it no longer holds (read-time validation).
    - ``department``, ``registrar``, ``registrar_faculty_sections`` or blank —
      a pin: never overwritten, counted as the teacher's load and toward D10.
    - ``copied_frozen`` — a scenario copy's pin for a section the source did
      not own, so the copy keeps the source's teacher.
    - ``kept`` — the engine's pick, kept with a timetable that no longer follows the
      teachers' list (``core/services/timetable_kept_teachers.py``): a pin.

    A teacher still to be decided is never stored: it is the absence of a row
    the read path cannot fill.  Another scenario's rows, and global rows, are
    read only for their own sections placed on this scenario's boards: those
    sections are frozen here and keep their owner's teacher.
    """

    scenario = models.ForeignKey(
        "TimetableScenario",
        on_delete=models.CASCADE,
        related_name="section_instructors",
        null=True,
        blank=True,
    )
    # The term of the real section, as on ``TermSection``; none on a timetable's own.
    academic_year = models.TextField(blank=True, default="", db_default="")
    term = models.TextField(blank=True, default="", db_default="")
    course_key = models.TextField()  # normalised on write (strip + upper)
    section = models.TextField()  # normalised on write (strip + upper)
    instructor = models.ForeignKey(
        Instructor,
        on_delete=models.PROTECT,
        related_name="section_links",
    )
    ROLE_CHOICES = (("primary", "Primary"), ("co", "Co-instructor"), ("lab", "Lab"))

    role = models.TextField(default="primary", choices=ROLE_CHOICES)
    source = models.TextField(blank=True, default="")  # provenance of the assignment
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "section_instructors"
        constraints = [
            # A unique index treats NULLs as distinct, so the scenario-owned and
            # global cases need separate partial constraints — the same split
            # ``TermSection`` uses, for the same reason.
            models.UniqueConstraint(
                fields=["scenario", "course_key", "section", "instructor"],
                condition=models.Q(scenario__isnull=False),
                name="ux_section_instructor_scenario",
            ),
            models.UniqueConstraint(
                fields=["academic_year", "term", "course_key", "section", "instructor"],
                condition=models.Q(scenario__isnull=True),
                name="ux_section_instructor_real",
            ),
            # Exactly one primary per section, mirroring
            # ``ux_course_instructor_one_primary``.  Without it "primary" would be
            # whichever row was inserted first — the defect migration 0035 fixed at
            # course level and that the dropped 0034 model never had.
            models.UniqueConstraint(
                fields=["scenario", "course_key", "section"],
                condition=models.Q(scenario__isnull=False, role="primary"),
                name="ux_section_instructor_one_primary_scenario",
            ),
            models.UniqueConstraint(
                fields=["academic_year", "term", "course_key", "section"],
                condition=models.Q(scenario__isnull=True, role="primary"),
                name="ux_section_instructor_one_primary_real",
            ),
            models.CheckConstraint(
                condition=_term_of_real_rows_only(),
                name="ck_section_instructor_term",
            ),
            # Enforced in the DATABASE, not in ``save()``.  The unique indexes
            # compare raw stored text, and ``bulk_create`` / ``QuerySet.update``
            # never call ``save()`` — so a Python-only normalisation let
            # ``cs111``/``m27`` sit beside ``CS111``/``M27`` as a second primary,
            # and let ``"   "`` pass a plain ``<> ''`` check.
            models.CheckConstraint(
                condition=models.Q(course_key=Upper(Trim(F("course_key"))))
                & ~models.Q(course_key=""),
                name="ck_si_course_key_normalised",
            ),
            models.CheckConstraint(
                condition=models.Q(section=Upper(Trim(F("section")))) & ~models.Q(section=""),
                name="ck_si_section_normalised",
            ),
            # ``role`` participates in the one-primary partial index by literal
            # value, so an unconstrained variant such as "Primary" would sit
            # outside it and silently give a section two primaries.
            models.CheckConstraint(
                condition=models.Q(role__in=("primary", "co", "lab")),
                name="ck_si_role_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["course_key", "section"], name="idx_si_lookup"),
            models.Index(fields=["instructor"], name="idx_si_instructor"),
        ]

    def __str__(self) -> str:
        return f"SectionInstructor({self.course_key}/{self.section}->{self.instructor_id})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        # Convenience for the ordinary path; the CHECK constraints are what make
        # it a guarantee, because bulk_create and .update() skip this method.
        self.course_key = (self.course_key or "").strip().upper()
        self.section = (self.section or "").strip().upper()
        self.role = (self.role or "primary").strip().lower()
        super().save(*args, **kwargs)


class InstructorTimeRule(models.Model):
    """One weekly teaching-time rule of a global ``Instructor``.

    ``unavailable`` means "cannot teach" on the chosen days during
    ``[start_minute, end_minute)``; ``available_only`` means "can teach only"
    then.  How a set of rules combines into the instructor's forbidden time is
    defined once, in :mod:`core.services.instructor_availability`.

    Days are a bit mask over SUN..THU (SUN=1, MON=2, TUE=4, WED=8, THU=16) and
    times are minutes from midnight, half-open, so a whole day is ``[0, 1440)``.
    Rules are global (every term and scenario) and stored as intervals, never as
    grid cells: lecture and lab columns differ, and a scenario may redefine both.

    Every invariant is a database constraint because ``bulk_create`` and
    ``QuerySet.update`` never call ``save()``.  The rows travel in the signed
    release seed (``ALLOWED_MODELS``): the import truncates every table it does
    not reload, so a model left out would be emptied on each production rebuild.
    """

    instructor = models.ForeignKey(
        Instructor,
        on_delete=models.CASCADE,
        related_name="time_rules",
    )
    KIND_CHOICES = (("unavailable", "Cannot teach"), ("available_only", "Can teach only"))

    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    day_mask = models.PositiveSmallIntegerField()  # bit i = day i, SUN=1 .. THU=16
    start_minute = models.PositiveSmallIntegerField()  # 0..1439
    end_minute = models.PositiveSmallIntegerField()  # 1..1440, exclusive
    note = models.TextField(blank=True, default="")  # <= 200 chars, enforced by the API
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "instructor_time_rules"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=("unavailable", "available_only")),
                name="ck_itr_kind_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(day_mask__gte=1, day_mask__lte=31),
                name="ck_itr_day_mask_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(start_minute__lt=F("end_minute"), end_minute__lte=1440),
                name="ck_itr_window_valid",
            ),
            models.UniqueConstraint(
                fields=["instructor", "kind", "day_mask", "start_minute", "end_minute"],
                name="ux_itr_rule_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["instructor"], name="idx_itr_instructor"),
        ]

    def __str__(self) -> str:
        return (
            f"InstructorTimeRule({self.instructor_id}/{self.kind}/{self.day_mask}/"
            f"{self.start_minute}-{self.end_minute})"
        )


class TermSection(models.Model):
    # Scenario FK: scopes auto-generated sections to a specific scenario
    # so two scenarios can both have CS211/S1 independently.
    # NULL for imported/scraped sections that are global (not scenario-specific).
    scenario = models.ForeignKey(
        "TimetableScenario",
        on_delete=models.CASCADE,
        related_name="term_sections",
        null=True,
        blank=True,
    )
    # The term a REAL section runs in, written like a registration's ("1448", "2"). Two terms
    # stand side by side from the day the next one is planned until the running one is over, so
    # CS301 M1 of one term is never CS301 M1 of the other. A timetable's own section has none:
    # its term is its timetable's. Read real sections through ``core.services.real_sections``.
    academic_year = models.TextField(blank=True, default="", db_default="")
    term = models.TextField(blank=True, default="", db_default="")
    source_tag = models.TextField(default="other")
    course_name = models.TextField(blank=True, default="")
    available_capacity = models.IntegerField(null=True, blank=True)
    registered_count = models.IntegerField(null=True, blank=True)
    course_code = models.TextField()
    course_number = models.TextField()
    course_key = models.TextField()
    section = models.TextField()
    source_file = models.TextField(blank=True, default="")
    created_at = models.TextField(blank=True, default="")
    updated_at = models.TextField(blank=True, default="")
    # "Mainly for programme": the one programme (upper-case code, e.g. "AI2") whose
    # students the seating puts in this section first; "" = any programme. Only a
    # scenario's own section can carry one (CHECK below). It never costs a seat:
    # see ``timetable_student_assignment._group_by_programme``.
    preferred_programme = models.CharField(max_length=32, blank=True, default="")
    # The registrar's page prints this real section without a time and without a student: it is
    # offered to nobody (``filter_sections_for_program``, ``section_is_open_to``) until the
    # portal gives it times again. Its times and its students' registrations stay.
    closed = models.BooleanField(default=False, db_default=False)

    class Meta:
        db_table = "term_sections"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(closed=False) | models.Q(scenario__isnull=True),
                name="ck_term_sections_closed_real_only",
            ),
            # Scenario-owned sections: unique per (scenario, course_key, section)
            models.UniqueConstraint(
                fields=["scenario", "course_key", "section"],
                condition=models.Q(scenario__isnull=False),
                name="ux_term_sections_scenario",
            ),
            # Real sections (imported/scraped): unique per term
            models.UniqueConstraint(
                fields=["academic_year", "term", "course_key", "section"],
                condition=models.Q(scenario__isnull=True),
                name="ux_term_sections_real",
            ),
            models.CheckConstraint(
                condition=_term_of_real_rows_only(),
                name="ck_term_sections_term",
            ),
            # A global (registrar) section belongs to no scenario, so no scenario
            # may mark it as mainly for one programme.
            models.CheckConstraint(
                condition=models.Q(preferred_programme="") | models.Q(scenario__isnull=False),
                name="ck_term_sections_pref_scenario_only",
            ),
        ]
        indexes = [
            models.Index(fields=["course_key"], name="idx_ts_course_key"),
        ]

    def __str__(self) -> str:
        when = f" {self.academic_year}/{self.term}" if self.term else ""
        return f"TermSection({self.course_key}:{self.section}{when})"


class TermSectionProgram(models.Model):
    """Programme membership for a real section.

    A section may serve more than one programme, so programme ownership is a
    normalized link instead of a comma-separated field on ``TermSection``.
    ``assignment_source`` distinguishes memberships observed through student
    registrations from authoritative memberships supplied by a section import.
    """

    term_section = models.ForeignKey(
        TermSection,
        on_delete=models.CASCADE,
        related_name="program_links",
    )
    program = models.CharField(max_length=32)
    assignment_source = models.CharField(max_length=24, default="observed")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "term_section_programs"
        constraints = [
            models.UniqueConstraint(
                fields=["term_section", "program"],
                name="uq_term_section_program",
            ),
            models.CheckConstraint(
                condition=~models.Q(program=""),
                name="ck_tsp_program_nonempty",
            ),
        ]
        indexes = [
            models.Index(
                fields=["program", "term_section"],
                name="idx_tsp_program_section",
            ),
        ]

    def __str__(self) -> str:
        return f"TermSectionProgram({self.term_section_id}/{self.program})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.program = (self.program or "").strip().upper()
        super().save(*args, **kwargs)


class TermSectionMeeting(models.Model):
    term_section = models.ForeignKey(
        TermSection,
        on_delete=models.CASCADE,
        related_name="meetings",
    )
    day = models.TextField()
    start_time = models.TextField()
    end_time = models.TextField()
    building = models.TextField(blank=True, default="")
    floor_wing = models.TextField(blank=True, default="")
    room = models.TextField(blank=True, default="")
    instructor = models.TextField(blank=True, default="")
    created_at = models.TextField(blank=True, default="")
    updated_at = models.TextField(blank=True, default="")

    class Meta:
        db_table = "term_section_meetings"
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "term_section",
                    "day",
                    "start_time",
                    "end_time",
                    "room",
                    "instructor",
                ],
                name="ux_term_section_meetings_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"Meeting({self.term_section_id}/{self.day})"


class StudentTermSection(models.Model):
    """One link from a student to a section, for one term, from one source.

    ``source`` is not decoration: it is the difference between "the registrar
    recorded this" and "an approved plan forecast this", and
    ``core.services.timetable_snapshots`` is the only place that decides which is
    which. See that module before reading a row's meaning off this table.
    """

    student_id = models.IntegerField()
    academic_year = models.TextField()
    term = models.TextField()
    term_section = models.ForeignKey(
        TermSection,
        on_delete=models.CASCADE,
        related_name="student_sections",
    )
    source = models.TextField(default="manual")
    created_at = models.TextField(blank=True, default="")
    updated_at = models.TextField(blank=True, default="")

    class Meta:
        db_table = "student_term_sections"
        constraints = [
            # ``source`` is part of the key BECAUSE a term may now hold both an
            # expected plan and the registrar's snapshot at once. Without it the
            # second snapshot cannot store the section the first one already
            # names — which is every section the student actually registered in
            # from the plan they were given, i.e. exactly the overlap the student
            # portal exists to show. Two rows of the SAME source for one section
            # remain impossible, which is the property the old key was protecting.
            models.UniqueConstraint(
                fields=["student_id", "academic_year", "term", "term_section", "source"],
                name="ux_sts_student_term_section_source",
            ),
        ]
        indexes = [
            models.Index(
                fields=["student_id"],
                name="ix_sts_student",
            ),
            # Every snapshot read is (student, year, term) then a filter on class.
            # With two snapshots per term the row count per student doubles, so the
            # term is worth indexing rather than scanned out of the student's rows.
            models.Index(
                fields=["student_id", "academic_year", "term"],
                name="ix_sts_student_term",
            ),
        ]

    def __str__(self) -> str:
        return f"STS({self.student_id}->{self.term_section_id})"


class UserScope(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
    )
    advisor_id = models.TextField(blank=True, default="")
    departments = models.TextField(blank=True, default="")
    student_id = models.IntegerField(null=True, blank=True, db_index=True)
    updated_at = models.TextField(blank=True, default="")
    # seed_advisors sets it on the accounts it creates, which share one first
    # password; PasswordChangeRequiredMiddleware holds such an account on its
    # profile page until it sets its own (owner 2026-12-03).
    password_change_required = models.BooleanField(default=False)
    #: Raised by every change of this account's roles, areas or active state. A
    #: write locks this row and decides again (core.services.access.write_guard).
    access_version = models.PositiveIntegerField(default=0, db_default=0)
    #: The account may hold staff roles. The constraint below keeps a student's
    #: account out of them, whichever code writes the row.
    staff_account = models.BooleanField(default=False, db_default=False)

    class Meta:
        db_table = "core_user_scope"
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(staff_account=True, student_id__isnull=False),
                name="ck_user_scope_staff_or_student",
            ),
        ]

    def __str__(self) -> str:
        return f"Scope(user={self.user_id})"


class StudentLoginOTP(models.Model):
    """One-time email code for student login. The code itself is never stored —
    only a salted SHA-256 hash. Short-lived, single-use, attempt-capped.

    ``consumed`` is also the activation gate.  A provider-backed replacement is
    created consumed and becomes usable only after the provider accepts it; this
    lets a failed resend leave the previously delivered code usable.
    """

    class DeliveryChannel(models.TextChoices):
        SMTP = "smtp", "SMTP"
        SENDGRID = "sendgrid", "Twilio SendGrid"

    class DeliveryStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        SKIPPED = "skipped", "Historical / unknown"

    student_id = models.IntegerField(db_index=True)
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.IntegerField(default=0)
    consumed = models.BooleanField(default=False)
    request_ip = models.CharField(max_length=64, blank=True, default="")
    delivery_channel = models.CharField(
        max_length=16,
        choices=DeliveryChannel.choices,
        default=DeliveryChannel.SMTP,
        db_default=DeliveryChannel.SMTP,
    )
    delivery_status = models.CharField(
        max_length=16,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
        # The retained database default exists for the old web process during a
        # rolling deploy. Those rows predate delivery receipts, so do not claim
        # they are pending SendGrid work that the new process may cancel.
        db_default=DeliveryStatus.SKIPPED,
    )
    delivery_finished_at = models.DateTimeField(null=True, blank=True)
    provider_message_id = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
    )

    class Meta:
        db_table = "core_student_login_otp"
        indexes = [models.Index(fields=["student_id", "consumed"], name="ix_otp_student_consumed")]

    def __str__(self) -> str:
        return f"OTP(student={self.student_id}, consumed={self.consumed})"


class AuditLog(models.Model):
    ts_utc = models.TextField()
    actor_username = models.TextField(blank=True, default="")
    actor_role = models.TextField(blank=True, default="")
    action = models.TextField()
    endpoint = models.TextField(blank=True, default="")
    method = models.TextField(blank=True, default="")
    status = models.TextField(blank=True, default="")
    details_json = models.TextField(blank=True, default="{}")
    error_text = models.TextField(blank=True, default="")
    prev_hash = models.TextField(blank=True, default="")
    entry_hash = models.TextField(blank=True, default="")

    class Meta:
        db_table = "core_audit_log"
        indexes = [
            models.Index(fields=["action"], name="idx_audit_action"),
            models.Index(fields=["actor_username"], name="idx_audit_actor"),
            models.Index(fields=["ts_utc"], name="idx_audit_ts"),
        ]

    def __str__(self) -> str:
        return f"AuditLog({self.id}/{self.action})"


# ── Exam Timetable Builder ──────────────────────────────────────


class ExamTimetableRun(models.Model):
    """One saved exam timetable.

    Build, Optimize, Fix, Add courses and Copy each save a NEW run. Save changes
    rewrites the run that was opened, in place (owner, 2026-11-18): the history
    holds one row per timetable, not one per save. ``core.services.exam_run_store``
    is the only writer of an existing run's board.
    """

    label = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)
    #: When the board was last written: at creation, then at each Save changes.
    #: What "saved" means everywhere - the history, rosters, exports, caches.
    saved_at = models.DateTimeField(default=timezone.now, db_default=Now())
    #: Bumped by each Save changes. A Save names the revision it was made on, so
    #: one made on a board someone has saved since is refused, never lost.
    revision = models.PositiveIntegerField(default=0, db_default=0)
    result_json = models.TextField(default="{}")

    class Meta:
        db_table = "exam_timetable_runs"

    def __str__(self) -> str:
        return f"ExamTimetableRun({self.id}/{self.label})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Every new run records whom it covers, whichever code creates it."""
        from core.services.access.exam_area import record_exam_area

        fields = kwargs.get("update_fields")
        with transaction.atomic(using=kwargs.get("using")):
            super().save(*args, **kwargs)
            if fields is None or "result_json" in fields:
                record_exam_area(self.pk, self.result_json, using=self._state.db)


class ExamRunArea(models.Model):
    """One programme and side an exam timetable covers, read from its contents.

    Pairs, never two lists: "CS men and IS women" is not "CS women". A run
    without a row here is open to a superuser only (core.services.access).
    ``programme`` ``*`` is the whole college.
    """

    WHOLE_COLLEGE = "*"

    run = models.ForeignKey(ExamTimetableRun, on_delete=models.CASCADE, related_name="areas")
    programme = models.CharField(max_length=32)
    side = models.CharField(max_length=1, choices=[("M", "Men"), ("F", "Women")])

    class Meta:
        db_table = "exam_run_areas"
        constraints = [
            models.UniqueConstraint(fields=["run", "programme", "side"], name="ux_exam_run_area"),
            models.CheckConstraint(
                condition=models.Q(side__in=("M", "F")), name="ck_exam_run_area_side"
            ),
        ]
        indexes = [models.Index(fields=["programme", "side"], name="ix_exam_run_area_place")]

    def __str__(self) -> str:
        return f"ExamRunArea({self.run_id}/{self.programme}/{self.side})"


class ExamTimetableJob(models.Model):
    """One Build, Optimize, Fix or Save of the exam timetable, run in the background.

    The page submits the action and polls this row for its stages instead of
    holding a request open for a minute. Only one job may be active at a time,
    across all users: the web service has half a CPU and 512 MB, and one CP-SAT
    build is most of both. The database enforces that, so it holds even while an
    old and a new instance overlap during a deploy.

    A job saves its run and becomes SUCCEEDED in one transaction, so a cancel,
    a crash or a restart can never leave a run in the history without a job
    that says it finished.
    """

    STATUS_QUEUED = "queued"
    STATUS_RUNNING = "running"
    STATUS_SUCCEEDED = "succeeded"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = (
        (STATUS_QUEUED, "Queued"),
        (STATUS_RUNNING, "Running"),
        (STATUS_SUCCEEDED, "Succeeded"),
        (STATUS_FAILED, "Failed"),
        (STATUS_CANCELLED, "Cancelled"),
    )
    ACTIVE_STATUSES = (STATUS_QUEUED, STATUS_RUNNING)

    KIND_BUILD = "build"
    KIND_OPTIMIZE = "optimize_loaded"
    KIND_REPAIR = "minimum_change_repair"
    KIND_SAVE = "save_loaded_changes"
    KIND_ADD = "add_courses"
    KIND_CHOICES = (
        (KIND_BUILD, "Build"),
        (KIND_OPTIMIZE, "Optimize current timetable"),
        (KIND_REPAIR, "Fix with fewest moves"),
        (KIND_SAVE, "Save changes"),
        (KIND_ADD, "Add courses"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=32, choices=KIND_CHOICES)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_QUEUED)
    #: The one active job allowed at a time is enforced on this constant.
    lane = models.CharField(max_length=16, default="exam", editable=False)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exam_timetable_jobs",
    )
    #: Echoed with a loaded board's result, so the page can tell it is for this edit.
    editor_revision = models.IntegerField(default=0)
    request_payload = models.JSONField(default=dict)
    #: The programme and side pairs it was asked to work on, kept when the payload
    #: is emptied: who may follow it is decided from them (core.services.access).
    area = models.JSONField(null=True, blank=True, editable=False)
    progress_json = models.JSONField(default=dict)
    cancel_requested = models.BooleanField(default=False)
    #: Who asked to stop it. Its owner is told when that was someone else - a
    #: SUPER_ADMIN stopping a colleague's job.
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    #: The run it saved. A Save changes job rewrites its opened run in place, so
    #: several jobs can share one run, and each is answered with it as it stands.
    result_run = models.ForeignKey(
        ExamTimetableRun,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
    )
    #: The HTTP status and body the action returned, except a saved run's
    #: result, which is served from ``result_run`` rather than copied here.
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    response_json = models.JSONField(default=dict)
    error_code = models.CharField(max_length=40, blank=True, default="")
    worker = models.CharField(max_length=128, blank=True, default="")
    submitted_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    #: When its owner's page showed how it ended, so a reload does not show it again.
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "exam_timetable_jobs"
        constraints = [
            models.UniqueConstraint(
                fields=["lane"],
                condition=models.Q(status__in=("queued", "running")),
                name="exam_job_one_active",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "heartbeat_at"], name="exam_job_status_heartbeat"),
            models.Index(fields=["submitted_by", "-submitted_at"], name="exam_job_user_recent"),
        ]

    def __str__(self) -> str:
        return f"ExamTimetableJob({self.id}/{self.kind}/{self.status})"


# ── Timetable Builder Workspace ─────────────────────────────────


class TimetableScenario(models.Model):
    academic_year = models.TextField()
    term = models.TextField()
    name = models.TextField()
    status = models.TextField(default="draft")
    slot_config = models.JSONField(default=list)
    lab_slot_config = models.JSONField(default=list)
    blocked_slots = models.JSONField(default=list)  # [{day, start}] protected institutional blocks
    # Structured cohort identity (populated at generation) so consumers never
    # parse the scenario name. gender = "M"/"F"; programs = ["AI", "DS", ...].
    gender = models.CharField(
        max_length=1, choices=[("M", "Male"), ("F", "Female")], blank=True, default=""
    )
    programs = models.JSONField(default=list)
    # The tick "Avoid late classes" of the Generate window. Its runs read it
    # (``core.services.timetable_late_classes``); a copy keeps it.
    avoid_late_classes = models.BooleanField(default=False, db_default=False)
    #: Since when the timetable keeps its teachers (``timetable_kept_teachers``): its own
    #: rows say who teaches, and naming teachers no longer changes it. Empty: its teachers
    #: follow the Instructors screen.
    teachers_kept_at = models.DateTimeField(null=True, blank=True)
    #: With it: the courses (``course_key``) that had somebody to choose from then. A section
    #: of theirs without a teacher is still to be decided; one of any other just has none.
    teachers_kept_courses = models.JSONField(null=True, blank=True)
    created_by = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "timetable_scenarios"
        constraints = [
            models.UniqueConstraint(
                fields=["academic_year", "term", "name"],
                name="ux_tt_scenario_year_term_name",
            ),
        ]

    def __str__(self) -> str:
        return f"Scenario({self.id}/{self.name})"


class DeliveryBoard(models.Model):
    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="boards",
    )
    label = models.TextField()
    nominal_term = models.IntegerField(null=True, blank=True)
    board_type = models.TextField(default="standard")
    program = models.TextField(blank=True, null=True)  # noqa: DJ001
    target_size = models.IntegerField(default=0)
    display_order = models.IntegerField(default=0)
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "delivery_boards"
        constraints = [
            models.UniqueConstraint(
                fields=["scenario", "label"],
                name="ux_delivery_board_scenario_label",
            ),
        ]
        indexes = [
            models.Index(fields=["scenario"], name="idx_db_scenario"),
        ]

    def __str__(self) -> str:
        return f"Board({self.id}/{self.label})"


class SectionPlacement(models.Model):
    board = models.ForeignKey(
        DeliveryBoard,
        on_delete=models.CASCADE,
        related_name="placements",
    )
    term_section = models.ForeignKey(
        TermSection,
        on_delete=models.CASCADE,
        related_name="placements",
    )
    day = models.TextField()
    start_time = models.TextField()
    end_time = models.TextField()
    room = models.TextField(blank=True, default="")
    is_locked = models.BooleanField(default=False)
    # A class the user starts a few minutes off its slot (``timetable_own_times``):
    # the start they gave it and the start of the column it belongs to. They count
    # only while the class still starts at ``own_start``.
    own_start = models.TextField(blank=True, default="", db_default="")
    regular_start = models.TextField(blank=True, default="", db_default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "section_placements"
        constraints = [
            models.UniqueConstraint(
                fields=["board", "term_section", "day", "start_time"],
                name="ux_placement_board_section_day_start",
            ),
        ]
        indexes = [
            models.Index(fields=["board"], name="idx_sp_board"),
            models.Index(fields=["term_section"], name="idx_sp_term_section"),
            models.Index(fields=["board", "day", "start_time"], name="idx_sp_board_day_start"),
        ]

    def __str__(self) -> str:
        return f"Placement({self.id}/{self.term_section_id})"


class BoardSectionVisibility(models.Model):
    board = models.ForeignKey(
        DeliveryBoard,
        on_delete=models.CASCADE,
        related_name="visible_sections",
    )
    term_section = models.ForeignKey(
        TermSection,
        on_delete=models.CASCADE,
        related_name="board_visibility",
    )

    class Meta:
        db_table = "board_section_visibility"
        constraints = [
            models.UniqueConstraint(
                fields=["board", "term_section"],
                name="ux_bsv_board_section",
            ),
        ]

    def __str__(self) -> str:
        return f"BSV({self.board_id}->{self.term_section_id})"


class BoardSectionArrangement(models.Model):
    """Where the user put a section on one board: its programme lane, by hand.

    Display only (programme lanes, owner 2026-12-01: "never change the
    optimiser or the planner, it's only display"). Nothing in Generate,
    Optimise, seating, the scheduler, the planner or the exports reads it;
    ``tests/test_timetable_board_arrangement.py`` pins that. The board's
    programme lanes put the section in ``lane`` before any other rule.

    Keyed by the section's course and number, never by its row: the
    scheduler's write-back deletes and recreates a scenario's sections and
    carries them by ``(course_key, label)``, so an arrangement outlives it. A
    row whose section is no longer on the board is never shown.
    """

    board = models.ForeignKey(
        DeliveryBoard,
        on_delete=models.CASCADE,
        related_name="section_arrangements",
    )
    #: The section's ``course_key`` (its code when it has none), as placed.
    course_key = models.TextField()
    #: The section's number (``TermSection.section``), as placed.
    section_label = models.TextField()
    #: A programme code, ``SHARED``, or "" (the rule decides the lane; the row
    #: then only pins the group).
    lane = models.TextField(blank=True, default="")
    #: The group inside its lane (G1 = 1) the user put it in; null: the
    #: lane's own packing decides (PR 3).
    group_no = models.IntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "board_section_arrangements"
        constraints = [
            models.UniqueConstraint(
                fields=["board", "course_key", "section_label"],
                name="ux_bsa_board_course_section",
            ),
        ]

    def __str__(self) -> str:
        return f"BSA({self.board_id}/{self.course_key} {self.section_label}->{self.lane})"


class ScenarioSectionCapacity(models.Model):
    """The most students seating puts in ONE section of a scenario.

    Overrides the course's ``ScenarioSectionBudget.max_per_section`` for that
    section only (CS289 S1 = 30 while S2 keeps the course's 45). A real engine
    input: seating reads it (``build_section_states_for_scenario``), so the
    quality read, Issues and soft seats follow. The one writer is
    ``core.services.timetable_section_capacity``.

    Keyed by the section's course and number, never by its row: the
    scheduler's write-back deletes and recreates a scenario's sections, so a
    TermSection FK would be lost. A row whose section does not exist is inert.
    """

    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="section_capacities",
    )
    #: The section's ``course_key`` (its code when it has none), as placed.
    course_key = models.TextField()
    #: The section's number (``TermSection.section``), as placed.
    section_label = models.TextField()
    max_students = models.PositiveIntegerField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "scenario_section_capacities"
        constraints = [
            models.UniqueConstraint(
                fields=["scenario", "course_key", "section_label"],
                name="ux_ssc_scenario_course_section",
            ),
        ]

    def __str__(self) -> str:
        return f"SSC({self.scenario_id}/{self.course_key} {self.section_label}={self.max_students})"


class ScenarioSectionHome(models.Model):
    """The department that opened ONE section of a timetable of several departments.

    A real engine input: the seating gives a department's own students its seats
    first. Written when the sections are counted (Generate, "Add section") by
    ``core.services.section_home_plan``. A section without a row is of no
    department: anybody may take its seats.

    Keyed by the section's course and number, never by its row, as its limit is
    (``ScenarioSectionCapacity``). A row whose section does not exist is inert.
    """

    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="section_homes",
    )
    #: The section's ``course_key`` (its code when it has none), as placed.
    course_key = models.TextField()
    #: The section's number (``TermSection.section``), as placed.
    section_label = models.TextField()
    department = models.ForeignKey(
        "Department",
        on_delete=models.PROTECT,
        related_name="timetable_sections",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "scenario_section_homes"
        constraints = [
            models.UniqueConstraint(
                fields=["scenario", "course_key", "section_label"],
                name="ux_ssh_scenario_course_section",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"SSH({self.scenario_id}/{self.course_key} {self.section_label}@{self.department_id})"
        )


class TimeSlotTemplate(models.Model):
    """Class times saved under a name, to generate a timetable with them again.

    ``slots`` are the lecture columns and ``lab_slots`` the lab columns; no lab
    columns means the default ones. ``is_default`` makes the lectures the ones every
    new draft starts from. ``revision`` counts the saves: a save names the one it read.
    """

    name = models.TextField()
    slots = models.JSONField(default=list)
    lab_slots = models.JSONField(
        default=list, db_default=models.Value([], output_field=models.JSONField())
    )
    is_default = models.BooleanField(default=False)
    created_by = models.TextField(blank=True, default="", db_default="")
    revision = models.PositiveIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "time_slot_templates"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="uq_time_slot_template_name"),
        ]

    def __str__(self) -> str:
        return f"SlotTemplate({self.id}/{self.name})"


# ── Timetable Workspace: Cohort Classification ─────────────────


class ScenarioStudentMap(models.Model):
    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="student_maps",
    )
    student_id = models.IntegerField()
    primary_term = models.IntegerField()
    is_cross_term = models.BooleanField(default=False)
    recommended_courses = models.JSONField(default=list)
    recommended_course_keys = models.JSONField(default=list)

    class Meta:
        db_table = "scenario_student_maps"
        constraints = [
            models.UniqueConstraint(
                fields=["scenario", "student_id"],
                name="ux_ssm_scenario_student",
            ),
        ]
        indexes = [
            models.Index(fields=["scenario"], name="idx_ssm_scenario"),
            models.Index(fields=["scenario", "primary_term"], name="idx_ssm_scenario_pt"),
        ]

    def __str__(self) -> str:
        return f"SSM({self.scenario_id}/{self.student_id}→T{self.primary_term})"


class ScenarioStudentCourseRequest(models.Model):
    """Normalised per-student course demand for a timetable scenario.

    ``ScenarioStudentMap`` remains the compact scenario classification snapshot. This
    table is the canonical row-level source for features that need request
    status, priority, blocked reason, or efficient course/student queries.
    """

    STATUS_REQUESTED = "requested"
    STATUS_BLOCKED = "blocked"
    STATUS_SERVED = "served"
    STATUS_IGNORED = "ignored"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = (
        (STATUS_REQUESTED, "Requested"),
        (STATUS_BLOCKED, "Blocked"),
        (STATUS_SERVED, "Served"),
        (STATUS_IGNORED, "Ignored"),
        (STATUS_CANCELLED, "Cancelled"),
    )

    PRIORITY_NORMAL = "normal"
    PRIORITY_GRADUATING = "graduating"
    PRIORITY_MANUAL_APPROVAL = "manual_approval"
    PRIORITY_SPECIAL_CASE = "special_case"
    PRIORITY_CHOICES = (
        (PRIORITY_NORMAL, "Normal"),
        (PRIORITY_GRADUATING, "Graduating"),
        (PRIORITY_MANUAL_APPROVAL, "Manual approval"),
        (PRIORITY_SPECIAL_CASE, "Special case"),
    )

    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="student_course_requests",
    )
    student_id = models.IntegerField()
    course_key = models.TextField()
    course_code = models.TextField()
    course_name = models.TextField(blank=True, default="")
    primary_term = models.IntegerField(null=True, blank=True)
    is_cross_term = models.BooleanField(default=False)
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_REQUESTED)
    priority = models.CharField(max_length=32, choices=PRIORITY_CHOICES, default=PRIORITY_NORMAL)
    reason_blocked = models.CharField(max_length=80, blank=True, default="")
    reason_detail = models.TextField(blank=True, default="")
    source = models.CharField(max_length=64, default="batch_recommender")
    source_payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "scenario_student_course_requests"
        constraints = [
            models.UniqueConstraint(
                fields=["scenario", "student_id", "course_key"],
                name="ux_sscr_scenario_student_course",
            ),
        ]
        indexes = [
            models.Index(fields=["scenario", "course_key"], name="idx_sscr_scenario_course"),
            models.Index(fields=["scenario", "student_id"], name="idx_sscr_scenario_student"),
            models.Index(fields=["scenario", "status"], name="idx_sscr_scenario_status"),
            models.Index(fields=["scenario", "priority"], name="idx_sscr_scenario_priority"),
        ]

    def __str__(self) -> str:
        return f"SSCR({self.scenario_id}/{self.student_id}/{self.course_key})"


class ScenarioSectionBudget(models.Model):
    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="section_budgets",
    )
    course_key = models.TextField(blank=True, null=True)  # noqa: DJ001
    course_code = models.TextField()
    course_name = models.TextField(blank=True, default="")
    department = models.TextField(blank=True, default="")
    credit_hours = models.IntegerField(default=0)
    planned_sections = models.IntegerField(default=0)
    max_per_section = models.IntegerField(default=40)
    total_demand = models.IntegerField(default=0)
    programme_term = models.IntegerField(null=True, blank=True)
    #: The weekly shape this scenario teaches the course in
    #: (``core.services.timetable_meeting_shape``). "" is the credit default;
    #: "2x100" is two 100-minute meetings a week in a lecture room (3 credits
    #: only). Every engine of the scenario reads it from here.
    meeting_pattern = models.CharField(max_length=16, blank=True, default="", db_default="")

    class Meta:
        db_table = "scenario_section_budgets"
        constraints = [
            models.UniqueConstraint(
                fields=["scenario", "course_key"],
                condition=models.Q(course_key__isnull=False) & ~models.Q(course_key=""),
                name="ux_ssb_scenario_course_key",
            ),
            models.CheckConstraint(
                condition=models.Q(meeting_pattern__in=["", "2x100"]),
                name="ck_ssb_meeting_pattern_known",
            ),
        ]
        indexes = [
            models.Index(fields=["scenario"], name="idx_ssb_scenario"),
            models.Index(fields=["scenario", "course_key"], name="idx_ssb_scenario_key"),
        ]

    def __str__(self) -> str:
        return f"Budget({self.scenario_id}/{self.course_key or self.course_code})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self.course_key:
            self.course_key = self.course_code
        super().save(*args, **kwargs)


class BoardStudentLink(models.Model):
    board = models.ForeignKey(
        DeliveryBoard,
        on_delete=models.CASCADE,
        related_name="student_links",
    )
    student_id = models.IntegerField()
    link_type = models.TextField(default="primary")

    class Meta:
        db_table = "board_student_links"
        constraints = [
            models.UniqueConstraint(
                fields=["board", "student_id"],
                name="ux_bsl_board_student",
            ),
        ]
        indexes = [
            models.Index(fields=["board"], name="idx_bsl_board"),
            models.Index(fields=["board", "link_type"], name="idx_bsl_board_type"),
        ]

    def __str__(self) -> str:
        return f"BSL({self.board_id}/{self.student_id}/{self.link_type})"


class PlannerJob(models.Model):
    """PR7 — async planner job audit row.

    Single-web-process async shim. See ``docs/PR7-DOR.md`` for the full
    "what this is not" floor (process-local; not durable across deploys;
    cooperative cancel only; no cross-process recovery).
    """

    STATUS_QUEUED = "queued"
    STATUS_RUNNING = "running"
    STATUS_SUCCEEDED = "succeeded"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = (
        (STATUS_QUEUED, "Queued"),
        (STATUS_RUNNING, "Running"),
        (STATUS_SUCCEEDED, "Succeeded"),
        (STATUS_FAILED, "Failed"),
        (STATUS_CANCELLED, "Cancelled"),
    )

    MODE_OPTIMISE_CURRENT = "optimise_current"
    MODE_FULL_REBUILD = "full_rebuild"
    MODE_OPTIMISE_V2_FULL = "optimise_v2_full"
    MODE_OPTIMISE_V2_CURRENT = "optimise_v2_current"
    #: Build with the `scheduler` subsystem instead of the original placer. Same
    #: scenario scaffold, same students, same section budgets — a different
    #: engine for the one question of where the classes go.
    MODE_SCHEDULER_BUILD = "scheduler_build"
    MODE_CHOICES = (
        (MODE_OPTIMISE_CURRENT, "Optimise current"),
        (MODE_FULL_REBUILD, "Full rebuild"),
        (MODE_OPTIMISE_V2_FULL, "Optimise V2 (full rebuild)"),
        (MODE_OPTIMISE_V2_CURRENT, "Optimise V2 (current)"),
        (MODE_SCHEDULER_BUILD, "New scheduler engine"),
    )

    STAGE_CHOICES = (
        ("greedy", "greedy"),
        ("sa", "sa"),
        ("cpsat", "cpsat"),
        ("chain", "chain"),
        ("rooming_repair", "rooming_repair"),
        # Stages reported by the alternative engine (MODE_SCHEDULER_BUILD).
        ("snapshot", "snapshot"),
        ("solve", "solve"),
        ("rooming", "rooming"),
        ("persist", "persist"),
    )

    id = models.UUIDField(primary_key=True, editable=False)
    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="planner_jobs",
    )
    board = models.ForeignKey(
        DeliveryBoard,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="planner_jobs",
    )
    mode = models.CharField(max_length=32, choices=MODE_CHOICES)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_QUEUED)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="planner_jobs",
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(null=True, blank=True)  # noqa: DJ001
    result_json = models.JSONField(null=True, blank=True)
    last_stage_seen = models.CharField(  # noqa: DJ001
        max_length=32, choices=STAGE_CHOICES, null=True, blank=True
    )
    cancel_requested = models.BooleanField(default=False)
    request_signature = models.CharField(max_length=64, blank=True, default="")
    # Per-request optimiser tuning (strategies, CP-SAT budget, iteration caps)
    # so an async V2 job replays the SAME params the synchronous path used.
    params = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "planner_jobs"
        indexes = [
            models.Index(fields=["scenario", "status"], name="idx_pj_scenario_status"),
            models.Index(fields=["submitted_by", "-submitted_at"], name="idx_pj_user_submitted"),
        ]

    def __str__(self) -> str:
        return f"PlannerJob({self.id}/{self.status})"


class TimetableRepairRun(models.Model):
    """Audited, read-first registration repair analysis run."""

    STATUS_PENDING = "pending"
    STATUS_RUNNING = "running"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending"),
        (STATUS_RUNNING, "Running"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_FAILED, "Failed"),
        (STATUS_CANCELLED, "Cancelled"),
    )

    MODE_CONSERVATIVE = "conservative"
    MODE_BALANCED = "balanced"
    MODE_SIMULATION = "simulation"
    MODE_CHOICES = (
        (MODE_CONSERVATIVE, "Conservative"),
        (MODE_BALANCED, "Balanced"),
        (MODE_SIMULATION, "Simulation"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="repair_runs",
    )
    target_placement = models.ForeignKey(
        SectionPlacement,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="repair_runs",
    )
    target_section = models.ForeignKey(
        TermSection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="repair_runs",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="timetable_repair_runs",
    )
    mode = models.CharField(max_length=24, choices=MODE_CHOICES, default=MODE_CONSERVATIVE)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    requested_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    solver_version = models.CharField(max_length=64, default="repair-readonly-v1")
    constraint_version = models.CharField(max_length=64, default="repair-constraints-v1")
    objective_version = models.CharField(max_length=64, default="conservative-readonly-v1")
    request_payload = models.JSONField(default=dict)
    summary_json = models.JSONField(default=dict)
    before_snapshot = models.JSONField(default=dict)
    error_message = models.TextField(blank=True, default="")

    class Meta:
        db_table = "timetable_repair_runs"
        indexes = [
            models.Index(fields=["scenario", "-requested_at"], name="idx_trr_scenario_time"),
            models.Index(fields=["requested_by", "-requested_at"], name="idx_trr_user_time"),
            models.Index(fields=["status"], name="idx_trr_status"),
        ]

    def __str__(self) -> str:
        return f"RepairRun({self.id}/{self.mode}/{self.status})"


class TimetableRepairCandidate(models.Model):
    """A candidate section move evaluated within a repair run."""

    STATUS_FEASIBLE = "feasible"
    STATUS_REJECTED = "rejected_before_solver"
    STATUS_NOT_SOLVED = "not_solved"
    STATUS_CHOICES = (
        (STATUS_FEASIBLE, "Feasible"),
        (STATUS_REJECTED, "Rejected before solver"),
        (STATUS_NOT_SOLVED, "Not solved"),
    )

    run = models.ForeignKey(
        TimetableRepairRun,
        on_delete=models.CASCADE,
        related_name="candidates",
    )
    candidate_id = models.CharField(max_length=64)
    day = models.TextField()
    start_time = models.TextField()
    end_time = models.TextField()
    room = models.TextField(blank=True, default="")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default=STATUS_NOT_SOLVED)
    solver_status = models.CharField(max_length=32, blank=True, default="not_run")
    score_rank = models.IntegerField(null=True, blank=True)
    metrics_json = models.JSONField(default=dict)
    explanation_json = models.JSONField(default=dict)
    rejection_reasons = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_repair_candidates"
        constraints = [
            models.UniqueConstraint(
                fields=["run", "candidate_id"],
                name="ux_trc_run_candidate",
            ),
        ]
        indexes = [
            models.Index(fields=["run", "status"], name="idx_trc_run_status"),
            models.Index(fields=["run", "score_rank"], name="idx_trc_run_rank"),
        ]

    def __str__(self) -> str:
        return f"RepairCandidate({self.run_id}/{self.candidate_id}/{self.status})"


class TimetableRepairCandidateMetric(models.Model):
    """Normalized scalar metrics for querying and reporting repair candidates."""

    candidate = models.ForeignKey(
        TimetableRepairCandidate,
        on_delete=models.CASCADE,
        related_name="metric_rows",
    )
    metric_key = models.CharField(max_length=160)
    category = models.CharField(max_length=64, blank=True, default="")
    value_number = models.FloatField(null=True, blank=True)
    value_text = models.TextField(blank=True, default="")
    value_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_repair_candidate_metrics"
        constraints = [
            models.UniqueConstraint(
                fields=["candidate", "metric_key"],
                name="ux_trcm_candidate_metric",
            ),
        ]
        indexes = [
            models.Index(fields=["candidate"], name="idx_trcm_candidate"),
            models.Index(fields=["category", "metric_key"], name="idx_trcm_category_key"),
            models.Index(fields=["metric_key"], name="idx_trcm_key"),
        ]

    def __str__(self) -> str:
        return f"RepairCandidateMetric({self.candidate_id}/{self.metric_key})"


class TimetableRepairRejectedCandidate(models.Model):
    """Structured rejection evidence for candidates skipped before solving."""

    run = models.ForeignKey(
        TimetableRepairRun,
        on_delete=models.CASCADE,
        related_name="rejected_candidates",
    )
    candidate = models.ForeignKey(
        TimetableRepairCandidate,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="rejection_rows",
    )
    candidate_key = models.CharField(max_length=64)
    day = models.TextField()
    start_time = models.TextField()
    end_time = models.TextField()
    room = models.TextField(blank=True, default="")
    reasons_json = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_repair_rejected_candidates"
        indexes = [
            models.Index(fields=["run"], name="idx_trrc_run"),
        ]

    def __str__(self) -> str:
        return f"RepairRejected({self.run_id}/{self.candidate_key})"


class TimetableRepairStudentChange(models.Model):
    """Student-level change proposed by a repair candidate."""

    CHANGE_UNCHANGED = "unchanged"
    CHANGE_MOVED = "moved_section"
    CHANGE_NEWLY_REGISTERED = "newly_registered"
    CHANGE_UNRESOLVED = "unresolved"
    CHANGE_LOST = "lost_course"
    CHANGE_LOCKED = "locked"
    CHANGE_CHOICES = (
        (CHANGE_UNCHANGED, "Unchanged"),
        (CHANGE_MOVED, "Moved section"),
        (CHANGE_NEWLY_REGISTERED, "Newly registered"),
        (CHANGE_UNRESOLVED, "Unresolved"),
        (CHANGE_LOST, "Lost course"),
        (CHANGE_LOCKED, "Locked"),
    )

    candidate = models.ForeignKey(
        TimetableRepairCandidate,
        on_delete=models.CASCADE,
        related_name="student_changes",
    )
    student_id = models.IntegerField()
    course_key = models.TextField()
    before_section_id = models.TextField(blank=True, default="")
    after_section_id = models.TextField(blank=True, default="")
    change_type = models.CharField(max_length=32, choices=CHANGE_CHOICES)
    details_json = models.JSONField(default=dict)

    class Meta:
        db_table = "timetable_repair_student_changes"
        indexes = [
            models.Index(fields=["candidate"], name="idx_trsc_candidate"),
            models.Index(fields=["student_id"], name="idx_trsc_student"),
            models.Index(fields=["course_key"], name="idx_trsc_course"),
        ]

    def __str__(self) -> str:
        return f"RepairStudentChange({self.candidate_id}/{self.student_id}/{self.change_type})"


class TimetableRepairSnapshot(models.Model):
    """JSON snapshot used for audit, rollback design, and reproducibility."""

    KIND_BEFORE = "before"
    KIND_AFTER = "after"
    KIND_COMPONENT = "component"
    KIND_CHOICES = (
        (KIND_BEFORE, "Before"),
        (KIND_AFTER, "After"),
        (KIND_COMPONENT, "Component"),
    )

    run = models.ForeignKey(
        TimetableRepairRun,
        on_delete=models.CASCADE,
        related_name="snapshots",
    )
    kind = models.CharField(max_length=24, choices=KIND_CHOICES)
    payload_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_repair_snapshots"
        indexes = [
            models.Index(fields=["run", "kind"], name="idx_trs_run_kind"),
        ]

    def __str__(self) -> str:
        return f"RepairSnapshot({self.run_id}/{self.kind})"


class TimetableRepairSolverLog(models.Model):
    """Compact solver/audit events for one repair run."""

    run = models.ForeignKey(
        TimetableRepairRun,
        on_delete=models.CASCADE,
        related_name="solver_logs",
    )
    candidate = models.ForeignKey(
        TimetableRepairCandidate,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="solver_logs",
    )
    level = models.CharField(max_length=16, default="info")
    message = models.TextField()
    payload_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_repair_solver_logs"
        indexes = [
            models.Index(fields=["run", "created_at"], name="idx_trsl_run_time"),
        ]

    def __str__(self) -> str:
        return f"RepairSolverLog({self.run_id}/{self.level})"


class TimetableRepairApproval(models.Model):
    """Approval gate for future apply/rollback flows."""

    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_APPLIED = "applied"
    STATUS_ROLLED_BACK = "rolled_back"
    STATUS_CHOICES = (
        (STATUS_PENDING, "Pending"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_REJECTED, "Rejected"),
        (STATUS_APPLIED, "Applied"),
        (STATUS_ROLLED_BACK, "Rolled back"),
    )

    run = models.ForeignKey(
        TimetableRepairRun,
        on_delete=models.CASCADE,
        related_name="approvals",
    )
    candidate = models.ForeignKey(
        TimetableRepairCandidate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approvals",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requested_timetable_repair_approvals",
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="decided_timetable_repair_approvals",
    )
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_PENDING)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "timetable_repair_approvals"
        indexes = [
            models.Index(fields=["run", "status"], name="idx_tra_run_status"),
        ]

    def __str__(self) -> str:
        return f"RepairApproval({self.run_id}/{self.status})"


class TimetableRepairGlobalPlan(models.Model):
    """Coordinated programme/level repair plan built from fresh repair runs."""

    STATUS_DRAFT = "draft"
    STATUS_APPROVED = "approved"
    STATUS_APPLIED = "applied"
    STATUS_ROLLED_BACK = "rolled_back"
    STATUS_FAILED = "failed"
    STATUS_EMPTY = "empty"
    STATUS_CHOICES = (
        (STATUS_DRAFT, "Draft"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_APPLIED, "Applied"),
        (STATUS_ROLLED_BACK, "Rolled back"),
        (STATUS_FAILED, "Failed"),
        (STATUS_EMPTY, "Empty"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="repair_global_plans",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requested_timetable_repair_global_plans",
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="decided_timetable_repair_global_plans",
    )
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    scope_program = models.CharField(max_length=64, blank=True, default="")
    scope_nominal_term = models.IntegerField(null=True, blank=True)
    mode = models.CharField(
        max_length=24,
        choices=TimetableRepairRun.MODE_CHOICES,
        default=TimetableRepairRun.MODE_CONSERVATIVE,
    )
    request_signature = models.CharField(max_length=64)
    request_payload = models.JSONField(default=dict)
    simulation_json = models.JSONField(default=dict)
    summary_json = models.JSONField(default=dict)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    rolled_back_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "timetable_repair_global_plans"
        indexes = [
            models.Index(fields=["scenario", "-created_at"], name="idx_trgp_scenario_time"),
            models.Index(fields=["status"], name="idx_trgp_status"),
            models.Index(fields=["request_signature"], name="idx_trgp_signature"),
        ]

    def __str__(self) -> str:
        return f"RepairGlobalPlan({self.id}/{self.status})"


class TimetableRepairGlobalPlanItem(models.Model):
    """One applyable repair candidate selected into a global repair plan."""

    STATUS_READY = "ready"
    STATUS_APPROVED = "approved"
    STATUS_APPLIED = "applied"
    STATUS_ROLLED_BACK = "rolled_back"
    STATUS_SKIPPED = "skipped"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = (
        (STATUS_READY, "Ready"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_APPLIED, "Applied"),
        (STATUS_ROLLED_BACK, "Rolled back"),
        (STATUS_SKIPPED, "Skipped"),
        (STATUS_FAILED, "Failed"),
    )

    plan = models.ForeignKey(
        TimetableRepairGlobalPlan,
        on_delete=models.CASCADE,
        related_name="items",
    )
    sequence = models.PositiveIntegerField()
    repair_run = models.ForeignKey(
        TimetableRepairRun,
        on_delete=models.CASCADE,
        related_name="global_plan_items",
    )
    candidate = models.ForeignKey(
        TimetableRepairCandidate,
        on_delete=models.CASCADE,
        related_name="global_plan_items",
    )
    placement = models.ForeignKey(
        SectionPlacement,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="repair_global_plan_items",
    )
    course_key = models.TextField(blank=True, default="")
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_READY)
    metrics_json = models.JSONField(default=dict)
    impact_json = models.JSONField(default=dict)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "timetable_repair_global_plan_items"
        constraints = [
            models.UniqueConstraint(fields=["plan", "sequence"], name="ux_trgpi_plan_sequence"),
            models.UniqueConstraint(fields=["plan", "repair_run"], name="ux_trgpi_plan_run"),
            models.UniqueConstraint(fields=["plan", "candidate"], name="ux_trgpi_plan_candidate"),
        ]
        indexes = [
            models.Index(fields=["plan", "status"], name="idx_trgpi_plan_status"),
            models.Index(fields=["repair_run"], name="idx_trgpi_run"),
            models.Index(fields=["candidate"], name="idx_trgpi_candidate"),
        ]

    def __str__(self) -> str:
        return f"RepairGlobalPlanItem({self.plan_id}/{self.sequence}/{self.status})"


class TimetableRepairJob(models.Model):
    """Durable queue row for repair analysis and simulation work."""

    STATUS_QUEUED = "queued"
    STATUS_RUNNING = "running"
    STATUS_SUCCEEDED = "succeeded"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = (
        (STATUS_QUEUED, "Queued"),
        (STATUS_RUNNING, "Running"),
        (STATUS_SUCCEEDED, "Succeeded"),
        (STATUS_FAILED, "Failed"),
        (STATUS_CANCELLED, "Cancelled"),
    )

    KIND_ANALYSIS = "repair_analysis"
    KIND_SIMULATION = "repair_simulation"
    KIND_CHOICES = (
        (KIND_ANALYSIS, "Repair analysis"),
        (KIND_SIMULATION, "Repair simulation"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=32, choices=KIND_CHOICES)
    scenario = models.ForeignKey(
        TimetableScenario,
        on_delete=models.CASCADE,
        related_name="repair_jobs",
    )
    repair_run = models.ForeignKey(
        TimetableRepairRun,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="timetable_repair_jobs",
    )
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_QUEUED)
    request_signature = models.CharField(max_length=64)
    cache_fingerprint = models.CharField(max_length=64, blank=True, default="")
    request_payload = models.JSONField(default=dict)
    progress_json = models.JSONField(default=dict)
    result_json = models.JSONField(default=dict)
    error_message = models.TextField(blank=True, default="")
    cancel_requested = models.BooleanField(default=False)
    attempt_count = models.IntegerField(default=0)
    locked_by = models.CharField(max_length=128, blank=True, default="")
    locked_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "timetable_repair_jobs"
        indexes = [
            models.Index(
                fields=["kind", "status", "submitted_at"], name="idx_trj_kind_status_time"
            ),
            models.Index(fields=["scenario", "kind", "status"], name="idx_trj_scenario_kind"),
            models.Index(fields=["submitted_by", "-submitted_at"], name="idx_trj_user_submitted"),
            models.Index(fields=["request_signature"], name="idx_trj_signature"),
        ]

    def __str__(self) -> str:
        return f"RepairJob({self.id}/{self.kind}/{self.status})"


# ── Adviser conversations ────────────────────────────────────────
#
# The chat previously kept its history in a JavaScript array — last eight turns,
# gone on reload. Nothing was stored, so there was nothing for a student to return
# to, nothing for an adviser to review, and nothing to attach feedback or an
# escalation to. Every one of those depends on messages existing.
#
# student_id is a plain indexed integer rather than a ForeignKey, matching
# StudentLoginOTP: the students table is externally sourced and re-imported, and a
# FK would let a refresh cascade away a student's conversation history.


class AdvisorConversation(models.Model):
    """One chat thread belonging to exactly one student."""

    STATUS_ACTIVE = "ACTIVE"
    STATUS_ARCHIVED = "ARCHIVED"
    STATUS_ESCALATED = "ESCALATED"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_ARCHIVED, "Archived"),
        (STATUS_ESCALATED, "Escalated"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student_id = models.IntegerField(db_index=True)
    title = models.TextField(blank=True, default="")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_message_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "advisor_conversations"
        # `-last_message_at` alone is not portable: SQLite sorts NULLs last on a
        # descending column, PostgreSQL sorts them first. A conversation whose send
        # failed before any message landed would therefore sit at the bottom in
        # development and at the top in production. Say which we mean.
        ordering = [F("last_message_at").desc(nulls_last=True), "-created_at"]
        indexes = [
            models.Index(fields=["student_id", "-last_message_at"], name="idx_adv_conv_student"),
        ]

    def __str__(self) -> str:
        return f"Conversation({self.id}/{self.student_id})"


class FinalDisposition(models.TextChoices):
    """What the final student-visible answer did.

    FAILED is separate from ABSTAIN on purpose: abstaining is a decision the
    adviser made about the evidence, while failing is the adviser never getting to
    decide. An escalation queue that cannot tell them apart fills with outages.
    """

    PASS = "PASS", "Answered"
    ABSTAIN = "ABSTAIN", "Declined to answer"
    ESCALATE = "ESCALATE", "Sent to a human adviser"
    FAILED = "FAILED", "Could not be produced"


class AdvisorMessage(models.Model):
    """One turn: its student-visible body and an optional safe view model.

    Raw tool results and judge traces are deliberately absent: they name database
    tables, quote row counts and cohort statistics. ``evidence_audit`` retains only
    redacted hashes and closed outcome categories, and the presentation field
    accepts only a server-whitelisted student display snapshot.
    """

    ROLE_STUDENT = "STUDENT"
    ROLE_ASSISTANT = "ASSISTANT"
    ROLE_CHOICES = [(ROLE_STUDENT, "Student"), (ROLE_ASSISTANT, "Assistant")]

    ROUTE_AGENT = "AGENT"
    ROUTE_SEEDED_FALLBACK = "SEEDED_FALLBACK"
    ROUTE_CHOICES = [(ROUTE_AGENT, "Agent loop"), (ROUTE_SEEDED_FALLBACK, "Seeded fallback")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(
        AdvisorConversation, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=16, choices=ROLE_CHOICES)
    content = models.TextField()
    presentation = models.JSONField(default=dict, blank=True)

    # How the answer was reached. Per-message rather than per-conversation because a
    # single thread mixes grounded policy answers with pure student-data ones, and
    # "was this grounded?" has to be answerable turn by turn.
    answer_mode = models.CharField(max_length=16, blank=True, default="")
    grounding_state = models.CharField(max_length=24, blank=True, default="")

    #: What the FINAL, validated answer did — not what the policies permitted. A
    #: rule marked PROHIBITED_FOR_DECISION constrains the answer; it does not by
    #: itself mean the turn abstained, because the same rule can be explained
    #: perfectly well in general terms.
    final_disposition = models.CharField(
        max_length=24, choices=FinalDisposition.choices, blank=True, default=""
    )

    #: Why the answer stopped where it did. Server-set from a closed vocabulary —
    #: an adviser triages on these, so a free-text reason is a category nobody can
    #: count. Written once, from the final result, in the same transaction as the
    #: answer and its citations.
    reason_codes = models.JSONField(default=list, blank=True)

    #: Structured only, and `[]` when the runtime produces nothing. Never extracted
    #: from the Arabic answer: parsing prose for "what was missing" invents a
    #: machine-readable field out of a sentence written for a person.
    missing_information = models.JSONField(default=list, blank=True)

    #: Bumped when the meaning of a stored outcome changes, so a reader can tell a
    #: row written under different rules from one it can interpret. Rows written
    #: before this contract existed carry "", which is not any version.
    outcome_schema_version = models.CharField(max_length=16, blank=True, default="")

    model_name = models.CharField(max_length=120, blank=True, default="")
    model_revision = models.CharField(max_length=120, blank=True, default="")
    route = models.CharField(max_length=24, choices=ROUTE_CHOICES, blank=True, default="")
    prompt_version = models.CharField(max_length=40, blank=True, default="")

    #: Redacted operator provenance only. This never contains the prompt, answer,
    #: tool arguments or tool results: only closed categories and sha256 hashes of
    #: the typed provider-visible evidence. Old and non-assistant rows are ``{}``.
    evidence_audit = models.JSONField(default=dict, blank=True)

    # Set by the client per send. A retry after a dropped response reuses it, so a
    # network failure cannot turn one question into two stored turns.
    idempotency_key = models.CharField(max_length=64, blank=True, default="", db_index=True)

    # Server-owned provenance for channel-specific evidence boundaries. Unlike
    # idempotency_key this is never copied from request JSON, so a web client
    # cannot label a full-record answer as safe Telegram history.
    generation_profile = models.CharField(
        max_length=32,
        blank=True,
        default="",
        editable=False,
    )

    # sha256 of the request that produced this turn. The unique key alone cannot
    # tell a genuine retry from a different question sent under a reused key; with
    # this, the first is replayed and the second is refused.
    request_hash = models.CharField(max_length=64, blank=True, default="")

    # Without a status, a crash between saving the student's message and saving the
    # assistant's leaves a half-turn that is indistinguishable from a question still
    # being answered — so a retry either duplicates it or is wrongly refused.
    STATUS_PENDING = "PENDING"
    STATUS_COMPLETED = "COMPLETED"
    STATUS_FAILED = "FAILED"
    STATUS_ABSTAINED = "ABSTAINED"
    STATUS_ESCALATED = "ESCALATED"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_FAILED, "Failed"),
        (STATUS_ABSTAINED, "Abstained"),
        (STATUS_ESCALATED, "Escalated"),
    ]
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_COMPLETED)

    # Position in the conversation, 1-based. `created_at` alone cannot order a
    # thread: two messages written in the same request land in the SAME microsecond
    # on a coarse system clock, and the UUID primary key is random, so the tiebreak
    # reversed question and answer. A chat that can render the reply above the
    # question is not a chat.
    sequence = models.PositiveIntegerField(default=0, db_index=True)

    # Which question this answers. Pairing by "first assistant row at or after the
    # question" is wrong the moment turns finish out of order — a resumed retry is
    # written AFTER answers to later questions, so the heuristic hands the student a
    # cited answer to a question they did not ask. Null on student turns, and on
    # assistant rows written before this column existed.
    in_reply_to = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="answers"
    )

    # When generation was claimed. A PENDING row is only trustworthy while something
    # is still working on it; if the worker is killed mid-call nothing ever moves it
    # on, and without an age the turn is stuck exactly as FAILED used to be.
    generation_started_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "advisor_messages"
        # `sequence` first: it is the only field guaranteed to increase within a
        # conversation. `created_at` stays as the fallback for rows written before
        # the column existed, which all carry sequence 0.
        ordering = ["sequence", "created_at"]
        indexes = [
            models.Index(fields=["conversation", "created_at"], name="idx_adv_msg_conv"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["conversation", "idempotency_key"],
                condition=models.Q(idempotency_key__gt=""),
                name="uq_adv_msg_idempotency",
            )
        ]

    def __str__(self) -> str:
        return f"Message({self.id}/{self.role})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Claim the next position in the conversation on first write.

        Computed here rather than by the callers, because a message written without
        one silently sorts to the front — and both write paths already run inside a
        transaction, which is what makes max+1 safe against the concurrent send the
        idempotency key exists to catch.
        """
        if not self.sequence and self.conversation_id:
            from django.db.models import Max

            highest = (
                AdvisorMessage.objects.filter(conversation_id=self.conversation_id)
                .aggregate(top=Max("sequence"))
                .get("top")
                or 0
            )
            self.sequence = highest + 1
        super().save(*args, **kwargs)


class AdvisorMessageCitation(models.Model):
    """A SNAPSHOT of the citation shown, not a pointer to the current record.

    Policies get revised. A foreign key would silently rewrite history: an answer
    given under edition 3 page 24 would later display whatever that policy says
    now, and the student's record of the advice would no longer match the advice.
    The version hash makes a later divergence detectable rather than invisible.
    """

    VALID = "VALID"
    INVALID = "INVALID"
    VALIDATION_CHOICES = [(VALID, "Valid"), (INVALID, "Invalid")]

    message = models.ForeignKey(AdvisorMessage, on_delete=models.CASCADE, related_name="citations")
    policy_id = models.CharField(max_length=120)
    document_title = models.TextField(blank=True, default="")
    edition = models.CharField(max_length=60, blank=True, default="")
    page = models.CharField(max_length=40, blank=True, default="")

    effective_from = models.CharField(max_length=40, blank=True, default="")
    effective_to = models.CharField(max_length=40, blank=True, default="")
    authority_status = models.CharField(max_length=40, blank=True, default="")

    validation_status = models.CharField(max_length=16, choices=VALIDATION_CHOICES, default=VALID)
    source_version_hash = models.CharField(max_length=64, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "advisor_message_citations"
        ordering = ["id"]
        indexes = [
            models.Index(fields=["message"], name="idx_adv_cit_message"),
            models.Index(fields=["policy_id"], name="idx_adv_cit_policy"),
        ]

    def __str__(self) -> str:
        return f"Citation({self.policy_id} p{self.page})"


class AdvisorFeedback(models.Model):
    """One current verdict per student per assistant message."""

    HELPFUL = "HELPFUL"
    NOT_HELPFUL = "NOT_HELPFUL"
    RATING_CHOICES = [(HELPFUL, "Helpful"), (NOT_HELPFUL, "Not helpful")]

    #: Offered on a negative rating. A closed set so the reasons can be counted;
    #: free text stays available for what the list does not cover.
    REASON_CODES = [
        "answer_incorrect",
        "did_not_understand_question",
        "information_outdated",
        "missing_details",
        "citation_not_helpful",
        "too_long",
        "needed_human_adviser",
    ]

    message = models.ForeignKey(AdvisorMessage, on_delete=models.CASCADE, related_name="feedback")
    student_id = models.IntegerField(db_index=True)
    rating = models.CharField(max_length=16, choices=RATING_CHOICES)
    reason_codes = models.JSONField(default=list, blank=True)
    comment = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "advisor_feedback"
        constraints = [
            models.UniqueConstraint(
                fields=["message", "student_id"], name="uq_adv_feedback_message_student"
            )
        ]
        indexes = [
            models.Index(fields=["rating"], name="idx_adv_fb_rating"),
        ]

    def __str__(self) -> str:
        return f"Feedback({self.message_id}/{self.rating})"


class AdvisorEscalation(models.Model):
    """A case handed to a human adviser, anchored to the turn that produced it.

    Anchored, not free-form: a support ticket that arrives without the question,
    the answer and the sources it rested on makes the adviser reconstruct the
    conversation before they can begin, and reconstruct it from the student's
    memory of it. The source message is therefore required, and the evidence
    travels with the case.

    `evidence_snapshot` is a FROZEN copy for the same reason the citation rows
    are: an escalation is a record of what was said at the time. If it were
    rebuilt from live policies and a live student record, a case opened today
    would quietly change its own facts before anyone read it — and the adviser
    would be answering a question the student never asked.
    """

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        ASSIGNED = "ASSIGNED", "Assigned"
        NEEDS_INFORMATION = "NEEDS_INFORMATION", "Needs information"
        RESOLVED = "RESOLVED", "Resolved"
        CLOSED = "CLOSED", "Closed"

    #: A case stops blocking a new one for the same turn once it reaches these.
    TERMINAL_STATUSES = (Status.RESOLVED, Status.CLOSED)

    class Reason(models.TextChoices):
        """Why this case was sent to a person.

        The SAME vocabulary the assistant turn uses, and deliberately not the same
        value. The message records why the ANSWER was limited; this records why a
        HUMAN was asked. A student who simply wants a person to look at a perfectly
        good answer produces STUDENT_REQUESTED here while the turn keeps whatever
        constrained it — which was nothing.

        Set by the server. A reason the student can choose is a reason the student
        can be wrong about, and it is what the adviser queue sorts on.
        """

        PROHIBITED_FOR_DECISION = (
            "PROHIBITED_FOR_DECISION",
            "The regulation reserves this decision to a person",
        )
        POLICY_NOT_FOUND = ("POLICY_NOT_FOUND", "No approved policy governs the question")
        POLICY_UNAVAILABLE = ("POLICY_UNAVAILABLE", "The policy store could not be consulted")
        STUDENT_DATA_MISSING = ("STUDENT_DATA_MISSING", "Required student facts were unavailable")
        PROCEDURE_NOT_DOCUMENTED = (
            "PROCEDURE_NOT_DOCUMENTED",
            "The procedure is not written down",
        )
        CONFLICTING_AUTHORITIES = (
            "CONFLICTING_AUTHORITIES",
            "Sources disagree and a person must choose",
        )
        JUDGE_REJECTED = ("JUDGE_REJECTED", "The answer did not survive review")
        MODEL_UNAVAILABLE = ("MODEL_UNAVAILABLE", "No answer could be produced")
        STUDENT_REQUESTED = ("STUDENT_REQUESTED", "The student asked for a human adviser")
        OUTPUT_NOT_GROUNDED = (
            "OUTPUT_NOT_GROUNDED",
            "The answer named identifiers the evidence does not support",
        )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    #: What the student and the adviser quote to each other. Stored rather than
    #: derived from the primary key: a reference that is a slice of the UUID hands
    #: out part of an internal identifier every time it is read aloud, and it is
    #: unreadable over a telephone. Allocated once, never changed — a case number
    #: that moves is worse than no case number.
    reference = models.CharField(max_length=24, unique=True, editable=False)

    # Real foreign keys: conversations and messages are OUR tables, so referential
    # integrity is free and a deleted conversation must not leave orphan cases.
    # `student_id` stays a bare integer — the same convention as the conversation
    # itself, because Student rows are re-imported wholesale and a cascade would
    # delete a student's case history on the next import.
    conversation = models.ForeignKey(
        AdvisorConversation, on_delete=models.CASCADE, related_name="escalations"
    )
    source_message = models.ForeignKey(
        AdvisorMessage, on_delete=models.CASCADE, related_name="escalations"
    )
    student_id = models.IntegerField(db_index=True)

    reason_code = models.CharField(max_length=32, choices=Reason.choices)
    student_note = models.TextField(blank=True, default="")

    #: Written for the adviser, from student-visible messages and an allowlist —
    #: never from the agent trace.
    generated_summary = models.TextField(blank=True, default="")
    evidence_snapshot = models.JSONField(default=dict, blank=True)

    status = models.CharField(max_length=24, choices=Status.choices, default=Status.OPEN)
    assigned_adviser_id = models.CharField(max_length=64, blank=True, default="")

    #: Adviser-only. Never serialised to the student: the case is about them, the
    #: working notes on it are not addressed to them.
    adviser_notes = models.TextField(blank=True, default="")

    #: What the adviser decided, written TO the student. A separate field from the
    #: notes above and not a repurposing of them: the moment one field has to serve
    #: both audiences, the first request to show the student an outcome publishes
    #: the internal discussion that reached it.
    resolution_message = models.TextField(blank=True, default="")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="advisor_escalations_resolved",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "advisor_escalations"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["student_id", "-created_at"], name="idx_adv_esc_student"),
            models.Index(fields=["status", "-created_at"], name="idx_adv_esc_status"),
            models.Index(fields=["assigned_adviser_id"], name="idx_adv_esc_adviser"),
        ]
        constraints = [
            # One LIVE case per turn. Pressing the button twice is the same request,
            # not two, and two open cases for one question means two advisers can
            # answer it differently. Resolved and closed cases are excluded so a
            # question that comes back later can be raised again.
            models.UniqueConstraint(
                fields=["source_message"],
                condition=~models.Q(status__in=("RESOLVED", "CLOSED")),
                name="uq_adv_esc_one_open_per_message",
            )
        ]

    def __str__(self) -> str:
        return f"{self.reference}({self.status})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self.reference:
            self.reference = allocate_escalation_reference()
        super().save(*args, **kwargs)


class RateLimitBucket(models.Model):
    """One counter, shared by every worker.

    A row rather than a dict or a cache entry, because the count has to survive
    both a second gunicorn worker and a restart, and because it has to be
    incremented atomically — `select_for_update` on a row gives that, while the
    database cache backend's `incr` is a get followed by a set.
    """

    #: "<budget>:<student_id>". The budget names the RESOURCE, not the endpoint, so
    #: two doors onto the same expensive work cannot each be given a full allowance.
    key = models.CharField(max_length=200, primary_key=True)
    window_start = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)
    #: What was spent in the window before this one. Carried forward so a new
    #: window does not hand back the whole allowance at its boundary.
    previous_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "rate_limit_buckets"
        indexes = [models.Index(fields=["window_start"], name="idx_ratelimit_window")]

    def __str__(self) -> str:
        return f"{self.key}={self.count}"


class AdvisorReferenceCounter(models.Model):
    """One row per year, holding the last case number issued.

    Counting existing rows and adding one is the obvious approach and it is wrong:
    two students escalating at the same moment both read the same count and both
    claim the same number, and a case number that is not unique is not a reference
    at all. Allocation locks this row instead.
    """

    year = models.PositiveIntegerField(primary_key=True)
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "advisor_reference_counters"

    def __str__(self) -> str:
        return f"{self.year}:{self.last_number}"


def allocate_escalation_reference(*, year: int | None = None) -> str:
    """The next case number, claimed under a row lock.

    Zero-padded and year-scoped so it reads over a telephone and sorts by hand:
    ADV-2026-00184.
    """
    from django.utils import timezone

    year = year or timezone.now().year
    with transaction.atomic():
        counter, _ = AdvisorReferenceCounter.objects.select_for_update().get_or_create(year=year)
        counter.last_number += 1
        counter.save(update_fields=["last_number"])
        return f"ADV-{year}-{counter.last_number:05d}"


class AdvisorEscalationEvent(models.Model):
    """Who did what to a case, and when.

    Append-only. A case's own columns hold its current state; this holds how it
    got there, which is the part anyone asking "why was this closed?" actually
    needs. Note and response bodies are NOT copied in — they live on the case and
    are edited there, and a duplicate that drifts is worse than a pointer.
    """

    class Kind(models.TextChoices):
        OPENED = "OPENED", "Opened by the student"
        VIEWED = "VIEWED", "Opened by an adviser"
        ASSIGNED = "ASSIGNED", "Assigned"
        STATUS_CHANGED = "STATUS_CHANGED", "Status changed"
        NOTE_ADDED = "NOTE_ADDED", "Internal note added"
        RESPONSE_RECORDED = "RESPONSE_RECORDED", "Reply to the student recorded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    escalation = models.ForeignKey(
        AdvisorEscalation, on_delete=models.CASCADE, related_name="events"
    )
    #: Null for the student's own action: they are identified by the case, and a
    #: staff user row would be the wrong thing to point at.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="advisor_escalation_events",
    )
    actor_label = models.CharField(max_length=120, blank=True, default="")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    from_status = models.CharField(max_length=24, blank=True, default="")
    to_status = models.CharField(max_length=24, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "advisor_escalation_events"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["escalation", "created_at"], name="idx_adv_evt_case"),
        ]

    def __str__(self) -> str:
        return f"{self.kind}@{self.escalation_id}"


class PlannerDraft(models.Model):
    """A timetable request handed from one screen to another, by reference.

    The chat says "I have put those courses in your planner" and sends the student
    to a link. The obvious way to do that is a query string carrying the course
    codes — and a query string is written by whoever is holding the keyboard, so
    the planner would be taking its subject matter from the address bar.

    A row instead. The link carries an opaque id; everything the planner acts on is
    read back from here under the student's own principal, and every code and
    section in it is re-validated against what that student may actually take. The
    draft is a convenience for carrying a selection across a navigation, never a
    grant of authority over its contents.

    Deliberately narrow: course codes, optional fixed sections, the retain choice,
    where it came from, and when it dies. No tool results, no model reasoning, no
    retrieved policies — a draft is an input to a screen, not a transcript.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    #: Bare integer, the external-table convention used throughout the adviser: a
    #: roster re-import must not cascade a student's drafts away.
    student_id = models.IntegerField(db_index=True)

    #: WHICH term is being planned. Part of the draft, not a parameter of the
    #: generate call: the term decides which registrations count as "current", so a
    #: draft that took it from the request could be generated twice, for two
    #: different terms, under one version — and the second answer would be served
    #: from the first one's cache. Set once, from the project's configured
    #: defaults, and only changed by editing the draft.
    academic_year = models.CharField(max_length=4, default="", blank=True)
    term = models.CharField(max_length=1, default="", blank=True)

    #: ["CS113", "AI221"] — codes only. Never section ids, never free text.
    course_codes = models.JSONField(default=list, blank=True)
    #: {"AI221": 4213} — course code to term_section id, for the ones the student
    #: pinned. A course absent from here is one the planner may choose freely.
    fixed_sections = models.JSONField(default=dict, blank=True)
    keep_current_sections = models.BooleanField(default=True)
    #: What the student asked to change about the courses they already hold: codes that
    #: may take another section, and codes they ask to drop. A held course in neither
    #: keeps its section. Codes only, never a copy of the registration: which courses
    #: ARE held is read from the record each time (`services.student_plan`).
    #:
    #: Nullable although NULL and [] mean the same thing (nothing asked): the release
    #: before this one inserts drafts without these columns, and PostgreSQL keeps no
    #: default for a column added by a migration, so NOT NULL would break opening the
    #: planner during a deployment and after a rollback.
    open_courses = models.JSONField(default=list, null=True, blank=True)
    dropped_courses = models.JSONField(default=list, null=True, blank=True)

    #: Where it came from, so a draft opened from chat can point back at the turn
    #: that produced it. Null for one the student built on the planner itself.
    source_message = models.ForeignKey(
        "AdvisorMessage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="planner_drafts",
    )

    #: Bumped by every change to the selection. A confirmation token is bound to a
    #: version, so editing the draft after confirming invalidates the confirmation —
    #: otherwise a student could confirm a harmless rebuild, change what it contains,
    #: and have the old approval carry.
    version = models.PositiveIntegerField(default=1)

    #: A HASH of the server-issued token, never the token. A posted
    #: `"confirmed": true` is written by whoever holds the keyboard; this is not.
    #: Bound to (student, draft, version) and single-use, so it authorises exactly
    #: one generation of exactly the inputs the student was shown when they
    #: confirmed — not whatever the draft becomes afterwards.
    rebuild_token_hash = models.CharField(max_length=64, blank=True, default="")
    rebuild_token_version = models.PositiveIntegerField(default=0)
    rebuild_token_expires_at = models.DateTimeField(null=True, blank=True)

    #: THE generated result, persisted rather than recomputed. The solver randomises
    #: and the catalogue moves, so regenerating on reload would quietly show a
    #: different set of timetables than the one the student was comparing.
    alternatives = models.JSONField(default=list, blank=True)
    #: The draft version this generation belongs to, as a COLUMN rather than a key
    #: inside `generated_inputs`, so it can be compared inside a conditional UPDATE.
    #: That single statement is what makes "one generation per version" hold on a
    #: backend without row locks: `select_for_update` is silently a no-op on SQLite,
    #: so a rule that rested on it alone would be enforced in production and merely
    #: hoped for everywhere the project actually runs its tests.
    generated_version = models.PositiveIntegerField(default=0)
    generated_at = models.DateTimeField(null=True, blank=True)
    #: What the alternatives were generated FROM, so a later request can tell whether
    #: the world moved underneath them: the validated courses, the pins, the retain
    #: choice, and the baseline the solver actually saw.
    generated_inputs = models.JSONField(default=dict, blank=True)
    #: Bumps when the shape of a stored result changes, so an old row is detectable
    #: rather than silently misread.
    generation_schema_version = models.CharField(max_length=16, blank=True, default="")

    #: The student's preference. NOT a registration, and nothing downstream may
    #: treat it as one.
    selected_alternative = models.CharField(max_length=200, blank=True, default="")
    selected_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    #: A hand-off, not a saved plan. An old draft describes a catalogue that may no
    #: longer exist, so it expires rather than lingering as a stale suggestion.
    expires_at = models.DateTimeField()

    class Meta:
        db_table = "planner_drafts"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["student_id", "-created_at"], name="idx_draft_student"),
            models.Index(fields=["expires_at"], name="idx_draft_expiry"),
        ]

    def __str__(self) -> str:
        return f"Draft({self.id}/{self.student_id})"

    @property
    def is_live(self) -> bool:
        from django.utils import timezone

        return self.expires_at > timezone.now()

    @property
    def has_current_generation(self) -> bool:
        """Whether a generation has RUN for this draft's current version.

        A generation belongs to the version that produced it. Change the selection
        and the stored timetables are about something else — showing them would be
        answering a question the student has already moved on from.

        Deliberately NOT `bool(self.alternatives)`. "The solver found nothing" is a
        result, and reading it as "nothing has run yet" made the one case that most
        needs explaining behave worst: the retry re-ran the solver for a version
        that already had an answer, the spent confirmation made that retry ask for
        permission again, and the `unplaced` reasons — the only useful output when
        there are no timetables — were computed, stored, and then withheld from the
        student because they hung off this same flag.
        """
        return self.generated_version != 0 and self.generated_version == self.version


# ---------------------------------------------------------------------------
# Student feedback on their expected timetable
# ---------------------------------------------------------------------------
#
# A student tells their academic advisor what is wrong with the timetable they
# have been shown for a term; the advisor answers, and the department sees what
# students report about each section. These tables hold that record and nothing
# else: they never write, and are never joined into, the timetable itself.
#
# EVERYTHING IS ANCHORED BY VALUE. Expected rows are deleted and recreated on
# every registration-plan re-import, scrapes rewrite a shared section's meetings,
# and the next term's import reuses TermSection ids. A foreign key into any of
# them would either cascade the feedback away or point at a section the student
# never saw, so a point stores the section's id as a plain integer beside a frozen
# copy of what the student was shown. `student_id` is a bare integer for the
# reason AdvisorEscalation's is: Student rows are re-imported wholesale.
#
# TEXT COPIED FROM ELSEWHERE IS STORED AS TEXT. Advisor ids, programmes, standing,
# course names and staff labels are copied from unbounded columns (some advisor
# ids hold whole Arabic names), and a bounded copy fails only on PostgreSQL.
#
# THE CHOICES LIVE AT MODULE LEVEL so the database checks below are built from the
# same values as the model fields. A choice added to one and not the other then
# shows up as a migration, not as a row the database silently refuses or allows.


class TimetableFeedbackStatus(models.TextChoices):
    SUBMITTED = "SUBMITTED", "Submitted"
    IN_REVIEW = "IN_REVIEW", "In review"
    NEEDS_INFORMATION = "NEEDS_INFORMATION", "Needs information from the student"
    FORWARDED = "FORWARDED", "Forwarded to the department"
    ANSWERED = "ANSWERED", "Answered"
    CLOSED = "CLOSED", "Closed"
    WITHDRAWN = "WITHDRAWN", "Withdrawn by the student"


#: A case stops counting as open once it reaches one of these. ANSWERED is
#: deliberately NOT here: the student still confirms the answer or reopens it.
TIMETABLE_FEEDBACK_TERMINAL_STATUSES = (
    TimetableFeedbackStatus.CLOSED.value,
    TimetableFeedbackStatus.WITHDRAWN.value,
)


class TimetableFeedbackCloseReason(models.TextChoices):
    DUPLICATE = "DUPLICATE", "Duplicate of another case"
    NOT_APPLICABLE = "NOT_APPLICABLE", "Not something the timetable can change"
    TERM_ENDED = "TERM_ENDED", "The term has ended"
    ANSWER_ACCEPTED = "ANSWER_ACCEPTED", "The student accepted the answer"
    NO_REPLY_AFTER_ANSWER = "NO_REPLY_AFTER_ANSWER", "No reply after the answer"
    OTHER = "OTHER", "Other"


class TimetableFeedbackAnchorKind(models.TextChoices):
    SECTION = "SECTION", "One section"
    TIMETABLE = "TIMETABLE", "The whole timetable"
    NO_FORECAST = "NO_FORECAST", "No timetable prepared"


class TimetableFeedbackReason(models.TextChoices):
    # About one section.
    TIME_CLASH = "TIME_CLASH", "Clashes with another course"
    TIME_UNSUITABLE = "TIME_UNSUITABLE", "The time does not suit me"
    PREFER_OTHER_SECTION = "PREFER_OTHER_SECTION", "I need another section"
    ALREADY_PASSED = "ALREADY_PASSED", "I have already passed this course"
    PREREQUISITE_NOT_MET = "PREREQUISITE_NOT_MET", "I have not met the prerequisite"
    NOT_IN_MY_PLAN = "NOT_IN_MY_PLAN", "Not in my study plan"
    SECTION_HAS_NO_TIMES = "SECTION_HAS_NO_TIMES", "The section has no times"
    # About the whole timetable.
    LOAD_TOO_HIGH = "LOAD_TOO_HIGH", "Too many credit hours"
    LOAD_TOO_LOW = "LOAD_TOO_LOW", "Too few credit hours"
    MISSING_COURSE = "MISSING_COURSE", "A course I need is missing"
    TOO_MANY_CAMPUS_DAYS = "TOO_MANY_CAMPUS_DAYS", "Too many days on campus"
    GRADUATION_CONCERN = "GRADUATION_CONCERN", "It puts my graduation at risk"
    # Either.
    OTHER = "OTHER", "Something else"
    # Only with no timetable at all.
    NO_FORECAST = "NO_FORECAST", "No timetable has been prepared for me"


class TimetableFeedbackAudience(models.TextChoices):
    STUDENT_VISIBLE = "STUDENT_VISIBLE", "Visible to the student"
    INTERNAL = "INTERNAL", "Staff only"


class TimetableFeedbackAuthorKind(models.TextChoices):
    STUDENT = "STUDENT", "The student"
    ADVISOR = "ADVISOR", "The student's advisor"
    DEPARTMENT = "DEPARTMENT", "The department"


class TimetableFeedbackEventKind(models.TextChoices):
    SUBMITTED = "SUBMITTED", "Submitted by the student"
    POINT_ADDED = "POINT_ADDED", "Point added"
    POINT_WITHDRAWN = "POINT_WITHDRAWN", "Point withdrawn"
    VIEWED = "VIEWED", "Opened by staff"
    TAKEN = "TAKEN", "Taken by an advisor"
    ASSIGNED = "ASSIGNED", "Assigned"
    STATUS_CHANGED = "STATUS_CHANGED", "Status changed"
    NOTE_ADDED = "NOTE_ADDED", "Internal note added"
    #: The student answering a request for information.
    STUDENT_REPLY = "STUDENT_REPLY", "Reply from the student"
    #: The student adding something unprompted; capped separately from replies.
    STUDENT_FOLLOWUP = "STUDENT_FOLLOWUP", "Follow-up from the student"
    STAFF_MESSAGE = "STAFF_MESSAGE", "Message to the student"
    FORWARDED = "FORWARDED", "Forwarded to the department"
    DEPARTMENT_DECISION = "DEPARTMENT_DECISION", "Department decision"
    ASSESSED = "ASSESSED", "Re-checked against the current timetable"
    REDACTED = "REDACTED", "Text redacted"
    ANSWER_CONFIRMED = "ANSWER_CONFIRMED", "Answer confirmed by the student"
    REOPENED = "REOPENED", "Reopened by the student"
    WITHDRAWN = "WITHDRAWN", "Withdrawn by the student"
    AUTO_CLOSED = "AUTO_CLOSED", "Closed automatically"


class TimetableFeedback(models.Model):
    """One student's feedback case about their timetable for one term.

    The unit of status, routing and conversation. What the student actually
    raised lives in its points; what was said about it, in its messages; how it
    moved, in its events. A student holds at most one OPEN case per term (a
    database constraint) and adds points to it rather than opening another.
    """

    Status = TimetableFeedbackStatus
    CloseReason = TimetableFeedbackCloseReason
    TERMINAL_STATUSES = TIMETABLE_FEEDBACK_TERMINAL_STATUSES

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    #: What the student and the advisor quote to each other: TTF-2026-00012.
    #: Allocated once from its own counter, never derived from the primary key.
    reference = models.CharField(max_length=24, unique=True, editable=False)
    student_id = models.IntegerField(db_index=True)
    #: The term the timetable was about, copied at creation and never re-read:
    #: a case is about the timetable the student saw, not the term configured now.
    academic_year = models.CharField(max_length=8)
    term = models.CharField(max_length=4)

    status = models.CharField(
        max_length=24, choices=TimetableFeedbackStatus.choices, default="SUBMITTED"
    )
    #: Set exactly when the case is CLOSED (a database constraint).
    close_reason = models.CharField(
        max_length=24, choices=TimetableFeedbackCloseReason.choices, blank=True, default=""
    )
    #: Bumped by every change of state; a write names the version it read, so two
    #: people acting on the same case cannot both succeed.
    version = models.PositiveIntegerField(default=0)

    #: Who took the case. The username and advisor id survive the account.
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="timetable_feedback_handled",
    )
    handled_by_username = models.CharField(max_length=150, blank=True, default="")
    handled_advisor_id = models.TextField(blank=True, default="")
    #: Set only by the department, to route the case to a named advisor.
    assigned_advisor_id = models.TextField(blank=True, default="")
    #: The student's advisor when they wrote. History only: routing follows the
    #: student's CURRENT advisor.
    routed_advisor_id = models.TextField(blank=True, default="")

    # Who the student was when they wrote, for the record and the department's
    # breakdowns. Copies, because each of these can change afterwards.
    program_at_submission = models.TextField(blank=True, default="")
    cohort_at_submission = models.CharField(max_length=1, blank=True, default="")
    standing_at_submission = models.TextField(blank=True, default="")
    has_registration_at_submission = models.BooleanField(default=False)
    submitted_language = models.CharField(max_length=8, blank=True, default="")

    #: The student's own verdict on the answer, when they gave one.
    answer_helpful = models.BooleanField(null=True, blank=True)

    forwarded_at = models.DateTimeField(null=True, blank=True)
    first_staff_action_at = models.DateTimeField(null=True, blank=True)
    last_staff_action_at = models.DateTimeField(null=True, blank=True)
    last_student_activity_at = models.DateTimeField(null=True, blank=True)
    #: When something the student may read last appeared, against when they last
    #: looked: the difference is the "new reply" signal.
    last_student_visible_at = models.DateTimeField(null=True, blank=True)
    student_seen_at = models.DateTimeField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "timetable_feedback"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["student_id", "-created_at"], name="idx_ttf_student"),
            models.Index(fields=["status", "-created_at"], name="idx_ttf_status"),
            models.Index(fields=["academic_year", "term", "status"], name="idx_ttf_term_status"),
            models.Index(fields=["assigned_advisor_id"], name="idx_ttf_assigned"),
        ]
        constraints = [
            # One OPEN case per student and term. The condition EXCLUDES the
            # terminal statuses rather than listing the open ones, so a status
            # added later is open by default and cannot slip past the rule.
            models.UniqueConstraint(
                fields=["student_id", "academic_year", "term"],
                condition=~models.Q(status__in=TIMETABLE_FEEDBACK_TERMINAL_STATUSES),
                name="uq_ttf_one_open_case_per_term",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=TimetableFeedbackStatus.values),
                name="ck_ttf_status_valid",
            ),
            # A closed case says why; nothing else carries a close reason.
            models.CheckConstraint(
                condition=(
                    models.Q(status=TimetableFeedbackStatus.CLOSED.value)
                    & models.Q(close_reason__in=TimetableFeedbackCloseReason.values)
                )
                | (
                    ~models.Q(status=TimetableFeedbackStatus.CLOSED.value)
                    & models.Q(close_reason="")
                ),
                name="ck_ttf_close_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.reference}({self.status})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self.reference:
            self.reference = allocate_feedback_reference()
        super().save(*args, **kwargs)


class TimetableFeedbackPoint(models.Model):
    """One thing a student raised, about one section or about the whole timetable.

    Carries its OWN frozen copy of what the student was shown when they wrote it
    (``seen_snapshot``, without instructor names) and that copy's fingerprint. Two
    identities are kept for a section: the physical section's, which the
    department groups by, and the course as the student's own plan names it.
    """

    AnchorKind = TimetableFeedbackAnchorKind
    Reason = TimetableFeedbackReason

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(TimetableFeedback, on_delete=models.CASCADE, related_name="points")
    anchor_kind = models.CharField(max_length=16, choices=TimetableFeedbackAnchorKind.choices)
    #: The section's id when the student wrote: a plain integer, NOT a foreign key.
    #: Re-imports delete sections, and the next term reuses the ids. Big, because
    #: TermSection's own key is.
    term_section_id = models.BigIntegerField(null=True, blank=True)
    course_key = models.TextField(blank=True, default="")
    section_label = models.TextField(blank=True, default="")
    #: The PHYSICAL section's course, CODE::NAME, which the department groups by.
    section_course_identity = models.TextField(blank=True, default="")
    #: The course as the student's own programme names it, CODE::NAME.
    plan_course_identity = models.TextField(blank=True, default="")
    #: False when the bare code names more than one course, or the course is off-plan.
    identity_certain = models.BooleanField(default=False)
    #: What the point is about, as one non-null value, so the uniqueness rule
    #: below also holds for points with no section: 'SECTION|<term_section_id>'
    #: (exactly, a database check), 'TIMETABLE' or 'NO_FORECAST'.
    anchor_key = models.CharField(max_length=64)
    reason_code = models.CharField(max_length=32, choices=TimetableFeedbackReason.choices)
    # What the student asked for instead, for the reasons that name one.
    requested_term_section_id = models.BigIntegerField(null=True, blank=True)
    requested_section_label = models.TextField(blank=True, default="")
    requested_course_key = models.TextField(blank=True, default="")
    requested_plan_course_identity = models.TextField(blank=True, default="")
    #: What was asked for instead, as one value: '' for nothing,
    #: 'SECTION|<requested_term_section_id>' or 'COURSE|<requested_course_key>'
    #: (exactly, a database check). Part of the point's identity: two missing
    #: courses are two points, not one point raised twice.
    request_key = models.TextField(blank=True, default="")
    note = models.TextField(blank=True, default="")
    note_redacted_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    #: The frozen evidence: what the student was shown, minus instructor names.
    seen_snapshot = models.JSONField(default=dict)
    seen_fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_feedback_points"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["term_section_id"], name="idx_ttfp_section"),
            models.Index(
                fields=["section_course_identity", "section_label", "reason_code"],
                name="idx_ttfp_board",
            ),
        ]
        constraints = [
            # The same point about the same timetable is one point: same anchor,
            # same reason, same request. A changed timetable (a new fingerprint)
            # or a withdrawn point lets it be raised again: the first is new
            # evidence, the second a fresh request.
            models.UniqueConstraint(
                fields=["case", "anchor_key", "reason_code", "request_key", "seen_fingerprint"],
                condition=models.Q(withdrawn_at__isnull=True),
                name="uq_ttfp_point",
            ),
            # The request key IS the request: nothing, exactly one section, or
            # exactly one course, never a key that disagrees with the fields.
            models.CheckConstraint(
                condition=(
                    models.Q(request_key="")
                    & models.Q(requested_term_section_id__isnull=True)
                    & models.Q(requested_course_key="")
                )
                | (
                    models.Q(requested_term_section_id__isnull=False)
                    & models.Q(requested_course_key="")
                    & models.Q(
                        request_key=Concat(
                            models.Value("SECTION|"),
                            Cast("requested_term_section_id", output_field=models.CharField()),
                        )
                    )
                )
                | (
                    models.Q(requested_term_section_id__isnull=True)
                    & ~models.Q(requested_course_key="")
                    & models.Q(
                        request_key=Concat(models.Value("COURSE|"), F("requested_course_key"))
                    )
                ),
                name="ck_ttfp_request_key",
            ),
            models.CheckConstraint(
                condition=models.Q(reason_code__in=TimetableFeedbackReason.values),
                name="ck_ttfp_reason_valid",
            ),
            # A section point names a section; the others name none.
            models.CheckConstraint(
                condition=(
                    models.Q(anchor_kind=TimetableFeedbackAnchorKind.SECTION.value)
                    & models.Q(term_section_id__isnull=False)
                    & ~models.Q(section_label="")
                )
                | (
                    models.Q(
                        anchor_kind__in=(
                            TimetableFeedbackAnchorKind.TIMETABLE.value,
                            TimetableFeedbackAnchorKind.NO_FORECAST.value,
                        )
                    )
                    & models.Q(term_section_id__isnull=True)
                    & models.Q(section_label="")
                ),
                name="ck_ttfp_anchor",
            ),
            # The anchor key IS its anchor: exactly 'SECTION|<term_section_id>' for
            # a section, so two keys for one section cannot both pass the
            # uniqueness rule above.
            models.CheckConstraint(
                condition=(
                    models.Q(anchor_kind=TimetableFeedbackAnchorKind.SECTION.value)
                    & models.Q(
                        anchor_key=Concat(
                            models.Value("SECTION|"),
                            Cast("term_section_id", output_field=models.CharField()),
                        )
                    )
                )
                | (models.Q(anchor_kind="TIMETABLE") & models.Q(anchor_key="TIMETABLE"))
                | (models.Q(anchor_kind="NO_FORECAST") & models.Q(anchor_key="NO_FORECAST")),
                name="ck_ttfp_anchor_key",
            ),
            # "No timetable" is its own anchor and its own reason, never mixed.
            models.CheckConstraint(
                condition=(
                    models.Q(anchor_kind="NO_FORECAST") & models.Q(reason_code="NO_FORECAST")
                )
                | (~models.Q(anchor_kind="NO_FORECAST") & ~models.Q(reason_code="NO_FORECAST")),
                name="ck_ttfp_no_forecast",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.anchor_key}:{self.reason_code}"


class TimetableFeedbackMessage(models.Model):
    """One message in a case's conversation, with an explicit audience.

    The audience is a column, not a convention: internal advisor or department
    text is INTERNAL and student serialisers filter on it in the query, so it can
    never reach the student by a template forgetting a condition.
    """

    Audience = TimetableFeedbackAudience
    AuthorKind = TimetableFeedbackAuthorKind

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(TimetableFeedback, on_delete=models.CASCADE, related_name="messages")
    audience = models.CharField(max_length=16, choices=TimetableFeedbackAudience.choices)
    #: Decided on the server, never taken from the request.
    author_kind = models.CharField(max_length=16, choices=TimetableFeedbackAuthorKind.choices)
    #: Null for the student, who is identified by the case.
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="timetable_feedback_messages",
    )
    author_username = models.CharField(max_length=150, blank=True, default="")
    #: Staff-side only; never sent to the student.
    author_label = models.TextField(blank=True, default="")
    body = models.TextField()
    #: 'ar', 'en' or 'mixed', so staff can be warned before answering in the
    #: other language.
    body_script = models.CharField(max_length=8, blank=True, default="")
    #: The department decision this message carried, when it was one.
    group_decision_id = models.UUIDField(null=True, blank=True)
    #: The message that corrected this one; the original is kept, never edited.
    corrected_by_message_id = models.UUIDField(null=True, blank=True)
    redacted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_feedback_messages"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["case", "created_at"], name="idx_ttfm_case")]
        constraints = [
            # Known values only: the visibility rule below compares against them,
            # and a misspelt audience or author would slip past it.
            models.CheckConstraint(
                condition=models.Q(audience__in=TimetableFeedbackAudience.values),
                name="ck_ttfm_audience_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(author_kind__in=TimetableFeedbackAuthorKind.values),
                name="ck_ttfm_author_kind_valid",
            ),
            # A student writes to their advisor, never into the staff-only notes,
            # and never as a staff account.
            models.CheckConstraint(
                condition=~models.Q(author_kind="STUDENT")
                | (models.Q(audience="STUDENT_VISIBLE") & models.Q(author__isnull=True)),
                name="ck_ttfm_student_visible",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.author_kind}->{self.audience}@{self.case_id}"


class TimetableFeedbackEvent(models.Model):
    """Who did what to a case, and when. Append-only.

    An event names the point or message it is about (``point_id``, ``message_id``)
    rather than copying its text: the text lives on that row, and a copy that
    drifts is worse than a pointer. Plain UUIDs, like the message's own pointers:
    points and messages are never deleted on their own (a redaction rewrites the
    text, a correction adds a message, and a case takes all three with it), so a
    foreign key would protect nothing.
    """

    Kind = TimetableFeedbackEventKind

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(TimetableFeedback, on_delete=models.CASCADE, related_name="events")
    #: Null for the student and for scheduled commands.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="timetable_feedback_events",
    )
    actor_username = models.CharField(max_length=150, blank=True, default="")
    actor_label = models.TextField(blank=True, default="")
    actor_advisor_id = models.TextField(blank=True, default="")
    kind = models.CharField(max_length=24, choices=TimetableFeedbackEventKind.choices)
    #: The point or message this event is about, when it is about one.
    point_id = models.UUIDField(null=True, blank=True)
    message_id = models.UUIDField(null=True, blank=True)
    #: Before and after, for a change: a status, an assignee's advisor id.
    from_value = models.TextField(blank=True, default="")
    to_value = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_feedback_events"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["case", "created_at"], name="idx_ttfe_case")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=TimetableFeedbackEventKind.values),
                name="ck_ttfe_kind_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind}@{self.case_id}"


class TimetableFeedbackCounter(models.Model):
    """One row per year, holding the last feedback case number issued.

    Its own series, apart from the adviser cases' ADV- numbers: a student quoting
    TTF-2026-00012 is talking about their timetable, and the two kinds of case
    are handled by different screens.
    """

    year = models.PositiveIntegerField(primary_key=True)
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "timetable_feedback_counters"

    def __str__(self) -> str:
        return f"{self.year}:{self.last_number}"


def allocate_feedback_reference(*, year: int | None = None) -> str:
    """The next feedback case number, claimed under a row lock.

    The same recipe as :func:`allocate_escalation_reference`: counting rows and
    adding one hands two students the same number. TTF-2026-00012.
    """
    from django.utils import timezone

    year = year or timezone.now().year
    with transaction.atomic():
        counter, _ = TimetableFeedbackCounter.objects.select_for_update().get_or_create(year=year)
        counter.last_number += 1
        counter.save(update_fields=["last_number"])
        return f"TTF-{year}-{counter.last_number:05d}"


# ---------------------------------------------------------------------------
# A student's request to have a timetable registered
# ---------------------------------------------------------------------------
#
# A student builds a timetable in the planner and sends it to their academic
# advisor. The advisor makes the changes in the university portal, marks each one
# here, and the student reads the answers. These tables hold that request and
# nothing else: nothing in them is a registration, and no code that builds, checks,
# optimises or seats a timetable may read them (a test says so).
#
# A FROZEN COPY, BY VALUE, for the reasons given above for feedback: section rows,
# registrations and student rows are all re-imported, and the draft the timetable
# was built in is deleted after a day. So a request keeps its own copy of the week
# asked for, of the week held when it was sent, and of each change.


class TimetableRequestStatus(models.TextChoices):
    SUBMITTED = "SUBMITTED", "Sent"
    IN_REVIEW = "IN_REVIEW", "The advisor is on it"
    NEEDS_INFORMATION = "NEEDS_INFORMATION", "Waiting for the student"
    FORWARDED = "FORWARDED", "With the department"
    FINISHED = "FINISHED", "Every change is answered"
    CLOSED = "CLOSED", "Closed"
    WITHDRAWN = "WITHDRAWN", "Withdrawn by the student"


#: A request stops counting as open once it reaches one of these. FINISHED is here,
#: unlike a feedback answer: every change has been registered or refused, and what the
#: student wants next may be another timetable, which a finished request must not block.
TIMETABLE_REQUEST_DONE_STATUSES = (
    TimetableRequestStatus.FINISHED.value,
    TimetableRequestStatus.CLOSED.value,
    TimetableRequestStatus.WITHDRAWN.value,
)


class TimetableRequestCloseReason(models.TextChoices):
    CONFIRMED = "CONFIRMED", "The student found the changes on their timetable"
    REPLACED = "REPLACED", "The student sent another timetable"


class TimetableRequestHeldKind(models.TextChoices):
    """What the student had when they sent the request."""

    REGISTERED = "REGISTERED", "A registered timetable"
    #: A forecast. Every course asked for then has to be registered, whether or not
    #: the forecast had it, because nothing says it is.
    EXPECTED_PLAN = "EXPECTED_PLAN", "Only an expected timetable"
    EMPTY = "EMPTY", "No timetable"


class TimetableRequestChangeKind(models.TextChoices):
    ADD = "ADD", "Register the course"
    CHANGE = "CHANGE", "Change its section"
    DROP = "DROP", "Drop the course"


class TimetableRequestAnswer(models.TextChoices):
    DONE = "DONE", "Done in the university portal"
    NOT_POSSIBLE = "NOT_POSSIBLE", "Not possible"


class TimetableRequestAnswerReason(models.TextChoices):
    FULL = "FULL", "The section is full"
    PORTAL_REFUSED = "PORTAL_REFUSED", "The portal refused it"
    LATER = "LATER", "Better in a later term"
    OTHER = "OTHER", "Another reason"


class TimetableRequestEventKind(models.TextChoices):
    SUBMITTED = "SUBMITTED", "Sent by the student"
    VIEWED = "VIEWED", "Opened by staff"
    #: One change marked: ``change_id`` names it, the values are the answers.
    ANSWERED = "ANSWERED", "A change was marked"
    STAFF_MESSAGE = "STAFF_MESSAGE", "Message to the student"
    FORWARDED = "FORWARDED", "Passed to the department"
    GIVEN_BACK = "GIVEN_BACK", "Given back to the advisor"
    FINISHED = "FINISHED", "Every change was answered"
    CHANGED_ANSWERS = "CHANGED_ANSWERS", "Opened again to change the answers"
    STUDENT_REPLY = "STUDENT_REPLY", "Reply from the student"
    STUDENT_FOLLOWUP = "STUDENT_FOLLOWUP", "Message from the student"
    CONFIRMED = "CONFIRMED", "Confirmed by the student"
    REOPENED = "REOPENED", "Reopened by the student"
    WITHDRAWN = "WITHDRAWN", "Withdrawn by the student"
    REPLACED = "REPLACED", "Replaced by another timetable"


class TimetableRequest(models.Model):
    """One timetable a student asked their advisor to register, for one term.

    What is asked for is its changes, each with its own answer; ``asked`` and ``held``
    are the two weeks as the student saw them. A student has at most one OPEN request
    per term (a database constraint): two would ask for two different weeks at once.
    """

    Status = TimetableRequestStatus
    CloseReason = TimetableRequestCloseReason
    HeldKind = TimetableRequestHeldKind
    DONE_STATUSES = TIMETABLE_REQUEST_DONE_STATUSES

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    #: What the student and the advisor quote to each other: TTR-2026-00012.
    reference = models.CharField(max_length=24, unique=True, editable=False)
    student_id = models.IntegerField(db_index=True)
    academic_year = models.CharField(max_length=8)
    term = models.CharField(max_length=4)

    status = models.CharField(
        max_length=24, choices=TimetableRequestStatus.choices, default="SUBMITTED"
    )
    #: Set exactly when the request is CLOSED (a database constraint).
    close_reason = models.CharField(
        max_length=24, choices=TimetableRequestCloseReason.choices, blank=True, default=""
    )
    #: Bumped by every change of state; a write names the version it read, so two
    #: people acting on the same request cannot both succeed.
    version = models.PositiveIntegerField(default=0)

    #: Who is making the changes. The username and advisor id survive the account.
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="timetable_requests_handled",
    )
    handled_by_username = models.CharField(max_length=150, blank=True, default="")
    handled_advisor_id = models.TextField(blank=True, default="")
    #: The student's advisor when they sent it. History only: a request follows the
    #: student's CURRENT advisor.
    routed_advisor_id = models.TextField(blank=True, default="")

    program_at_submission = models.TextField(blank=True, default="")
    submitted_language = models.CharField(max_length=8, blank=True, default="")

    held_kind = models.CharField(max_length=16, choices=TimetableRequestHeldKind.choices)
    #: The week asked for and the week held: {"courses": [...], "meetings": [...]}, in the
    #: words the student saw. No room, teacher or seat count.
    asked = models.JSONField(default=dict)
    held = models.JSONField(default=dict, blank=True)
    #: Hours, the limit they were counted against and the two graduation forecasts.
    facts = models.JSONField(default=dict, blank=True)

    #: Since when it is with the department; empty when it is not. It outlives a question
    #: the department asks the student, so their reply goes back to the department. One the
    #: advisor asks takes the request back.
    forwarded_at = models.DateTimeField(null=True, blank=True)
    first_staff_action_at = models.DateTimeField(null=True, blank=True)
    last_staff_action_at = models.DateTimeField(null=True, blank=True)
    last_student_activity_at = models.DateTimeField(null=True, blank=True)
    #: When something the student may read last appeared, against when they last looked.
    last_student_visible_at = models.DateTimeField(null=True, blank=True)
    student_seen_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    #: The student said a finished request is not right yet, and has no new answer: it goes to
    #: the top.
    reopened_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "timetable_requests"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["student_id", "-created_at"], name="idx_ttr_student"),
            models.Index(fields=["status", "created_at"], name="idx_ttr_status"),
            models.Index(fields=["academic_year", "term", "status"], name="idx_ttr_term_status"),
        ]
        constraints = [
            # The condition EXCLUDES the done statuses rather than listing the open
            # ones, so a status added later is open by default.
            models.UniqueConstraint(
                fields=["student_id", "academic_year", "term"],
                condition=~models.Q(status__in=TIMETABLE_REQUEST_DONE_STATUSES),
                name="uq_ttr_one_open_per_term",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=TimetableRequestStatus.values),
                name="ck_ttr_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(held_kind__in=TimetableRequestHeldKind.values),
                name="ck_ttr_held_kind_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status=TimetableRequestStatus.CLOSED.value)
                    & models.Q(close_reason__in=TimetableRequestCloseReason.values)
                )
                | (
                    ~models.Q(status=TimetableRequestStatus.CLOSED.value)
                    & models.Q(close_reason="")
                ),
                name="ck_ttr_close_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.reference}({self.status})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self.reference:
            self.reference = allocate_request_reference()
        super().save(*args, **kwargs)


class TimetableRequestChange(models.Model):
    """One change to make in the university portal, and the advisor's answer to it.

    The section's ids are plain integers beside a copy of what the student saw, never a
    foreign key: the rows behind them are deleted and reused by every import.
    """

    Kind = TimetableRequestChangeKind
    Answer = TimetableRequestAnswer
    Reason = TimetableRequestAnswerReason

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(TimetableRequest, on_delete=models.CASCADE, related_name="changes")
    position = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=8, choices=TimetableRequestChangeKind.choices)
    course_code = models.TextField()
    #: The physical course, as CODE::NAME: one code can name two courses.
    course_identity = models.TextField(blank=True, default="")
    course_name = models.TextField(blank=True, default="")
    course_name_ar = models.TextField(blank=True, default="")
    credits = models.PositiveSmallIntegerField(default=0)
    #: The section held, for a change of section or a drop. Blank when it is not on file.
    from_section = models.TextField(blank=True, default="")
    from_meetings = models.JSONField(default=list, blank=True)
    #: The section asked for; blank for a drop.
    to_section = models.TextField(blank=True, default="")
    to_section_ids = models.JSONField(default=list, blank=True)
    to_meetings = models.JSONField(default=list, blank=True)

    answer = models.CharField(
        max_length=16, choices=TimetableRequestAnswer.choices, blank=True, default=""
    )
    answer_reason = models.CharField(
        max_length=16, choices=TimetableRequestAnswerReason.choices, blank=True, default=""
    )
    answered_at = models.DateTimeField(null=True, blank=True)
    answered_by_username = models.CharField(max_length=150, blank=True, default="")
    #: What the student was last told: ``answer`` and its reason, copied when the advisor
    #: finishes. The student's pages read only these, so a mark made while the advisor is
    #: still working in the portal is not yet an answer.
    told_answer = models.CharField(
        max_length=16, choices=TimetableRequestAnswer.choices, blank=True, default=""
    )
    told_reason = models.CharField(
        max_length=16, choices=TimetableRequestAnswerReason.choices, blank=True, default=""
    )

    class Meta:
        db_table = "timetable_request_changes"
        ordering = ["case", "position"]
        constraints = [
            models.UniqueConstraint(fields=["case", "course_code"], name="uq_ttrc_course"),
            models.CheckConstraint(
                condition=models.Q(kind__in=TimetableRequestChangeKind.values),
                name="ck_ttrc_kind_valid",
            ),
            # A drop names no section to go to; everything else does.
            models.CheckConstraint(
                condition=(models.Q(kind="DROP") & models.Q(to_section=""))
                | (~models.Q(kind="DROP") & ~models.Q(to_section="")),
                name="ck_ttrc_section",
            ),
            models.CheckConstraint(
                condition=models.Q(answer__in=["", *TimetableRequestAnswer.values]),
                name="ck_ttrc_answer_valid",
            ),
            # Only a change that could not be made has a reason. One without is a mark
            # still to be completed, which the request cannot be finished with.
            models.CheckConstraint(
                condition=models.Q(answer_reason="")
                | (
                    models.Q(answer="NOT_POSSIBLE")
                    & models.Q(answer_reason__in=TimetableRequestAnswerReason.values)
                ),
                name="ck_ttrc_reason",
            ),
            # The student is told an answer whole, or not at all.
            models.CheckConstraint(
                condition=(models.Q(told_answer__in=["", "DONE"]) & models.Q(told_reason=""))
                | (
                    models.Q(told_answer="NOT_POSSIBLE")
                    & models.Q(told_reason__in=TimetableRequestAnswerReason.values)
                ),
                name="ck_ttrc_told",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.course_code} {self.to_section}".strip()


class TimetableRequestMessage(models.Model):
    """One message about a request, with an explicit audience.

    As with feedback the audience is a column, and what the student is shown filters on
    it in the query, so a note to the department cannot reach them through a template.
    """

    Audience = TimetableFeedbackAudience
    AuthorKind = TimetableFeedbackAuthorKind

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(TimetableRequest, on_delete=models.CASCADE, related_name="messages")
    audience = models.CharField(max_length=16, choices=TimetableFeedbackAudience.choices)
    #: Decided on the server, never taken from the request.
    author_kind = models.CharField(max_length=16, choices=TimetableFeedbackAuthorKind.choices)
    #: Null for the student, who is identified by the case.
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="timetable_request_messages",
    )
    author_username = models.CharField(max_length=150, blank=True, default="")
    #: Staff-side only; never sent to the student.
    author_label = models.TextField(blank=True, default="")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_request_messages"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["case", "created_at"], name="idx_ttrm_case")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(audience__in=TimetableFeedbackAudience.values),
                name="ck_ttrm_audience_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(author_kind__in=TimetableFeedbackAuthorKind.values),
                name="ck_ttrm_author_kind_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(author_kind="STUDENT")
                | (models.Q(audience="STUDENT_VISIBLE") & models.Q(author__isnull=True)),
                name="ck_ttrm_student_visible",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.author_kind}->{self.audience}@{self.case_id}"


class TimetableRequestEvent(models.Model):
    """Who did what to a request, and when. Append-only."""

    Kind = TimetableRequestEventKind

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(TimetableRequest, on_delete=models.CASCADE, related_name="events")
    #: Null for the student.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="timetable_request_events",
    )
    actor_username = models.CharField(max_length=150, blank=True, default="")
    actor_label = models.TextField(blank=True, default="")
    kind = models.CharField(max_length=24, choices=TimetableRequestEventKind.choices)
    #: The change or message this event is about, when it is about one.
    change_id = models.UUIDField(null=True, blank=True)
    message_id = models.UUIDField(null=True, blank=True)
    #: Before and after: a status, or a change's answer.
    from_value = models.TextField(blank=True, default="")
    to_value = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "timetable_request_events"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["case", "created_at"], name="idx_ttre_case")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=TimetableRequestEventKind.values),
                name="ck_ttre_kind_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind}@{self.case_id}"


class TimetableRequestCounter(models.Model):
    """One row per year, holding the last request number issued: a series of its own."""

    year = models.PositiveIntegerField(primary_key=True)
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "timetable_request_counters"

    def __str__(self) -> str:
        return f"{self.year}:{self.last_number}"


def allocate_request_reference(*, year: int | None = None) -> str:
    """The next request number, claimed under a row lock as the feedback's is: TTR-2026-00012."""
    from django.utils import timezone

    year = year or timezone.now().year
    with transaction.atomic():
        counter, _ = TimetableRequestCounter.objects.select_for_update().get_or_create(year=year)
        counter.last_number += 1
        counter.save(update_fields=["last_number"])
        return f"TTR-{year}-{counter.last_number:05d}"


# ── Courses that students need and find no seat in ──────────────


class CourseNeed(models.Model):
    """A student says that they need a course of one term and find no seat in it.

    One row for each course: said, taken back, said again. It is no registration, no request and
    no place in a queue. What has become of it is worked out whenever it is read
    (`core.services.course_needs`) and stands nowhere here.
    """

    #: A plain number, as on a request: the roster is replaced as a whole.
    student_id = models.IntegerField()
    academic_year = models.CharField(max_length=8)
    term = models.CharField(max_length=4)
    course_code = models.TextField()
    course_name = models.TextField(blank=True, default="")
    course_name_ar = models.TextField(blank=True, default="")
    #: What the student met on the day they said it (`core.services.open_sections`).
    wall = models.CharField(max_length=16, blank=True, default="")
    #: Empty where it was taken back without a word before: what an answer to their request says
    #: for them.
    said_at = models.DateTimeField(null=True, blank=True)
    #: Empty while it stands.
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "course_needs"
        constraints = [
            # In this order it also finds all of a term, and those of one student in it.
            models.UniqueConstraint(
                fields=["academic_year", "term", "student_id", "course_code"],
                name="uq_course_need",
            ),
            models.CheckConstraint(
                condition=models.Q(said_at__isnull=False) | models.Q(withdrawn_at__isnull=False),
                name="ck_course_need_says_something",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.course_code} {self.academic_year}/{self.term}"


# ── Departments, programmes and staff roles ─────────────────────
#
# Who may do what, and where: core.services.access is the only reader and
# writer. A role is a fixed bundle of abilities (its catalogue); a person holds
# any number of roles, each with its own areas.


class Department(models.Model):
    """A department of the college. Its id is permanent; its code and names may change."""

    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=120)
    name_ar = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "college_departments"
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code


class Programme(models.Model):
    """A degree programme: the code students, plans and timetables carry."""

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    name_ar = models.CharField(max_length=120)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="programmes")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "college_programmes"
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code


class AccessLock(models.Model):
    """The rows access changes are serialised on. ``version`` counts the changes."""

    ADMIN = "admin"
    STRUCTURE = "structure"

    key = models.CharField(max_length=16, primary_key=True)
    version = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "access_locks"

    def __str__(self) -> str:
        return f"AccessLock({self.key}@{self.version})"


class RoleAssignment(models.Model):
    """One role a person holds, or held. A change ends this row and adds a new one,
    so the history keeps the areas as they were."""

    class Role(models.TextChoices):
        ADVISOR = "advisor", "Advisor"
        GENERAL_ADVISOR = "general_advisor", "General advisor"
        TIMETABLE_COMMITTEE = "timetable_committee", "Timetable committee"
        EXAM_COMMITTEE = "exam_committee", "Exam committee"
        TRAINING_COMMITTEE = "training_committee", "Training committee"
        HEAD = "head", "Head of department"
        VICE_DEAN = "vice_dean", "Vice Dean for Academic Affairs"
        SUPERUSER = "superuser", "Superuser"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="role_assignments"
    )
    role = models.CharField(max_length=24, choices=Role.choices)
    #: The last day the role works, Asia/Riyadh, that day included.
    ends_on = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True, default="")
    granted_at = models.DateTimeField(default=timezone.now)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    granted_by_username = models.CharField(max_length=150, blank=True, default="")
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    ended_by_username = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        db_table = "role_assignments"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "role"],
                condition=models.Q(ended_at__isnull=True),
                name="ux_role_assignment_current",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    role__in=(
                        "advisor",
                        "general_advisor",
                        "timetable_committee",
                        "exam_committee",
                        "training_committee",
                        "head",
                        "vice_dean",
                        "superuser",
                    )
                ),
                name="ck_role_assignment_role",
            ),
        ]

    def __str__(self) -> str:
        return f"RoleAssignment({self.user_id}/{self.role})"


class RoleArea(models.Model):
    """Where one role works: the college, a department or a programme, and which side."""

    class Kind(models.TextChoices):
        COLLEGE = "college", "Whole college"
        DEPARTMENT = "department", "Department"
        PROGRAMME = "programme", "Programme"

    class Side(models.TextChoices):
        BOTH = "B", "Men and women"
        MEN = "M", "Men"
        WOMEN = "F", "Women"

    assignment = models.ForeignKey(RoleAssignment, on_delete=models.CASCADE, related_name="areas")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    programme = models.ForeignKey(
        Programme, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    side = models.CharField(max_length=1, choices=Side.choices, default=Side.BOTH)

    class Meta:
        db_table = "role_areas"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(kind="college", department__isnull=True, programme__isnull=True)
                    | models.Q(kind="department", department__isnull=False, programme__isnull=True)
                    | models.Q(kind="programme", department__isnull=True, programme__isnull=False)
                ),
                name="ck_role_area_shape",
            ),
            models.CheckConstraint(
                condition=models.Q(side__in=("B", "M", "F")), name="ck_role_area_side"
            ),
            models.UniqueConstraint(
                fields=["assignment"],
                condition=models.Q(kind="college"),
                name="ux_role_area_college",
            ),
            models.UniqueConstraint(
                fields=["assignment", "department"],
                condition=models.Q(kind="department"),
                name="ux_role_area_department",
            ),
            models.UniqueConstraint(
                fields=["assignment", "programme"],
                condition=models.Q(kind="programme"),
                name="ux_role_area_programme",
            ),
        ]

    def __str__(self) -> str:
        return f"RoleArea({self.assignment_id}/{self.kind}/{self.side})"


# ---------------------------------------------------------------------------
# Extensions: services a department may offer its students
# ---------------------------------------------------------------------------
#
# An extension is written in code (`core.services.extensions`) and each department switches it on
# or off. What every extension needs stands here once: the switch with the department's own
# values, the requests with their history, the official letters with the signature under them, and
# the files. What only one extension needs belongs to that extension.
#
# Nothing here is a registration or a timetable. No code that builds, checks, improves or seats a
# timetable may read these tables (a test says so).


class StoredFile(models.Model):
    """One small file, kept in the database so that the nightly copy holds it.

    Never changed once it is saved: a new file is a new row.
    """

    class Kind(models.TextChoices):
        LETTER = "letter", "Letter"
        SIGNATURE = "signature", "Signature"
        STAMP = "stamp", "Stamp"
        PAPER = "paper", "Department paper"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    content_type = models.CharField(max_length=40)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    content = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "stored_files"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=("letter", "signature", "stamp", "paper")),
                name="ck_stored_file_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind}({self.size})"


class DepartmentExtension(models.Model):
    """One extension in one department: is it on, and with which values.

    ``setup`` is read through the extension's own checked form and never directly: a value that is
    missing or no longer makes sense is the extension's default.
    """

    extension = models.CharField(max_length=32)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="extensions")
    is_on = models.BooleanField(default=False)
    setup = models.JSONField(default=dict, blank=True)
    #: Bumped by every change: a save names the version its page showed.
    version = models.PositiveIntegerField(default=0)
    switched_at = models.DateTimeField(null=True, blank=True)
    switched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    switched_by_username = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        db_table = "department_extensions"
        constraints = [
            models.UniqueConstraint(
                fields=["extension", "department"], name="ux_department_extension"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.extension}@{self.department_id}({'on' if self.is_on else 'off'})"


class ServiceRequestStatus(models.TextChoices):
    WAITING = "WAITING", "Waiting for the department"
    SENT_BACK = "SENT_BACK", "Sent back to the student"
    APPROVED = "APPROVED", "Approved"
    REFUSED = "REFUSED", "Refused"
    CANCELLED = "CANCELLED", "Cancelled by the student"


class ServiceRequestDesk(models.TextChoices):
    """Who in the department has a waiting request."""

    COMMITTEE = "COMMITTEE", "The committee"
    HEAD = "HEAD", "The head of department"


class ServiceRequestAsks(models.TextChoices):
    """What a student asks for beside the thing itself, where a condition is not met."""

    NOTHING = "", "Nothing more"
    CORRECTION = "CORRECTION", "Our copy of the record is older"
    EXCEPTION = "EXCEPTION", "An exception"


class ServiceRequestEventKind(models.TextChoices):
    SENT = "SENT", "Sent"
    SENT_AGAIN = "SENT_AGAIN", "Corrected and sent again"
    CANCELLED = "CANCELLED", "Cancelled"
    CORRECTED = "CORRECTED", "Corrected by the department"
    SENT_BACK = "SENT_BACK", "Sent back"
    REFUSED = "REFUSED", "Refused"
    APPROVED = "APPROVED", "Approved"
    WITHDRAWN = "WITHDRAWN", "Letter withdrawn"


class ServiceRequest(models.Model):
    """Something one student asks a department for, through one extension.

    ``asked`` holds the student's own words and choices, ``facts`` what the record said when it
    was sent. Both are copies: the record is imported anew, and a request keeps what it was
    decided on.
    """

    Status = ServiceRequestStatus
    Desk = ServiceRequestDesk
    Asks = ServiceRequestAsks

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    #: What the student and the department quote to each other: TRN-2027-00012.
    reference = models.CharField(max_length=24, unique=True)
    extension = models.CharField(max_length=32)
    student_id = models.IntegerField()
    #: Where the student was when they sent it: who may see it goes by these three.
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="service_requests"
    )
    programme = models.CharField(max_length=32)
    side = models.CharField(max_length=1, blank=True, default="")
    #: The term it is for, as "1448/3".
    period = models.CharField(max_length=8)
    #: One line that says what it is about, as every list shows it: whom a letter is for.
    subject = models.CharField(max_length=200)

    status = models.CharField(
        max_length=16, choices=ServiceRequestStatus.choices, default="WAITING"
    )
    #: Set exactly while the request waits (a database constraint).
    waits_on = models.CharField(
        max_length=12, choices=ServiceRequestDesk.choices, blank=True, default="COMMITTEE"
    )
    asks = models.CharField(
        max_length=12, choices=ServiceRequestAsks.choices, blank=True, default=""
    )
    #: Why, in the student's words, where they ask for a correction or an exception.
    reason = models.TextField(blank=True, default="")
    #: The last day the answer is of use, where the student named one. It sorts the list.
    due_on = models.DateField(null=True, blank=True)
    asked = models.JSONField(default=dict)
    facts = models.JSONField(default=dict, blank=True)

    #: The department's last answer, where it did not approve: a reason of the extension's list,
    #: and a note.
    answer_code = models.CharField(max_length=32, blank=True, default="")
    answer_note = models.TextField(blank=True, default="")

    #: Bumped by every change of state; a write names the version it read, so two people
    #: acting on one request cannot both succeed.
    version = models.PositiveIntegerField(default=0)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    handled_by_username = models.CharField(max_length=150, blank=True, default="")
    submitted_language = models.CharField(max_length=8, blank=True, default="")

    #: When it began to wait: sent, or sent again.
    waiting_since = models.DateTimeField(default=timezone.now)
    #: When the student had something new to read, against when they last looked.
    told_at = models.DateTimeField(null=True, blank=True)
    seen_at = models.DateTimeField(null=True, blank=True)
    #: When an e-mail told them of it. A new answer empties it.
    emailed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "service_requests"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["student_id", "extension"], name="idx_service_request_student"),
            models.Index(
                fields=["extension", "department", "status"], name="idx_service_request_desk"
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=ServiceRequestStatus.values),
                name="ck_service_request_status",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="WAITING", waits_on__in=("COMMITTEE", "HEAD"))
                    | (~models.Q(status="WAITING") & models.Q(waits_on=""))
                ),
                name="ck_service_request_waits_on",
            ),
            models.CheckConstraint(
                condition=models.Q(asks__in=("", "CORRECTION", "EXCEPTION")),
                name="ck_service_request_asks",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.reference}({self.status})"


class ServiceRequestEvent(models.Model):
    """Who did what to a request, and when. Append-only."""

    Kind = ServiceRequestEventKind

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.ForeignKey(ServiceRequest, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=16, choices=ServiceRequestEventKind.choices)
    #: Null for the student.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    actor_username = models.CharField(max_length=150, blank=True, default="")
    #: The reason given and, for a correction, each value before and after.
    data = models.JSONField(default=dict, blank=True)
    note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "service_request_events"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["request", "created_at"], name="idx_service_event")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=ServiceRequestEventKind.values),
                name="ck_service_event_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind}@{self.request_id}"


class ServiceCounter(models.Model):
    """The last number given out in one series of one year, as TRN of 2027."""

    prefix = models.CharField(max_length=8)
    year = models.PositiveIntegerField()
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "service_counters"
        constraints = [
            models.UniqueConstraint(fields=["prefix", "year"], name="ux_service_counter"),
        ]

    def __str__(self) -> str:
        return f"{self.prefix}-{self.year}:{self.last_number}"


def allocate_service_reference(prefix: str, *, year: int | None = None) -> str:
    """The next number of a series, claimed under a row lock like the other references."""
    year = year or timezone.localdate().year
    with transaction.atomic():
        counter, _ = ServiceCounter.objects.select_for_update().get_or_create(
            prefix=prefix, year=year
        )
        counter.last_number += 1
        counter.save(update_fields=["last_number"])
        return f"{prefix}-{year}-{counter.last_number:05d}"


class DepartmentSignature(models.Model):
    """The signature and the stamp under a department's letters, lent by one person for a time.

    It works only while that person may still sign for the department: their roles are asked at
    every letter, so nothing has to be switched off when somebody else becomes the head.
    """

    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="signatures")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    owner_username = models.CharField(max_length=150)
    #: As they stand under the letter.
    name = models.CharField(max_length=120)
    title = models.CharField(max_length=160)
    signature = models.ForeignKey(StoredFile, on_delete=models.PROTECT, related_name="+")
    stamp = models.ForeignKey(
        StoredFile, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    starts_on = models.DateField()
    ends_on = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by_username = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        db_table = "department_signatures"
        constraints = [
            models.UniqueConstraint(
                fields=["department"],
                condition=models.Q(ended_at__isnull=True),
                name="ux_department_signature_current",
            ),
            models.CheckConstraint(
                condition=models.Q(ends_on__gte=models.F("starts_on")),
                name="ck_department_signature_days",
            ),
        ]

    def __str__(self) -> str:
        return f"DepartmentSignature({self.department_id}/{self.owner_username})"


class DepartmentPaper(models.Model):
    """The paper a department prints its letters on, and the free band between its head and foot."""

    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="papers")
    file = models.ForeignKey(StoredFile, on_delete=models.PROTECT, related_name="+")
    top_mm = models.PositiveSmallIntegerField()
    bottom_mm = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    created_by_username = models.CharField(max_length=150, blank=True, default="")
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by_username = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        db_table = "department_papers"
        constraints = [
            models.UniqueConstraint(
                fields=["department"],
                condition=models.Q(ended_at__isnull=True),
                name="ux_department_paper_current",
            ),
        ]

    def __str__(self) -> str:
        return f"DepartmentPaper({self.department_id})"


class OfficialLetter(models.Model):
    """A letter that was issued, kept as it is. It is never made again.

    ``content`` holds every word on it and ``file`` the paper itself. A new text, name or
    signature changes nothing that was already sent. The check page finds it by ``check_code``.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.CharField(max_length=24, unique=True)
    #: 80 random bits as 16 characters, without the dashes they are printed with.
    check_code = models.CharField(max_length=16, unique=True)
    extension = models.CharField(max_length=32)
    #: The request it answers. One request has one letter at most.
    request = models.OneToOneField(
        ServiceRequest, on_delete=models.PROTECT, null=True, blank=True, related_name="letter"
    )
    student_id = models.IntegerField(db_index=True)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="official_letters"
    )
    programme = models.CharField(max_length=32)
    side = models.CharField(max_length=1, blank=True, default="")
    addressee = models.CharField(max_length=200)
    content = models.JSONField(default=dict)
    file = models.OneToOneField(StoredFile, on_delete=models.PROTECT, related_name="+")
    signature = models.ForeignKey(DepartmentSignature, on_delete=models.PROTECT, related_name="+")
    issued_at = models.DateTimeField(default=timezone.now)
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    #: Empty where the letter was issued by itself, as the department set it.
    issued_by_username = models.CharField(max_length=150, blank=True, default="")
    valid_until = models.DateField()
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawn_by_username = models.CharField(max_length=150, blank=True, default="")
    withdraw_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "official_letters"
        ordering = ["-issued_at"]

    def __str__(self) -> str:
        return self.number


class StudentArabicName(models.Model):
    """A student's name in Arabic, as they typed it once and the department confirmed it.

    The record holds the English spelling only. Every later letter starts from this one.
    """

    student_id = models.IntegerField(unique=True)
    name_ar = models.CharField(max_length=120)
    confirmed_at = models.DateTimeField(default=timezone.now)
    confirmed_by_username = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        db_table = "student_arabic_names"

    def __str__(self) -> str:
        return f"StudentArabicName({self.student_id})"


class ReadingFromPortal(models.Model):
    """How it stands with one student on a list that the Chrome helper reads from the portal.

    A list is made when its reading begins (``core/services/portal_list.py``), and is there until
    the next one of its kind begins.
    """

    class State(models.TextChoices):
        WAITING = "waiting", "Waiting"
        READ = "read", "Read"
        #: The portal knows no such number, or shows what the site must not take. Not asked again.
        REFUSED = "refused", "Refused"
        #: No answer came, or none that could be used or stored. Asked again.
        FAILED = "failed", "Failed"

    state = models.CharField(max_length=8, choices=State.choices, default=State.WAITING)
    #: Why not: a word of the helper's ("slow"), or the site's own sentence.
    why = models.TextField(blank=True, default="")
    #: How many things were new.
    changes = models.PositiveIntegerField(default=0)
    #: What the helper says of it: the way the pages came, and how long it took.
    report = models.TextField(blank=True, default="")
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"{type(self).__name__}({self.pk})"


class PortalReading(ReadingFromPortal):
    """On the list of all students of the site."""

    student = models.OneToOneField(
        Student, on_delete=models.CASCADE, primary_key=True, related_name="+"
    )

    class Meta:
        db_table = "portal_readings"


class PortalFileReading(ReadingFromPortal):
    """On the list of a file that somebody handed in (``core/services/students_file.py``).

    The site may not have this student yet, so the number is no relation.
    """

    student_id = models.IntegerField(primary_key=True)
    #: As the file says them, and as they are stored with the student.
    program = models.CharField(max_length=8)
    section = models.CharField(max_length=1)
    #: The name of the file, the same in every row.
    file = models.CharField(max_length=100)

    class Meta:
        db_table = "portal_file_readings"


class PortalResult(models.Model):
    """A student who showed a result of the running term on the portal before the next term was
    planned here. After some of them nobody is stored until it is
    (``core/services/portal_helper.py``)."""

    #: As "1448/1". Of any other term the row says nothing.
    term = models.CharField(max_length=8)
    #: A student of a file may not be on the site, and is not stored then either.
    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, related_name="+", db_constraint=False
    )

    class Meta:
        db_table = "portal_results"
        constraints = [
            models.UniqueConstraint(fields=["term", "student"], name="uq_portal_result"),
        ]

    def __str__(self) -> str:
        return f"PortalResult({self.term}, {self.student_id})"
