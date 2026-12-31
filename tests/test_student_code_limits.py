"""How many sign-in codes may be asked for, and which browser a code belongs to.

Everything goes through the real pages. The clock of the whole process stands still until
a test moves it, and the email provider is the only thing that is replaced.
"""

import logging
import math
import re
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from core import student_auth_views
from core.models import RateLimitBucket, Student, StudentLoginOTP
from core.services import student_otp
from core.services.client_address import client_network_key
from core.services.transactional_email import SERVICE_NOTICE

ME, SOMEBODY, THIRD = 4901234, 4905678, 4907777
UNKNOWN = 4999999
CAMPUS, ELSEWHERE = "10.50.0.1", "10.50.0.2"
RESEND_DELAY, CODE_LIFE, DAY = 50, 600, 86_400
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _pinned_settings(settings):
    """The rules under test, whatever the machine's own configuration says."""

    settings.ALLOWED_HOSTS = ["testserver"]
    settings.STUDENT_OTP_EMAIL_PROVIDER = "brevo"
    settings.BREVO_MAX_SUBMISSIONS = 300
    settings.SENDGRID_MAX_SUBMISSIONS = 4700
    settings.STUDENT_OTP_MAX_SENDS = 3
    settings.STUDENT_OTP_SEND_WINDOW_SECONDS = 900
    settings.STUDENT_OTP_RESEND_DELAY_SECONDS = RESEND_DELAY
    settings.STUDENT_OTP_TTL_SECONDS = CODE_LIFE
    settings.STUDENT_OTP_MAX_ATTEMPTS = 5


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    clock = SimpleNamespace(now=timezone.now())

    def advance(seconds):
        clock.now += timedelta(seconds=seconds)

    clock.advance = advance
    monkeypatch.setattr(timezone, "now", lambda: clock.now)
    return clock


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    """The email provider: the codes it took, in order, and whether it takes any."""

    provider = SimpleNamespace(codes=[], asked=0, up=True)

    def send(to_email, subject, body):
        provider.asked += 1
        if not provider.up:
            raise RuntimeError("provider is down")
        provider.codes.append(re.search(r"\d{6}", body).group(0))
        return "test-message-id"

    monkeypatch.setattr(student_otp, "send_transactional_email", send)
    return provider


@pytest.fixture
def late_mail(monkeypatch):
    """Deliveries wait until the test hands them to the provider, one by one."""

    waiting = []
    deliver = student_otp._dispatch_code
    monkeypatch.setattr(student_otp, "_dispatch_code", lambda **code: waiting.append(code))
    return SimpleNamespace(waiting=waiting, arrive=lambda: deliver(**waiting.pop(0)))


@pytest.fixture(autouse=True)
def students():
    for student_id in (ME, SOMEBODY, THIRD):
        _register(student_id)


def _register(student_id):
    Student.objects.create(student_id=student_id, name="Test", program="DS2", section="M")


class Browser:
    """One browser with its own cookies, on one network."""

    def __init__(self, address=CAMPUS, language="en"):
        self.client = Client(REMOTE_ADDR=address)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = language

    def open(self):
        return self.client.get(reverse("student_login"))

    def ask(self, student_id=ME):
        return self.client.post(reverse("student_login"), {"student_id": str(student_id)})

    def resend(self):
        return self.client.post(reverse("student_otp_resend"))

    def type(self, code):
        return self.client.post(reverse("student_otp_verify"), {"code": code})


def _signed_in(response):
    return response.status_code == 302 and response.headers["Location"] == "/student/"


def _wrong(code):
    return f"{(int(code) + 1) % 1_000_000:06d}"


def _network(address):
    return client_network_key(RequestFactory().get("/", REMOTE_ADDR=address))[:32]


def _unused(address=CAMPUS):
    return RateLimitBucket.objects.filter(key__startswith=f"student_code:{_network(address)}:")


def _used(address=CAMPUS):
    return RateLimitBucket.objects.filter(key__startswith=f"student_code:used:{_network(address)}:")


def _sign_in(provider, student_id=ME, address=CAMPUS):
    browser = Browser(address)
    assert browser.ask(student_id).context["step"] == "otp"
    assert _signed_in(browser.type(provider.codes[-1]))


# ── A: how many codes ──


