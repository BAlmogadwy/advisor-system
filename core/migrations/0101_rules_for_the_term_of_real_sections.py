"""One course and label once in EACH term, and a term on every real section and teacher link.

A draft timetable's own rows carry none: they are of the term of the timetable.

Once the sections of a second term are loaded this cannot be taken back: the old rule, one
course and label at all, does not hold for them. Take that term out first, its sections and its
teacher links, and only then go back to an older program: docs/CHANGE-OF-TERM.md has the steps.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0100_real_sections_have_a_term"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="sectioninstructor",
            name="ux_section_instructor_global",
        ),
        migrations.RemoveConstraint(
            model_name="sectioninstructor",
            name="ux_section_instructor_one_primary_global",
        ),
        migrations.RemoveConstraint(
            model_name="termsection",
            name="ux_term_sections_global",
        ),
        migrations.AddConstraint(
            model_name="sectioninstructor",
            constraint=models.UniqueConstraint(
                condition=models.Q(("scenario__isnull", True)),
                fields=("academic_year", "term", "course_key", "section", "instructor"),
                name="ux_section_instructor_real",
            ),
        ),
        migrations.AddConstraint(
            model_name="sectioninstructor",
            constraint=models.UniqueConstraint(
                condition=models.Q(("role", "primary"), ("scenario__isnull", True)),
                fields=("academic_year", "term", "course_key", "section"),
                name="ux_section_instructor_one_primary_real",
            ),
        ),
        migrations.AddConstraint(
            model_name="sectioninstructor",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("scenario__isnull", True),
                        ("term__in", ("1", "2", "3")),
                        models.Q(("academic_year", ""), _negated=True),
                    ),
                    models.Q(("academic_year", ""), ("scenario__isnull", False), ("term", "")),
                    _connector="OR",
                ),
                name="ck_section_instructor_term",
            ),
        ),
        migrations.AddConstraint(
            model_name="termsection",
            constraint=models.UniqueConstraint(
                condition=models.Q(("scenario__isnull", True)),
                fields=("academic_year", "term", "course_key", "section"),
                name="ux_term_sections_real",
            ),
        ),
        migrations.AddConstraint(
            model_name="termsection",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("scenario__isnull", True),
                        ("term__in", ("1", "2", "3")),
                        models.Q(("academic_year", ""), _negated=True),
                    ),
                    models.Q(("academic_year", ""), ("scenario__isnull", False), ("term", "")),
                    _connector="OR",
                ),
                name="ck_term_sections_term",
            ),
        ),
    ]
