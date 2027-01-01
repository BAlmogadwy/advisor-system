from typing import Any
from urllib.parse import urlencode

from django.db.utils import OperationalError
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.authz import role_required
from core.models import AuditLog
from core.services.audit import (
    audit_record,
    export_audit_logs_csv,
    query_audit_logs,
    validate_hash_chain,
)
from core.services.audit_page import STATUSES, by_day, in_words, moment_of, status_in_words
from core.services.days_said import day
from core.services.rbac import ROLE_SUPER_ADMIN
from core.sidebar_context import get_sidebar_context

#: The page reads the newest so many records, and shows so many of them at a time.
NEWEST = (200, 500, 1000, 2000, 5000)
ON_A_PAGE = (25, 50, 100, 250)

#: So many of the oldest records are checked for their chain.
CHECKED = 2000


def _safe_int(value: str | None, default: int) -> int:
    try:
        return int(value) if value else default
    except (ValueError, TypeError):
        return default


def _text(request: HttpRequest, name: str) -> str:
    return (request.GET.get(name) or "").strip()


def _asked(request: HttpRequest) -> dict[str, Any]:
    """The filters of the address, as ``query_audit_logs`` takes them."""
    return {
        "action": _text(request, "action") or None,
        "actor_username": _text(request, "user") or None,
        "status": _text(request, "status") or None,
        "from_utc": _text(request, "from") or None,
        "to_utc": _text(request, "to") or None,
    }


def _excel_csv_response(filename: str, content: str) -> HttpResponse:
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("\ufeff")
    response.write(content)
    return response


# ── the page ─────────────────────────────────────────────────────


class _Address:
    """What the address of the page asks for, and the same list with something changed."""

    #: What goes without saying.
    USUAL = {"limit": "200", "size": "50", "view": "table", "page": "1"}

    def __init__(self, request: HttpRequest) -> None:
        self.filters = {
            name: _text(request, name) for name in ("user", "action", "status", "from", "to")
        }
        self.limit = max(1, min(_safe_int(request.GET.get("limit"), NEWEST[0]), NEWEST[-1]))
        size = _safe_int(request.GET.get("size"), 50)
        self.size = size if size in ON_A_PAGE else 50
        self.view = "timeline" if request.GET.get("view") == "timeline" else "table"
        self.page = max(1, _safe_int(request.GET.get("page"), 1))

    def link(self, **changes: Any) -> str:
        """Another choice begins at the first page, unless it names one."""
        said = {**self.filters, "limit": self.limit, "size": self.size, "view": self.view}
        words = {name: str(value) for name, value in {**said, **changes}.items()}
        return "?" + urlencode(
            {name: one for name, one in words.items() if one and one != self.USUAL.get(name)}
        )


def _numbers(page: int, pages: int) -> list[int]:
    """The first page, this one and the last; 0 stands for the ones left out between them."""
    said: list[int] = []
    for one in sorted({1, page, pages}):
        if said and one - said[-1] > 1:
            said.append(0)
        said.append(one)
    return said


def _choices(at: _Address, arabic: bool) -> dict[str, Any]:
    """What the fields offer, and what is set in them. An address may name what none offers."""
    chosen = at.filters
    actions = set(AuditLog.objects.order_by().values_list("action", flat=True).distinct())
    statuses = {**STATUSES, **({chosen["status"]: None} if chosen["status"] else {})}
    return {
        "actions": sorted({*actions, chosen["action"]} - {""}),
        "statuses": [(one, status_in_words(one, arabic=arabic)) for one in statuses],
        "newest": [(one, f"{one:,}") for one in sorted({*NEWEST, at.limit})],
        "sizes": ON_A_PAGE,
    }


def _time_said(value: str, arabic: bool) -> str:
    when = moment_of(value)
    return f"{day(when.date(), 'ar' if arabic else 'en')} {when:%H:%M}" if when else value


