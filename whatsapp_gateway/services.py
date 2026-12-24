import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from core.models import AcademicAdvisor, Student
from core.services import rate_limit
from core.services.advisor_principal import AdvisorPrincipal
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
    get_user_role,
    get_user_scope,
)
from core.services.student_identity import student_email
from core.services.transactional_email import EmailDeliveryError, send_transactional_email
from core.services.virtual_advisor import answer_virtual_advisor
from whatsapp_gateway.models import (
    WhatsAppConversation,
    WhatsAppMessageLog,
    WhatsAppOtpChallenge,
    WhatsAppUserLink,
)


class WhatsAppGatewayError(RuntimeError):
    """Base error for the WhatsApp gateway."""


class IdentityResolutionError(WhatsAppGatewayError):
    """Raised when a university identity cannot be safely resolved."""


class OtpChallengeError(WhatsAppGatewayError):
    """Raised when an OTP challenge cannot be started or verified."""


class LinkRequestLimited(OtpChallengeError):
    """Raised when a sender or a university ID has asked for too many codes."""


#: Said for every accepted link request, so that it never tells whether an ID exists.
LINK_REQUEST_REPLY = (
    "If that university ID is registered, a verification code was sent to its "
    "university email. Reply with the code to continue."
)


@dataclass(frozen=True)
class ResolvedIdentity:
    university_id: str
    role: str
    email: str
    user_id: int | None = None
    student_id: int | None = None
    advisor_id: str = ""
    departments: str = ""


def normalize_wa_id(value: Any) -> str:
    return re.sub(r"\D+", "", str(value or ""))


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    if not local or not domain:
        return "***"
    if len(local) <= 2:
        masked_local = local[0] + "*"
    else:
        masked_local = f"{local[0]}***{local[-1]}"
    return f"{masked_local}@{domain}"


def _hash_otp(*, wa_id: str, otp: str) -> str:
    payload = f"{normalize_wa_id(wa_id)}|{otp.strip()}".encode()
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _student_email(student: Student) -> str:
    email = str(getattr(student, "email", "") or "").strip()
    if email:
        return email
    domain = str(getattr(settings, "STUDENT_EMAIL_DOMAIN", "taibahu.edu.sa") or "").strip()
    try:
        return student_email(student.student_id, domain=domain)
    except ValueError:
        return ""


def resolve_university_identity(university_id: str) -> ResolvedIdentity:
    uid = str(university_id or "").strip()
    if not uid:
        raise IdentityResolutionError("University ID is required.")

    advisor = AcademicAdvisor.objects.filter(advisor_id=uid).first()
    if advisor:
        email = str(advisor.email or "").strip()
        if not email:
            raise IdentityResolutionError("This advisor does not have a registered email address.")
        return ResolvedIdentity(
            university_id=uid,
            role=ROLE_ADVISOR,
            email=email,
            advisor_id=str(advisor.advisor_id).strip(),
            departments=str(advisor.department or "").strip(),
        )

    User = get_user_model()
    user = User.objects.filter(username__iexact=uid).first()
    if user:
        role = get_user_role(user)
        if role == ROLE_SUPER_ADMIN and not bool(
            getattr(settings, "WHATSAPP_ALLOW_SUPER_ADMIN", False)
        ):
            raise IdentityResolutionError("Super admin WhatsApp access is disabled.")
        scope = get_user_scope(user)
        if role == ROLE_STUDENT:
            # Web OTP provisioning intentionally leaves ``User.email`` empty and
            # binds the immutable student identity on UserScope.  Resolve that
            # binding before reading a generic User email so an existing portal
            # account cannot disable WhatsApp linking or redirect its OTP away
            # from the cohort-aware university mailbox.
            scoped_student_id = scope.get("student_id")
            scoped_student = (
                Student.objects.filter(student_id=scoped_student_id).first()
                if scoped_student_id is not None
                else None
            )
            email = _student_email(scoped_student) if scoped_student is not None else ""
            if not scoped_student or not email:
                raise IdentityResolutionError(
                    "This student account is not linked to a valid university record."
                )
            return ResolvedIdentity(
                university_id=uid,
                role=ROLE_STUDENT,
                email=email,
                user_id=int(user.id),
                student_id=int(scoped_student.student_id),
            )

        email = str(getattr(user, "email", "") or "").strip()
        if not email:
            raise IdentityResolutionError("This user does not have a registered email address.")
        departments = ",".join(str(x).strip().upper() for x in scope.get("departments", []))
        return ResolvedIdentity(
            university_id=uid,
            role=role,
            email=email,
            user_id=int(user.id),
            advisor_id=str(scope.get("advisor_id") or "").strip(),
            departments=departments,
        )

    student: Student | None = None
    try:
        student = Student.objects.filter(student_id=int(uid)).first()
    except ValueError:
        student = None
    if student:
        email = _student_email(student)
        if not email:
            raise IdentityResolutionError(
                "Student email is not configured yet. Add a verified student email source before "
                "enabling WhatsApp student linking."
            )
        return ResolvedIdentity(
            university_id=uid,
            role=ROLE_STUDENT,
            email=email,
            student_id=int(student.student_id),
        )

    raise IdentityResolutionError("No matching university identity was found.")


