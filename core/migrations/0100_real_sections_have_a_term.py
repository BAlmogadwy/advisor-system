"""A real section, and the teacher link of one, says which term it runs in.

Until now the table could hold the real sections of one term only, and nothing on them said of
which. Every one there belongs to the term its students are registered in; where nobody is, to
the running one. The ids stay: saved exam timetables, requests and feedback point at them.

The rules that need the term follow in 0101: PostgreSQL does not take both in one step.
"""

from collections import defaultdict

from django.db import migrations, models

#: What the registrar recorded; a forecast says nothing about the term of a section.
_REGISTRAR = ("scraper_timetable", "fallback_studying")


def _stamp(apps, schema_editor):
    using = schema_editor.connection.alias
    sections = apps.get_model("core", "TermSection").objects.using(using)
    links = apps.get_model("core", "SectionInstructor").objects.using(using)
    registrations = apps.get_model("core", "StudentTermSection").objects.using(using)
    settings = apps.get_model("core", "AcademicSettings").objects.using(using).filter(pk=1).first()
    running = (
        (str(settings.current_year), str(settings.current_term or 1)) if settings else ("1448", "1")
    )

    of_section = {
        section: (year, term)
        for section, year, term in registrations.filter(
            source__in=_REGISTRAR, term_section__scenario__isnull=True
        )
        .order_by("academic_year", "term")
        .values_list("term_section_id", "academic_year", "term")
        .distinct()
    }
    of_label = {}
    found = defaultdict(list)
    for pk, key, label in sections.filter(scenario__isnull=True).values_list(
        "pk", "course_key", "section"
    ):
        of_label[key, label] = of_section.get(pk, running)
        found[of_label[key, label]].append(pk)
    taught = defaultdict(list)
    for pk, key, label in links.filter(scenario__isnull=True).values_list(
        "pk", "course_key", "section"
    ):
        taught[of_label.get((key, label), running)].append(pk)

    for rows, by_term in ((sections, found), (links, taught)):
        for (year, term), ids in by_term.items():
            for start in range(0, len(ids), 500):
                rows.filter(pk__in=ids[start : start + 500]).update(academic_year=year, term=term)


class Migration(migrations.Migration):
    dependencies = [("core", "0099_class_own_times")]

    operations = [
        *(
            migrations.AddField(
                model_name=model,
                name=name,
                field=models.TextField(blank=True, db_default="", default=""),
            )
            for model in ("termsection", "sectioninstructor")
            for name in ("academic_year", "term")
        ),
        migrations.RunPython(_stamp, migrations.RunPython.noop),
    ]
