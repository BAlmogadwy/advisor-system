from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0105_section_homes"),
    ]

    operations = [
        migrations.AddField(
            model_name="timetablescenario",
            name="avoid_late_classes",
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
