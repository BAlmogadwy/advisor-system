"""One list of people, and the links of advisors and teachers to it (empty at first)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0095_user_types_database_cascade"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Person",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("name", models.TextField()),
                ("name_en", models.TextField(blank=True, default="")),
                ("created_from", models.CharField(max_length=32)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "user",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="person",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "people",
            },
        ),
        migrations.AddField(
            model_name="academicadvisor",
            name="person",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="advisor",
                to="core.person",
            ),
        ),
        migrations.AddField(
            model_name="instructor",
            name="person",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="teacher",
                to="core.person",
            ),
        ),
        migrations.CreateModel(
            name="PersonName",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("key", models.TextField()),
                ("spelling", models.TextField()),
                ("source", models.CharField(max_length=32)),
                (
                    "confirmed_by",
                    models.CharField(blank=True, default="", max_length=150),
                ),
                ("confirmed_at", models.DateTimeField(auto_now_add=True)),
                (
                    "person",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="names",
                        to="core.person",
                    ),
                ),
            ],
            options={
                "db_table": "person_names",
                "indexes": [models.Index(fields=["key"], name="idx_person_names_key")],
                "constraints": [
                    models.UniqueConstraint(fields=("person", "key"), name="uq_person_name_key"),
                    models.CheckConstraint(
                        condition=models.Q(("key", ""), _negated=True),
                        name="ck_person_name_key",
                    ),
                ],
            },
        ),
    ]