def _spend_link_request(name: str) -> None:
    if not rate_limit.consume(rate_limit.WHATSAPP_LINK, name).allowed:
        raise LinkRequestLimited("Too many code requests. Try again later.")


def _asked_for(university_id: str, identity: ResolvedIdentity | None) -> str:
    """One name for one student, however the ID was typed."""
    if identity and identity.student_id is not None:
        return str(identity.student_id)
    uid = str(university_id or "").strip()
    try:
        return str(int(uid))
    except ValueError:
        return uid.lower()


def _open_challenge(wa_id: str, **fields: Any) -> WhatsAppOtpChallenge:
    """Add a request; the earlier ones stay open, each until its own time."""
    ttl = int(getattr(settings, "WHATSAPP_OTP_TTL_SECONDS", 300))
    return WhatsAppOtpChallenge.objects.create(
        wa_id=wa_id, expires_at=timezone.now() + timedelta(seconds=ttl), **fields
    )


def start_link_challenge(
    *,
    wa_id: str,
    phone_number: str = "",
    university_id: str,
) -> WhatsAppOtpChallenge:
    wa_id = normalize_wa_id(wa_id)
    if not wa_id:
        raise OtpChallengeError("WhatsApp sender ID is required.")

    _spend_link_request(f"sender:{wa_id}")
    identity: ResolvedIdentity | None = None
    try:
        identity = resolve_university_identity(university_id)
    finally:
        # Spent for an unknown ID too, so the limit does not say which IDs exist.
        _spend_link_request(f"id:{_asked_for(university_id, identity)}")
    otp = _generate_otp()

    try:
        challenge = _open_challenge(
            wa_id,
            phone_number=phone_number,
            university_id=identity.university_id,
            resolved_role=identity.role,
            resolved_user_id=identity.user_id,
            resolved_student_id=identity.student_id,
            resolved_advisor_id=identity.advisor_id,
            resolved_departments=identity.departments,
            email_masked=mask_email(identity.email),
            otp_hash=_hash_otp(wa_id=wa_id, otp=otp),
        )
        # Keep provider admission outside the challenge transaction. The shared
        # The provider counter must commit before the network request and must not be
        # rolled back when delivery fails (the provider may still have counted an
        # ambiguous timeout against its allowance).
        send_transactional_email(
            identity.email,
            "Your WhatsApp advisor verification code",
            (
                "Use this code to link WhatsApp to your university advisor account:\n\n"
                f"{otp}\n\n"
                "This code expires in 5 minutes. If you did not request it, ignore this email."
            ),
        )
    except EmailDeliveryError:
        # The provider adapter has already collapsed the failure to a safe code.
        # Do not surface recipients, message contents, or provider response bodies.
        WhatsAppOtpChallenge.objects.filter(pk=challenge.pk).delete()
        raise OtpChallengeError("Unable to send a verification code. Try again later.") from None
    return challenge


