"""Limits on passwords: what they refuse, whom they leave alone and what people read.

Everything goes through the real pages. Only the last test reads the code: it turns red
when another page starts to check passwords.
"""

from __future__ import annotations

import ast
import html
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import Group, User
from django.core import signing
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core import auth_views, profile_views
from core.models import RateLimitBucket, Student
from core.services import password_limits, strict_limit
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ensure_role_groups,
    set_user_scope,
)
from core.services.student_otp import provision_student_user

pytestmark = pytest.mark.django_db

RIGHT = "RightOne!48213"
NEW = "NewOne!90314xy"
CAMPUS = "203.0.113.1"
HOME = "198.51.100.4"
COOKIE = "known_browser"

WRONG = "Invalid username, email or password."
WAIT = (
    "Too many wrong passwords for this account. Try again in {wait}. "
    "If you forgot it, ask the administrator for a new one."
)
ELSEWHERE = " If it was not you, use another connection such as mobile data."
WRONG_AR = "اسم المستخدم أو البريد الإلكتروني أو كلمة المرور غير صحيحة."
WAIT_AR = (
    "محاولات كثيرة بكلمة مرور خاطئة لهذا الحساب. حاول بعد {wait}. "
    "إن نسيت كلمة المرور، فاطلب من مدير النظام تعيين كلمة جديدة."
)
ELSEWHERE_AR = " وإن لم تكن أنت من حاول، فاستخدم اتصالًا آخر مثل بيانات الجوال."