def test_one_network_cannot_use_up_the_codes_of_the_day(clock, provider):
    numbers = range(4_980_000, 4_980_100)
    for number in numbers[::2]:
        _register(number)

    answers = []
    for number in numbers:
        browser = Browser()
        answers.append(browser.ask(number))
        clock.advance(5)

    assert [answer.context["step"] for answer in answers] == ["otp"] * 60 + ["id"] * 40
    # Numbers that do not exist take a place too, although no email is sent for them.
    assert _unused().count() == 60 and provider.asked == 30
    assert {answer.context["refused"] for answer in answers[60:]} == {"network"}
    # The refused number stays in the form, and the browser is told to remember nothing.
    assert f'value="{numbers[-1]}"' in answers[-1].content.decode()
    assert settings.SESSION_COOKIE_NAME not in answers[-1].cookies

    assert Browser(ELSEWHERE).ask(numbers[-1]).context["step"] == "otp"


def test_a_network_where_people_sign_in_has_more_room(settings, clock, provider):
    settings.BREVO_MAX_SUBMISSIONS = 20  # a fifth of it is 4
    for number in range(4_980_000, 4_980_006):
        _register(number)
        _sign_in(provider, number)

    steps = [Browser().ask(4_981_000 + n).context["step"] for n in range(7)]

    assert steps == ["otp"] * 6 + ["id"]
    assert (_unused().count(), _used().count()) == (6, 6)
    clock.advance(DAY)
    steps = [Browser().ask(4_982_000 + n).context["step"] for n in range(5)]
    assert steps == ["otp"] * 4 + ["id"], "yesterday's sign-ins still made room"


def test_the_day_counts_every_network_and_says_when_it_ends(settings, clock, provider):
    settings.BREVO_MAX_SUBMISSIONS = 3
    _sign_in(provider, address="10.50.1.1")  # a used code was sent all the same
    clock.advance(3600)
    for n in (2, 3):
        assert Browser(f"10.50.1.{n}").ask(SOMEBODY).context["step"] == "otp"

    refused = Browser("10.50.1.4").ask(SOMEBODY)

    assert refused.context["refused"] == "day"
    assert "Try again in about 23 hours." in refused.content.decode()
    clock.advance(23 * 3600)
    assert Browser("10.50.1.4").ask(SOMEBODY).context["step"] == "otp"


def test_the_emails_that_tell_of_an_answer_come_out_of_the_same_day(settings, clock, provider):
    settings.BREVO_MAX_SUBMISSIONS = 3
    for n in range(2):
        RateLimitBucket.objects.create(key=f"{SERVICE_NOTICE}{n}", window_start=clock.now)

    steps = [Browser(f"10.50.1.{n}").ask(SOMEBODY).context["step"] for n in (1, 2)]

    assert steps == ["otp", "id"]
    clock.advance(DAY)
    steps = [Browser(f"10.50.2.{n}").ask(SOMEBODY).context["step"] for n in (1, 2, 3)]
    assert steps == ["otp"] * 3


def test_the_fourth_code_for_a_number_says_how_long_to_wait(clock, provider):
    browser = Browser()
    browser.ask()
    for _ in range(2):
        clock.advance(100)
        assert browser.resend().context["resent"] is True
    clock.advance(100)

    refused = browser.resend()

    # The first of the three codes leaves the 15 minutes 600 seconds from now.
    assert (refused.context["step"], refused.context["refused"]) == ("otp", "number")
    assert refused.context["resend_seconds"] == 600
    assert "The next one is possible in 10 minutes." in refused.content.decode()
    assert len(provider.codes) == _unused().count() == 3
    # A code that arrived still signs in from this very page.
    assert _signed_in(browser.type(provider.codes[1]))


def test_another_browser_of_the_same_network_waits_as_long(clock, provider):
    Browser().ask()
    clock.advance(20)
    other = Browser()

    refused = other.ask()

    assert (refused.context["step"], refused.context["refused"]) == ("id", "too_soon")
    assert "Try again in 1 minute, or use another connection" in refused.content.decode()
    assert settings.SESSION_COOKIE_NAME not in other.client.cookies
    assert Browser(ELSEWHERE).ask().context["step"] == "otp"
    clock.advance(30)
    assert other.ask().context["step"] == "otp"


def test_a_sign_in_does_not_shorten_the_wait_for_another_code(clock, provider):
    _sign_in(provider)
    clock.advance(20)

    refused = Browser().ask()

    assert refused.context.get("refused") == "too_soon"
    assert Browser(ELSEWHERE).ask().context["step"] == "otp"
    clock.advance(30)
    assert Browser().ask().context["step"] == "otp"


