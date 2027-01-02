import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """A table for the one list of teachers of a course. The lists of before stay as they are."""

    dependencies = [
        ("core", "0115_times_and_results_of_readings"),
    ]

    operations = [
        migrations.CreateModel(
            name="CourseTeacher",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("course_key", models.TextField()),
                (
                    "side",
                    models.CharField(choices=[("M", "Men"), ("F", "Women")], max_length=1),
                ),
                ("students_of", models.CharField(blank=True, default="", max_length=16)),
                ("place", models.PositiveSmallIntegerField()),
                ("max_sections", models.PositiveSmallIntegerField(blank=True, null=True)),
                (
                    "instructor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="named_for",
                        to="core.instructor",
                    ),
                ),
            ],
            options={
                "db_table": "course_teachers",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("course_key", "side", "students_of", "instructor"),
                        name="uq_course_teacher",
                    ),
                    models.UniqueConstraint(
                        fields=("course_key", "side", "students_of", "place"),
                        name="uq_course_teacher_place",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("side__in", ["M", "F"])), name="ck_course_teacher_side"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("max_sections__isnull", True),
                            models.Q(("max_sections__gte", 1), ("max_sections__lte", 99)),
                            _connector="OR",
                        ),
                        name="ck_course_teacher_1_to_99",
                    ),
                ],
            },
        ),
    ]
