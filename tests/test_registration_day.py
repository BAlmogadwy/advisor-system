"""The last day to change registration: who writes it, for which term, and what follows from it.

The day is one row beside the terms. It is for one term and says nothing of another. Once it is
over no timetable can be sent any more, while everything that was sent before goes on. What a
request's own page says of it is tested with the other facts (`test_timetable_request_facts`).
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import AcademicSettings, AuditLog, TimetableRequest
from core.services import days_said, real_sections, registration_day
from core.services import timetable_request as requests
from core.services import timetable_request_copy as copy
from core.services import timetable_request_staff as staff_service
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN
from core.services.real_sections import Term
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.access_kit import college as whole
from tests.access_kit import department as of
from tests.access_kit import keep_superuser, person, role
from tests.test_timetable_request_student_views import (
    IN_THESE,
    LANGUAGES,
    LIST,
    SPEAKS_OF_ANOTHER,
    Screen,
    Sending,
    begin,
    by_staff,
    in_language,
    plain,
    press,
    request_in,
    see,
    url,
)

pytestmark = pytest.mark.django_db

PAGE = "/ops/settings/registration-day/"
HERE = ZoneInfo("Asia/Riyadh")
ACTION = "settings.registration_day"
NOT_SET = {
    "en": "The last day to change registration is not on this site yet. The university announces it.",
    "ar": "لم يُدرج آخر يوم للحذف والإضافة هنا بعد، وتعلنه الجامعة.",
}


@pytest.fixture(autouse=True)
def _here(settings):
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"


@pytest.fixture(name="admin")
def _admin() -> Client:
    return tr.client_of(keep_superuser())


def today() -> date:
    return timezone.localdate()


def planned() -> Term:
    return real_sections.planned()


def close_registration() -> None:
    """Yesterday was the last day."""
    registration_day.set_day(planned(), today() - timedelta(days=1))


def write(client: Client, day: object = "", language: str = "en", **more: str) -> Screen:
    data = {"term": str(planned()), "day": str(day), "action": "save", **more}
    return Screen(client.post(PAGE, data, **in_language(language)))


def after(client: Client, screen: Screen, language: str = "en") -> Screen:
    """The page a press leads to."""
    assert (screen.status, screen.response["Location"]) == (302, PAGE)
    return see(PAGE, language, client=client)


# ── the day and its term ─────────────────────────────────────────


def test_a_day_is_that_of_one_term_and_silent_of_every_other():
    save_defaults(1448, 1, 1448, 1)
    day = today() + timedelta(days=9)
    assert registration_day.on_file() is None and registration_day.of_planned_term() is None
    registration_day.set_day(Term("1448", "1"), day)
    assert registration_day.of_planned_term() == registration_day.last_day(1448, 1) == day
    assert registration_day.last_day("1448", "2") is None

    save_defaults(1448, 2, 1448, 1)
    assert registration_day.of_planned_term() is None
    assert registration_day.on_file() == (Term("1448", "1"), day)
    # It is still told of the term it was written for.
    assert registration_day.last_day("1448", "1") == day

    registration_day.set_day(planned(), day)
    assert registration_day.last_day("1448", "1") is None, "there is one day, not one of each term"
    registration_day.take_away()
    assert registration_day.on_file() is None


def test_the_day_itself_is_still_a_day_and_ends_at_midnight_in_madinah():
    day = date(2027, 1, 14)
    noon = datetime(2027, 1, 14, 12, tzinfo=HERE)
    midnight = datetime(2027, 1, 15, tzinfo=HERE)
    assert not registration_day.is_over(day, noon)
    assert not registration_day.is_over(day, midnight - timedelta(microseconds=1))
    assert registration_day.is_over(day, midnight)
    assert not registration_day.is_over(None, midnight)


@pytest.mark.parametrize(
    "half",
    [{"registration_last_day": date(2027, 1, 14)}, {"registration_last_day_term": "1448/1"}],
    ids=["a day without a term", "a term without a day"],
)
def test_neither_half_can_stand_alone(half):
    planned()
    with pytest.raises(IntegrityError), transaction.atomic():
        AcademicSettings.objects.filter(pk=1).update(**half)


# ── who may write it ─────────────────────────────────────────────


@pytest.mark.parametrize("roles", [False, True], ids=["older-roles", "roles"])
def test_only_whoever_may_change_the_colleges_settings_opens_it(settings, roles):
    settings.ACCESS_ROLES_ENABLED = roles
    keep_superuser()
    if roles:
        kept_out = [
            person("a.head", role("head", whole())),
            person("a.vice.dean", role("vice_dean", whole())),
            person("a.general", role("general_advisor", of("CS"))),
            person("an.advisor", role("advisor"), advisor_id="9001"),
        ]
        may = [keep_superuser()]
    else:
        kept_out = [tr.staff_user("a.general", ROLE_GENERAL_ADVISOR, departments="CS")]
        may = [keep_superuser(), tr.staff_user("an.admin", ROLE_SUPER_ADMIN)]
    sp.build_world()
    day = today() + timedelta(days=5)
    clients = [Client(), sp.student_client(), *(tr.client_of(user) for user in kept_out)]
    for client in clients:
        for answer in (client.get(PAGE), client.post(PAGE, {"term": str(planned()), "day": day})):
            assert answer.status_code in (302, 403)
        assert registration_day.on_file() is None
        # Nor does a page of theirs lead there.
        assert PAGE not in client.get("/", follow=True).content.decode()
    for user in may:
        client = tr.client_of(user)
        answer = client.get(PAGE)
        assert answer.status_code == 200 and "no-store" in answer["Cache-Control"]
        assert write(client, day).status == 302
        assert registration_day.of_planned_term() == day
        registration_day.take_away()


def test_a_press_without_the_pages_token_writes_nothing():
    client = Client(enforce_csrf_checks=True)
    client.force_login(keep_superuser())
    assert write(client, today()).status == 403
    assert registration_day.on_file() is None


# ── the page ─────────────────────────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_page_shows_what_students_read_before_and_after_a_change(admin, language):
    page = see(PAGE, language, client=admin)
    assert page.said("rgdRead") == NOT_SET[language]
    field = page.id("rgdDay").attrs
    assert field["value"] == "" and (field["min"], field["max"]) == (
        (today() - timedelta(days=60)).isoformat(),
        (today() + timedelta(days=150)).isoformat(),
    )
    buttons = [button.attrs["value"] for button in page.id("rgdForm").all("button")]
    assert buttons == ["save"], "there is nothing to take away"
    # What the day does is in sight beside the field, and a screen reader reads it with it.
    assert field["aria-describedby"] == "rgdAfter"
    assert (
        page.said("rgdAfter")
        == {
            "en": "After it no new timetable can be sent. Work on those already sent goes on.",
            "ar": "لا يمكن بعده إرسال جدول جديد، أما ما أُرسل قبله فيستمر العمل عليه.",
        }[language]
    )

    day = today() + timedelta(days=9)
    page = after(admin, write(admin, day, language), language)
    said = {"en": "The day was saved.", "ar": "حُفظ اليوم."}[language]
    assert page.said("ttfNotice") == said
    assert days_said.weekday(day, language) in page.said("rgdRead")
    assert page.said("rgdRead") != NOT_SET[language]
    assert page.id("rgdDay").attrs["value"] == day.isoformat()
    buttons = [button.attrs["value"] for button in page.id("rgdForm").all("button")]
    assert buttons == ["save", "take_away"]
    # It is said once.
    assert see(PAGE, language, client=admin).id("ttfNotice") is None

    page = after(admin, write(admin, "", language, action="take_away"), language)
    assert (
        page.said("ttfNotice") == {"en": "The day was taken away.", "ar": "أُزيل اليوم."}[language]
    )
    assert page.said("rgdRead") == NOT_SET[language]


def test_a_day_that_has_passed_can_be_written_and_the_page_says_what_follows(admin):
    page = after(admin, write(admin, today() - timedelta(days=1)))
    assert page.said("ttfNotice") == (
        "The day was saved. It has passed, so timetables can no longer be sent."
    )
    assert page.said("rgdRead").startswith("The last day to change registration was ")
    # Today is not over yet.
    assert after(admin, write(admin, today())).said("ttfNotice") == "The day was saved."


@pytest.mark.parametrize(
    "typed", ["", "   ", "soon", "2027-02-30", "2027-13-01", "14/01/2027", "\x00", "9" * 5000]
)
def test_what_is_no_day_is_refused_and_stays_in_the_field(admin, typed):
    registration_day.set_day(planned(), today())
    page = write(admin, typed)
    assert (page.status, page.said("rgdError")) == (400, "Please choose a day.")
    assert registration_day.of_planned_term() == today()
    assert not AuditLog.objects.filter(action=ACTION).exists()


def test_a_day_too_far_away_is_refused_and_stays_in_the_field(admin):
    first, last = today() - timedelta(days=60), today() + timedelta(days=150)
    between = " and ".join(days_said.day(day, "en") for day in (first, last))
    for day in (first - timedelta(days=1), last + timedelta(days=1)):
        page = write(admin, day)
        assert page.status == 400
        assert page.said("rgdError") == f"The day must be between {between}."
        field = page.id("rgdDay").attrs
        assert field["value"] == day.isoformat() and field["aria-invalid"] == "true"
        assert field["aria-describedby"] == "rgdError rgdAfter" and "autofocus" in field
    assert registration_day.on_file() is None
    for day in (first, last):
        assert write(admin, day).status == 302 and registration_day.of_planned_term() == day


def test_a_page_that_was_drawn_for_another_term_writes_nothing(admin):
    save_defaults(1448, 1, 1448, 1)
    day = today() + timedelta(days=9)
    registration_day.set_day(planned(), day)
    save_defaults(1448, 2, 1448, 1)
    for more in ({"action": "save"}, {"action": "take_away"}):
        for shown in ("1448/1", "", "x"):
            page = write(admin, day + timedelta(days=1), term=shown, **more)
            assert page.status == 400
            assert page.said("rgdError") == (
                "The planned term is now 1448/2, so nothing was saved. Please look at the day"
                " again."
            )
    assert registration_day.on_file() == (Term("1448", "1"), day)
    # The page says that the day on file is another term's, and has nothing to take away.
    page = see(PAGE, client=admin)
    assert "1448/1" in page.said("rgdOlder")
    assert days_said.weekday(day, "en") in page.said("rgdOlder")
    assert page.said("rgdRead") == NOT_SET["en"] and page.id("rgdDay").attrs["value"] == ""
    assert len(page.id("rgdForm").all("button")) == 1
    after(admin, write(admin, day))
    assert see(PAGE, client=admin).id("rgdOlder") is None


def test_the_audit_log_keeps_who_changed_it_from_what_and_to_what(admin):
    first, second = today() + timedelta(days=5), today() + timedelta(days=6)
    write(admin, first)
    write(admin, second)
    write(admin, action="take_away")
    term = str(planned())
    kept = AuditLog.objects.filter(action=ACTION).order_by("pk")
    details = kept.values_list("details_json", flat=True)
    states = [{}, *({"term": term, "day": day.isoformat()} for day in (first, second)), {}]
    assert [(one["before"], one["after"]) for one in map(json.loads, details)] == [
        (states[0], states[1]),
        (states[1], states[2]),
        (states[2], states[3]),
    ]
    assert {(row.actor_username, row.status) for row in kept} == {("the-superuser", "success")}


# ── where it is told ─────────────────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_panel_of_the_terms_says_it_and_leads_to_it(admin, language):
    panel = see(reverse("db_admin_page"), language, client=admin).id("dLastDay")
    assert panel.text().strip().startswith(NOT_SET[language])
    assert [link.attrs["href"] for link in panel.all("a")] == [PAGE]
    day = today() + timedelta(days=9)
    registration_day.set_day(planned(), day)
    panel = see(reverse("db_admin_page"), language, client=admin).id("dLastDay")
    assert days_said.weekday(day, language) in panel.text()
    assert NOT_SET[language] not in panel.text()


def test_whoever_can_write_it_is_told_where_it_is_missing_and_the_others_read_it(settings, admin):
    settings.ACCESS_ROLES_ENABLED = True
    sums = reverse("timetable_request_demand")
    head = tr.client_of(person("a.head", role("head", of("CS"))))
    for address, name in (("/", "dccAsksLastDay"), (sums, "rqdLastDay")):
        missing = see(address, client=admin).id(name)
        assert missing.text().strip() == (
            "The last day to change registration is not on this site yet, and students are told so."
            " Set the day"
        )
        assert [link.attrs["href"] for link in missing.all("a")] == [PAGE]
        assert see(address, client=head).id(name) is None
    day = today() + timedelta(days=9)
    registration_day.set_day(planned(), day)
    for client in (admin, head):
        assert see("/", client=client).id("dccAsksLastDay") is None
        page = see(sums, client=client)
        assert page.said("rqdLastDay") == f"Last registration day {plain(copy.day_html(day, 'en'))}"
        # Whoever may write it has the way there beside it: in the bar, and among the figures of
        # a window whose bar has no room for the day.
        links = page.root.all("a")
        ways = [link.attrs["href"] for link in links if link.text().strip() == "Change"]
        assert ways == ([PAGE, PAGE] if client is admin else [])
    close_registration()
    assert see(sums, client=head).said("rqdLastDay").startswith("Registration closed ")


# ── what follows from it ─────────────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_after_the_day_no_timetable_can_be_sent_and_the_pages_say_why(language):
    begin()
    sending = Sending("SP211")
    planner = reverse("student_planner_page", args=[sending.page.draft_id])
    registration_day.set_day(planned(), today())
    on = see(planner, language)
    assert on.id("stpSend") is not None and on.id("stpOver") is None
    assert days_said.weekday(today(), language) in on.said("stpLastDay")

    close_registration()
    over = plain(copy.refusal("REGISTRATION_OVER", language))
    off = see(planner, language)
    assert off.said("stpOver") == over and off.id("stpLastDay") is None
    # The box that sends is opened by a button that the script draws only where one is taken.
    assert sending.page.read()["request"]["accepting"] is False
    answer = sending.post(language=language)
    assert (answer.status_code, answer.json()["code"]) == (409, "REGISTRATION_OVER")
    assert not TimetableRequest.objects.exists()
    # Of another term it says nothing.
    registration_day.set_day(Term("1440", "1"), today() - timedelta(days=1))
    assert sending.post(language=language).status_code == 201


def test_what_was_sent_before_the_day_goes_on_after_it():
    case, people = request_in("asked")
    close_registration()
    assert press(case, "reply", "This one").status == 302
    tr.finish(case, people.advisor, **{one.course_code: "DONE" for one in case.changes.all()})
    assert press(case, "reopen", "Not there").status == 302
    by_staff(staff_service.finish, case, people.advisor)
    assert press(case, "confirm").status == 302
    case.refresh_from_db()
    assert case.status == "CLOSED" and not requests.accepting_from(sp.SID)


@pytest.mark.parametrize("state", SPEAKS_OF_ANOTHER)
def test_after_the_day_no_page_invites_a_student_to_send_another_timetable(state):
    case, _people = request_in(state)
    another = copy.strings("en")[IN_THESE[state]] if state in IN_THESE else copy.SEND_ANOTHER[0]

    def invited() -> bool:
        return any(another in part.text() for part in see(url(case)).content)

    assert invited()
    close_registration()
    assert not invited()
    (new,) = see(LIST).id("newRequestMenu").all(**{"data-kind": "timetable"})
    assert new.attrs["aria-disabled"] == "true" and "href" not in new.attrs