def test_a_code_that_was_used_is_still_one_of_the_three(clock, provider):
    _sign_in(provider)
    browser = Browser()
    for ask in (browser.ask, browser.resend):
        clock.advance(100)
        assert ask().context["step"] == "otp"
    clock.advance(100)

    refused = browser.resend()

    assert refused.context.get("refused") == "number"
    # The used one is the first to leave the 15 minutes, 600 seconds from now.
    assert refused.context["resend_seconds"] == 600
    clock.advance(600)
    assert browser.resend().context["resent"] is True


def test_a_resend_that_comes_too_soon_for_the_network_waits_for_the_real_time(clock, provider):
    browser = Browser()
    browser.ask()
    clock.advance(RESEND_DELAY)
    assert Browser().ask().context["step"] == "otp"
    clock.advance(10)

    refused = browser.resend()  # its own countdown is over

    assert refused.context["step"] == "otp" and refused.context["resend_too_soon"] is True
    assert refused.context["resend_seconds"] == 40
    assert len(provider.codes) == 2


def test_a_full_network_is_named_in_the_log_once_a_day_without_the_person(
    settings, clock, provider, caplog
):
    settings.BREVO_MAX_SUBMISSIONS = 5  # one unused code for each network

    def warnings():
        with caplog.at_level(logging.WARNING):
            caplog.clear()
            for _ in range(3):
                assert Browser().ask(SOMEBODY).context["refused"] == "network"
        return [record.getMessage() for record in caplog.records]

    Browser().ask()
    clock.advance(60)
    [warning] = warnings()
    assert _network(CAMPUS) in warning
    assert not any(str(private) in warning for private in (ME, SOMEBODY, CAMPUS))

    clock.advance(DAY - 61)
    assert warnings() == []
    # The warning is no code: it takes no place of the day.
    assert RateLimitBucket.objects.filter(key__startswith="student_code:").count() == 1

    clock.advance(61)
    Browser().ask()
    assert len(warnings()) == 1


# ── C: a code that was typed correctly gives its place back ──


def test_signing_in_gives_back_every_code_this_browser_asked_for(clock, provider):
    browser = Browser()
    browser.ask()
    clock.advance(60)
    browser.resend()
    started = sorted(_unused().values_list("window_start", flat=True))

    assert _signed_in(browser.type(provider.codes[0]))

    assert (_unused().count(), _used().count()) == (0, 2)
    # They keep their time, because the emails were sent then.
    assert sorted(_used().values_list("window_start", flat=True)) == started
    assert "otp_requests" not in browser.client.session


def test_signing_in_where_somebody_else_is_signed_in_gives_the_place_back(provider):
    browser = Browser()
    browser.ask()
    # A member of staff signs in from another tab, which keeps the code form. The student's
    # sign-in then starts a new session, without the list of what this browser asked for.
    browser.client.force_login(User.objects.create_superuser("staff"))

    assert _signed_in(browser.type(provider.codes[0]))

    assert (_unused().count(), _used().count()) == (0, 1)


def test_nobody_gets_places_back_when_somebody_else_signs_in(clock, provider):
    stranger = Browser(ELSEWHERE)
    neighbour = Browser()
    stranger.ask()
    neighbour.ask()
    clock.advance(60)

    _sign_in(provider)

    assert _unused(ELSEWHERE).count() == 1 and not _used(ELSEWHERE).exists()
    assert _unused().count() == 1 and _used().count() == 1


def test_one_number_gets_ten_codes_a_day_back(clock, provider):
    for _ in range(12):
        _sign_in(provider)
        clock.advance(400)

    assert (_unused().count(), _used().count()) == (2, 10)


def test_a_right_code_for_an_account_that_is_refused_gives_nothing_back(provider):
    User.objects.create_user(username=str(ME), password="unused", is_staff=True)
    browser = Browser()
    browser.ask()

    refused = browser.type(provider.codes[0])

    assert refused.status_code == 200 and refused.context["step"] == "id"
    assert (_unused().count(), _used().count()) == (1, 0)


# ── D: the provider takes no messages ──


def _fail(clock, provider, student_ids):
    provider.up = False
    for n, student_id in enumerate(student_ids):
        assert Browser(f"10.50.2.{n}").ask(student_id).context["step"] == "otp"
        clock.advance(1)


