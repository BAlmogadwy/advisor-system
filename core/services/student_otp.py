"""Student login OTP delivery, verification, and lazy user provisioning.

The code is never stored in plaintext — only a SECRET_KEY-salted SHA-256 hash,
compared in constant time.  Delivery always uses the student's canonical
university mailbox; there is intentionally no recipient-redirect escape hatch.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import secrets
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from enum import Enum

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.mail import send_mail
from django.db import close_old_connections, connections, transaction
from django.db.models import F, QuerySet
from django.http import HttpRequest
from django.utils import timezone

from core.models import Student, StudentLoginOTP, UserScope
from core.services.rbac import ROLE_NAMES, ROLE_STUDENT, ensure_role_groups, set_user_scope
from core.services.student_identity import normalize_student_id, student_email
from core.services.transactional_email import send_transactional_email

logger = logging.getLogger(__name__)

STUDENT_AUTHENTICATED_AT_SESSION_KEY = "student_authenticated_at"
DEFAULT_RECENT_AUTH_SECONDS = 10 * 60
CHANNEL_SMTP = "smtp"
# Historical value stored for OTPs sent through a transactional email provider.
CHANNEL_SENDGRID = "sendgrid"

_DELIVERY_PENDING = StudentLoginOTP.DeliveryStatus.PENDING
_DELIVERY_ACCEPTED = StudentLoginOTP.DeliveryStatus.ACCEPTED
_DELIVERY_FAILED = StudentLoginOTP.DeliveryStatus.FAILED
_DELIVERY_CANCELLED = StudentLoginOTP.DeliveryStatus.CANCELLED
_SUPPORTED_CHANNELS = {CHANNEL_SMTP, CHANNEL_SENDGRID}
_OTP_SUBJECT = "رمز التحقق لتسجيل الدخول / Student portal verification code"
# Waiting for the email provider must not hold a request thread. These threads are
# not daemons: when the web server stops for a deploy or a worker restart, the
# interpreter sends every code already handed over before it exits, unless the
# container's stop grace period ends first.
_DELIVERY_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="otp-email")
_PAUSE_AFTER_FAILURES = timedelta(minutes=5)
# A restart can leave a delivery PENDING for good, so only a young one counts as running.
_DELIVERY_IS_RUNNING = timedelta(minutes=1)


def _minutes_ar(value: int) -> str:
    minutes = int(value)
    if minutes == 1:
        return "دقيقة واحدة"
    if minutes == 2:
        return "دقيقتين"
    if 3 <= minutes <= 10:
        return f"{minutes} دقائق"
    return f"{minutes} دقيقة"


class OTPError(Exception):
    """Raised for an unusable student number or channel, or an account conflict."""


class CodeCheck(Enum):
    """What a typed code is worth. Compare with ``is``: every member is truthy."""

    RIGHT = "right"
    #: The right code, but its lifetime is over. It signs nobody in.
    TOO_OLD = "too_old"
    WRONG = "wrong"


def mark_student_authentication(request: HttpRequest) -> None:
    """Record a successful student authentication in this browser session."""

    request.session[STUDENT_AUTHENTICATED_AT_SESSION_KEY] = int(timezone.now().timestamp())


def has_recent_student_authentication(
    request: HttpRequest, *, max_age_seconds: int | None = None
) -> bool:
    """Whether this exact session completed student authentication recently.

    ``User.last_login`` is account-wide: a login on the student's phone would make
    a stale shared-lab session look fresh. The session marker is deliberately
    browser-specific, and sessions created before this control fail closed.
    """

    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return False
    raw = request.session.get(STUDENT_AUTHENTICATED_AT_SESSION_KEY)
    try:
        authenticated_at = int(raw)
    except (TypeError, ValueError):
        return False
    configured_age = (
        getattr(
            settings,
            "TELEGRAM_LINK_AUTH_MAX_AGE_SECONDS",
            DEFAULT_RECENT_AUTH_SECONDS,
        )
        if max_age_seconds is None
        else max_age_seconds
    )
    age = int(timezone.now().timestamp()) - authenticated_at
    return 0 <= age <= max(1, int(configured_age))


def _hash(code: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), code.encode(), hashlib.sha256).hexdigest()


def _request_ip_fingerprint(ip: str) -> str:
    """Return a domain-separated HMAC without retaining the network address."""

    raw = str(ip or "").strip()
    if not raw:
        return ""
    try:
        normalized = ipaddress.ip_address(raw).compressed.lower()
    except ValueError:
        # Direct service callers may supply a proxy-specific token rather than an
        # address. It still must never be persisted in plaintext.
        normalized = raw.lower()
    payload = f"student-login-otp-request-ip\0{normalized}".encode()
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _otp_body(code: str) -> str:
    minutes = max(1, settings.STUDENT_OTP_TTL_SECONDS // 60)
    return (
        f"رمز التحقق لتسجيل الدخول إلى بوابة الطالب: {code}\n"
        f"تنتهي صلاحية الرمز خلال {_minutes_ar(minutes)}. لا تشاركه مع أي شخص.\n"
        "يعمل الرمز فقط في المتصفح الذي طلبته منه.\n\n"
        f"Your login code is: {code}\n"
        f"It expires in {minutes} minutes. Do not share it with anyone.\n"
        "It works only in the browser where you asked for it."
    )


def _send_code(student_id: int, code: str) -> None:
    """Legacy SMTP adapter retained only for local/test compatibility."""

    send_mail(
        subject=_OTP_SUBJECT,
        message=_otp_body(code),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[student_email(student_id)],
        fail_silently=False,
    )


def _send_code_sendgrid(student_id: int, code: str) -> str:
    return send_transactional_email(
        student_email(student_id),
        _OTP_SUBJECT,
        _otp_body(code),
    )


def _lock_student(student_id: int) -> bool:
    """Lock the stable identity row used to serialize this student's OTP state."""

    try:
        Student.objects.select_for_update().only("student_id").get(student_id=student_id)
    except Student.DoesNotExist:
        return False
    return True


