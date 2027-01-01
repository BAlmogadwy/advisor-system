"""Academic defaults through the web API, worker, and one-time migration."""

import json
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from importlib import import_module

import pytest
from django.db import connection
from django.urls import reverse


# Nothing of `core` is imported up here, nor a helper that does: the worker below is a
# process of its own that loads this file before its Django is set up.
def _start_worker(test_db, defaults_path):
    import django
    from django.conf import settings
    from django.db import connections

    # This process has its own filesystem settings and uses the parent's test database.
    os.environ["SITE_DEFAULTS_PATH"] = str(defaults_path)
    settings.DATABASES["default"].update(test_db)
    connections["default"].settings_dict.update(test_db)
    django.setup()


def _read_worker_settings():
    from core.services.academic_settings import load_defaults
    from core.services.planner_drafts import planning_term

    return load_defaults(), planning_term()


@pytest.mark.django_db(transaction=True)
def test_running_postgres_worker_observes_web_saves(admin_client, tmp_path):
    if connection.vendor != "postgresql":
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("PostgreSQL was required")
        pytest.skip("Requires independent PostgreSQL sessions")

    url = reverse("settings_defaults")
    with ProcessPoolExecutor(
        max_workers=1,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=_start_worker,
        initargs=(connection.settings_dict, tmp_path / "worker-defaults.json"),
    ) as worker:
        for values in (
            {"academic_year": 1450, "term": 2, "currentYear": 1449, "currentTerm": 1},
            {"academic_year": 1451, "term": 1, "currentYear": 1450, "currentTerm": 3},
        ):
            response = admin_client.post(url, values, content_type="application/json")
            assert response.status_code == 200
            assert admin_client.get(url).json() == values
            assert worker.submit(_read_worker_settings).result(timeout=45) == (
                values,
                (str(values["academic_year"]), str(values["term"])),
            )


@pytest.mark.django_db
def test_settings_permissions_and_omitted_current_term(client, django_user_model):
    from django.contrib.auth.models import Group

    from core.services.academic_settings import load_defaults
    from core.services.rbac import ROLE_GENERAL_ADVISOR

    url = reverse("settings_defaults")
    assert client.get(url).status_code == 302
    user = django_user_model.objects.create_user(username="advisor")
    client.force_login(user)
    initial = load_defaults()
    payload = {"academic_year": 1451, "term": 3}
    assert client.post(url, payload, content_type="application/json").status_code == 403
    assert load_defaults() == initial

    group, _ = Group.objects.get_or_create(name=ROLE_GENERAL_ADVISOR)
    user.groups.add(group)
    assert client.post(url, payload, content_type="application/json").status_code == 200
    assert client.get(url).json() == {**initial, **payload}


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("academic_year", 1399),
        ("term", 4),
        ("currentYear", 1601),
        ("currentTerm", -1),
        # No section is of a term 0, so every page would be empty.
        ("term", 0),
        ("currentTerm", 0),
    ],
)
def test_invalid_setting_preserves_saved_values(admin_client, field, value):
    url = reverse("settings_defaults")
    saved = {"academic_year": 1451, "term": 2, "currentYear": 1450, "currentTerm": 3}
    assert admin_client.post(url, saved, content_type="application/json").status_code == 200
    invalid = {**saved, field: value}
    assert admin_client.post(url, invalid, content_type="application/json").status_code == 400
    assert admin_client.get(url).json() == saved


@pytest.mark.django_db
def test_a_term_that_is_over_cannot_be_planned(admin_client):
    url = reverse("settings_defaults")

    def save(planning, running):
        asked = {"academic_year": planning[0], "term": planning[1]}
        asked |= {"currentYear": running[0], "currentTerm": running[1]}
        return admin_client.post(url, asked, content_type="application/json").status_code

    assert save((1448, 2), (1448, 1)) == 200
    # The running term alone moved on, or the two were filled in the wrong way round.
    for planning, running in (((1448, 1), (1448, 2)), ((1447, 2), (1448, 1))):
        assert save(planning, running) == 400
    assert admin_client.get(url).json() == {
        "academic_year": 1448,
        "term": 2,
        "currentYear": 1448,
        "currentTerm": 1,
    }
    assert save((1448, 2), (1448, 2)) == 200