def test_a_provider_that_is_down_pauses_everybody_until_one_message_is_taken(
    clock, provider, late_mail
):
    provider.up = False
    for n, student_id in enumerate((ME, ME, SOMEBODY)):
        assert Browser(f"10.50.2.{n}").ask(student_id).context["step"] == "otp"
        late_mail.arrive()
        clock.advance(60)
    rows = RateLimitBucket.objects.count()

    for number in (ME, UNKNOWN):
        paused = Browser(ELSEWHERE).ask(number)
        assert (paused.context["step"], paused.context["refused"]) == ("id", "paused")
    assert RateLimitBucket.objects.count() == rows
    assert StudentLoginOTP.objects.count() == provider.asked == 3 and late_mail.waiting == []

    # Five minutes after the last failure one request tries, and the others wait for it.
    clock.advance(240)
    provider.up = True
    assert Browser(ELSEWHERE).ask(ME).context["step"] == "otp"
    assert Browser(ELSEWHERE).ask(SOMEBODY).context["refused"] == "paused"
    late_mail.arrive()
    assert Browser(ELSEWHERE).ask(SOMEBODY).context["step"] == "otp"


def test_a_delivery_that_a_sign_in_cancelled_does_not_end_the_pause(clock, provider, late_mail):
    browser = Browser()
    browser.ask()
    late_mail.arrive()
    provider.up = False
    for n, student_id in enumerate((ME, SOMEBODY, ME)):
        Browser(f"10.50.2.{n}").ask(student_id)
    clock.advance(60)
    browser.resend()
    for _ in range(3):
        late_mail.arrive()
    clock.advance(1)

    assert _signed_in(browser.type(provider.codes[0]))

    # The newest row now has a finishing time, but it says nothing about the provider.
    assert StudentLoginOTP.objects.latest("delivery_finished_at").delivery_status == "cancelled"
    assert Browser(ELSEWHERE).ask(THIRD).context["refused"] == "paused"


def test_failures_of_one_student_pause_nobody(clock, provider):
    _fail(clock, provider, [ME, ME, ME])

    assert Browser(ELSEWHERE).ask(SOMEBODY).context["step"] == "otp"


def test_a_delivery_that_never_ended_pauses_nobody_for_good(clock, provider, late_mail):
    provider.up = False
    for n, student_id in enumerate((ME, SOMEBODY, ME)):
        Browser(f"10.50.2.{n}").ask(student_id)
        late_mail.arrive()
    clock.advance(301)
    assert Browser(ELSEWHERE).ask(ME).context["step"] == "otp"
    late_mail.waiting.clear()  # the server stopped before it was sent

    clock.advance(59)
    assert Browser(CAMPUS).ask(ME).context["refused"] == "paused"
    clock.advance(1)
    assert Browser(CAMPUS).ask(ME).context["step"] == "otp"


# ── E: a code belongs to the browser that asked for it ──


@pytest.mark.parametrize("address", [CAMPUS, ELSEWHERE], ids=["same-network", "other-network"])
def test_what_one_browser_does_leaves_the_code_of_another_working(address, clock, provider):
    mine, other = Browser(), Browser(address)
    mine.ask()
    clock.advance(60)

    other.ask()
    my_code, other_code = provider.codes
    for _ in range(5):
        assert not _signed_in(other.type(_wrong(other_code)))

    # The other browser has used up its own five tries, and only its own.
    assert not _signed_in(other.type(other_code))
    assert _signed_in(mine.type(my_code))


def test_a_code_typed_in_the_wrong_browser_costs_the_right_one_nothing(clock, provider):
    mine, other = Browser(), Browser(ELSEWHERE)
    mine.ask()
    other.ask()
    my_code, other_code = provider.codes

    refused = other.type(my_code)

    assert not _signed_in(refused) and refused.context["code_wrong"] is True
    assert StudentLoginOTP.objects.earliest("pk").attempts == 0
    assert _signed_in(mine.type(my_code))
    assert _signed_in(other.type(other_code)), "a sign-in elsewhere ended this code"