def _still_open(
    requests: list[WhatsAppOtpChallenge], *, now: datetime, most: int
) -> list[WhatsAppOtpChallenge]:
    """Those of ``requests`` that can still be answered; the others are closed."""
    live = []
    for request in requests:
        if request.expires_at <= now:
            request.status = WhatsAppOtpChallenge.STATUS_EXPIRED
        elif request.attempts >= most:
            request.status = WhatsAppOtpChallenge.STATUS_LOCKED
        else:
            live.append(request)
            continue
        request.save(update_fields=["status"])
    return live


def _count_wrong_code(requests: list[WhatsAppOtpChallenge], *, most: int) -> None:
    for request in requests:
        request.attempts += 1
        if request.attempts >= most:
            request.status = WhatsAppOtpChallenge.STATUS_LOCKED
        request.save(update_fields=["attempts", "status"])


def verify_link_otp(*, wa_id: str, otp: str) -> WhatsAppUserLink:
    wa_id = normalize_wa_id(wa_id)
    code = str(otp or "").strip()
    if not wa_id or not code:
        raise OtpChallengeError("WhatsApp sender ID and OTP are required.")

    max_attempts = int(getattr(settings, "WHATSAPP_OTP_MAX_ATTEMPTS", 5))
    now = timezone.now()
    expected = _hash_otp(wa_id=wa_id, otp=code)
    with transaction.atomic():
        pending = list(
            WhatsAppOtpChallenge.objects.select_for_update()
            .filter(wa_id=wa_id, status=WhatsAppOtpChallenge.STATUS_PENDING)
            .order_by("pk")
        )
        if not pending:
            raise OtpChallengeError("No pending OTP challenge was found.")
        live = _still_open(pending, now=now, most=max_attempts)
        # The newest one that the code fits.
        challenge = next(
            (r for r in reversed(live) if hmac.compare_digest(r.otp_hash, expected)), None
        )
        # Raised after the block: an exception inside it would take back the count.
        if challenge is None and live:
            _count_wrong_code(live, most=max_attempts)
            refusal = "Invalid OTP."
        elif challenge is None and any(
            r.status == WhatsAppOtpChallenge.STATUS_EXPIRED for r in pending
        ):
            refusal = "OTP expired. Request a new code."
        elif challenge is None:
            refusal = "Too many OTP attempts. Request a new code."
        else:
            WhatsAppOtpChallenge.objects.filter(
                pk__in=[r.pk for r in live if r.pk != challenge.pk]
            ).update(status=WhatsAppOtpChallenge.STATUS_EXPIRED)
            challenge.status = WhatsAppOtpChallenge.STATUS_VERIFIED
            challenge.verified_at = now
            challenge.save(update_fields=["status", "verified_at"])

            link, _ = WhatsAppUserLink.objects.update_or_create(
                wa_id=wa_id,
                defaults={
                    "phone_number": challenge.phone_number,
                    "role": challenge.resolved_role,
                    "status": WhatsAppUserLink.STATUS_ACTIVE,
                    "user_id": challenge.resolved_user_id,
                    "student_id": challenge.resolved_student_id,
                    "advisor_id": challenge.resolved_advisor_id,
                    "departments": challenge.resolved_departments,
                    "verified_at": now,
                    "last_seen_at": now,
                    "revoked_at": None,
                    "updated_at": now,
                },
            )
            WhatsAppConversation.objects.update_or_create(
                wa_id=wa_id,
                defaults={
                    "state": "linked",
                    "last_auth_at": now,
                    "last_message_at": now,
                    "step_up_required": False,
                    "updated_at": now,
                },
            )
            return link
    raise OtpChallengeError(refusal)


def active_link_for_wa_id(wa_id: str) -> WhatsAppUserLink | None:
    wa_id = normalize_wa_id(wa_id)
    if not wa_id:
        return None
    return (
        WhatsAppUserLink.objects.filter(wa_id=wa_id, status=WhatsAppUserLink.STATUS_ACTIVE)
        .select_related("user", "student")
        .first()
    )