@pytest.mark.django_db
def test_db_admin_shows_what_is_on_file_for_each_term(admin_client):
    from core.models import (
        ElectiveCourse,
        StudentTermSection,
        TermSection,
        TermSectionMeeting,
        TimetableScenario,
    )
    from core.services.academic_settings import save_defaults
    from tests.electives_support import map_elective

    def section(label, term, scenario=None):
        when = {} if scenario else {"academic_year": "1448", "term": term}
        return TermSection.objects.create(
            course_code="CS",
            course_number="301",
            course_key="CS301",
            section=label,
            scenario=scenario,
            **when,
        )

    def rows():
        page = admin_client.get("/db-admin/")
        counts = ("term", "sections", "timed", "students")
        return [
            (*(one[name] for name in counts), one["electives"]["M"], one["electives"]["F"])
            for one in page.context["here_for_terms"]
        ]

    save_defaults(1448, 1, 1448, 1)
    # The term after the running one is always there: its page is looked for before a change.
    assert rows() == [("1448/1", 0, 0, 0, 0, 0), ("1448/2", 0, 0, 0, 0, 0)]

    draft = TimetableScenario.objects.create(name="Draft", academic_year="1448", term="2")
    timed, untimed = section("M1", "2"), section("M2", "2")
    own, running = section("S1", "2", scenario=draft), section("M1", "1")
    for one in (timed, own, running):
        for day in ("SUN", "TUE"):
            TermSectionMeeting.objects.create(
                term_section=one, day=day, start_time="08:00", end_time="09:15"
            )
    for number, one, term, source in (
        (1, timed, "2", "scraper_timetable"),
        (1, untimed, "2", "scraper_timetable"),
        (2, timed, "2", "registration_plan_1448_t2"),
        (3, timed, "2", "planner"),
        # Written as term 2, in a section of term 1.
        (4, running, "2", "scraper_timetable"),
        (4, running, "1", "scraper_timetable"),
    ):
        StudentTermSection.objects.create(
            student_id=number, term_section=one, academic_year="1448", term=term, source=source
        )
    elective = ElectiveCourse.objects.create(course_code="CS481", course_name="Mining")
    for slot, sides in (("CS1", "MF"), ("CS2", "F")):
        map_elective(
            academic_year="1448",
            term=2,
            programme="CS",
            placeholder_code=slot,
            elective=elective,
            sides=sides,
        )

    # Sections, those with times, students, and the electives of the men and of the women.
    assert rows() == [("1448/1", 1, 1, 1, 0, 0), ("1448/2", 2, 1, 1, 1, 2)]
    # A term that is over stays in the table as long as its sections are here.
    save_defaults(1449, 1, 1448, 2)
    assert [row[0] for row in rows()] == ["1448/1", "1448/2", "1449/1"]


@pytest.fixture
def empty_settings_migration(db):
    from django.db.migrations.executor import MigrationExecutor

    name = "0082_academic_settings"
    apps = MigrationExecutor(connection).loader.project_state([("core", name)]).apps
    model = apps.get_model("core", "AcademicSettings")
    model.objects.all().delete()
    forward = import_module(f"core.migrations.{name}").seed_academic_settings
    return model, lambda: forward(apps, connection.schema_editor())


@pytest.mark.parametrize("use_export", [False, True], ids=["legacy-file", "deployment-export"])
def test_migration_imports_four_deployment_values(
    empty_settings_migration, tmp_path, monkeypatch, use_export
):
    model, migrate = empty_settings_migration
    saved = {"academic_year": 1452, "term": 0, "currentYear": 1451, "currentTerm": 3}
    path = tmp_path / "site_defaults.json"
    monkeypatch.setenv("SITE_DEFAULTS_PATH", str(path))
    monkeypatch.delenv("ACADEMIC_DEFAULTS_SEED_JSON", raising=False)
    if use_export:
        monkeypatch.setenv("ACADEMIC_DEFAULTS_SEED_JSON", json.dumps(saved))
    else:
        path.write_text(json.dumps(saved), encoding="utf-8")
    migrate()
    assert model.objects.values_list(
        "pk", "academic_year", "term", "current_year", "current_term"
    ).get() == (1, 1452, 0, 1451, 3)


def test_invalid_export_does_not_seed_defaults(empty_settings_migration, monkeypatch):
    model, migrate = empty_settings_migration
    monkeypatch.setenv("ACADEMIC_DEFAULTS_SEED_JSON", '{"academic_year": 1452, "term": 2}')
    with pytest.raises(ValueError):
        migrate()
    assert not model.objects.exists()


def test_render_predeploy_requires_active_settings(empty_settings_migration, monkeypatch):
    model, migrate = empty_settings_migration
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("ACADEMIC_DEFAULTS_SEED_JSON", raising=False)
    monkeypatch.delenv("SITE_DEFAULTS_PATH", raising=False)
    with pytest.raises(ValueError, match="ACADEMIC_DEFAULTS_SEED_JSON"):
        migrate()
    assert not model.objects.exists()


@pytest.mark.django_db
def test_a_two_field_save_keeps_the_current_term_and_is_recorded(admin_client):
    from core.models import AuditLog

    url = reverse("settings_defaults")
    start = {"academic_year": 1450, "term": 2, "currentYear": 1449, "currentTerm": 3}
    admin_client.post(url, start, content_type="application/json")
    AuditLog.objects.all().delete()

    answer = admin_client.post(
        url, {"academic_year": 1451, "term": 1}, content_type="application/json"
    )

    after = {**start, "academic_year": 1451, "term": 1}
    assert answer.json() == {
        "message": "Defaults saved: year=1451, term=1, currentYear=1449, currentTerm=3",
        **after,
    }
    assert admin_client.get(url).json() == after
    row = AuditLog.objects.get()
    assert (row.action, row.status) == ("settings.academic_term", "success")
    details = json.loads(row.details_json)
    assert (details["before"], details["after"]) == (start, after)


@pytest.mark.django_db
def test_a_refused_save_of_the_term_leaves_no_row(admin_client):
    from core.models import AuditLog

    answer = admin_client.post(
        reverse("settings_defaults"),
        {"academic_year": 1, "term": 1},
        content_type="application/json",
    )

    assert answer.status_code == 400
    assert not AuditLog.objects.exists()
