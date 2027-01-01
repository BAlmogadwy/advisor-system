"""Every address of the site while the roles decide: is it listed, who may use it, and
does it ever show or change something outside a person's roles?

The world, its questions and the walk are those of ``test_every_route_scope``: every
address of the URL configuration is asked, a new one too. The students are all men of
the programme AI, so every role for another department, or for women, must find nothing.
"""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings as project
from django.contrib.auth.models import AnonymousUser, User
from django.db import connection, transaction
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.urls import resolve, reverse

from core import authz
from core.models import (
    DeliveryBoard,
    ExamTimetableJob,
    ExamTimetableRun,
    ProgrammeRequirement,
    Student,
    TimetableScenario,
    UserScope,
)
from core.services.access import catalogue as can
from core.services.access import guards
from core.services.access.gate import AccessMiddleware
from core.services.access.routes import ROUTES, need_of
from tests.access_kit import college, department, person, programme, role
from tests.test_every_route_scope import (
    ADVISOR,
    MARK,
    MARKED,
    OWN,
    OWN_MARK,
    PROGRAM,
    TERM,
    YEAR,
    _ask,
    _named_routes,
    _patterns,
    _questions,
    _said,
    _walk,
    world,  # noqa: F401 - the fixture
)

pytestmark = pytest.mark.django_db

EVERYONE = {*MARKED, *OWN}
AREA_ROLES = sorted(can.AREA_ROLES)
METHODS = ("get", "post", "put", "patch", "delete")
#: Sums over whole programmes, which an advisor has none of.
WHOLE_PROGRAMMES = {
    ("advisor", "report_summary"),
    ("advisor", "export_aggregate_csv"),
    ("advisor", "export_aggregate_xlsx"),
    ("advisor", "section_moves"),
    ("advisor", "section_move"),
}
#: They change what is the caller's own: the account's name, password, language, session.
OWN_THINGS = {"admin:logout", "logout", "profile_change_username", "profile_change_password"}


@pytest.fixture(autouse=True)
def _on(settings):
    settings.ACCESS_ROLES_ENABLED = True
    settings.TIMETABLE_REPAIR_WORKER = True  # else its addresses only say that none runs


@pytest.fixture
def ai_world(world):  # noqa: F811
    """The same world, with the exam timetable and its job saying for whom they are."""
    scope = {"programs": [PROGRAM], "sections": ["M"]}
    for run in ExamTimetableRun.objects.all():
        run.result_json = json.dumps({**json.loads(run.result_json), "enrollment_scope": scope})
        run.save()
    for job in ExamTimetableJob.objects.all():
        job.request_payload = {**job.request_payload, **scope}
        job.save()
    return world


def _client(user: User) -> Client:
    client = Client(raise_request_exception=False)
    client.force_login(user)
    return client


def answer_of(client: Client, method: str, address: str, kwargs: dict) -> int:
    return getattr(client, method)(reverse(address, kwargs=kwargs)).status_code


def _roles_for(*areas) -> User:
    """Every role that takes an area, all of them for ``areas`` only."""
    return person("many-roles", *(role(name, *areas) for name in AREA_ROLES))


# ── The table is complete ────────────────────────────────────────


def test_every_address_is_in_the_table_and_the_table_has_no_other():
    names = {name for name, _parameters, _route in _patterns() if name}
    ours = {name for name in names if not name.startswith("admin:")}

    assert ours - set(ROUTES) == set(), "new addresses: say in routes.py who may use them"
    assert set(ROUTES) - names == set(), "routes.py names addresses that no longer exist"


def test_an_address_nobody_listed_is_refused(settings, monkeypatch):
    head = _client(person("head", role("head", college())))
    page = reverse("advisor_portfolio_page")
    assert head.get(page).status_code == 200
    monkeypatch.delitem(ROUTES, "advisor_portfolio_page")
    # By the gate itself: an older check of the page would answer 403 too.
    for client in (head, _client(person("boss", role("superuser")))):
        answer = client.get(page)
        assert (answer.status_code, b"NOT_LISTED" in answer.content) == (403, True)


