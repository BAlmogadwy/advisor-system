from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0107_service_request_emailed_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="timetablescenario",
            name="avoid_late_classes",
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
