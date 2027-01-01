from django.db import migrations

#: What a limit can be. Until now an import could write any number.
LOWEST, HIGHEST = 1, 500


def to_both_sides(apps, schema_editor):
    """Until now a limit was for men and women alike, so each side starts with the same one.

    A number below 1 was read as no limit, and stays none. One above 500 never closed a section,
    and 500 does not either.
    """
    database = schema_editor.connection.alias
    before = apps.get_model("core", "ProgrammeRequirement").objects.using(database)
    found = {}
    for programme, code, limit in before.filter(max_capacity__gte=LOWEST).values_list(
        "program", "course_code", "max_capacity"
    ):
        # As the code is compared everywhere. Two rows that are one course then: the lower limit.
        course = programme, str(code).replace("\u00a0", " ").strip().upper().replace(" ", "")
        found[course] = min(limit, HIGHEST, found.get(course, HIGHEST))
    SectionLimit = apps.get_model("core", "SectionLimit")
    SectionLimit.objects.using(database).bulk_create(
        [
            SectionLimit(programme=programme, course_code=code, side=side, max_students=limit)
            for (programme, code), limit in sorted(found.items())
            for side in ("M", "F")
        ],
        batch_size=500,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0112_limits_for_each_side"),
    ]

    operations = [
        # Going back needs nothing: the column before is as it was, and 0112 takes the table away.
        migrations.RunPython(to_both_sides, migrations.RunPython.noop),
    ]