def _mark_delivery_failed(student_id: int, otp_id: int) -> None:
    now = timezone.now()
    with transaction.atomic():
        _lock_student(student_id)
        StudentLoginOTP.objects.filter(
            pk=otp_id,
            student_id=student_id,
            delivery_status=_DELIVERY_PENDING,
        ).update(
            consumed=True,
            delivery_status=_DELIVERY_FAILED,
            delivery_finished_at=now,
            provider_message_id="",
        )


def _finish_smtp_delivery(student_id: int, otp_id: int) -> None:
    now = timezone.now()
    with transaction.atomic():
        _lock_student(student_id)
        StudentLoginOTP.objects.filter(
            pk=otp_id,
            student_id=student_id,
            delivery_status=_DELIVERY_PENDING,
        ).update(
            delivery_status=_DELIVERY_ACCEPTED,
            delivery_finished_at=now,
        )


def _accept_sendgrid_delivery(student_id: int, otp_id: int, message_id: str) -> None:
    """Make a provider-backed code usable. It ends no other code: an email that is
    slow, or that another browser asked for, must still sign its reader in."""

    now = timezone.now()
    with transaction.atomic():
        if not _lock_student(student_id):
            StudentLoginOTP.objects.filter(
                pk=otp_id,
                delivery_status=_DELIVERY_PENDING,
            ).update(
                consumed=True,
                delivery_status=_DELIVERY_CANCELLED,
                delivery_finished_at=now,
            )
            return

        candidate = (
            StudentLoginOTP.objects.select_for_update()
            .filter(pk=otp_id, student_id=student_id)
            .first()
        )
        # A successful verification may have cancelled this pending code while its
        # HTTP request was in flight.  Never resurrect it afterwards.
        if candidate is None or candidate.delivery_status != _DELIVERY_PENDING:
            return

        candidate.delivery_status = _DELIVERY_ACCEPTED
        candidate.delivery_finished_at = now
        candidate.provider_message_id = message_id
        candidate.consumed = False
        candidate.save(
            update_fields=[
                "delivery_status",
                "delivery_finished_at",
                "provider_message_id",
                "consumed",
            ]
        )


