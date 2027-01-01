"""The log of actions as its page says it (``core.audit_views``): a record in words.

The records keep their codes: an action, a role and a state are stored, filtered and exported by
them. The times are UTC, as they are stored and as the filters compare them.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.services.access.catalogue import ROLE_TEXT
from core.services.access.display import role_name
from core.services.days_said import day, weekday

#: What became of an action: in English, in Arabic, and whether it was refused or failed.
STATUSES: dict[str, tuple[str, str, bool]] = {
    "success": ("Success", "ناجح", False),
    "ok": ("OK", "تم", False),
    "allow": ("Allowed", "مسموح", False),
    "deny": ("Refused", "مرفوض", True),
    "error": ("Error", "خطأ", True),
    "critical": ("Critical", "حرج", True),
}

#: The roles of earlier versions, and the accounts that have no role, as records name them.
_OTHER_ROLES: dict[str, tuple[str, str]] = {
    "SUPER_ADMIN": ("Super admin", "مدير النظام"),
    "GENERAL_ACADEMIC_ADVISOR": ("General advisor", "مرشد أكاديمي عام"),
    "ADVISOR": ("Advisor", "مرشد أكاديمي"),
    "EXAM_COMMITTEE": ("Exam committee", "لجنة الاختبارات"),
    "STUDENT": ("Student", "طالب"),
    "SYSTEM": ("System", "النظام"),
    "student": ("Student", "طالب"),
    "staff": ("Staff", "موظف"),
}

#: One short detail stands in the row of a record, and not who did it, which has its own column.
#: A reference (TTR-2027-00049) says by itself what it is.
_SHORT = 40
_THE_ACTOR = ("actor user", "actor user id")


def status_in_words(status: str, *, arabic: bool) -> str:
    """A state that is not known here keeps the name it is stored by."""
    english, in_arabic, _ = STATUSES.get(status, (status, status, False))
    return in_arabic if arabic else english


def role_in_words(role: str, *, arabic: bool) -> str:
    """``head+advisor`` is somebody with two roles."""
    said = []
    for one in filter(None, role.split("+")):
        if one in ROLE_TEXT:
            said.append(role_name(one, arabic=arabic))
        else:
            said.append(_OTHER_ROLES[one][arabic] if one in _OTHER_ROLES else one)
    return ("، " if arabic else ", ").join(said)


def moment_of(stamp: str) -> datetime | None:
    """The time of a record or of a filter, in UTC; nothing where it is no time."""
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return when.astimezone(UTC) if when.tzinfo else when.replace(tzinfo=UTC)


def _plain(value: Any) -> bool:
    return value is None or isinstance(value, str | int | float)


def _value(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(_plain(one) for one in value):
        return ", ".join(_value(one) for one in value)
    if isinstance(value, dict) and all(_plain(one) for one in value.values()):
        return ", ".join(f"{name}: {_value(one)}" for name, one in value.items())
    return json.dumps(value, ensure_ascii=False)


def code(name: str) -> SafeString:
    """``tw.placement.move`` goes to a second line after a mark, and not inside a word."""
    *before, last = re.split(r"(?<=[._@-])", name)
    return format_html("{}{}", format_html_join("", "{}<wbr>", ((one,) for one in before)), last)


def _facts(details: Any) -> list[tuple[str, str]]:
    """``student_id: 7`` is the student 7. What is empty says nothing."""
    if not isinstance(details, dict):
        return [("details", _value(details))] if details else []
    return [
        (key.removesuffix("_id").replace("_", " "), _value(value))
        for key, value in details.items()
        if key != "reason_code" and value not in (None, "", [], {})
    ]


def in_words(row: Mapping[str, Any], *, arabic: bool) -> dict[str, Any]:
    """One record of ``query_audit_logs``, with what a page shows of it."""
    language = "ar" if arabic else "en"
    when = moment_of(row["ts_utc"])
    details = row["details"]
    reason = details.get("reason_code") if isinstance(details, dict) else ""
    facts = _facts(details)
    short = (
        value if name == "reference" else f"{name} {value}"
        for name, value in facts
        if len(value) <= _SHORT and name not in _THE_ACTOR
    )
    return {
        **row,
        "iso": when.isoformat() if when else "",
        # The day of the UTC time: `days_said` would take a moment into the site's own zone.
        "day": day(when.date(), language) if when else row["ts_utc"],
        "weekday": weekday(when.date(), language) if when else row["ts_utc"],
        "clock": f"{when:%H:%M:%S}" if when else "",
        "name": code(row["action"]),
        "who": code(row["actor_username"]),
        "role": role_in_words(row["actor_role"], arabic=arabic),
        "state": status_in_words(row["status"], arabic=arabic),
        "refused": STATUSES.get(row["status"], ("", "", False))[2],
        "reason": str(reason or "").replace("_", " ").capitalize(),
        "facts": facts,
        "what": next(short, ""),
    }


def by_day(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The records in the order they came, each day's together under its name."""
    days: list[dict[str, Any]] = []
    for record in records:
        if not days or days[-1]["name"] != record["weekday"]:
            days.append({"name": record["weekday"], "records": []})
        days[-1]["records"].append(record)
    return days


__all__ = [
    "STATUSES",
    "by_day",
    "code",
    "in_words",
    "moment_of",
    "role_in_words",
    "status_in_words",
]