def revoke_link(*, wa_id: str) -> bool:
    wa_id = normalize_wa_id(wa_id)
    now = timezone.now()
    updated = WhatsAppUserLink.objects.filter(
        wa_id=wa_id,
        status=WhatsAppUserLink.STATUS_ACTIVE,
    ).update(
        status=WhatsAppUserLink.STATUS_REVOKED,
        revoked_at=now,
        updated_at=now,
    )
    return updated > 0


def scope_for_link(link: WhatsAppUserLink) -> dict[str, Any]:
    if link.role == ROLE_STUDENT:
        return {"role": ROLE_STUDENT, "student_id": link.student_id}
    if link.user_id:
        return get_user_scope(link.user)
    if link.role == ROLE_ADVISOR:
        return {"role": ROLE_ADVISOR, "advisor_id": link.advisor_id, "departments": []}
    if link.role == ROLE_GENERAL_ADVISOR:
        departments = [x.strip().upper() for x in link.departments.split(",") if x.strip()]
        return {"role": ROLE_GENERAL_ADVISOR, "advisor_id": "", "departments": departments}
    if link.role == ROLE_SUPER_ADMIN and bool(
        getattr(settings, "WHATSAPP_ALLOW_SUPER_ADMIN", False)
    ):
        return {"role": ROLE_SUPER_ADMIN, "advisor_id": "", "departments": []}
    # None, not -1. A negative sentinel travels into the same field a real id
    # occupies, and any clamp to a positive minimum silently promotes this refusal
    # into student number 1.
    return {"role": ROLE_STUDENT, "student_id": None}


def recent_history_for_wa_id(
    *, wa_id: str, latest_message: str = "", limit: int = 8
) -> list[dict[str, str]]:
    wa_id = normalize_wa_id(wa_id)
    if not wa_id:
        return []
    rows = list(
        WhatsAppMessageLog.objects.filter(wa_id=wa_id, message_type="text")
        .order_by("-created_at", "-id")
        .values("direction", "text_preview")[: max(limit + 2, 4)]
    )
    rows = list(reversed(rows))
    history: list[dict[str, str]] = []
    latest = latest_message[:500].strip()
    for idx, row in enumerate(rows):
        text = str(row.get("text_preview") or "").strip()
        if not text:
            continue
        direction = str(row.get("direction") or "")
        if direction == WhatsAppMessageLog.DIRECTION_INBOUND:
            if latest and text == latest and idx == len(rows) - 1:
                continue
            history.append({"role": "user", "content": text})
        elif direction == WhatsAppMessageLog.DIRECTION_OUTBOUND:
            history.append({"role": "assistant", "content": text})
    return history[-limit:]


def answer_for_link(
    *, link: WhatsAppUserLink, message: str, model: str | None = None
) -> dict[str, Any]:
    scope = scope_for_link(link)
    history = recent_history_for_wa_id(wa_id=link.wa_id, latest_message=message)
    # Built from the SAME scope the link resolves to, rather than re-plumbing a
    # student id beside it. This path has no session behind it, so it is the one
    # place where a second identity channel would be easiest to reintroduce and
    # hardest to notice.
    principal = AdvisorPrincipal(
        role=str(scope.get("role") or ""),
        student_id=scope.get("student_id"),
        advisor_id=str(scope.get("advisor_id") or ""),
        departments=tuple(scope.get("departments") or ()),
    )
    return answer_virtual_advisor(
        question=message, principal=principal, model=model, history=history
    )