def test_a_code_that_arrives_after_a_second_request_still_works_once(clock, provider, late_mail):
    browser = Browser()
    browser.ask()
    clock.advance(60)
    browser.resend()
    late_mail.arrive()
    late_mail.arrive()
    first, second = provider.codes

    assert _signed_in(browser.type(first))

    assert not StudentLoginOTP.objects.filter(consumed=False).exists()
    browser.client.logout()
    clock.advance(RESEND_DELAY)
    assert browser.ask().context["step"] == "otp"
    for code in (first, second):
        assert not _signed_in(browser.type(code))


def test_a_right_code_that_is_too_old_signs_nobody_in_and_ends_only_old_codes(clock, provider):
    browser = Browser()
    browser.ask()
    clock.advance(CODE_LIFE - 60)
    browser.resend()
    old, newer = provider.codes
    clock.advance(60)

    refused = browser.type(old)

    assert refused.status_code == 200 and refused.context["code_too_old"] is True
    assert "_auth_user_id" not in browser.client.session
    assert (_unused().count(), _used().count()) == (0, 2)
    # The old one is used up by now, and trying it cost the newer code nothing.
    assert browser.type(old).context["code_wrong"] is True
    assert _signed_in(browser.type(newer))


def test_only_the_last_ten_requests_of_a_browser_are_kept(clock):
    browser = Browser()
    for n in range(12):
        browser.ask(4_980_000 + n)

    asked = browser.client.session["otp_requests"]
    assert [entry["student_id"] for entry in asked] == [4_980_002 + n for n in range(10)]


# ── F: what each page does ──


def test_coming_back_to_the_number_form_sends_no_second_code(clock, provider):
    browser = Browser()
    first = browser.ask()
    clock.advance(20)

    assert browser.open().context["step"] == "id"
    again = browser.ask()  # typed again, in a second tab

    assert again.context["step"] == "otp" and again.context["sent"] is True
    assert again.context["resend_seconds"] == 30
    assert again.context["resend_deadline_ms"] == first.context["resend_deadline_ms"]
    assert provider.asked == _unused().count() == 1
    # Opening the page did not take the code form of the first tab away.
    browser.open()
    assert _signed_in(browser.type(provider.codes[0]))


def test_a_number_typed_again_after_the_code_has_expired_asks_for_a_new_one(clock, provider):
    browser = Browser()
    browser.ask()
    clock.advance(CODE_LIFE - 1)
    browser.ask()
    assert provider.asked == 1

    clock.advance(1)
    browser.ask()
    assert provider.asked == 2


def test_another_number_replaces_the_code_step(provider):
    browser = Browser()
    browser.ask()

    answer = browser.ask(SOMEBODY)

    assert answer.context["student_id"] == str(SOMEBODY)
    my_code, code_of_somebody = provider.codes
    assert not _signed_in(browser.type(my_code))
    assert _signed_in(browser.type(code_of_somebody))
    # The code of the first number was not used, so its place stays taken.
    assert (_unused().count(), _used().count()) == (1, 1)


def _refused_by_too_soon(clock, provider, settings, number):
    Browser().ask(number)


def _refused_by_number(clock, provider, settings, number):
    for _ in range(3):
        Browser().ask(number)
        clock.advance(RESEND_DELAY)


def _refused_by_network(clock, provider, settings, number):
    settings.BREVO_MAX_SUBMISSIONS = 5
    Browser().ask(4_980_001)
    clock.advance(RESEND_DELAY)


def _refused_by_day(clock, provider, settings, number):
    settings.BREVO_MAX_SUBMISSIONS = 10
    for n in range(10):  # two for each of five other networks
        Browser(f"10.50.3.{n // 2}").ask(4_980_001 + n)


def _refused_by_paused(clock, provider, settings, number):
    _fail(clock, provider, [SOMEBODY, THIRD, SOMEBODY])


_REFUSALS = {
    "too_soon": _refused_by_too_soon,
    "number": _refused_by_number,
    "network": _refused_by_network,
    "day": _refused_by_day,
    "paused": _refused_by_paused,
}


@pytest.mark.parametrize("refusal", ["network", "day", "paused"])
def test_a_refused_resend_keeps_the_code_form_only_while_a_code_can_work(
    refusal, settings, clock, provider
):
    browser = Browser()
    browser.ask()
    clock.advance(RESEND_DELAY)
    _REFUSALS[refusal](clock, provider, settings, ME)
    before = dict(browser.client.session.items())

    refused = browser.resend()

    assert (refused.context["step"], refused.context["refused"]) == ("otp", refusal)
    assert refused.context["resend_seconds"] == RESEND_DELAY
    # The page counts down to this time.
    opens_at = math.ceil((clock.now.timestamp() + RESEND_DELAY) * 1000)
    assert refused.context["resend_deadline_ms"] == opens_at
    clock.advance(CODE_LIFE)
    if refusal == "paused":
        _fail(clock, provider, [SOMEBODY])
    refused = browser.resend()
    assert (refused.context["step"], refused.context["refused"]) == ("id", refusal)
    assert f'value="{ME}"' in refused.content.decode()
    assert dict(browser.client.session.items()) == before


