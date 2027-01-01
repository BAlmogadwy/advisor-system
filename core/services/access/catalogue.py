"""What each role may do: the one list. Fixed in code, never edited on a screen.

An ability is one named permission. A role is a bundle of abilities. Where a role
works (college, departments, programmes, men's or women's side) belongs to the
person, not to the role: see ``core.services.access.resolver``.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.models import RoleAssignment

Role = RoleAssignment.Role

STUDENTS_VIEW = "students.view"
STUDENTS_ADVISE = "students.advise"
REQUESTS_VIEW = "requests.view"
REQUESTS_ANSWER = "requests.answer"
REPORTS_VIEW = "reports.view"
SECTIONS_VIEW = "sections.view"
SECTIONS_EDIT = "sections.edit"
TIMETABLE_VIEW = "timetable.view"
TIMETABLE_EDIT = "timetable.edit"
TIMETABLE_EXPORT = "timetable.export"
TIMETABLE_STUDENTS = "timetable.students"
TEACHERS_VIEW = "teachers.view"
TEACHERS_ASSIGN = "teachers.assign"
TEACHERS_EDIT = "teachers.edit"
ELECTIVES_VIEW = "electives.view"
ELECTIVES_EDIT = "electives.edit"
EXAMS_VIEW = "exams.view"
EXAMS_EDIT = "exams.edit"
EXAMS_ROSTERS = "exams.rosters"
EXAMS_DELETE = "exams.delete"
EXTENSIONS_VIEW = "extensions.view"
EXTENSIONS_SWITCH = "extensions.switch"
LETTERS_SIGN = "letters.sign"
TRAINING_VIEW = "training.view"
TRAINING_HANDLE = "training.handle"
TRAINING_DECIDE = "training.decide"
TRAINING_SETTINGS = "training.settings"
SETTINGS_COLLEGE = "settings.college"
DATA_IMPORT = "data.import"
DATABASE = "database"
USERS_MANAGE = "users.manage"
AUDIT_VIEW = "audit.view"

ABILITIES = frozenset(
    {
        STUDENTS_VIEW,
        STUDENTS_ADVISE,
        REQUESTS_VIEW,
        REQUESTS_ANSWER,
        REPORTS_VIEW,
        SECTIONS_VIEW,
        SECTIONS_EDIT,
        TIMETABLE_VIEW,
        TIMETABLE_EDIT,
        TIMETABLE_EXPORT,
        TIMETABLE_STUDENTS,
        TEACHERS_VIEW,
        TEACHERS_ASSIGN,
        TEACHERS_EDIT,
        ELECTIVES_VIEW,
        ELECTIVES_EDIT,
        EXAMS_VIEW,
        EXAMS_EDIT,
        EXAMS_ROSTERS,
        EXAMS_DELETE,
        EXTENSIONS_VIEW,
        EXTENSIONS_SWITCH,
        LETTERS_SIGN,
        TRAINING_VIEW,
        TRAINING_HANDLE,
        TRAINING_DECIDE,
        TRAINING_SETTINGS,
        SETTINGS_COLLEGE,
        DATA_IMPORT,
        DATABASE,
        USERS_MANAGE,
        AUDIT_VIEW,
    }
)

#: The abilities that change something; the others only show it.
CHANGING = frozenset(
    {
        STUDENTS_ADVISE,
        REQUESTS_ANSWER,
        SECTIONS_EDIT,
        TIMETABLE_EDIT,
        TEACHERS_ASSIGN,
        TEACHERS_EDIT,
        ELECTIVES_EDIT,
        EXAMS_EDIT,
        EXAMS_DELETE,
        EXTENSIONS_SWITCH,
        LETTERS_SIGN,
        TRAINING_HANDLE,
        TRAINING_DECIDE,
        TRAINING_SETTINGS,
        SETTINGS_COLLEGE,
        DATA_IMPORT,
        DATABASE,
        USERS_MANAGE,
    }
)

_VIEW_DEPARTMENT = frozenset(
    {
        STUDENTS_VIEW,
        REQUESTS_VIEW,
        REPORTS_VIEW,
        SECTIONS_VIEW,
        TIMETABLE_VIEW,
        TIMETABLE_EXPORT,
        TIMETABLE_STUDENTS,
        TEACHERS_VIEW,
        ELECTIVES_VIEW,
        EXAMS_VIEW,
        EXAMS_ROSTERS,
        EXTENSIONS_VIEW,
        TRAINING_VIEW,
    }
)

BUNDLES: dict[str, frozenset[str]] = {
    Role.ADVISOR: frozenset(
        {
            STUDENTS_VIEW,
            STUDENTS_ADVISE,
            REQUESTS_VIEW,
            REQUESTS_ANSWER,
            REPORTS_VIEW,
            ELECTIVES_VIEW,
        }
    ),
    Role.GENERAL_ADVISOR: frozenset(
        {
            STUDENTS_VIEW,
            STUDENTS_ADVISE,
            REQUESTS_VIEW,
            REQUESTS_ANSWER,
            REPORTS_VIEW,
            SECTIONS_VIEW,
            TIMETABLE_VIEW,
            TIMETABLE_EXPORT,
            TIMETABLE_STUDENTS,
            TEACHERS_VIEW,
            ELECTIVES_VIEW,
        }
    ),
    Role.TIMETABLE_COMMITTEE: frozenset(
        {
            SECTIONS_VIEW,
            SECTIONS_EDIT,
            TIMETABLE_VIEW,
            TIMETABLE_EDIT,
            TIMETABLE_EXPORT,
            TIMETABLE_STUDENTS,
            TEACHERS_VIEW,
            TEACHERS_ASSIGN,
            ELECTIVES_VIEW,
        }
    ),
    Role.EXAM_COMMITTEE: frozenset({EXAMS_VIEW, EXAMS_EDIT, EXAMS_ROSTERS}),
    Role.TRAINING_COMMITTEE: frozenset({TRAINING_VIEW, TRAINING_HANDLE}),
    Role.HEAD: _VIEW_DEPARTMENT
    | {
        STUDENTS_ADVISE,
        REQUESTS_ANSWER,
        SECTIONS_EDIT,
        TIMETABLE_EDIT,
        TEACHERS_ASSIGN,
        TEACHERS_EDIT,
        ELECTIVES_EDIT,
        EXAMS_EDIT,
        EXAMS_DELETE,
        EXTENSIONS_SWITCH,
        LETTERS_SIGN,
        TRAINING_HANDLE,
        TRAINING_DECIDE,
        TRAINING_SETTINGS,
    },
    # The one thing a vice dean changes: which services a department offers its students.
    Role.VICE_DEAN: _VIEW_DEPARTMENT | {EXTENSIONS_SWITCH},
    Role.SUPERUSER: ABILITIES,
}

#: Roles whose students come from the advisor link, not from an area.
OWN_STUDENTS_ROLES = frozenset({Role.ADVISOR.value})
#: Roles that never take an area: the superuser covers everything.
COLLEGE_ROLES = frozenset({Role.SUPERUSER.value})
#: The roles of the student services, and the lines about them in ``THINGS``. They are shown only
#: where the site has these services.
SERVICE_ROLES = frozenset({Role.TRAINING_COMMITTEE.value})
SERVICE_THINGS = frozenset({"training", "extensions"})
#: Roles that need at least one area.
AREA_ROLES = frozenset(set(BUNDLES) - OWN_STUDENTS_ROLES - COLLEGE_ROLES)


@dataclass(frozen=True)
class RoleText:
    name: str
    name_ar: str
    about: str
    about_ar: str


ROLE_TEXT: dict[str, RoleText] = {
    Role.ADVISOR: RoleText("Advisor", "مرشد أكاديمي", "Own students only.", "طلابه فقط."),
    Role.GENERAL_ADVISOR: RoleText(
        "General advisor",
        "مرشد أكاديمي عام",
        "Works with the students of the chosen programmes and views their timetables.",
        "يعمل مع طلاب البرامج المختارة ويطّلع على جداولهم.",
    ),
    Role.TIMETABLE_COMMITTEE: RoleText(
        "Timetable committee",
        "لجنة الجداول",
        "Builds class timetables and section plans.",
        "تُعدّ الجداول الدراسية وخطط الشعب.",
    ),
    Role.EXAM_COMMITTEE: RoleText(
        "Exam committee",
        "لجنة الاختبارات",
        "Builds exam timetables and their student lists.",
        "تُعدّ جداول الاختبارات وقوائم طلابها.",
    ),
    Role.TRAINING_COMMITTEE: RoleText(
        "Training committee",
        "لجنة التدريب",
        "Approves the training letters that students ask for.",
        "تعتمد خطابات التدريب التي يطلبها الطلاب.",
    ),
    Role.HEAD: RoleText(
        "Head of department",
        "رئيس القسم",
        "Edits everything in the department.",
        "يعدّل كل ما يخص القسم.",
    ),
    Role.VICE_DEAN: RoleText(
        "Vice Dean for Academic Affairs",
        "وكيل الكلية للشؤون الأكاديمية",
        "Views everything in the chosen area and changes no records.",
        "يطّلع على كل شيء في نطاقه ولا يعدّل البيانات.",
    ),
    Role.SUPERUSER: RoleText(
        "Superuser",
        "مدير النظام",
        "Everything in the whole college, users and settings too.",
        "كل شيء في الكلية، ومن ذلك المستخدمون والإعدادات.",
    ),
}


@dataclass(frozen=True)
class Thing:
    """One line of "What this person can do"."""

    key: str
    view: str
    #: "" when nobody changes it, only looks.
    edit: str
    name: str
    name_ar: str
    #: It has no men's or women's side, so changing it takes a role for both.
    both_sides: bool = False
    #: Whoever may look at it sees it for every programme.
    seen_whole: bool = False


THINGS: tuple[Thing, ...] = (
    Thing("timetable", TIMETABLE_VIEW, TIMETABLE_EDIT, "Class timetables", "الجداول الدراسية"),
    Thing("limits", SECTIONS_VIEW, SECTIONS_EDIT, "Section limits", "حدود الشعب"),
    Thing(
        "patterns",
        SECTIONS_VIEW,
        SECTIONS_EDIT,
        "Weekly patterns",
        "أنماط الأسبوع",
        both_sides=True,
    ),
    Thing(
        "assign",
        TEACHERS_VIEW,
        TEACHERS_ASSIGN,
        "Who teaches each course",
        "توزيع المقررات على أعضاء هيئة التدريس",
    ),
    Thing(
        "teachers",
        TEACHERS_VIEW,
        TEACHERS_EDIT,
        "Teacher records",
        "بيانات أعضاء هيئة التدريس",
        both_sides=True,
    ),
    Thing(
        "electives",
        ELECTIVES_VIEW,
        ELECTIVES_EDIT,
        "Elective courses",
        "المقررات الاختيارية",
        seen_whole=True,
    ),
    Thing("exams", EXAMS_VIEW, EXAMS_EDIT, "Exam timetables", "جداول الاختبارات"),
    Thing("rosters", EXAMS_ROSTERS, "", "Exam student lists", "قوائم طلاب الاختبارات"),
    Thing("students", STUDENTS_VIEW, STUDENTS_ADVISE, "Students", "الطلاب"),
    Thing(
        "requests",
        REQUESTS_VIEW,
        REQUESTS_ANSWER,
        "Student questions and requests",
        "أسئلة الطلاب وطلباتهم",
    ),
    Thing("training", TRAINING_VIEW, TRAINING_HANDLE, "Training letters", "خطابات التدريب"),
    Thing(
        "extensions",
        EXTENSIONS_VIEW,
        EXTENSIONS_SWITCH,
        "Student services: on or off",
        "خدمات الطلاب: تفعيل وإيقاف",
        both_sides=True,
    ),
    Thing("reports", REPORTS_VIEW, "", "Reports", "التقارير"),
    Thing(
        "system",
        USERS_MANAGE,
        USERS_MANAGE,
        "People, settings and data imports",
        "الحسابات والإعدادات واستيراد البيانات",
    ),
)
