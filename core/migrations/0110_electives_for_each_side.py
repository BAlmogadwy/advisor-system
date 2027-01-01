import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """A table for the electives of each side. The table before it stays as it is."""

    dependencies = [
        ("core", "0109_timetable_keeps_its_teachers"),
    ]

    operations = [
        migrations.CreateModel(
            name="TermElective",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("academic_year", models.TextField()),
                ("term", models.PositiveSmallIntegerField()),
                (
                    "side",
                    models.CharField(choices=[("M", "Men"), ("F", "Women")], max_length=1),
                ),
                ("programme", models.TextField()),
                ("placeholder_code", models.TextField()),
                (
                    "elective",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="core.electivecourse",
                    ),
                ),
            ],
            options={
                "db_table": "term_electives",
                "constraints": [
                    models.UniqueConstraint(
                        fields=(
                            "academic_year",
                            "term",
                            "side",
                            "programme",
                            "placeholder_code",
                            "elective",
                        ),
                        name="uq_term_elective",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("side__in", ["M", "F"])), name="ck_term_elective_side"
                    ),
                ],
            },
        ),
    ]