def test_a_refused_resend_does_not_undo_the_accepted_one_of_another_tab(
    clock, provider, monkeypatch
):
    browser, second_tab = Browser(), Browser()
    browser.ask()
    second_tab.client.cookies = browser.client.cookies
    clock.advance(RESEND_DELAY)
    reserve_code = student_auth_views.reserve_code

    def reserve_after_the_first_tab(*args, **kwargs):
        # The second tab has read the session. Now the first one asks and is answered.
        monkeypatch.setattr(student_auth_views, "reserve_code", reserve_code)
        assert browser.resend().context["resent"] is True
        return reserve_code(*args, **kwargs)

    monkeypatch.setattr(student_auth_views, "reserve_code", reserve_after_the_first_tab)
    assert second_tab.resend().context["refused"] == "too_soon"

    assert _signed_in(browser.type(provider.codes[1]))
    assert (_unused().count(), _used().count()) == (0, 2)


# ── the answer never tells whether a number exists ──


def _flow(step, browser, clock, provider, settings, number):
    """Every answer of one visit, from the first to the one that ``step`` is about."""

    kind, _, refusal = step.partition(":")
    if kind == "first":
        if refusal:
            _REFUSALS[refusal](clock, provider, settings, number)
        return [browser.ask(number)]
    answers = [browser.ask(number)]
    if kind == "again":
        clock.advance(20)
        return [*answers, browser.ask(number)]
    if kind == "wrong":
        return [*answers, browser.type("no-code")]
    clock.advance(CODE_LIFE if kind == "late-resend" else RESEND_DELAY)
    if refusal:
        _REFUSALS[refusal](clock, provider, settings, number)
    return [*answers, browser.resend()]


@pytest.mark.parametrize(
    "step",
    [
        "first",
        "again",
        "resend",
        "wrong",
        *(f"{kind}:{name}" for kind in ("first", "resend", "late-resend") for name in _REFUSALS),
    ],
)
def test_a_number_that_exists_and_one_that_does_not_get_the_same_answer(
    step, clock, provider, settings
):
    seen = {}
    start = clock.now
    for number in (ME, UNKNOWN):
        clock.now = start
        provider.up = True
        settings.BREVO_MAX_SUBMISSIONS = 300
        StudentLoginOTP.objects.all().delete()
        RateLimitBucket.objects.all().delete()
        browser = Browser()
        answers = _flow(step, browser, clock, provider, settings, number)
        if ":" in step:
            shown = answers[-1].context
            assert shown["refused"] == step.partition(":")[2], "the wrong refusal was tested"
            assert shown["step"] == ("otp" if step.startswith("resend") else "id")
        seen[number] = [
            [_plain(answer, number) for answer in answers],
            sorted(browser.client.session.keys()),
            sorted(
                (re.sub(r"[0-9a-f]{32}", "*", key), started)
                for key, started in RateLimitBucket.objects.values_list("key", "window_start")
            ),
        ]

    assert seen[ME] == seen[UNKNOWN]


def _plain(answer, number):
    """Status, headers, cookies and page, without the number and the random tokens.

    An "expires" is only the second in which the page was made, on the real clock.
    """

    page = answer.content.decode().replace(str(number), "NUMBER")
    page = re.sub(r'name="csrfmiddlewaretoken" value="[^"]+"', "csrf", page)
    headers = {name: value for name, value in answer.headers.items() if name != "Expires"}
    cookies = {
        name: {key: value for key, value in morsel.items() if key != "expires"}
        for name, morsel in answer.cookies.items()
    }
    return answer.status_code, headers, cookies, page


# ── the words ──


