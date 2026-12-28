"""The last day to change registration, beside the terms and with the term it is for.

An older program neither reads nor writes these two columns: the day may be empty, and the term
is filled by the database itself.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0101_rules_for_the_term_of_real_sections"),
    ]

    operations = [
        migrations.AddField(
            model_name="academicsettings",
            name="registration_last_day",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="academicsettings",
            name="registration_last_day_term",
            field=models.CharField(blank=True, db_default="", default="", max_length=8),
        ),
        migrations.AddConstraint(
            model_name="academicsettings",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("registration_last_day__isnull", True),
                        ("registration_last_day_term", ""),
                    ),
                    models.Q(
                        ("registration_last_day__isnull", False),
                        models.Q(("registration_last_day_term", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="academic_settings_day_has_term",
            ),
        ),
    ]