class _Clock:
    """Stands in for django.utils.timezone in the limits, so that a test can wait."""

    def __init__(self) -> None:
        self.at = timezone.now()

    def now(self):
        return self.at

    def move(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


@pytest.fixture(autouse=True)
def clock(monkeypatch, settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    settings.IP_FROM_XFF = False  # the tests name the network in REMOTE_ADDR
    clock = _Clock()
    for module in (strict_limit, password_limits):
        monkeypatch.setattr(module, "timezone", clock)
    return clock


@pytest.fixture
def checked(monkeypatch):
    """Every password that was compared with the one of an account."""
    passwords = []
    compare = AbstractBaseUser.check_password

    def check_password(user, raw_password):
        passwords.append(raw_password)
        return compare(user, raw_password)

    monkeypatch.setattr(AbstractBaseUser, "check_password", check_password)
    return passwords


def _person(username: str, password: str = RIGHT, role: str = ROLE_ADVISOR) -> User:
    ensure_role_groups()
    user = User.objects.create_user(username, password=password)
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.id, advisor_id="7", departments="AI")
    return user


def _sign_in(browser: Client, username: str, password: str, network: str = CAMPUS, **more):
    form = {"username": username, "password": password, **more}
    return browser.post(reverse("login"), form, REMOTE_ADDR=network)


def _change(browser: Client, current: str, new: str = NEW, network: str = CAMPUS):
    return browser.post(
        reverse("profile_change_password"),
        {"current_password": current, "new_password": new},
        content_type="application/json",
        REMOTE_ADDR=network,
    )


def _rename(browser: Client, username: str) -> None:
    answer = browser.post(
        reverse("profile_change_username"),
        {"new_username": username},
        content_type="application/json",
    )
    assert answer.status_code == 200


def _sign_out(browser: Client) -> None:
    browser.post(reverse("logout"))


def _known_browser(username: str) -> Client:
    """A browser in which this person signed in and out again."""
    browser = Client()
    assert _sign_in(browser, username, RIGHT).status_code == 302
    _sign_out(browser)
    return browser


def _message(answer) -> str:
    shown = re.search(
        r'<p class="gate-alert" id="gateError" role="alert">.*?<span>(.*?)</span></p>',
        answer.content.decode(),
    )
    return html.unescape(shown.group(1)) if shown else ""


def _five_wrong(username: str, network: str = CAMPUS) -> None:
    for _ in range(5):
        assert _message(_sign_in(Client(), username, "wrong", network)) == WRONG


def _works_while_its_network_has_to_wait(browser: Client, username: str, password: str) -> bool:
    """What sets a known browser apart from every other one."""
    _five_wrong(username)
    assert _message(_sign_in(Client(), username, password)).startswith("Too many")
    return _sign_in(browser, username, password).status_code == 302


def _counted():
    return RateLimitBucket.objects.filter(key__startswith="password:")


# ── The limit ─────────────────────────────────────────────────────


def _try_on_login(browser, password):
    answer = _sign_in(browser, "someone", password)
    return answer.status_code, _message(answer)


def _try_on_profile(browser, password):
    answer = _change(browser, password)
    return answer.status_code, answer.json().get("error", "")


@pytest.mark.parametrize(
    ("attempt", "wrong", "refused", "right"),
    [
        (_try_on_login, (200, WRONG), 200, 302),
        (_try_on_profile, (400, "Current password is incorrect"), 429, 200),
    ],
    ids=["login", "profile"],
)
def test_the_sixth_password_waits_even_if_it_is_the_right_one(
    attempt, wrong, refused, right, clock, checked
):
    browser = Client()
    user = _person("someone")
    if attempt is _try_on_profile:
        browser.force_login(user)

    for _ in range(5):
        assert attempt(browser, "wrong") == wrong
        clock.move(10)
    # The first try is 50 seconds old, so 250 are left.
    assert attempt(browser, RIGHT) == (refused, WAIT.format(wait="5 minutes") + ELSEWHERE)
    clock.move(249)
    assert attempt(browser, RIGHT) == (refused, WAIT.format(wait="1 minute") + ELSEWHERE)
    assert checked == ["wrong"] * 5

    clock.move(1)
    assert attempt(browser, RIGHT) == (right, "")


def test_twenty_tries_in_one_place_are_enough_for_a_day(clock):
    _person("someone")
    for _ in range(4):
        _five_wrong("someone")
        clock.move(300)

    refused = _sign_in(Client(), "someone", RIGHT)
    assert _message(refused) == WAIT.format(wait="24 hours") + ELSEWHERE
    clock.move(86_400 - 4 * 300 - 1)
    refused = _sign_in(Client(), "someone", RIGHT)
    assert _message(refused) == WAIT.format(wait="1 minute") + ELSEWHERE
    clock.move(1)
    assert _sign_in(Client(), "someone", RIGHT).status_code == 302


def test_both_pages_count_together_in_one_browser(checked):
    user = _person("someone")
    browser = Client()
    assert _sign_in(browser, "someone", RIGHT).status_code == 302
    checked.clear()

    for _ in range(3):
        assert _change(browser, "wrong").status_code == 400
    _sign_out(browser)
    for _ in range(2):
        assert _message(_sign_in(browser, "someone", "wrong")) == WRONG

    # Another connection would change nothing here, so the text does not name one.
    assert _message(_sign_in(browser, "someone", RIGHT)) == WAIT.format(wait="5 minutes")
    browser.force_login(user)
    refused = _change(browser, RIGHT)
    assert refused.status_code == 429
    assert refused.json() == {"error": WAIT.format(wait="5 minutes")}
    assert checked == ["wrong"] * 5


def test_the_texts_are_in_arabic_on_an_arabic_page():
    user = _person("someone")
    known = _known_browser("someone")
    new = Client()
    for browser in (known, new):
        browser.cookies["advisor_language"] = "ar"
        for _ in range(5):
            assert _message(_sign_in(browser, "someone", "wrong")) == WRONG_AR

    text = WAIT_AR.format(wait="٥ دقائق")
    assert _message(_sign_in(known, "someone", RIGHT)) == text
    assert _message(_sign_in(new, "someone", RIGHT)) == text + ELSEWHERE_AR
    new.force_login(user)
    assert _change(new, RIGHT).json() == {"error": text + ELSEWHERE_AR}


def test_new_passwords_that_the_rules_refuse_are_no_wrong_tries():
    browser = Client()
    browser.force_login(_person("someone"))

    for refused in ("12345678", "password", "someone1", "short", RIGHT, "87654321"):
        answer = _change(browser, RIGHT, refused)
        assert answer.status_code == 400
        assert answer.json()["error"] != "Current password is incorrect"
    assert _change(browser, RIGHT, NEW).status_code == 200
    # Five wrong ones in between would have counted.
    assert [_change(browser, "wrong").status_code for _ in range(6)] == [400] * 5 + [429]
    # Only a sign-in makes a browser known.
    assert COOKIE not in browser.cookies


# ── Whom it leaves alone ──────────────────────────────────────────


def test_tries_elsewhere_never_use_up_those_of_a_known_browser(clock):
    _person("someone")
    browser = _known_browser("someone")

    for network in (CAMPUS, *(f"192.0.2.{n}" for n in range(10))):
        for _ in range(4):
            _five_wrong("someone", network)
            clock.move(300)

    assert _message(_sign_in(Client(), "someone", RIGHT)).startswith("Too many")
    assert _sign_in(browser, "someone", RIGHT).status_code == 302
    _sign_out(browser)
    assert _sign_in(browser, "someone", RIGHT, "192.0.2.3").status_code == 302
    # Those who try elsewhere have to wait as before.
    assert _message(_sign_in(Client(), "someone", RIGHT)).startswith("Too many")


@pytest.mark.parametrize("networks", [1, 20])
def test_a_first_sign_in_works_while_other_networks_have_to_wait(networks, clock):
    _person("someone")
    for n in range(networks):
        for _ in range(4):
            _five_wrong("someone", f"192.0.2.{n}")
            clock.move(300)

    assert _message(_sign_in(Client(), "someone", RIGHT, "192.0.2.0")).startswith("Too many")
    assert _sign_in(Client(), "someone", RIGHT, HOME).status_code == 302


def test_a_thousand_tries_from_all_networks_stop_only_browsers_that_are_new(clock):
    _person("someone")
    _person("someone-else")
    browser = _known_browser("someone")
    _sign_in(Client(), "someone", "wrong", "192.0.2.1")
    account = _counted().get().key.split(":")[1]
    clock.move(3600)
    RateLimitBucket.objects.bulk_create(
        RateLimitBucket(key=f"password:{account}:n{n:032x}:{n:032x}", window_start=clock.now())
        for n in range(998)
    )

    assert _message(_sign_in(Client(), "someone", "wrong", HOME)) == WRONG
    refused = _sign_in(Client(), "someone", RIGHT, HOME)
    assert _message(refused) == WAIT.format(wait="23 hours")
    assert _sign_in(browser, "someone", RIGHT, HOME).status_code == 302
    assert _sign_in(Client(), "someone-else", RIGHT, HOME).status_code == 302

    clock.move(86_400 - 3600 - 1)
    assert _message(_sign_in(Client(), "someone", RIGHT, HOME)).startswith("Too many")
    clock.move(1)
    assert _sign_in(Client(), "someone", RIGHT, HOME).status_code == 302


def test_another_connection_is_named_only_while_it_would_help(clock):
    _person("someone")
    _five_wrong("someone")
    account = _counted().first().key.split(":")[1]
    RateLimitBucket.objects.bulk_create(
        RateLimitBucket(
            key=f"password:{account}:n{n:032x}:{n:032x}",
            window_start=clock.now() - timedelta(seconds=86_400 - 60),
        )
        for n in range(994)
    )
    arabic = Client()
    arabic.cookies["advisor_language"] = "ar"
    five_minutes = [WAIT.format(wait="5 minutes"), WAIT_AR.format(wait="٥ دقائق")]

    def texts(network):
        return [_message(_sign_in(b, "someone", RIGHT, network)) for b in (Client(), arabic)]

    # 999 tries in all, so another network still has one.
    assert texts(CAMPUS) == [five_minutes[0] + ELSEWHERE, five_minutes[1] + ELSEWHERE_AR]
    assert _message(_sign_in(Client(), "someone", "wrong", HOME)) == WRONG

    # 1,000: for one more minute no network has any, whatever its own limits say.
    clock.move(59)
    assert texts(CAMPUS) == five_minutes
    assert texts(HOME) == [WAIT.format(wait="1 minute"), WAIT_AR.format(wait="دقيقة واحدة")]
    clock.move(1)
    assert texts(CAMPUS)[0] == WAIT.format(wait="4 minutes") + ELSEWHERE
    assert _sign_in(Client(), "someone", RIGHT, HOME).status_code == 302


def test_a_hall_full_of_people_signs_in_for_the_first_time_behind_one_address():
    names = [f"person-{n}" for n in range(130)]
    browsers = {name: Client() for name in names}
    for name, browser in browsers.items():
        _person(name, "FirstOne!48213")
        assert _message(_sign_in(browser, name, "typo")) == WRONG
        assert _sign_in(browser, name, "FirstOne!48213").status_code == 302
        assert _change(browser, "FirstOne!48213", f"{name}!Own90314").status_code == 200
        _sign_out(browser)
    # A right password takes the wrong ones before it along.
    assert not _counted().exists()

    for name in (names[0], names[-1]):
        assert _works_while_its_network_has_to_wait(browsers[name], name, f"{name}!Own90314")


def _on_the_user_page(admin: Client, user: User) -> None:
    form = {"username": user.username, "new_password": NEW}
    answer = admin.post(reverse("users_set_password"), form, content_type="application/json")
    assert answer.status_code == 200


def _on_djangos_user_page(admin: Client, user: User) -> None:
    form = {"password1": NEW, "password2": NEW, "usable_password": "true"}
    answer = admin.post(reverse("admin:auth_user_password_change", args=[user.pk]), form)
    assert answer.status_code == 302


def _in_a_shell(admin: Client, user: User) -> None:
    user.set_password(NEW)
    user.save()


@pytest.mark.parametrize("set_password", [_on_the_user_page, _on_djangos_user_page, _in_a_shell])
def test_a_new_password_works_at_once_and_the_browser_stays_known(set_password):
    user = _person("someone")
    browser = _known_browser("someone")
    admin = Client()
    admin.force_login(User.objects.create_superuser("chief"))
    _five_wrong("someone")
    assert _message(_sign_in(Client(), "someone", RIGHT)).startswith("Too many")

    set_password(admin, user)

    assert _sign_in(Client(), "someone", NEW).status_code == 302
    assert _works_while_its_network_has_to_wait(browser, "someone", NEW)


def test_a_password_hash_that_django_renews_leaves_no_try_behind(settings):
    """Django stores a new hash of the same password when its hasher has changed."""
    user = _person("someone")
    settings.PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]
    browser = _known_browser("someone")

    user.refresh_from_db()
    assert user.password.startswith("pbkdf2_sha1$")
    assert not _counted().exists()
    settings.PASSWORD_HASHERS = settings.PASSWORD_HASHERS[:1]
    assert _works_while_its_network_has_to_wait(browser, "someone", RIGHT)