@pytest.mark.parametrize(
    ("language", "form", "refusal", "text"),
    [
        (
            "en",
            "id",
            "too_soon",
            "No code was sent. Codes were already requested for this number from this network. "
            "Try again in 1 minute, or use another connection such as mobile data.",
        ),
        (
            "ar",
            "id",
            "number",
            "لم يُرسل رمز. سبق طلب رموز لهذا الرقم من هذه الشبكة. حاول بعد ١٣ دقيقة، أو استخدم "
            "اتصالًا آخر مثل بيانات الجوال.",
        ),
        (
            "en",
            "otp",
            "number",
            "No new code was sent. Several codes were already requested for this number from this "
            "network. A code you received may still work until it expires. The next one is "
            "possible in 12 minutes.",
        ),
        (
            "ar",
            "otp",
            "number",
            "لم يُرسل رمز جديد. سبق طلب عدة رموز لهذا الرقم من هذه الشبكة. قد يظل الرمز الذي وصلك "
            "صالحًا حتى انتهاء صلاحيته. يمكنك طلب رمز آخر بعد ١٢ دقيقة.",
        ),
        (
            "en",
            "id",
            "network",
            "No code was sent. Too many codes were requested from this network and not used. Use "
            "another connection such as mobile data, or try again later.",
        ),
        (
            "ar",
            "id",
            "network",
            "لم يُرسل رمز. طُلبت رموز كثيرة من هذه الشبكة ولم تُستخدم. استخدم اتصالًا آخر مثل بيانات "
            "الجوال، أو حاول لاحقًا.",
        ),
        (
            "en",
            "otp",
            "day",
            "No code was sent. Today's sign-in emails have run out. Try again in about 24 hours.",
        ),
        (
            "ar",
            "id",
            "day",
            "لم يُرسل رمز. نفدت رسائل تسجيل الدخول المتاحة لهذا اليوم. حاول بعد ٢٤ ساعة تقريبًا.",
        ),
        (
            "en",
            "id",
            "paused",
            "No code was sent. Sign-in emails cannot be sent at the moment. Try again in a few "
            "minutes.",
        ),
        (
            "ar",
            "otp",
            "paused",
            "لم يُرسل رمز. يتعذّر إرسال رسائل تسجيل الدخول في الوقت الحالي. حاول بعد بضع دقائق.",
        ),
    ],
)
def test_a_refusal_says_that_nothing_was_sent_and_what_to_do(
    language, form, refusal, text, clock, provider, settings
):
    browser = Browser(language=language)
    if form == "otp":
        browser.ask()
        clock.advance(RESEND_DELAY)
    _REFUSALS[refusal](clock, provider, settings, ME)

    page = (browser.resend() if form == "otp" else browser.ask()).content.decode()

    assert f">{text}<" in re.sub(r"\s*\n\s*", "", page)
    assert ('name="code"' in page) is (form == "otp")


@pytest.mark.parametrize(
    ("language", "wrong", "too_old", "after_a_resend", "rule"),
    [
        (
            "en",
            "The code is wrong, has expired, or was requested in another browser.",
            "This code is too old. Ask for a new one.",
            ". An earlier code may still work until it expires.",
            "Only 3 codes are allowed per 15 minutes. A code works only in the browser where it "
            "was requested, until it expires.",
        ),
        (
            "ar",
            "رمز التحقق غير صحيح، أو انتهت صلاحيته، أو طُلب من متصفح آخر.",
            "انتهت صلاحية هذا الرمز. اطلب رمزًا جديدًا.",
            ". قد يظل الرمز السابق صالحًا حتى انتهاء صلاحيته.",
            "يمكن طلب ثلاثة رموز كحد أقصى خلال ١٥ دقيقة. يعمل الرمز فقط في المتصفح الذي طُلب منه، "
            "وحتى انتهاء صلاحيته.",
        ),
    ],
)
def test_the_code_form_says_where_and_how_long_a_code_works(
    language, wrong, too_old, after_a_resend, rule, clock, provider
):
    browser = Browser(language=language)
    assert rule in browser.ask().content.decode()
    clock.advance(RESEND_DELAY)
    assert after_a_resend in browser.resend().content.decode()
    first, _ = provider.codes
    assert wrong in browser.type("no-code").content.decode()
    clock.advance(CODE_LIFE)
    assert too_old in browser.type(first).content.decode()


def test_the_email_says_in_which_browser_the_code_works():
    body = student_otp._otp_body("123456")

    assert "It works only in the browser where you asked for it." in body
    assert "يعمل الرمز فقط في المتصفح الذي طلبته منه." in body
