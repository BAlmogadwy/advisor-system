import re
from collections import defaultdict

from django.db import migrations

from core.services.course_identity import one_course, planner_course_key
from core.services.student_helpers import normalize_code

#: The letters of a course code to the programme of that name, where they differ.
PROGRAMME_OF = {"CYB": "CYP"}


def one_list_for_each_course(apps, schema_editor):
    """Until now each programme had its own list of a course's teachers, so CS named those of CS111
    for the students of CS, and nobody named them for those of IS. They become one list: first who
    was named by the department that teaches the course, then the others, each with the smallest
    number they had. A course of another college keeps a list for each department.

    The name of the course is the one in the plan of the programme, or in the catalogue of
    electives: the CS112 of the old plans and that of the new ones are two courses. Where neither
    has it, it is the one that every other plan has. A code that is two courses there says nothing,
    so the list stays under the code alone, where the page shows it by itself.
    """
    database = schema_editor.connection.alias

    def rows(model, *fields):
        every = apps.get_model("core", model).objects.using(database).order_by("pk")
        return every.values_list(*fields)

    department_of = dict(rows("Programme", "code", "department__code"))
    in_catalogue = {
        normalize_code(code): name
        for code, name in rows("ElectiveCourse", "course_code", "course_name")
    }
    in_plan = {
        (program, normalize_code(code)): name
        for program, code, name in rows(
            "ProgrammeRequirement", "program", "course_code", "course_name"
        )
    }
    in_any_plan = defaultdict(set)
    for (_program, code), name in in_plan.items():
        in_any_plan[code].add(one_course(planner_course_key(code, name)))
    links = []
    for program, raw, side, teacher, role, most in rows(
        "CourseInstructor",
        "program",
        "course_code",
        "section",
        "instructor_id",
        "role",
        "max_sections",
    ):
        code = normalize_code(raw)
        letters = re.match(r"[A-Z]*", code)[0]
        teaches = department_of.get(PROGRAMME_OF.get(letters, letters), "")
        students = department_of.get(program, "")
        name = in_plan.get((program, code)) or in_catalogue.get(code)
        course = one_course(planner_course_key(code, name))
        if not name and len(in_any_plan[code]) == 1:
            (course,) = in_any_plan[code]
        key = course, side, "" if teaches else students
        links.append((teaches != students, program, role != "primary", key, teacher, most))
    lists = defaultdict(dict)
    # Stable: who was named for one course by one programme keeps the order they were named in.
    for _other, _program, _second, key, teacher, most in sorted(links, key=lambda link: link[:3]):
        known = lists[key].get(teacher)
        lists[key][teacher] = min(filter(None, (known, most)), default=None)
    CourseTeacher = apps.get_model("core", "CourseTeacher")
    CourseTeacher.objects.using(database).bulk_create(
        [
            CourseTeacher(
                course_key=course,
                side=side,
                students_of=students_of,
                instructor_id=teacher,
                place=place,
                max_sections=most,
            )
            for (course, side, students_of), teachers in sorted(lists.items())
            for place, (teacher, most) in enumerate(teachers.items())
        ],
        batch_size=500,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0116_teachers_of_a_course"),
    ]

    operations = [
        # Going back needs nothing: the lists of before are as they were, and 0116 takes this
        # table away.
        migrations.RunPython(one_list_for_each_course, migrations.RunPython.noop),
    ]