# ── Names ─────────────────────────────────────────────────────────


def test_a_username_that_nobody_has_looks_like_one_that_somebody_has():
    _person("someone")

    def seen(username):
        RateLimitBucket.objects.all().delete()
        for password in ("", *["wrong"] * 6):
            answer = _sign_in(Client(), username, password)
            # The count of audit rows for names nobody has is no limit, and no answer shows it.
            keys = RateLimitBucket.objects.exclude(key__contains="signin-unknown").values_list(
                "key", flat=True
            )
            yield (
                answer.status_code,
                re.sub(r'value="\w{64}"', "", answer.content.decode()),  # the CSRF token
                # "Expires" is only the second in which the page was made, on the real clock.
                {name: value for name, value in answer.headers.items() if name != "Expires"},
                sorted(answer.cookies),
                sorted(re.sub("[0-9a-f]{32}", "#", key) for key in keys),
            )

    real = list(seen("someone"))
    assert list(seen("nobody")) == real
    # An empty password is no try. Then one lock and a row for each try, five at most.
    assert [len(rows) for *_, rows in real] == [0, 2, 3, 4, 5, 6, 6]
    assert "Too many wrong passwords" in real[-1][1]


def test_an_empty_field_costs_no_try(monkeypatch):
    _person("someone")
    monkeypatch.setattr(auth_views, "authenticate", lambda *a, **k: pytest.fail("nothing to check"))
    for username, password in [("someone", ""), ("", "x"), ("  ", "x"), ("", "")] * 3:
        assert _message(_sign_in(Client(), username, password)) == WRONG
    assert not RateLimitBucket.objects.exists()