def _chain_said(chain: dict[str, Any], at: _Address) -> dict[str, Any]:
    wrong = list(dict.fromkeys(chain.get("invalid_ids", [])))
    return {
        **chain,
        "checked": f"{chain['checked']:,}",
        "part": chain["checked"] >= CHECKED,
        "wrong": [{"id": one, "link": at.link(record=one)} for one in wrong[:10]],
        "more": len(wrong) > 10,
    }


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def audit_explorer_page(request: HttpRequest) -> HttpResponse:
    """The newest records as a table or day by day, and with ``?record=`` one of them: its own
    page, or with ``?beside`` the part of it that stands beside the list."""
    arabic = (getattr(request, "LANGUAGE_CODE", "") or "").startswith("ar")
    at = _Address(request)
    if number := _safe_int(request.GET.get("record"), 0):
        return _one_record(request, number, back=at.link(page=at.page), arabic=arabic)
    try:
        rows = query_audit_logs(**_asked(request), limit=at.limit)
        chain = validate_hash_chain(limit=CHECKED)
        choices = _choices(at, arabic)
    except OperationalError:
        rows = []
        chain = {"ok": False, "checked": 0, "error": "audit table missing"}
        choices = {}

    pages = max(1, -(-len(rows) // at.size))
    page = min(at.page, pages)
    first = (page - 1) * at.size
    shown = [
        {**in_words(row, arabic=arabic), "link": at.link(record=row["id"], page=page)}
        for row in rows[first : first + at.size]
    ]
    numbers = _numbers(page, pages) if pages > 1 else []
    return render(
        request,
        "core/audit_explorer.html",
        {
            **get_sidebar_context(request),
            **choices,
            "days": by_day(shown),
            "view": at.view,
            "views": {one: at.link(view=one, page=page) for one in ("table", "timeline")},
            "filters": {**at.filters, "limit": at.limit, "size": at.size},
            "narrowed": any(at.filters.values()),
            "clear": at.link(**dict.fromkeys(at.filters, "")),
            "times": [
                {"name": name, "said": _time_said(said, arabic), "link": at.link(**{name: ""})}
                for name, said in at.filters.items()
                if said and name in ("from", "to")
            ],
            "export": urlencode(
                {name: one for name, one in {**at.filters, "limit": at.limit}.items() if one}
            ),
            "found": {
                "first": f"{first + 1:,}",
                "last": f"{first + len(shown):,}",
                "all": f"{len(rows):,}",
                "one": len(rows) == 1,
                "newest": len(rows) >= at.limit,
            },
            "pages": [
                {"number": one, "link": at.link(page=one), "current": one == page}
                for one in numbers
            ],
            "previous": at.link(page=page - 1) if page > 1 else "",
            "following": at.link(page=page + 1) if page < pages else "",
            "chain": _chain_said(chain, at),
        },
    )


def _one_record(request: HttpRequest, number: int, *, back: str, arabic: bool) -> HttpResponse:
    found = audit_record(number)
    if found is None:
        raise Http404
    beside = bool(request.GET.get("beside"))
    context = {"record": in_words(found, arabic=arabic), "back": back, "beside": beside}
    if beside:
        return render(request, "core/partials/audit_record.html", context)
    return render(request, "core/audit_record.html", {**get_sidebar_context(request), **context})


# ── the records as data ──────────────────────────────────────────


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def audit_explorer_api(request: HttpRequest) -> JsonResponse:
    limit = _safe_int(request.GET.get("limit"), 200)
    try:
        rows = query_audit_logs(**_asked(request), limit=limit)
        chain = validate_hash_chain(limit=CHECKED)
    except OperationalError:
        rows = []
        chain = {"ok": False, "checked": 0, "error": "audit table missing"}
    return JsonResponse({"count": len(rows), "items": rows, "chain": chain})


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def audit_export_csv_view(request: HttpRequest) -> HttpResponse:
    limit = _safe_int(request.GET.get("limit"), 2000)
    try:
        csv_text = export_audit_logs_csv(query_audit_logs(**_asked(request), limit=limit))
    except OperationalError:
        csv_text = "id,ts_utc,actor_username,actor_role,action,status,endpoint,method,error_text\n"
    return _excel_csv_response("audit_explorer.csv", csv_text)
