"""The people screens: the list of accounts, one account's roles, and one person's names.

They work while the roles decide (``ACCESS_ROLES_ENABLED``); otherwise the older user
page stays. Every change goes through ``core.services.access.writer``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import wraps
from typing import Any

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBase, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core.authz import role_required
from core.models import AcademicAdvisor, Person, Student, UserScope
from core.services import people_names, people_repair
from core.services.access import people, writer
from core.services.access.refusals import in_language, is_arabic
from core.services.access.resolver import enabled
from core.services.access.writer import AreaSpec, RoleChangeRefused, RoleSpec
from core.services.audit import audit_actor, audited_transaction
from core.services.password_limits import admit, password_was_right, refusal_text
from core.services.rbac import ROLE_SUPER_ADMIN
from core.sidebar_context import get_sidebar_context
from core.utils import parse_json_body

PEOPLE_PER_PAGE = 30
_MOST_FOUND = 20
_MOST_ROLES, _MOST_AREAS, _MOST_NAMES = 20, 100, 200
_WHERE = (people_repair.GOES, people_repair.STAYS, people_repair.BOTH)
_MOST_ID = 2**63 - 1
View = Callable[..., HttpResponseBase]


class _Bad(Exception):
    """A request the page never sends: answered with 400."""


def _people_only(view: View) -> View:
    """For the superuser, and only while the roles decide."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if not enabled():
            if request.method in {"GET", "HEAD"}:
                return redirect("user_management_page")
            return JsonResponse({"error": "The new roles are not in use yet."}, status=409)
        if not all(0 < kwargs.get(name, 1) <= _MOST_ID for name in ("user_id", "person_id")):
            raise Http404
        return view(request, *args, **kwargs)

    return role_required(ROLE_SUPER_ADMIN)(never_cache(wrapper))


def _refused(request: HttpRequest, exc: RoleChangeRefused) -> JsonResponse:
    text = in_language(request, (exc.text, exc.text_ar))
    return JsonResponse({"error": text, "code": exc.code, "role": exc.role}, status=exc.status)


def _bad(request: HttpRequest, en: str, ar: str, code: str = "INVALID") -> JsonResponse:
    return JsonResponse({"error": in_language(request, (en, ar)), "code": code}, status=400)