def test_every_changing_address_asks_for_a_changing_ability():
    """An address that is only read may take a POST for its long question."""
    computed = {
        "term_setup_state",
        "section_plan_generate",
        "section_plan_export",
        "section_plan_export_rosters",
        "group_availability_compute",
        "group_availability_export_xlsx",
        "classify",
        "parse_and_classify",
        "planner_context",
        "planner_sections_catalog",
        "planner_build",
        "planner_graduation_projection",
        "recommend",
        "virtual_advisor_tool_preview",
        "virtual_advisor_chat",
        "tw_scenario_export_per_plan",
        "exam_timetable_preview_courses",
        "exam_department_export",
        "exam_roster_detail",
        "exam_roster_lookup",
        "exam_student_export_preflight",
        "exam_student_export",
    }
    posts = {
        name
        for name, route in ROUTES.items()
        if route.change and route.change.ability and route.change.ability not in can.CHANGING
    }
    assert posts == computed


def test_the_timetable_pages_hold_back_every_change_of_a_timetable_only_viewed():
    """Their own rule for an address and this table agree, so that a viewer is told why
    before anything is sent, and is not kept from what they may do."""
    script = (Path(project.BASE_DIR) / "static/js/timetable-access.js").read_text("utf-8")
    rule = re.compile(re.search(r"const CHANGES = /(.+)/;", script)[1].replace("\\/", "/"))
    not_this_one = {
        "tw_scenario_create",
        "tw_generate_workspace",
        "tw_slot_template_create",
        "tw_slot_template_update",
        "tw_slot_template_delete",
    }
    wrong, held = [], 0
    for name, _parameters, route in _patterns():
        need = ROUTES[name].change if name in ROUTES else None
        if need is None or not route.startswith("ops/tw/"):
            continue
        changes = need.ability in can.CHANGING and name not in not_this_one
        held += changes
        if bool(rule.search("/" + re.sub(r"<[^>]+>", "1", route))) != changes:
            wrong.append(f"{name} {route}")
    assert not wrong, "\n".join(wrong)
    assert held > 30


# ── Who may use an address ───────────────────────────────────────


@pytest.mark.parametrize("name", ["advisor", *AREA_ROLES])
def test_a_role_opens_exactly_the_addresses_of_its_abilities(ai_world, name):
    """In its own area: refused where the ability is missing, never where it is there."""
    if name == "advisor":
        user = person("someone", role("advisor"), advisor_id=ADVISOR)
    else:
        user = person("someone", role(name, department("AIDS")))
    client, bundle, wrong = _client(user), can.BUNDLES[name], []
    examples = {key: str(values[0]) for key, values in ai_world.values.items()}
    question = {**examples, **_questions(ai_world)[1], "student_id": next(iter(OWN))}

    for address, kwargs in _named_routes(ai_world):
        if name == "advisor" and kwargs.get("student_id") in MARKED:
            continue  # somebody else's student: asked in test_every_route_scope
        for method in ("get", "post"):
            need = need_of(address, method.upper())
            if need.who == "public" or address in OWN_THINGS:
                continue
            if need.who:
                # A student's page sends staff to their own home page; the reader's own
                # pages have their own tests.
                if need.who == "student" and answer_of(client, method, address, kwargs) < 300:
                    wrong.append(f"{method} {address} is open")
                continue
            allowed = need.ability in bundle
            if method == "get" and (name, address) in WHOLE_PROGRAMMES:
                allowed = False
            if allowed and (method == "post" or ROUTES[address].read is None):
                continue  # what a change does is asked below, and by the pages' own tests
            authz._rate_buckets.clear()
            url = reverse(address, kwargs=kwargs)
            answer = getattr(client, method)(url, question if method == "get" else None)
            if (answer.status_code == 403) == allowed:
                wrong.append(f"{method} {address} {kwargs} -> {answer.status_code}")

    assert not wrong, f"{len(wrong)}:\n" + "\n".join(wrong[:60])