def _dispatch_code(*, student_id: int, otp_id: int, code: str, channel: str) -> None:
    """Send and persist the receipt without exposing delivery details to callers."""

    close_old_connections()
    try:
        # A successful verification can cancel a queued worker before it opens an
        # external connection.
        if not StudentLoginOTP.objects.filter(
            pk=otp_id,
            student_id=student_id,
            delivery_status=_DELIVERY_PENDING,
        ).exists():
            return
        if channel == CHANNEL_SENDGRID:
            message_id = _send_code_sendgrid(student_id, code)
            _accept_sendgrid_delivery(student_id, otp_id, message_id)
        else:
            _send_code(student_id, code)
            _finish_smtp_delivery(student_id, otp_id)
    except Exception:  # noqa: BLE001 - provider errors must never reach the request/log
        try:
            _mark_delivery_failed(student_id, otp_id)
        except Exception:  # noqa: BLE001 - still do not log DB/provider exception details
            logger.error("student OTP delivery state update failed")
        logger.error("student OTP email delivery failed")
    finally:
        close_old_connections()


def _deliver_in_pool(task: Callable[[], None]) -> None:
    """Run one delivery on a pool thread, leaving no database connection behind.

    A pool thread has no request cycle, so a connection kept there would sit idle
    and could be dead by the next code.
    """

    try:
        task()
    finally:
        connections.close_all()


def _hand_over(task: Callable[[], None]) -> None:
    try:
        _DELIVERY_POOL.submit(_deliver_in_pool, task)
    except RuntimeError:
        # The interpreter is already shutting down: the pool takes no more work.
        task()


def provider_is_down() -> bool:
    """Whether sending is paused, because the email provider does not take messages.

    The last three deliveries that ended all failed. They belong to two students or
    more, so one address that the provider refuses does not pause everybody. The pause
    ends five minutes after the last failure; then the next delivery tries, and the
    others wait for its result.
    """

    now = timezone.now()
    # Only these two states are the provider's answers. The others have an empty or
    # another date, and databases do not agree on where an empty one is sorted.
    last = list(
        StudentLoginOTP.objects.filter(delivery_status__in=[_DELIVERY_ACCEPTED, _DELIVERY_FAILED])
        .order_by("-delivery_finished_at")
        .values_list("delivery_status", "student_id", "delivery_finished_at")[:3]
    )
    if [status for status, _, _ in last] != [_DELIVERY_FAILED] * 3:
        return False
    if len({student_id for _, student_id, _ in last}) < 2:
        return False
    newest_end = last[0][2]
    if newest_end and now - newest_end < _PAUSE_AFTER_FAILURES:
        return True
    return StudentLoginOTP.objects.filter(
        delivery_status=_DELIVERY_PENDING, created_at__gt=now - _DELIVERY_IS_RUNNING
    ).exists()


def issue_otp(
    student_id: int | str,
    ip: str = "",
    *,
    channel: str = CHANNEL_SMTP,
) -> int:
    """Create and dispatch a code, and return the id of its row.

    How many codes may be asked for is decided before this is called, in
    ``student_code_limits``. Earlier codes are left alone: they belong to the browser
    that asked for them, which has to remember the id returned here.

    SMTP remains an explicit local/test compatibility channel.  Production views
    select the transactional email provider, whose candidates start inactive and
    become usable once the provider accepts the email.
    """

    try:
        student_id = normalize_student_id(student_id)
    except ValueError as exc:
        raise OTPError("invalid_student_id") from exc
    channel = str(channel or "").strip().lower()
    if channel not in _SUPPORTED_CHANNELS:
        raise OTPError("unsupported_channel")

    now = timezone.now()
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction.atomic():
        if not _lock_student(student_id):
            raise OTPError("invalid_student_id")

        candidate = StudentLoginOTP.objects.create(
            student_id=student_id,
            code_hash=_hash(code),
            expires_at=now + timedelta(seconds=settings.STUDENT_OTP_TTL_SECONDS),
            request_ip=_request_ip_fingerprint(ip),
            consumed=channel != CHANNEL_SMTP,
            delivery_channel=channel,
            delivery_status=_DELIVERY_PENDING,
        )

    def _dispatch() -> None:
        _dispatch_code(
            student_id=student_id,
            otp_id=candidate.pk,
            code=code,
            channel=channel,
        )

    if getattr(settings, "STUDENT_OTP_BACKGROUND_DELIVERY", True):
        # On commit: a pool thread must not look for a row that is not there yet,
        # and a rolled-back request sends nothing.
        transaction.on_commit(lambda: _hand_over(_dispatch))
    else:
        _dispatch()
    return candidate.pk


