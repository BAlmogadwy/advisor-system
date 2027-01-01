from django.db import migrations, models


class Migration(migrations.Migration):
    """When a timetable began to keep its teachers. Both are empty for every timetable on
    file, so an older program reads and writes the table as before."""

    dependencies = [
        ("core", "0108_avoid_late_classes"),
    ]

    operations = [
        migrations.AddField(
            model_name="timetablescenario",
            name="teachers_kept_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="timetablescenario",
            name="teachers_kept_courses",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