#: Open to everybody, signed in or not. Written here a second time on purpose: a page
#: that is marked public by mistake is not in this list.
OPEN_TO_ALL = set(
    """
    login logout set_language health admin:login admin:logout student_login
    student_otp_resend student_otp_verify whatsapp_webhook telegram_webhook telegram_card
    telegram_card_asset letter_check letter_check_code
    """.split()
)


def test_only_these_addresses_are_open_to_everybody():
    public = {(name, m) for name in ROUTES for m in ("GET", "POST") if _is_public(name, m)}
    assert public == {(name, method) for name in OPEN_TO_ALL for method in ("GET", "POST")}


def _is_public(name: str, method: str) -> bool:
    need = need_of(name, method)
    return need is not None and need.who == "public"


def test_without_a_role_every_address_is_closed(world):  # noqa: F811
    client, wrong = _client(person("nobody")), []
    for address, kwargs in _named_routes(world):
        if address in OPEN_TO_ALL:
            continue
        url = reverse(address, kwargs=kwargs)
        for how, answer in (
            ("page", client.get(url, headers={"accept": "text/html"})),
            ("get", client.get(url)),
            ("post", client.post(url)),
        ):
            if answer.status_code != 403:
                wrong.append(f"{how} {address} -> {answer.status_code}")
    assert not wrong, "\n".join(wrong)


def test_a_student_opens_no_address_of_the_staff(world):  # noqa: F811
    user = User.objects.create_user("a.student")
    UserScope.objects.update_or_create(user=user, defaults={"student_id": min(OWN)})
    client, wrong = _client(user), []
    for address, kwargs in _named_routes(world):
        for method in ("get", "post"):
            if need_of(address, method.upper()).who:
                continue  # public, the student's own, or any signed-in person's
            answer = getattr(client, method)(reverse(address, kwargs=kwargs))
            if answer.status_code != 403 or b"STAFF_ONLY" not in answer.content:
                wrong.append(f"{method} {address} -> {answer.status_code}")
    assert not wrong, "\n".join(wrong)


def test_without_signing_in_only_the_public_addresses_open(world):  # noqa: F811
    client, wrong = Client(raise_request_exception=False), []
    for address, kwargs in _named_routes(world):
        for method in ("get", "post"):
            if need_of(address, method.upper()).who == "public":
                continue
            answer = getattr(client, method)(reverse(address, kwargs=kwargs))
            if answer.status_code < 300 or answer.status_code >= 500:
                wrong.append(f"{method} {address} -> {answer.status_code}")
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize(
    "address, who, status",
    [
        ("advisor_portfolio_page", "nobody", 302),
        ("tw_scenarios_list", "nobody", 401),
        ("student_courses", "nobody", 302),
        ("student_courses", "staff", 403),
    ],
)
def test_a_page_that_lost_its_own_check_stays_closed(address, who, status):
    """The gate lets the page word the refusal; a page that says something instead is
    not shown, and can save nothing."""
    path = reverse(address)
    accept = "application/json" if address.startswith("tw_") else "text/html"
    request = RequestFactory().get(path, headers={"accept": accept})
    request.resolver_match = resolve(path)
    request.user = person("head", role("head", college())) if who == "staff" else AnonymousUser()

    def page(asked):
        assert gate.process_view(asked, page, (), {}) is None
        assert asked.access_gate.guard.active
        assert not asked.access_gate.passed
        return HttpResponse("names of students")

    gate = AccessMiddleware(page)
    answer = gate(request)
    assert answer.status_code == status
    assert b"names of students" not in answer.content


# ── What a person meets outside their roles ──────────────────────


@pytest.mark.parametrize(
    "areas",
    [(department("IS"),), (department("AIDS", "F"), department("IS", "M"))],
    ids=["another department", "the women's side"],
)
def test_no_address_says_a_word_about_a_student_outside_the_roles(ai_world, areas):
    client = _client(_roles_for(*areas))
    found = _walk(client, ai_world, hidden=set(EVERYONE), marks=(MARK, OWN_MARK))
    # Nothing at all is an answer here: the walk's complaint about silence is not.
    found = [one for one in found if "no question got an answer" not in one]
    assert not found, f"{len(found)} answers:\n" + "\n".join(found[:40])