def test_a_new_username_gives_no_new_tries(checked):
    _person("someone")
    browser = Client()
    assert _sign_in(browser, "someone", RIGHT).status_code == 302
    checked.clear()

    for n in range(200):
        if n % 5 == 0:
            _rename(browser, f"someone-{n}")
        _change(browser, "wrong")
    assert checked == ["wrong"] * 5

    # The browser is still known under the new name, and still has to wait.
    _sign_out(browser)
    assert _message(_sign_in(browser, "someone-195", RIGHT)) == WAIT.format(wait="5 minutes")
    RateLimitBucket.objects.all().delete()
    assert _works_while_its_network_has_to_wait(browser, "someone-195", RIGHT)


def test_a_new_username_in_the_middle_of_a_sign_in_signs_nobody_in(monkeypatch):
    """Every answer is about the account whose try was counted."""
    user = _person("someone")
    authenticate = auth_views.authenticate

    def renamed_just_before(request, *, username, password):
        User.objects.filter(pk=user.pk).update(username=username)
        return authenticate(request, username=username, password=password)

    monkeypatch.setattr(auth_views, "authenticate", renamed_just_before)
    browser = Client()
    assert _message(_sign_in(browser, "new-name", RIGHT)) == WRONG
    assert "_auth_user_id" not in browser.session
    assert COOKIE not in browser.cookies
    # From then on it is an ordinary username.
    assert _sign_in(browser, "new-name", RIGHT).status_code == 302