def _answers(view: View) -> View:
    """A change of the page: refusals of the writer in the reader's language."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        payload, error = parse_json_body(request)
        if error:
            return error
        try:
            return view(request, payload, *args, **kwargs)
        except RoleChangeRefused as exc:
            return _refused(request, exc)
        except _Bad:
            return _bad(request, "The request is not complete.", "الطلب غير مكتمل.")

    return _people_only(require_POST(wrapper))


def _actor(request: HttpRequest) -> writer.Actor:
    username, role = audit_actor(request)
    return writer.Actor(request.user.pk, username, role, request.path, str(request.method))


# ── Reading what the page sends ──────────────────────────────────


@dataclass(frozen=True)
class _Wanted:
    specs: tuple[RoleSpec, ...]
    #: The advisor whose account this is, chosen for one of nobody; "" for none.
    advisor_id: str


def _text(value: object, most: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > most or "\x00" in value:
        raise _Bad
    return value.strip()


def _number(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 < value <= _MOST_ID:
        raise _Bad
    return value


def _day(value: object) -> date | None:
    text = _text(value, 10)
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise _Bad from exc


def _list(value: object, most: int) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > most:
        raise _Bad
    if not all(isinstance(one, dict) for one in value):
        raise _Bad
    return value


def _wanted(payload: dict[str, Any]) -> _Wanted:
    specs = tuple(
        RoleSpec(
            role=_text(one.get("role"), 24),
            areas=tuple(
                AreaSpec(
                    _text(area.get("kind"), 12),
                    _text(area.get("code"), 32),
                    _text(area.get("side"), 1),
                )
                for area in _list(one.get("areas", []), _MOST_AREAS)
            ),
            ends_on=_day(one.get("ends_on")),
            note=_text(one.get("note"), 200),
        )
        for one in _list(payload.get("roles"), _MOST_ROLES)
    )
    return _Wanted(specs, _text(payload.get("advisor_id"), 64))


def _not_to_choose(request: HttpRequest, user_id: int, chosen: str) -> JsonResponse | None:
    """The refusal of an advisor who is not on the page's list. An account that has its advisor
    keeps them, so what is chosen for it counts for nothing (``writer.set_roles``)."""
    if not chosen or UserScope.objects.filter(user_id=user_id).exclude(advisor_id="").exists():
        return None
    if people.without_their_account(user_id).filter(advisor_id=chosen).exists():
        return None
    return _bad(
        request, "Choose an advisor from the list.", "اختر مرشدًا من القائمة.", "ADVISOR_UNKNOWN"
    )


def _own_password(
    request: HttpRequest, payload: dict[str, Any]
) -> tuple[bool, HttpResponse | None]:
    """Whether the superuser has just entered their own password, or the refusal.

    Asked for only where a superuser's account changes (``PASSWORD_NEEDED``).
    """
    password = payload.get("password")
    if not password:
        return False, None
    if not isinstance(password, str) or len(password) > 4096:
        raise _Bad
    user = request.user
    assert isinstance(user, User)
    admission = admit(request, user.get_username())
    if admission.wait:
        text = refusal_text(request, admission)
        return False, JsonResponse({"error": text, "code": "PASSWORD_WAIT"}, status=429)
    if not (admission.is_for(user) and user.check_password(password)):
        wrong = ("This is not your password.", "كلمة المرور هذه ليست كلمة مرورك.")
        return False, _bad(request, *wrong, code="PASSWORD_WRONG")
    password_was_right(admission)
    return True, None


# ── The list ─────────────────────────────────────────────────────


def _lists(wanted: people.Filters, shown: int, *, arabic: bool) -> list[dict[str, Any]]:
    """The lists of the page, each with how many it has of what is looked for."""
    found = []
    for state, en, ar in people.LISTS:
        if state == wanted.listed:
            count = shown
        elif state == people.WITHOUT_ACCOUNT:
            count = people.without_account(wanted.text).count()
        else:
            count = people.accounts(people.Filters(text=wanted.text, state=state)).count()
        query = people.Filters(text=wanted.text, state=state).query()
        found.append({"key": state, "name": ar if arabic else en, "count": count, "query": query})
    return found


def people_page(request: HttpRequest) -> HttpResponse:
    """Every staff account with its roles. ``user_management_page`` answers with it."""
    arabic = is_arabic(request)
    wanted = people.Filters.of(request.GET)
    persons = wanted.state == people.WITHOUT_ACCOUNT
    rows = people.without_account(wanted.text) if persons else people.accounts(wanted)
    page = Paginator(rows, PEOPLE_PER_PAGE).get_page(request.GET.get("page"))
    line = people.people_lines if persons else people.lines
    sides = (("", "All", "الكل"), ("M", "Men", "الطلاب"), ("F", "Women", "الطالبات"))
    return render(
        request,
        "core/people.html",
        {
            **get_sidebar_context(request),
            "people": line(list(page.object_list), arabic=arabic),
            "lists": _lists(wanted, page.paginator.count, arabic=arabic),
            "page": page,
            "query": wanted.query(),
            "whole": people.Filters(state=wanted.listed).query(),
            "wanted": wanted,
            "roles": people.role_choices(arabic=arabic),
            "departments": people.places_to_choose(arabic=arabic)["departments"],
            "sides": [
                {"side": side, "name": ar if arabic else en, "query": wanted.query(side=side)}
                for side, en, ar in sides
            ],
            "states": [(value, ar if arabic else en) for value, en, ar in people.STATES],
        },
    )


@_answers
def person_create(request: HttpRequest, payload: dict[str, Any]) -> HttpResponse:
    username = _text(payload.get("username"), 150)
    password = payload.get("first_password")
    if not username or not isinstance(password, str) or not password:
        return _bad(
            request,
            "Enter a username and a first password.",
            "أدخل اسم المستخدم وكلمة المرور الأولى.",
        )
    try:
        UnicodeUsernameValidator()(username)
    except ValidationError:
        return _bad(
            request,
            "A username has letters, digits and the signs @ . + - _ only.",
            "يتكون اسم المستخدم من أحرف وأرقام والعلامات @ . + - _ فقط.",
            "USERNAME",
        )
    # A student signs in by their number, so no staff account may carry one.
    if username.isdecimal() and Student.objects.filter(student_id=int(username[:18])).exists():
        return _bad(
            request,
            "This username is a student's number. Choose another one.",
            "اسم المستخدم هذا رقم طالب. اختر اسمًا آخر.",
            "USERNAME",
        )
    weak = _weak(request, password, User(username=username))
    if weak:
        return weak
    name = people_names.clean_name(_text(payload.get("name"), 200))
    try:
        with audited_transaction():  # the account and whose it is, or neither
            user_id = _new_account(
                request, username, password, name, _text(payload.get("person"), 20)
            )
    except people_names.NameAsked as asked:
        text = in_language(request, asked.text)
        body = {"error": text, "code": asked.code, "question": asked.question()}
        return JsonResponse(body, status=409)
    return JsonResponse({"ok": True, "url": reverse("person_page", args=[user_id])})


def _new_account(request: HttpRequest, username: str, password: str, name: str, answer: str) -> int:
    """The account, and with a name the person it belongs to and their advisor record."""
    if not name:
        return writer.create_account(_actor(request), username, password)
    by = request.user.get_username()
    person = people_names.typed(name, people_names.ACCOUNT, source="account", by=by, answer=answer)
    user_id = writer.create_account(_actor(request), username, password)
    person.user_id = user_id
    person.save(update_fields=["user"])
    record = AcademicAdvisor.objects.filter(person=person).first()
    if record is not None:
        writer.link_advisor(_actor(request), user_id, record.advisor_id)
    return user_id


def _weak(request: HttpRequest, password: str, user: User) -> JsonResponse | None:
    try:
        validate_password(password, user)
    except ValidationError as exc:
        text = " ".join(exc.messages)
        return JsonResponse({"error": text, "code": "PASSWORD_WEAK"}, status=400)
    return None


# ── One person ───────────────────────────────────────────────────


@_people_only
@require_GET
def person_page(request: HttpRequest, user_id: int) -> HttpResponse:
    """One account on its own page, or with ``?beside`` the part of it that stands beside the list."""
    beside = "beside" in request.GET
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        raise Http404
    arabic = is_arabic(request)
    scope = UserScope.objects.filter(user_id=user_id).first() or UserScope(user_id=user_id)
    student = writer.is_student(user, scope)
    held = () if student else writer.held_by(user)
    link = (scope.advisor_id or "").strip()
    named = Person.objects.filter(user_id=user_id).first()
    name = (
        (named.name if named else "")
        or people.advisor_names([link]).get(link, "")
        or user.get_full_name()
    )
    records = people.records([named.pk], arabic=arabic).get(named.pk, []) if named else []
    can = people.what_they_can_do(people.access_of_specs(held, link), arabic=arabic)
    closed = [thing["name"] for thing in can if not (thing["edit"] or thing["view"])]
    editor = {
        "name": name or user.username,
        "version": scope.access_version,
        "held": people.as_payload(held),
        "advisor": people.advisor_of(link, arabic=arabic),
        "roles": people.role_choices(arabic=arabic),
        **people.places_to_choose(arabic=arabic),
        "advisors": []
        if student or link
        else [
            {"id": one.advisor_id, "name": one.full_name, "department": one.department}
            for one in people.without_their_account(user_id)
        ],
        "username": user.username,
        "own": user.pk == request.user.pk,
        "superuser": any(spec.role == writer.Role.SUPERUSER for spec in held),
        "active": user.is_active,
        "urls": {
            name: reverse(f"person_{name}", args=[user_id])
            for name in ("preview", "save", "set_password", "set_active", "delete")
        },
    }
    return render(
        request,
        "core/partials/person_beside.html" if beside else "core/person.html",
        {
            **get_sidebar_context(request),
            "person": user,
            "person_name": name,
            "teaches": [one["places"][0] for one in records if one["kind"] == people_names.TEACHER],
            "is_student_account": student,
            "is_own_account": user.pk == request.user.pk,
            "waits_for_password": scope.password_change_required,
            "editor": editor,
            "can": can,
            "closed": ("، " if arabic else ", ").join(closed),
            "history": [] if student or beside else people.history(user_id, arabic=arabic),
            "names_of": named,
        },
    )


@_answers
def person_preview(request: HttpRequest, payload: dict[str, Any], user_id: int) -> HttpResponse:
    """What the roles on the screen would allow, and what a save would change."""
    wanted = _wanted(payload)
    refusal = _not_to_choose(request, user_id, wanted.advisor_id)
    if refusal:
        return refusal
    checked = writer.review(user_id, wanted.specs, advisor_id=wanted.advisor_id)
    arabic = is_arabic(request)
    was, link = checked.advisor
    access = people.access_of_specs(checked.after, link)
    return JsonResponse(
        {
            "ok": True,
            "can": people.what_they_can_do(access, arabic=arabic),
            "changes": people.changes(checked, arabic=arabic),
            "advisor": people.advisor_names([link]).get(link, link) if link != was else "",
            "needs_password": checked.needs_password,
            "warnings": _warnings(request, user_id, checked),
        }
    )


def _warnings(request: HttpRequest, user_id: int, checked: writer.Review) -> list[str]:
    roles = {spec.role for spec in checked.after}
    was, link = checked.advisor
    found = []
    if not roles:
        found.append(
            (
                "Without a role this person can sign in but open nothing.",
                "من دون دور يستطيع هذا الشخص الدخول لكنه لا يفتح أي صفحة.",
            )
        )
    if link != was:
        found.append(
            (
                "Check the name: once it is saved, it cannot be changed here.",
                "تحقق من الاسم: لا يمكن تغييره من هنا بعد الحفظ.",
            )
        )
    if writer.Role.ADVISOR in roles:
        others = ", ".join(people.also_linked(link, user_id))
        if not link:
            found.append(
                (
                    "No advisor is chosen, so the Advisor role shows no students.",
                    "لم يُختر مرشد، لذلك لا يعرض دور المرشد أي طالب.",
                )
            )
        elif others:
            found.append(
                (
                    f"The same advisor is also linked to: {others}.",
                    f"المرشد نفسه مرتبط أيضًا بالحساب: {others}.",
                )
            )
    if user_id == request.user.pk and writer.Role.SUPERUSER not in roles:
        found.append(
            (
                "You end your own superuser role: you will not be able to open this page again.",
                "أنت تنهي دور مدير النظام عن نفسك، ولن تستطيع فتح هذه الصفحة بعد ذلك.",
            )
        )
    return [in_language(request, text) for text in found]


@_answers
def person_save(request: HttpRequest, payload: dict[str, Any], user_id: int) -> HttpResponse:
    version = payload.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise _Bad
    wanted = _wanted(payload)
    unknown = _not_to_choose(request, user_id, wanted.advisor_id)
    if unknown:
        return unknown
    confirmed, refusal = _own_password(request, payload)
    if refusal:
        return refusal
    writer.set_roles(
        _actor(request),
        user_id,
        wanted.specs,
        expected_version=version,
        advisor_id=wanted.advisor_id,
        confirmed=confirmed,
    )
    own = user_id == request.user.pk
    still = any(spec.role == writer.Role.SUPERUSER for spec in wanted.specs)
    return JsonResponse(
        {
            "ok": True,
            "url": reverse("profile_page")
            if own and not still
            else reverse("person_page", args=[user_id]),
        }
    )


@_answers
def person_set_password(
    request: HttpRequest, payload: dict[str, Any], user_id: int
) -> HttpResponse:
    password = payload.get("first_password")
    if not isinstance(password, str) or not password:
        return _bad(request, "Enter a first password.", "أدخل كلمة المرور الأولى.")
    user = User.objects.filter(pk=user_id).first() or User()
    weak = _weak(request, password, user)
    if weak:
        return weak
    confirmed, refusal = _own_password(request, payload)
    if refusal:
        return refusal
    writer.set_first_password(_actor(request), user_id, password, confirmed=confirmed)
    return JsonResponse({"ok": True})


@_answers
def person_set_active(request: HttpRequest, payload: dict[str, Any], user_id: int) -> HttpResponse:
    active = payload.get("active")
    if not isinstance(active, bool):
        raise _Bad
    confirmed, refusal = _own_password(request, payload)
    if refusal:
        return refusal
    writer.set_active(_actor(request), user_id, active, confirmed=confirmed)
    return JsonResponse({"ok": True})


@_answers
def person_delete(request: HttpRequest, payload: dict[str, Any], user_id: int) -> HttpResponse:
    username = User.objects.filter(pk=user_id).values_list("username", flat=True).first()
    # The page asks for the name, so that nobody deletes the wrong account.
    if username is not None and payload.get("username") != username:
        return _bad(
            request,
            "The username does not match, so nothing was deleted.",
            "اسم المستخدم غير مطابق، فلم يُحذف شيء.",
            "NAME_MISMATCH",
        )
    confirmed, refusal = _own_password(request, payload)
    if refusal:
        return refusal
    writer.delete_account(_actor(request), user_id, confirmed=confirmed)
    return JsonResponse({"ok": True, "url": reverse("user_management_page")})


# ── One person's names, and the two repairs ──────────────────────


def _person_or_404(person_id: int) -> Person:
    person = Person.objects.filter(pk=person_id).first()
    if person is None:
        raise Http404
    return person


@_people_only
@require_GET
def person_names(request: HttpRequest, person_id: int) -> HttpResponse:
    person = _person_or_404(person_id)
    arabic = is_arabic(request)
    records = people.records([person_id], arabic=arabic).get(person_id, [])
    username = people.username_of(person)
    whole = {one["kind"]: f"{one['name']} ({one['places'][0]})" for one in records}
    whole[people_names.ACCOUNT] = f"{'حساب' if arabic else 'Account'} {username}"
    parted = people_repair.parts(person)
    alike = Person.objects.filter(pk__in=people_names.alike(person)).order_by("name", "pk")
    made = request.GET.get("made", "")
    made_id = int(made) if made.isdecimal() and len(made) < 20 else 0
    return render(
        request,
        "core/person_names.html",
        {
            **get_sidebar_context(request),
            "person": person,
            "username": username,
            "records": records,
            "names": people.names_of(person, arabic=arabic),
            "parts": [{"part": one, "words": whole[one]} for one in parted],
            "joined": request.GET.get("done") == "same",
            "made": Person.objects.filter(pk=made_id).first(),
            "page_data": {
                "alike": people.who_they_are(alike[:_MOST_FOUND], arabic=arabic),
                "begins": {one: people_repair.begins(person, one) for one in parted},
                "urls": {
                    "search": reverse("person_search", args=[person_id]),
                    "same": reverse("person_same", args=[person_id]),
                    "apart": reverse("person_apart", args=[person_id]),
                },
            },
        },
    )


@_answers
def person_search(request: HttpRequest, payload: dict[str, Any], person_id: int) -> HttpResponse:
    """The other entries that a text finds: by name, by username or by advisor number."""
    text = _text(payload.get("text"), 100)
    found = Q(pk__in=people_names.called(text))
    if text:
        found |= Q(user__username__icontains=text) | Q(advisor__advisor_id=text)
    others = Person.objects.filter(found).exclude(pk=person_id).order_by("name", "pk")
    rows = list(others[: _MOST_FOUND + 1])
    return JsonResponse(
        {
            "ok": True,
            "people": people.who_they_are(rows[:_MOST_FOUND], arabic=is_arabic(request)),
            "more": len(rows) > _MOST_FOUND,
        }
    )


def _told(request: HttpRequest, told: people_repair.Outcome) -> JsonResponse:
    return JsonResponse(
        {
            "ok": True,
            "lines": [in_language(request, one) for one in told.lines],
            "warnings": [in_language(request, one) for one in told.warnings],
            "accounts": people.account_choices(told.accounts, arabic=is_arabic(request)),
            "account": told.account,
            "needs_password": told.needs_password,
            "seen": told.seen,
        }
    )


@_answers
def person_same(request: HttpRequest, payload: dict[str, Any], person_id: int) -> HttpResponse:
    """Another entry is this person. Without ``seen`` only what would happen."""
    account = payload.get("account")
    seen = _text(payload.get("seen"), 64) or None
    confirmed, refusal = _own_password(request, payload) if seen else (False, None)
    if refusal:
        return refusal
    told = people_repair.same(
        _actor(request),
        person_id,
        _number(payload.get("other")),
        account=None if account is None else _number(account),
        seen=seen,
        confirmed=confirmed,
    )
    if seen is None:
        return _told(request, told)
    url = reverse("person_names", args=[person_id])
    return JsonResponse({"ok": True, "url": f"{url}?done=same"})


@_answers
def person_apart(request: HttpRequest, payload: dict[str, Any], person_id: int) -> HttpResponse:
    """This entry is two people. Without ``seen`` only what would happen."""
    names = payload.get("names")
    if not isinstance(names, dict) or len(names) > _MOST_NAMES:
        raise _Bad
    if not all(one in _WHERE for one in names.values()):
        raise _Bad
    seen = _text(payload.get("seen"), 64) or None
    part = _text(payload.get("part"), 10)
    told = people_repair.apart(_actor(request), person_id, part, names, seen=seen)
    if seen is None:
        return _told(request, told)
    url = reverse("person_names", args=[person_id])
    return JsonResponse({"ok": True, "url": f"{url}?made={told.made}"})
