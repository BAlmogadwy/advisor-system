from django.db import migrations


def to_both_sides(apps, schema_editor):
    """Until now a course was for men and women alike, so each side starts with the same list.

    Every term comes along. The running one matters most: what a student is studying is marked
    by it, and a list for one side alone would take the marks of the other one away.
    """
    database = schema_editor.connection.alias
    before = apps.get_model("core", "ElectiveTermMapping").objects.using(database)
    TermElective = apps.get_model("core", "TermElective")
    TermElective.objects.using(database).bulk_create(
        [
            TermElective(side=side, **row)
            for row in before.order_by("pk").values(
                "academic_year", "term", "programme", "placeholder_code", "elective_id"
            )
            for side in ("M", "F")
        ],
        batch_size=500,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0110_electives_for_each_side"),
    ]

    operations = [
        # Going back needs nothing: the table before is as it was, and 0110 takes this one away.
        migrations.RunPython(to_both_sides, migrations.RunPython.noop),
    ]