#: A number that nobody has, as long as the stranger's.
UNUSED = 4459990
#: Page tokens, the time of day, and the language, which some addresses switch.
NEW_EACH_TIME = re.compile(r"[A-Za-z0-9]{64}|\d\d:\d\d:\d\d|Content-Language: .*")


def _told_apart(client: Client, ai) -> dict[str, str]:
    """The addresses that answer differently about a student and about an unused number."""
    stranger, apart = min(OWN), {}
    assert not Student.objects.filter(student_id=UNUSED).exists()

    def told(address: str, kwargs: dict, number: int) -> tuple[int, str]:
        kwargs = {key: number if key == "student_id" else kwargs[key] for key in kwargs}
        asked = {"year": YEAR, "academic_year": YEAR, "semester": TERM, "term": TERM}
        asked |= {"program": PROGRAM, "student_id": number, "student_ids": [number]}
        asked |= {"q": number, "search": number, "message": f"Tell me about student {number}"}
        answer = _ask(client, address, kwargs, asked)
        return answer.status_code, NEW_EACH_TIME.sub("", _said(answer).replace(str(number), "N"))

    for address, kwargs in _named_routes(ai):
        if (
            address in {*OWN_THINGS, "set_language"}
            or kwargs.get("student_id", stranger) != stranger
        ):
            continue
        for _ in range(2):  # twice, for a date or a minute that ends in between
            one, other = told(address, kwargs, stranger), told(address, kwargs, UNUSED)
            if one == other:
                break
        else:
            at = next(
                (i for i, (a, b) in enumerate(zip(one[1], other[1], strict=False)) if a != b), 0
            )
            words = [f"{said[0]} {said[1][max(0, at - 60) : at + 60]!r}" for said in (one, other)]
            apart[address] = f"{kwargs}: {words[0]} / {words[1]}"
    return apart


@pytest.mark.parametrize(
    "spec",
    [role("head", department("IS")), role("advisor")],
    ids=["head of another department", "another advisor"],
)
def test_no_address_tells_a_strangers_number_from_an_unused_one(ai_world, spec):
    apart = _told_apart(_client(person("reader", spec, advisor_id="ADV-9")), ai_world)
    assert not apart, "\n".join(f"{name} {words}" for name, words in apart.items())


def test_the_same_questions_do_reach_a_student_of_ones_own(ai_world):
    """Else the test above would pass where nothing answers."""
    apart = _told_apart(_client(person("reader", role("head", department("AIDS")))), ai_world)
    assert {
        "admin_graduation_planning_page",
        "admin_graduation_student_page",
        "group_availability_compute",
        "missing_high_priority_view",
        "planner_context",
        "recommend",
        "student_plan_view",
        "virtual_advisor_chat",
    } <= set(apart), sorted(apart)


@pytest.mark.parametrize("coding", ["utf-8", "utf-8-sig", "utf-16"])
def test_a_body_in_another_coding_hides_nothing_from_the_check(ai_world, coding):
    body = json.dumps({"scenario_id": TimetableScenario.objects.get().pk, "mode": "full_rebuild"})
    client = _client(person("head", role("head", department("IS"))))
    address = reverse("planner_job_submit")
    answer = client.post(address, body.encode(coding), content_type="application/json")
    assert (answer.status_code, b"OUTSIDE_AREA" in answer.content) == (403, True)


def _shared_with_ds() -> tuple[TimetableScenario, ExamTimetableRun]:
    """The timetable and the exam timetable of two programmes together."""
    scenario = TimetableScenario.objects.get()
    scenario.programs = [PROGRAM, "DS"]
    scenario.save()
    DeliveryBoard.objects.create(scenario=scenario, label="Term 2", nominal_term=2, program="DS")
    for run in ExamTimetableRun.objects.all():
        run.label = "Finals"
        both = {"programs": [PROGRAM, "DS"], "sections": ["M"]}
        run.result_json = json.dumps({**json.loads(run.result_json), "enrollment_scope": both})
        run.save()
    return scenario, run


