"""Staff sign-ins and sign-outs go on the audit record.

Students sign in with an emailed code and get no row (Django keeps ``last_login``).

A row never holds a password, or a name that no account has: people type passwords
into the name field. And writing it never stops a sign-in.

Anybody can make up names, each with fresh tries, so the rows that name no account
are counted per network and over all networks, in the database that every process
shares.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.http import HttpRequest

from core.services.audit import audit_actor_for_user, record_audit_event
from core.services.client_address import client_address, client_network_key
from core.services.password_limits import Admission, just_filled
from core.services.rbac import ROLE_STUDENT, get_assigned_role
from core.services.strict_limit import StrictLimit, take

logger = logging.getLogger(__name__)

UNKNOWN_ACCOUNT = "unknown account"
#: Rows naming no account in any hour: from one network, and from everywhere.
UNKNOWN_PER_NETWORK = 10
UNKNOWN_IN_ALL = 100


def connect() -> None:
    """Django sends these signals from every door, ``/admin/`` included."""
    user_logged_in.connect(_signed_in, dispatch_uid="core.sign_in_records.in")
    user_login_failed.connect(_sign_in_failed, dispatch_uid="core.sign_in_records.failed")
    user_logged_out.connect(_signed_out, dispatch_uid="core.sign_in_records.out")


def password_was_wrong(request: HttpRequest, admission: Admission, username: str) -> None:
    """One row when this try filled a limit. The refusals that follow write nothing."""
    try:
        if just_filled(admission):
            _record(request, "auth.sign_in_blocked", "deny", _account(username))
    except Exception:
        logger.warning("A blocked sign-in was not recorded", exc_info=True)


def _signed_in(sender: Any, request: HttpRequest | None = None, user: Any = None, **_: Any) -> None:
    try:
        _record(request, "auth.sign_in", "success", user)
    except Exception:
        logger.warning("A sign-in was not recorded", exc_info=True)


def _signed_out(
    sender: Any, request: HttpRequest | None = None, user: Any = None, **_: Any
) -> None:
    try:
        if user is not None:  # nobody was signed in
            _record(request, "auth.sign_out", "success", user)
    except Exception:
        logger.warning("A sign-out was not recorded", exc_info=True)


def _sign_in_failed(
    sender: Any, credentials: dict[str, Any], request: HttpRequest | None = None, **_: Any
) -> None:
    try:
        username = str(credentials.get(get_user_model().USERNAME_FIELD) or "")
        _record(request, "auth.sign_in_failed", "error", _account(username))
    except Exception:
        logger.warning("A failed sign-in was not recorded", exc_info=True)


def _account(username: str) -> Any:
    users = get_user_model()
    try:
        return users._default_manager.get_by_natural_key(username)
    except users.DoesNotExist:
        return None


def _record(request: HttpRequest | None, action: str, status: str, user: Any) -> None:
    # Only a web request is a door: code and the test client sign in without one.
    if request is None or not request.method:
        return
    if user is not None and get_assigned_role(user) == ROLE_STUDENT:
        return
    if user is None and not _room_for_unknown(request):
        logger.warning("%s with an unknown account not recorded: the hour is full", action)
        return
    details: dict[str, Any] = {"network_address": client_address(request)}
    actor, role = UNKNOWN_ACCOUNT, ""
    if user is not None:
        details["user_id"] = user.pk
        # Explicit: a failed or a new sign-in is not yet the request's own user.
        actor, role = audit_actor_for_user(user)
    record_audit_event(
        actor_username=actor,
        actor_role=role,
        action=action,
        endpoint=request.path,
        method=request.method,
        status=status,
        details=details,
    )


def _room_for_unknown(request: HttpRequest) -> bool:
    """Count one more row that names no account, unless the hour is full."""
    rows = "signin-unknown"
    network = f"{rows}:{client_network_key(request)[:32]}:"
    limits = [
        StrictLimit("network", network, UNKNOWN_PER_NETWORK, 3600),
        StrictLimit("all", f"{rows}:", UNKNOWN_IN_ALL, 3600),
    ]
    # One lock for all, so that the limit over all networks is exact.
    return take(f"{network}{secrets.token_hex(16)}", limits, lock=rows) is None