def verify_meta_signature(*, body: bytes, signature_header: str) -> bool:
    secret = str(getattr(settings, "WHATSAPP_APP_SECRET", "") or "").strip()
    require_signature = bool(getattr(settings, "WHATSAPP_REQUIRE_SIGNATURE", False))
    if not secret:
        return not require_signature
    if not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def extract_text_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    extracted: list[dict[str, str]] = []
    for entry in payload.get("entry", []) if isinstance(payload.get("entry"), list) else []:
        for change in entry.get("changes", []) if isinstance(entry.get("changes"), list) else []:
            value = change.get("value") if isinstance(change, dict) else {}
            if not isinstance(value, dict):
                continue
            contacts = value.get("contacts") if isinstance(value.get("contacts"), list) else []
            phone_by_wa = {
                normalize_wa_id(item.get("wa_id")): str(item.get("wa_id") or "")
                for item in contacts
                if isinstance(item, dict)
            }
            for message in (
                value.get("messages", []) if isinstance(value.get("messages"), list) else []
            ):
                if not isinstance(message, dict):
                    continue
                wa_id = normalize_wa_id(message.get("from"))
                msg_type = str(message.get("type") or "")
                text = ""
                if msg_type == "text":
                    text_obj = message.get("text") if isinstance(message.get("text"), dict) else {}
                    text = str(text_obj.get("body") or "").strip()
                if wa_id and text:
                    extracted.append(
                        {
                            "wa_id": wa_id,
                            "phone_number": phone_by_wa.get(wa_id, wa_id),
                            "message_id": str(message.get("id") or ""),
                            "message_type": msg_type,
                            "text": text,
                        }
                    )
    return extracted


def process_inbound_text(
    *,
    wa_id: str,
    text: str,
    phone_number: str = "",
    model: str | None = None,
) -> dict[str, Any]:
    wa_id = normalize_wa_id(wa_id)
    text = str(text or "").strip()
    now = timezone.now()
    WhatsAppMessageLog.objects.create(
        wa_id=wa_id,
        direction=WhatsAppMessageLog.DIRECTION_INBOUND,
        message_type="text",
        text_preview=text[:500],
        status="received",
    )
    WhatsAppConversation.objects.update_or_create(
        wa_id=wa_id,
        defaults={"last_message_at": now, "updated_at": now},
    )

    if text.lower() in {"unlink", "logout", "remove whatsapp"}:
        revoked = revoke_link(wa_id=wa_id)
        reply = (
            "Your WhatsApp link has been removed."
            if revoked
            else "No active WhatsApp link was found."
        )
        return {"ok": True, "action": "unlink", "reply": reply}

    link = active_link_for_wa_id(wa_id)
    if link:
        link.last_seen_at = now
        link.updated_at = now
        link.save(update_fields=["last_seen_at", "updated_at"])
        result = answer_for_link(link=link, message=text, model=model)
        return {
            "ok": True,
            "action": "answered",
            "reply": str(result.get("answer") or ""),
            "result": result,
        }

    pending = WhatsAppOtpChallenge.objects.filter(
        wa_id=wa_id,
        status=WhatsAppOtpChallenge.STATUS_PENDING,
    ).exists()
    # Exactly a code: a seven-digit student number asks for a new one instead.
    if pending and re.fullmatch(r"\d{6}", text):
        try:
            link = verify_link_otp(wa_id=wa_id, otp=text)
        except OtpChallengeError as exc:
            return {"ok": False, "action": "otp_error", "reply": str(exc)}
        return {
            "ok": True,
            "action": "linked",
            "reply": ("WhatsApp linked successfully. You can now ask academic advisor questions."),
            "link_id": link.id,
        }

    if not re.fullmatch(r"[A-Za-z0-9_.@-]{2,40}", text) or text.lower() in {
        "hi",
        "hello",
        "salam",
        "start",
    }:
        return {
            "ok": True,
            "action": "request_university_id",
            "reply": "Please send your university ID to link WhatsApp to your advisor account.",
        }

    try:
        start_link_challenge(wa_id=wa_id, phone_number=phone_number, university_id=text)
    except LinkRequestLimited as exc:
        return {"ok": False, "action": "otp_error", "reply": str(exc)}
    except (IdentityResolutionError, OtpChallengeError):
        # No code went out. A request that no code can answer is opened, so that what
        # follows is the same as for an ID that was sent one.
        _open_challenge(
            wa_id,
            phone_number=phone_number,
            university_id=text,
            resolved_role="",
            otp_hash="",
        )

    return {"ok": True, "action": "otp_sent", "reply": LINK_REQUEST_REPLY}