#: Each is made for the programme its address names.
PROGRAMME_REPORTS = """
    program_plan_view prerequisites_view export_prerequisites_xlsx course_eligibility_view
    export_course_eligibility_csv conflict_matrix_view export_conflict_matrix_xlsx
    recommendation_debug_view export_recommendation_debug_csv export_recommendation_debug_xlsx
    missing_high_priority_view export_missing_high_priority_xlsx
""".split()


@pytest.mark.parametrize("address", PROGRAMME_REPORTS)
def test_a_report_is_made_for_the_programmes_of_the_role_only(address):
    client = _client(person("head", role("head", department("CS")), role("advisor")))
    asks = {"year": "1448", "semester": "1", "course_code": "CS111"}
    seen = {
        named: client.get(reverse(address), {**asks, "program": named}).status_code
        for named in ("CS", "CS2", "IS", "CS,IS")
    }
    assert (seen["IS"], seen["CS,IS"]) == (403, 403), seen
    assert 403 not in (seen["CS"], seen["CS2"]), seen


def test_the_dashboard_offers_the_programmes_of_the_role_only():
    for code in ("CS", "IS"):
        ProgrammeRequirement.objects.create(
            program=code, course_code="CS111", course_name="Intro", credit_hours=3
        )
    offered = {}
    for name, area in (("head", department("CS")), ("vice_dean", college())):
        page = _client(person(name, role(name, area))).get(reverse("dashboard"))
        offered[name] = page.context["programs"]
    assert offered == {"head": ["CS"], "vice_dean": ["CS", "IS"]}


def test_a_page_that_forgot_its_reduced_view_is_not_shown(ai_world, monkeypatch):
    """The whole page must not reach somebody who may see a part of it."""
    scenario, run = _shared_with_ds()
    client = _client(_roles_for(programme("DS")))
    monkeypatch.setattr(guards, "partial_built", lambda request: None)
    for address, one in (("timetable_part_page", scenario), ("exam_read_run", run)):
        answer = client.get(reverse(address, args=[one.pk]))
        assert (answer.status_code, b"OUTSIDE_AREA" in answer.content) == (403, True)


def test_a_partly_covered_timetable_says_no_word_about_students(ai_world):
    """Whoever works in the other programme sees the reduced view."""
    scenario, run = _shared_with_ds()
    client = _client(_roles_for(programme("DS")))
    for address, one in (("timetable_part_page", scenario), ("exam_read_run", run)):
        assert client.get(reverse(address, args=[one.pk])).status_code == 200
        assert client.get(f"{reverse('timetable_workspace_page')}").status_code == 200
    assert client.get(reverse("tw_scenario_detail", args=[scenario.pk])).status_code == 403

    found = _walk(client, ai_world, hidden=set(EVERYONE), marks=(MARK, OWN_MARK))

    found = [one for one in found if "no question got an answer" not in one]
    assert not found, f"{len(found)} answers:\n" + "\n".join(found[:40])


# ── What a person changes outside their roles ────────────────────

#: Written by every request, or the reader's own.
_NOT_COMPARED = {"core.AuditLog", "sessions.Session", "auth.Permission"}


def _everything_saved() -> dict[str, list]:
    return {
        model._meta.label: sorted(map(repr, model.objects.order_by().values_list()))
        for model in apps.get_models()
        if model._meta.label not in _NOT_COMPARED and model._meta.managed
    }


class _Watch:
    """Whether a statement wrote to a table that is compared."""

    def __init__(self) -> None:
        self.wrote = False
        self.ignored = {apps.get_model(label)._meta.db_table for label in _NOT_COMPARED}

    def __call__(self, execute, sql, params, many, context):
        words = sql.split(None, 3)
        if words and words[0].upper() in {"INSERT", "UPDATE", "DELETE", "REPLACE"}:
            self.wrote |= not any(f'"{table}"' in sql for table in self.ignored)
        return execute(sql, params, many, context)


