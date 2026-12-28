"""The courses that students say they need and find no seat in, in a table of their own.

An older program does not know the table: it neither reads it nor writes to it, and nothing else
in the database points there.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0102_last_day_of_registration"),
    ]

    operations = [
        migrations.CreateModel(
            name="CourseNeed",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("student_id", models.IntegerField()),
                ("academic_year", models.CharField(max_length=8)),
                ("term", models.CharField(max_length=4)),
                ("course_code", models.TextField()),
                ("course_name", models.TextField(blank=True, default="")),
                ("course_name_ar", models.TextField(blank=True, default="")),
                ("wall", models.CharField(blank=True, default="", max_length=16)),
                ("said_at", models.DateTimeField(blank=True, null=True)),
                ("withdrawn_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "db_table": "course_needs",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("academic_year", "term", "student_id", "course_code"),
                        name="uq_course_need",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("said_at__isnull", False),
                            ("withdrawn_at__isnull", False),
                            _connector="OR",
                        ),
                        name="ck_course_need_says_something",
                    ),
                ],
            },
        ),
    ]