def test_a_new_username_in_the_middle_of_a_password_change_leaves_the_password(
    monkeypatch, checked
):
    user = _person("someone")
    browser = Client()
    browser.force_login(user)
    admit = profile_views.admit

    def renamed_just_before(request, username):
        User.objects.filter(pk=user.pk).update(username="new-name")
        return admit(request, username)

    with monkeypatch.context() as during:
        during.setattr(profile_views, "admit", renamed_just_before)
        answer = _change(browser, RIGHT)
    assert answer.status_code == 400
    assert answer.json() == {"error": "Current password is incorrect"}
    assert checked == []
    assert _change(browser, RIGHT).status_code == 200


# ── The cookie ────────────────────────────────────────────────────


@pytest.mark.parametrize("https", [False, True])
def test_the_cookie_is_signed_hidden_from_scripts_and_names_nobody(https, settings):
    settings.SESSION_COOKIE_SECURE = https
    user = _person("someone")
    browser = _known_browser("someone")
    _sign_in(browser, "someone", "wrong")
    _sign_in(Client(), "someone", "wrong")

    cookie = browser.cookies[COOKIE]
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "Lax"
    assert bool(cookie["secure"]) is https
    assert cookie["max-age"] == 180 * 86_400
    assert cookie["path"] == "/"

    payload = signing.b64_decode(cookie.value.split(":")[0].encode()).decode()
    stored = " ".join([payload, *RateLimitBucket.objects.values_list("key", flat=True)])
    assert _counted().count() == 2
    assert "someone" not in stored
    assert CAMPUS not in stored
    # Only labels, separators and hashes or random ids of 32 characters.
    assert not re.sub(r"\b[bn]?[0-9a-f]{32}\b|lock|password|[\[\]\",: ]", "", stored)
    assert str(user.pk) not in re.split(r"[^0-9a-z]+", stored)


def _changed(value: str) -> str:
    end = "A" if value[-1] != "A" else "B"
    return value[:-1] + end


def _with_another_browser_id(value: str) -> str:
    payload, rest = value.split(":", 1)
    listed = signing.b64_decode(payload.encode()).decode()
    listed = re.sub(r"[0-9a-f]{32}", "0" * 32, listed, count=1)
    return f"{signing.b64_encode(listed.encode()).decode()}:{rest}"


@pytest.mark.parametrize(
    ("change", "status"),
    [
        pytest.param(lambda value: value, 302, id="unchanged"),
        pytest.param(_changed, 200, id="another signature"),
        pytest.param(_with_another_browser_id, 200, id="another browser id"),
        pytest.param(lambda value: "", 200, id="empty"),
    ],
)
def test_only_a_cookie_that_this_site_wrote_counts(change, status):
    _person("someone")
    value = _known_browser("someone").cookies[COOKIE].value
    browser = Client()
    browser.cookies[COOKIE] = change(value)

    _five_wrong("someone")
    answer = _sign_in(browser, "someone", RIGHT)
    assert answer.status_code == status
    if status == 200:
        assert _message(answer) == WAIT.format(wait="5 minutes") + ELSEWHERE


def test_the_browser_of_an_exam_committee_member_is_known_too():
    _person("someone", role=ROLE_EXAM_COMMITTEE)
    browser = _known_browser("someone")
    assert _works_while_its_network_has_to_wait(browser, "someone", RIGHT)