def _end_codes(codes: QuerySet[StudentLoginOTP], now: datetime) -> None:
    # One that is still waiting on the email provider is cancelled too, so that its
    # late 202 cannot make it usable.
    codes.filter(delivery_status=_DELIVERY_PENDING).update(
        delivery_status=_DELIVERY_CANCELLED,
        delivery_finished_at=now,
    )
    codes.update(consumed=True)


def verify_otp(student_id: int | str, code: str, otp_ids: Sequence[int]) -> CodeCheck:
    """Compare a typed code with the codes that one browser asked for (``otp_ids``).

    Other codes of the same student are neither compared nor changed. Atomic under the
    student's lock, so that concurrent guesses cannot exceed the attempt cap. A right
    code ends every code in ``otp_ids``; one that is too old ends only the expired ones,
    because a newer code may be on its way.
    """
    try:
        student_id = normalize_student_id(student_id)
    except ValueError:
        return CodeCheck.WRONG

    now = timezone.now()
    with transaction.atomic():
        if not _lock_student(student_id):
            return CodeCheck.WRONG
        asked_for = StudentLoginOTP.objects.filter(pk__in=otp_ids, student_id=student_id)
        open_codes = list(
            asked_for.select_for_update().filter(
                delivery_status=_DELIVERY_ACCEPTED,
                consumed=False,
                attempts__lt=settings.STUDENT_OTP_MAX_ATTEMPTS,
            )
        )
        typed = _hash(str(code).strip())
        right = [otp for otp in open_codes if hmac.compare_digest(otp.code_hash, typed)]
        if not right:
            asked_for.filter(pk__in=[otp.pk for otp in open_codes]).update(
                attempts=F("attempts") + 1
            )
            return CodeCheck.WRONG
        if all(otp.expires_at <= now for otp in right):
            _end_codes(asked_for.filter(expires_at__lte=now), now)
            return CodeCheck.TOO_OLD
        _end_codes(asked_for, now)
        return CodeCheck.RIGHT


def provision_student_user(student_id: int | str) -> User:
    """Get-or-create the student's Django user (username == Uni ID), never staff,
    always in the STUDENT group, with the immutable student_id persisted on scope.
    Refuses to attach to any pre-existing NON-student account (staff, superuser,
    any staff-role group, or a usable password)."""
    try:
        student_id = normalize_student_id(student_id)
    except ValueError as exc:
        raise OTPError("invalid_student_id") from exc

    ensure_role_groups()
    student_group = Group.objects.get(name=ROLE_STUDENT)
    with transaction.atomic():
        user, created = User.objects.get_or_create(
            username=str(student_id), defaults={"is_staff": False, "is_superuser": False}
        )
        if created:
            user.set_unusable_password()
            user.save(update_fields=["password"])
        else:
            privileged = (
                user.is_staff
                or user.is_superuser
                or user.has_usable_password()
                or user.groups.filter(name__in=ROLE_NAMES).exists()
                or UserScope.objects.filter(user=user, staff_account=True).exists()
            )
            if privileged:
                raise OTPError("account_conflict")
        if not user.groups.filter(name=ROLE_STUDENT).exists():
            user.groups.add(student_group)
        # Inside the transaction: a user must never exist without its identity
        # binding, which is what every student-scope guard reads.
        set_user_scope(user.id, student_id=student_id)
    return user
