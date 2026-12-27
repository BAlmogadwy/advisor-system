"""Migrations 0100 and 0101: every real section and teacher link on file is given its term."""

from __future__ import annotations

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = [("core", "0099_class_own_times")]
AFTER = [("core", "0101_rules_for_the_term_of_real_sections")]


def _at(state):
    """The database at ``state``, and its models as they were then."""
    executor = MigrationExecutor(connection)
    executor.migrate(state)
    executor = MigrationExecutor(connection)
    return executor.loader.project_state(state).apps.get_model


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("settled", [True, False])
def test_each_is_given_the_term_its_students_are_registered_in(settled: bool) -> None:
    model = _at(BEFORE)
    if settled:
        # The next term is being planned already: that says nothing of what is on file.
        model("core", "AcademicSettings").objects.update_or_create(
            pk=1,
            defaults={"academic_year": 1449, "term": 1, "current_year": 1448, "current_term": 2},
        )
    else:
        model("core", "AcademicSettings").objects.all().delete()
    running = ("1448", "2") if settled else ("1448", "1")
    draft = model("core", "TimetableScenario").objects.create(name="Draft")
    person = model("core", "Instructor").objects.create(full_name="One", normalised_name="one")

    def section(code, *registrations, scenario=None):
        made = model("core", "TermSection").objects.create(
            course_key=code, course_code=code, section="M1", scenario=scenario
        )
        for student, (year, term, source) in enumerate(registrations):
            model("core", "StudentTermSection").objects.create(
                student_id=student,
                academic_year=year,
                term=term,
                source=source,
                term_section=made,
            )
        return made.pk

    registrar, second = "scraper_timetable", "fallback_studying"
    wanted = {
        section("A1", ("1447", "2", registrar)): ("1447", "2"),
        # Seen in two terms: it is the later one's, whichever of the registrar's two sources.
        section("A2", ("1447", "2", registrar), ("1448", "1", second)): ("1448", "1"),
        # What was forecast, or a plan somebody tried, is no registration.
        section(
            "A3", ("1449", "1", "registration_plan_1449_t1"), ("1449", "1", "planner")
        ): running,
        section("A4"): running,
        section("A5", scenario=draft): ("", ""),
    }

    def teacher(code, scenario=None):
        links = model("core", "SectionInstructor").objects
        return links.create(course_key=code, section="M1", instructor=person, scenario=scenario).pk

    # "A9" has no section on file: its teacher waits for the next import of the running term.
    taught = {
        teacher("A1"): ("1447", "2"),
        teacher("A3"): running,
        teacher("A9"): running,
        teacher("A5", draft): ("", ""),
    }

    def terms(name):
        rows = model("core", name).objects.values_list("pk", "academic_year", "term")
        return {pk: (year, term) for pk, year, term in rows}

    model = _at(AFTER)
    assert (terms("TermSection"), terms("SectionInstructor")) == (wanted, taught)

    # The sections of one term alone: the step can still be taken back, and loses nothing.
    model = _at(BEFORE)
    assert set(model("core", "TermSection").objects.values_list("pk", flat=True)) == set(wanted)
    assert model("core", "SectionInstructor").objects.count() == len(taught)

    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())