def test_a_cookie_counts_only_for_the_people_who_signed_in_with_it():
    _person("someone")
    _person("colleague")
    browser = _known_browser("someone")

    _five_wrong("colleague")
    refused = _sign_in(browser, "colleague", RIGHT)
    assert _message(refused) == WAIT.format(wait="5 minutes") + ELSEWHERE
    assert _works_while_its_network_has_to_wait(browser, "someone", RIGHT)


@pytest.mark.parametrize(("age", "still_known"), [(-5, True), (5, False)])
def test_a_browser_is_known_for_180_days(age, still_known, clock, monkeypatch):
    # The signature reads the clock of the test too, so a slow computer makes no cookie older.
    monkeypatch.setattr(signing, "time", SimpleNamespace(time=lambda: clock.now().timestamp()))
    _person("someone")
    browser = _known_browser("someone")
    clock.move(180 * 86_400 + age)

    _five_wrong("someone")
    answer = _sign_in(browser, "someone", RIGHT)
    assert (answer.status_code == 302) is still_known


def test_a_shared_computer_knows_the_last_ten_people():
    names = [f"person-{n}" for n in range(12)]
    computer = Client()
    for name in names:
        _person(name)
        assert _sign_in(computer, name, RIGHT).status_code == 302
        assert _change(computer, RIGHT, f"{name}!Own90314").status_code == 200
        _sign_out(computer)

    known = []
    for name in names:
        _five_wrong(name)
        # The network has to wait now. A known browser still has tries of its own.
        if _message(_sign_in(computer, name, "wrong")) == WRONG:
            known.append(name)
    assert known == names[-10:]


def test_a_shared_computer_counts_somebody_who_signs_in_again_only_once():
    names = [f"person-{n}" for n in range(11)]
    for name in names:
        _person(name)

    computer = Client()
    # Two of the first ten come again, then somebody new. The last ten are all but person-1.
    for name in (*names[:10], names[0], names[9], names[0], names[10]):
        assert _sign_in(computer, name, RIGHT).status_code == 302
        _sign_out(computer)

    for name in (names[0], names[2]):
        assert _works_while_its_network_has_to_wait(computer, name, RIGHT)
        _sign_out(computer)


def test_somebody_elses_sign_in_gives_no_new_tries_at_a_shared_computer(checked):
    _person("someone")
    _person("colleague")
    computer = _known_browser("someone")
    checked.clear()

    for n in range(30):
        if n % 5 == 0:
            assert _sign_in(computer, "colleague", RIGHT).status_code == 302
            _sign_out(computer)
        _sign_in(computer, "someone", f"wrong-{n}")
    assert [password for password in checked if password != RIGHT] == [
        f"wrong-{n}" for n in range(5)
    ]


# ── The admin's own password pages ────────────────────────────────


@pytest.mark.parametrize("method", ["get", "post"])
def test_the_admin_sign_in_page_leads_to_the_login_page(method, checked):
    User.objects.create_superuser("chief", password=RIGHT)
    form = {"username": "chief", "password": RIGHT}

    def leads_to(**more):
        browser = Client()
        answer = getattr(browser, method)(reverse("admin:login"), {**form, **more})
        assert answer.status_code == 302
        assert "_auth_user_id" not in browser.session
        return answer.url

    assert leads_to(next="/admin/core/course/?q=AI") == (
        "/login/?next=%2Fadmin%2Fcore%2Fcourse%2F%3Fq%3DAI"
    )
    assert leads_to() == "/login/?next=%2Fadmin%2F"
    assert leads_to(next="https://other.example/admin/") == "/login/?next=%2Fadmin%2F"
    assert checked == []


def test_an_administrator_signs_in_on_the_way_to_an_admin_page():
    chief = User.objects.create_superuser("chief", password=RIGHT)
    browser = Client()

    form = browser.get("/admin/core/course/?q=AI", follow=True)
    assert form.request["PATH_INFO"] == reverse("login")
    wanted = re.search(r'name="next" value="([^"]*)"', form.content.decode()).group(1)
    page = browser.post(
        reverse("login"),
        {"username": "chief", "password": RIGHT, "next": html.unescape(wanted)},
        follow=True,
    )
    assert page.status_code == 200
    assert (page.request["PATH_INFO"], page.request["QUERY_STRING"]) == (
        "/admin/core/course/",
        "q=AI",
    )

    # Somebody who is signed in goes straight on, but never to another site.
    login = reverse("admin:login")
    assert browser.get(login, {"next": "/admin/core/course/"}).url == "/admin/core/course/"
    assert browser.get(login, {"next": "https://other.example/"}).url == "/admin/"
    assert browser.get(login).url == "/admin/"

    _sign_out(browser)
    assert _works_while_its_network_has_to_wait(browser, chief.username, RIGHT)


