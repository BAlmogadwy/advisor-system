from django.db import migrations, models


class Migration(migrations.Migration):
    """A table for the limits of each side. The column before it stays as it is."""

    dependencies = [
        ("core", "0111_electives_to_both_sides"),
    ]

    operations = [
        migrations.CreateModel(
            name="SectionLimit",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("programme", models.TextField()),
                ("course_code", models.TextField()),
                (
                    "side",
                    models.CharField(choices=[("M", "Men"), ("F", "Women")], max_length=1),
                ),
                ("max_students", models.PositiveSmallIntegerField()),
            ],
            options={
                "db_table": "section_limits",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("programme", "course_code", "side"), name="uq_section_limit"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("side__in", ["M", "F"])), name="ck_section_limit_side"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("max_students__gte", 1), ("max_students__lte", 500)),
                        name="ck_section_limit_1_to_500",
                    ),
                ],
            },
        ),
    ]
