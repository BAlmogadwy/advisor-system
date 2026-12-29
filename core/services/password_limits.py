"""How many passwords may be tried for one account, and what a refused person reads.

Every page that checks a password calls ``admit`` directly before the check and
``password_was_right`` directly after it. A try counts for the account and for the
place it comes from: a browser this person has signed in with before, or else the
network. So what happens elsewhere never uses up the tries of a known browser.

There is no limit for a network over all accounts, because a whole campus shares one
address.

No username and no address is stored, neither in the counters nor in the cookie.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.base_user import AbstractBaseUser
from django.core import signing
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from core.models import RateLimitBucket
from core.services.client_address import client_network_key
from core.services.strict_limit import StrictLimit, take, wait_text

COOKIE_NAME = "known_browser"
_COOKIE_SALT = "core.services.password_limits.known_browser"
_COOKIE_SECONDS = 180 * 86_400
#: A shared computer remembers this many people, those who signed in last.
_COOKIE_PERSONS = 10


@dataclass(frozen=True)
class Admission:
    """``wait`` is 0 when the password may be checked now, else the seconds to wait."""

    wait: int
    known_browser: bool
    #: No other connection helps, because the limit over all networks is full.
    networks_full: bool
    #: Whose try it is, "" for a username that nobody has.
    person: str
    #: The counted rows of this account and place start with this and a colon.
    rows: str
    #: True for the one try that left a limit full.
    fills_limit: bool

    def is_for(self, user: AbstractBaseUser) -> bool:
        """False if the username went to somebody else after the try was counted.

        A page then answers as to a wrong password, so that every answer it gives is
        about an account whose tries were counted.
        """
        return self.person == _person(user)


def could_be_email(typed: str) -> bool:
    """Only plain letters: about capitals such as that of the German sharp s, Python and
    the database do not agree, and then the counts would tell which emails exist."""
    return "@" in typed and typed.isascii()


def admit(request: HttpRequest, username: str) -> Admission:
    """Count one try for this account from this place, unless a limit is full."""
    users = get_user_model()
    try:
        # The lookup of ModelBackend, so that both always mean the same account.
        user = users._default_manager.get_by_natural_key(username)
    except users.DoesNotExist:
        # Counted like a real one, so the page does not tell which names exist.
        # The capitals of an email make no difference for a real one, so not here either.
        name = username.upper() if could_be_email(username) else username
        person, account = "", _keyed_hash("password-username", name)
    else:
        # With the stored hash in it a new password starts with fresh counts, however
        # it was set. The id, not the name: people can change their own username.
        person = _person(user)
        account = _keyed_hash("password-account", str(user.pk), user.password)

    browser, persons = _read_cookie(request)
    known = person in persons
    place = f"b{browser}" if known else f"n{client_network_key(request)[:32]}"
    rows = f"password:{account}:{place}"
    limits = [
        StrictLimit("minutes", f"{rows}:", 5, 300),
        StrictLimit("day", f"{rows}:", 20, 86_400),
    ]
    networks = StrictLimit("networks", f"password:{account}:n", 1000, 86_400)
    if not known:
        limits.append(networks)
    key = f"{rows}:{secrets.token_hex(16)}"
    refusal = take(key, limits, lock=rows)
    # A refusal names only the full limit that lasts longest, so the one over all
    # networks can be full without being named.
    networks_full = refusal is not None and _is_full(networks)
    fills_limit = False
    if refusal is None:
        # Counted up to this try's own time: tries that arrive with it and are
        # counted after it must not make it look like the one that filled a limit.
        own = RateLimitBucket.objects.filter(key=key).values_list("window_start", flat=True)
        fills_limit = any(_is_full(limit, at=own.first()) for limit in limits)
    wait = refusal.wait if refusal else 0
    return Admission(wait, known, networks_full, person, rows, fills_limit)


def password_was_right(admission: Admission) -> None:
    """Forget the tries of this account in this place."""
    RateLimitBucket.objects.filter(key__startswith=f"{admission.rows}:").delete()


def remember_browser(request: HttpRequest, response: HttpResponse, user: AbstractBaseUser) -> None:
    """From now on this browser has tries of its own for this person.

    The cookie signs nobody in. Its browser id stays the same as long as the cookie is
    valid: a new one at every sign-in would give everybody else in it fresh tries.
    """
    browser, persons = _read_cookie(request)
    person = _person(user)
    persons = [person, *(other for other in persons if other != person)][:_COOKIE_PERSONS]
    response.set_cookie(
        COOKIE_NAME,
        signing.dumps([browser or secrets.token_hex(16), *persons], salt=_COOKIE_SALT),
        max_age=_COOKIE_SECONDS,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )


def refusal_text(request: HttpRequest, admission: Admission) -> str:
    """How long to wait, and what else to do."""
    arabic = _is_arabic(request)
    wait = wait_text(admission.wait, arabic=arabic)
    if arabic:
        text = (
            f"محاولات كثيرة بكلمة مرور خاطئة لهذا الحساب. حاول بعد {wait}. "
            "إن نسيت كلمة المرور، فاطلب من مدير النظام تعيين كلمة جديدة."
        )
        elsewhere = "وإن لم تكن أنت من حاول، فاستخدم اتصالًا آخر مثل بيانات الجوال."
    else:
        text = (
            f"Too many wrong passwords for this account. Try again in {wait}. "
            "If you forgot it, ask the administrator for a new one."
        )
        elsewhere = "If it was not you, use another connection such as mobile data."
    # A known browser is counted on its own, whatever connection it uses. And while the
    # limit over all networks is full, every other connection is refused too.
    if admission.known_browser or admission.networks_full:
        return text
    return f"{text} {elsewhere}"


def wrong_password_text(request: HttpRequest) -> str:
    """The same for a username or an email that nobody has."""
    if _is_arabic(request):
        return "اسم المستخدم أو البريد الإلكتروني أو كلمة المرور غير صحيحة."
    return "Invalid username, email or password."


def _is_arabic(request: HttpRequest) -> bool:
    return str(getattr(request, "LANGUAGE_CODE", "") or "").lower().startswith("ar")


def _is_full(limit: StrictLimit, at: datetime | None = None) -> bool:
    """Counted in the same way as in ``take``, now or as it stood ``at`` a moment."""
    since = (at or timezone.now()) - timedelta(seconds=limit.seconds)
    counted = RateLimitBucket.objects.filter(key__startswith=limit.prefix, window_start__gt=since)
    if at:
        counted = counted.filter(window_start__lte=at)
    return counted.count() >= limit.most


def _keyed_hash(label: str, *parts: str) -> str:
    text = "\0".join((label, *parts))
    key = settings.SECRET_KEY.encode("utf-8")
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def _person(user: AbstractBaseUser) -> str:
    """The id alone, so a browser stays known after a new password or a new username."""
    return _keyed_hash("password-person", str(user.pk))


def _read_cookie(request: HttpRequest) -> tuple[str, list[str]]:
    """The browser id and the persons in the cookie. Nothing if it is not ours or too old."""
    try:
        browser, *persons = signing.loads(
            request.COOKIES.get(COOKIE_NAME, ""), salt=_COOKIE_SALT, max_age=_COOKIE_SECONDS
        )
    except signing.BadSignature:
        return "", []
    return browser, persons