def _an_advisor() -> User:
    return _person("someone")


def _a_student() -> User:
    Student.objects.create(student_id=4901234, name="Test Student", program="AI", section="M")
    return provision_student_user(4901234)


@pytest.mark.parametrize(
    ("who", "page"), [(_an_advisor, "dashboard"), (_a_student, "student_home")]
)
def test_whoever_may_not_use_the_admin_ends_on_a_normal_page(who, page):
    browser = Client()
    browser.force_login(who())
    for path in ("/admin/", "/admin/login/", "/admin/password_change/"):
        answer = browser.get(path, follow=True)
        assert (answer.status_code, answer.request["PATH_INFO"]) == (200, reverse(page))


@pytest.mark.parametrize("method", ["get", "post"])
def test_administrators_change_their_password_on_the_profile_page(method, checked):
    browser = Client()
    browser.force_login(User.objects.create_superuser("chief", password=RIGHT))
    form = {"old_password": RIGHT, "new_password1": NEW, "new_password2": NEW}
    answer = getattr(browser, method)(reverse("admin:password_change"), form)
    assert (answer.status_code, answer.url) == (302, reverse("profile_page"))
    assert checked == []


# ── The form ──────────────────────────────────────────────────────


@pytest.mark.parametrize("field", ["id_username", "id_password"])
def test_a_phone_does_not_change_what_is_typed_into_the_login_form(field):
    page = Client().get(reverse("login")).content.decode()
    tag = re.search(rf'<input id="{field}"[^>]*>', page).group(0)
    assert 'autocapitalize="none"' in tag
    assert 'autocorrect="off"' in tag
    assert 'spellcheck="false"' in tag


# ── The code ──────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("core", "config", "scheduler", "telegram_gateway", "whatsapp_gateway")
CHECKS_A_PASSWORD = {
    "authenticate",
    "aauthenticate",
    "check_password",
    "acheck_password",
    "verify_password",
}
STEPS = CHECKS_A_PASSWORD | {"admit", "is_for", "password_was_right"}
#: Django's pages, forms and URLs that check a password on their own. Another AdminSite
#: would bring its own two password pages.
DJANGOS_OWN = re.compile(
    r"django\.contrib\.(auth\.(views|forms|urls)|admin\.forms)\b|\bAdminSite\b"
)


def _names_in_the_code(path: Path):
    """The names a file uses, in reading order, and every module and text in it."""
    used, named = [], []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Name):
            used.append((node.end_lineno, node.end_col_offset, node.id))
        elif isinstance(node, ast.Attribute):
            used.append((node.end_lineno, node.end_col_offset, node.attr))
        elif isinstance(node, ast.Import | ast.ImportFrom):
            module = f"{node.module}." if isinstance(node, ast.ImportFrom) else ""
            for alias in node.names:
                named.append(module + alias.name)
                if alias.asname:  # a use, because the other name is not looked for
                    used.append((alias.lineno, alias.col_offset, alias.name))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            named.append(node.value)
    return [name for *_, name in sorted(used)], [*named, *(name for *_, name in used)]


def test_every_page_that_checks_a_password_asks_the_limits_first():
    """Another such page belongs in this list, with the same steps in the same order.

    Django's own pages know nothing of the limits, so nothing may use them.
    """
    pages, djangos_own = {}, set()
    for package in PACKAGES:
        for path in (ROOT / package).rglob("*.py"):
            used, named = _names_in_the_code(path)
            where = path.relative_to(ROOT).as_posix()
            if CHECKS_A_PASSWORD & set(used):
                pages[where] = [name for name in used if name in STEPS]
            if any(DJANGOS_OWN.search(name) for name in named):
                djangos_own.add(where)

    assert pages == {
        "core/auth_views.py": ["admit", "authenticate", "is_for", "password_was_right"],
        # A superuser's own password, before a superuser's account changes.
        "core/people_views.py": ["admit", "is_for", "check_password", "password_was_right"],
        "core/profile_views.py": ["admit", "is_for", "check_password", "password_was_right"],
    }
    assert djangos_own == set()