def _change_everything(client: Client, asked) -> list[str]:
    watch = _Watch()
    with connection.execute_wrapper(watch):
        return _change(client, asked, watch)


def _change(client: Client, asked, watch: _Watch) -> list[str]:
    """Send every address every kind of change; the ones after which something differs."""
    user = User.objects.get(pk=client.session["_auth_user_id"])
    before, found, number = _everything_saved(), [], itertools.count()
    for address, kwargs in _named_routes(asked):
        if need_of(address, "POST").who == "public" or address in OWN_THINGS:
            continue
        examples = {
            key: [value if isinstance(value, int) else str(value) for value in values]
            for key, values in asked.values.items()
        }
        first = {key: values[0] for key, values in examples.items()}
        last = {key: values[-1] for key, values in examples.items()}
        for body, method in itertools.product(
            (
                {},
                {**first, **_questions(asked)[1], **BODY},
                {**last, **_questions(asked)[9], **BODY, "programs": [PROGRAM]},
            ),
            METHODS[1:],
        ):
            authz._rate_buckets.clear()
            if body:
                body = {**body, "name": f"Taken over {next(number)}"}
            point = transaction.savepoint()
            answer = getattr(client, method)(
                reverse(address, kwargs=kwargs), json.dumps(body), content_type="application/json"
            )
            if connection.needs_rollback:
                # A page answered its own database error; outside a test nothing is held.
                connection.set_rollback(False)
                transaction.savepoint_rollback(point)
            if answer.status_code >= 500:
                found.append(f"{method} {address}: an error page")
            if answer.status_code == 302 and "_auth_user_id" not in client.session:
                client.force_login(user)
        if not watch.wrote:
            continue
        watch.wrote = False
        now = _everything_saved()
        differs = [label for label in now if now[label] != before[label]]
        if differs:
            found.append(f"{address} {kwargs}: changed {', '.join(differs)}")
            before = now
    return found


#: Values that make many changes complete, so that a missing check would save something.
BODY = {
    "label": "Taken over",
    "gender": "M",
    "academic_year": YEAR,
    "term": TERM,
    "nominal_term": 1,
    "day": "TUE",
    "start_time": "13:00",
    "end_time": "14:15",
    "room": "R1",
    "locked": True,
    "sections": ["M"],
    "active": False,
    "is_active": False,
    "action": "resolve",
    "text": "words",
    "body": "words",
    "course_code": "NX201",
    "course_codes": ["NX201"],
    "course_key": "NX201",
    "max_capacity": 40,
    "limits": {"NX201": 30},
}


def test_nothing_of_another_department_can_be_changed(ai_world):
    found = _change_everything(_client(_roles_for(department("IS"))), ai_world)
    assert not found, "\n".join(found)


def test_nothing_of_the_other_side_can_be_changed(ai_world):
    found = _change_everything(_client(_roles_for(department("AIDS", "F"))), ai_world)
    assert not found, "\n".join(found)


def test_the_vice_dean_changes_nothing_anywhere(ai_world):
    dean = person("dean", role("vice_dean", college()))
    found = _change_everything(_client(dean), ai_world)
    assert not found, "\n".join(found)


def test_the_same_changes_do_save_something_for_a_head_of_the_department(ai_world):
    """So the tests above are not green because every body was useless. The changes that
    need a longer body have their own cases in ``test_access_changes``."""
    head = person("head", role("head", department("AIDS")))
    found = _change_everything(_client(head), ai_world)
    changed = {one.split()[0] for one in found if "changed" in one}
    assert len(changed) >= 9, sorted(changed)


def test_ask_uses_the_kit(world):  # noqa: F811
    """The walk's own question reaches a page of somebody with the role."""
    head = _client(person("head", role("head", department("AIDS"))))
    answer = _ask(head, "advisor_portfolio_page", {}, {})
    assert answer.status_code == 200
