"""What the people screens show: the accounts and their roles, and in words what a set
of roles allows. Nothing here changes anything; ``writer`` does."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.contrib.auth.models import User
from django.db.models import Count, Exists, OuterRef, Prefetch, Q, QuerySet
from django.utils.http import urlencode

from core.models import (
    AcademicAdvisor,
    Department,
    Instructor,
    Person,
    PersonName,
    Programme,
    RoleArea,
    RoleAssignment,
    Student,
    UserScope,
)
from core.services import days_said, people_names, real_sections
from core.services.access import catalogue, writer
from core.services.access.display import place_in_words, role_name
from core.services.access.refusals import describe
from core.services.access.resolver import (
    ANY_PROGRAMME,
    SIDES,
    Access,
    Grant,
    Pair,
    access_with,
    today,
)
from core.services.access.targets import codes_of
from core.services.access.writer import RoleSpec
from core.services.rbac import ROLE_STUDENT

WITHOUT_ACCOUNT = "person"
STUDENTS = "students"
#: The lists of the page, each with the state that asks for it: (value, English, Arabic).
LISTS = (
    ("", "Accounts", "الحسابات"),
    (WITHOUT_ACCOUNT, "Without an account", "بلا حساب"),
    (STUDENTS, "Students", "الطلاب"),
)
#: What the accounts can be narrowed to: (value, English, Arabic).
STATES = (
    ("", "All", "الكل"),
    ("on", "Can sign in", "يمكنه الدخول"),
    ("off", "Off", "موقوف"),
    ("none", "No role", "بلا دور"),
    ("ended", "A role has ended", "انتهى أحد أدواره"),
    ("never", "Never signed in", "لم يدخل بعد"),
)
#: The roles in the order of the pages. One that this version does not know comes last.
_ORDER = {str(role): number for number, role in enumerate(catalogue.BUNDLES)}
_HISTORY_ROWS = 100


@dataclass(frozen=True)
class Filters:
    text: str = ""
    role: str = ""
    department: str = ""
    side: str = ""
    state: str = ""

    @classmethod
    def of(cls, query: Any) -> Filters:
        """From the page's address; anything unknown is left out."""
        side = str(query.get("side", ""))
        role = str(query.get("role", ""))
        state = str(query.get("state", ""))
        return cls(
            text=str(query.get("q", "")).replace("\x00", "").strip()[:100],
            role=role if role in catalogue.BUNDLES else "",
            department=str(query.get("department", "")).replace("\x00", "").strip()[:16],
            side=side if side in SIDES else "",
            state=state if state in {value for value, _, _ in (*LISTS, *STATES)} else "",
        )

    @property
    def listed(self) -> str:
        """Which of the lists it is."""
        return self.state if self.state in {WITHOUT_ACCOUNT, STUDENTS} else ""

    @property
    def narrowed(self) -> bool:
        """Whether anything is left out of that list."""
        return self != Filters(state=self.listed)

    def query(self, **changes: str) -> str:
        """The address of the list with these filters, or with ``changes`` of them."""
        now = {
            "q": self.text,
            "role": self.role,
            "department": self.department,
            "side": self.side,
            "state": self.state,
        }
        return urlencode({name: value for name, value in {**now, **changes}.items() if value})


# ── The list ─────────────────────────────────────────────────────


def _is_student() -> Q:
    return Q(userscope__student_id__isnull=False) | Q(
        pk__in=User.objects.filter(groups__name=ROLE_STUDENT).values("pk")
    )


def _live() -> Q:
    return Q(ends_on__isnull=True) | Q(ends_on__gte=today())


def _works_in(department: str, side: str) -> Exists:
    """The roles that work in this department and on this side."""
    areas = RoleArea.objects.filter(assignment=OuterRef("pk"))
    if department:
        areas = areas.filter(
            Q(kind=RoleArea.Kind.COLLEGE)
            | Q(department__code=department)
            | Q(programme__department__code=department)
        )
    if side:
        areas = areas.filter(side__in=(RoleArea.Side.BOTH, side))
    return Exists(areas)


def _advisors_of(department: str) -> list[str]:
    """The advisor records of this department: an advisor's role has no area."""
    codes = set(
        Programme.objects.filter(department__code=department).values_list("code", flat=True)
    )
    rows = AcademicAdvisor.objects.values_list("advisor_id", "department")
    return [advisor_id for advisor_id, text in rows if codes_of(text) & codes]


def accounts(wanted: Filters) -> QuerySet[User]:
    """The accounts the filters leave, by username. Role, department and side are asked
    of one role together: "exam committee in CS for men"."""
    users = User.objects.order_by("username")
    if wanted.state == STUDENTS:
        users = users.filter(_is_student())
    else:
        users = users.exclude(_is_student())
    current = RoleAssignment.objects.filter(user=OuterRef("pk"), ended_at__isnull=True)
    if wanted.state in {"on", "off"}:
        users = users.filter(is_active=wanted.state == "on")
    elif wanted.state == "none":
        users = users.filter(~Exists(current.filter(_live())), is_superuser=False)
    elif wanted.state == "ended":
        users = users.filter(Exists(current.filter(ends_on__lt=today())))
    elif wanted.state == "never":
        users = users.filter(last_login__isnull=True)
    if wanted.text:
        named = AcademicAdvisor.objects.filter(
            Q(full_name__icontains=wanted.text) | Q(email__icontains=wanted.text)
        ).values_list("advisor_id", flat=True)
        users = users.filter(
            Q(username__icontains=wanted.text)
            | Q(first_name__icontains=wanted.text)
            | Q(last_name__icontains=wanted.text)
            | Q(email__icontains=wanted.text)
            | Q(userscope__advisor_id__in=[one for one in named if one])
            | Q(pk__in=_called(wanted.text).filter(user__isnull=False).values("user_id"))
        )
    if wanted.role or wanted.department or wanted.side:
        users = users.filter(_with_role(wanted, current.filter(_live())))
    return users


def _called(text: str) -> QuerySet[Person]:
    """The people with this text in any spelling of their name."""
    spelt = PersonName.objects.filter(spelling__icontains=text).values("person_id")
    return Person.objects.filter(Q(pk__in=spelt) | Q(name_en__icontains=text))


def without_account(text: str = "") -> QuerySet[Person]:
    """The people on the list who cannot sign in, by name."""
    people = _called(text) if text else Person.objects.all()
    return people.filter(user__isnull=True).order_by("name", "pk")


def people_lines(people: Sequence[Person], *, arabic: bool) -> list[dict[str, Any]]:
    """``lines`` for people without an account."""
    details = records([one.pk for one in people], arabic=arabic)
    return [
        {
            "id": None,
            "person": one.pk,
            "username": "",
            "name": one.name,
            "details": details.get(one.pk, []),
        }
        for one in people
    ]


def _advises(advisor_id: str, students: int, *, arabic: bool) -> dict[str, Any]:
    words = f"الطلاب: {students}" if arabic else f"{students} student{'s'[: students != 1]}"
    name = f"مرشد رقم {advisor_id}" if arabic else f"Advisor no. {advisor_id}"
    return {"kind": people_names.ADVISOR, "number": advisor_id, "name": name, "places": [words]}


def advisor_of(advisor_id: str, *, arabic: bool) -> dict[str, Any] | None:
    """The advisor an account is, in words, or None where it is nobody's."""
    if not advisor_id:
        return None
    students = Student.objects.filter(advisor_id=advisor_id).count()
    return _advises(advisor_id, students, arabic=arabic)


def records(person_ids: Sequence[int], *, arabic: bool) -> dict[int, list[dict[str, Any]]]:
    """What each person is here besides an account: an advisor, a teacher."""
    found: dict[int, list[dict[str, Any]]] = {}
    advisors = list(AcademicAdvisor.objects.filter(person_id__in=person_ids))
    advised = Student.objects.filter(advisor_id__in=[row.advisor_id for row in advisors])
    counts = dict(advised.values_list("advisor_id").annotate(Count("pk")))
    for row in advisors:
        assert row.person_id is not None  # they were found by it
        students = counts.get(row.advisor_id, 0)
        found.setdefault(row.person_id, []).append(
            _advises(row.advisor_id, students, arabic=arabic)
        )
    now = real_sections.running()
    teachers = Instructor.objects.filter(person_id__in=person_ids).annotate(
        real=Count(
            "section_links", filter=Q(section_links__in=real_sections.teachers_of_term(*now))
        )
    )
    for one in teachers:
        assert one.person_id is not None
        words = f"الشعب: {one.real}" if arabic else f"{one.real} section{'s'[: one.real != 1]}"
        name = "أستاذ مقرر" if arabic else "Teacher"
        found.setdefault(one.person_id, []).append(
            {"kind": people_names.TEACHER, "name": name, "places": [words]}
        )
    return found


def _with_role(wanted: Filters, current: QuerySet[RoleAssignment]) -> Q:
    if wanted.role:
        current = current.filter(role=wanted.role)
    emergency = Q(is_superuser=True) if wanted.role in catalogue.COLLEGE_ROLES else Q(pk__in=[])
    if not (wanted.department or wanted.side):
        return Q(Exists(current)) | emergency
    found = Q(Exists(current.filter(_works_in(wanted.department, wanted.side))))
    if wanted.department and not wanted.side:
        own = current.filter(role__in=catalogue.OWN_STUDENTS_ROLES)
        found |= Q(Exists(own), userscope__advisor_id__in=_advisors_of(wanted.department))
    return found


def _areas() -> Prefetch:
    return Prefetch("areas", RoleArea.objects.select_related("department", "programme"))


def _place(area: RoleArea, *, arabic: bool) -> str:
    """A place where a role works, a department by its name."""
    column = "name_ar" if arabic else "name"
    return place_in_words(
        area.kind,
        getattr(area.department or area.programme, "code", ""),
        area.side,
        name=getattr(area.department, column, ""),
        arabic=arabic,
    )


def _role_line(row: RoleAssignment, *, arabic: bool) -> dict[str, Any]:
    return {
        "role": row.role,
        "name": role_name(row.role, arabic=arabic),
        "places": sorted(_place(area, arabic=arabic) for area in row.areas.all()),
        "until": row.ends_on,
        "ended": row.ends_on is not None and row.ends_on < today(),
    }


def advisor_names(ids: Iterable[str]) -> dict[str, str]:
    wanted = {one for one in ids if one}
    rows = AcademicAdvisor.objects.filter(advisor_id__in=wanted)
    return dict(rows.values_list("advisor_id", "full_name"))


def _more(
    roles: list[dict[str, Any]], details: list[dict[str, Any]], number: str
) -> list[dict[str, Any]]:
    """``details`` without what a role says already: the role Advisor works with the students of
    the advisor the account is, so they stand as its place."""
    left = []
    for one in details:
        role = next((row for row in roles if row["role"] in catalogue.OWN_STUDENTS_ROLES), None)
        if role is None or one.get("number") != number or not number:
            left.append(one)
        else:
            role["places"] = one["places"]
    return left


def lines(users: Sequence[User], *, arabic: bool) -> list[dict[str, Any]]:
    """One line of the list for each of ``users``."""
    ids = [user.pk for user in users]
    scopes = {row.user_id: row for row in UserScope.objects.filter(user_id__in=ids)}
    names = advisor_names(row.advisor_id for row in scopes.values())
    person_of = {one.user_id: one for one in Person.objects.filter(user_id__in=ids)}
    details = records([one.pk for one in person_of.values()], arabic=arabic)
    held: dict[int, list[dict[str, Any]]] = {}
    rows = RoleAssignment.objects.filter(user_id__in=ids, ended_at__isnull=True)
    last = len(_ORDER)
    for row in sorted(rows.prefetch_related(_areas()), key=lambda one: _ORDER.get(one.role, last)):
        held.setdefault(row.user_id, []).append(_role_line(row, arabic=arabic))
    superuser = str(catalogue.Role.SUPERUSER)
    found = []
    for user in users:
        scope = scopes.get(user.pk)
        person = person_of.get(user.pk)
        roles = held.get(user.pk, [])
        number = scope.advisor_id if scope else ""
        more = _more(roles, details.get(person.pk, []) if person else [], number)
        if user.is_superuser and all(one["role"] != superuser for one in roles):
            name = role_name(superuser, arabic=arabic)
            roles = [*roles, {"role": superuser, "name": name, "places": []}]
        found.append(
            {
                "id": user.pk,
                "username": user.username,
                "name": (person.name if person else "")
                or names.get(number, "")
                or user.get_full_name(),
                "roles": roles,
                "details": more,
                "active": user.is_active,
                "waits": bool(scope and scope.password_change_required),
                "last_login": user.last_login,
            }
        )
    return found


# ── One person ───────────────────────────────────────────────────


def places_to_choose(*, arabic: bool) -> dict[str, list[dict[str, str]]]:
    """The departments and programmes a role can be given for."""

    def shown(row: Programme) -> dict[str, str]:
        name = row.name_ar if arabic else row.name
        return {"code": row.code, "name": name if row.code in name else f"{name} ({row.code})"}

    departments = Department.objects.filter(is_active=True)
    return {
        "departments": [
            {"code": row.code, "name": row.name_ar if arabic else row.name} for row in departments
        ],
        "programmes": [shown(row) for row in Programme.objects.filter(is_active=True)],
    }


def role_choices(*, arabic: bool) -> list[dict[str, str]]:
    """The roles in the order of the page, and what else each one asks for. While the site has no
    student services, their roles are there only if somebody holds one."""
    left_out: frozenset[str] = frozenset()
    if not settings.EXTENSIONS_ENABLED:
        held = RoleAssignment.objects.filter(
            role__in=catalogue.SERVICE_ROLES, ended_at__isnull=True
        )
        left_out = catalogue.SERVICE_ROLES - set(held.values_list("role", flat=True))
    found = []
    for role in catalogue.BUNDLES:
        if role in left_out:
            continue
        text = catalogue.ROLE_TEXT[role]
        if role in catalogue.AREA_ROLES:
            asks = "areas"
        else:
            asks = "advisor" if role in catalogue.OWN_STUDENTS_ROLES else ""
        found.append(
            {
                "role": str(role),
                "name": text.name_ar if arabic else text.name,
                "about": text.about_ar if arabic else text.about,
                "asks": asks,
            }
        )
    return found


def without_their_account(user_id: int) -> QuerySet[AcademicAdvisor]:
    """The advisors whose account this one may be: those who have none."""
    theirs = Q(person__user__isnull=True) | Q(person__user=user_id)
    return AcademicAdvisor.objects.filter(theirs).order_by("full_name", "advisor_id")


def as_payload(specs: Iterable[RoleSpec]) -> list[dict[str, Any]]:
    """The roles in the shape the page edits and sends back."""
    return [
        {
            "role": str(spec.role),
            "areas": [
                {"kind": str(area.kind), "code": area.code, "side": str(area.side)}
                for area in spec.areas
            ],
            "ends_on": spec.ends_on.isoformat() if spec.ends_on else "",
            "note": spec.note,
        }
        for spec in specs
    ]


def access_of_specs(specs: Iterable[RoleSpec], advisor_id: str = "") -> Access:
    """What an account with exactly these roles may do today."""
    of_department: dict[str, list[str]] = {}
    for code, department in Programme.objects.values_list("code", "department__code"):
        of_department.setdefault(department, []).append(code)
    rows: list[tuple] = []
    for spec in specs:
        rows.append((spec.role, spec.ends_on, None, None, None, None, None))
        for area in spec.areas:
            head = (spec.role, spec.ends_on, None, area.kind, area.side)
            if area.kind == RoleArea.Kind.DEPARTMENT:
                rows += [(*head, None, code) for code in of_department.get(area.code, [])]
            else:
                rows.append((*head, area.code or None, None))
    return access_with(rows, advisor_id)


def _area_of(grant: Grant, *, both_sides: bool = False) -> set[Pair]:
    sides = SIDES if grant.everything else grant.college_sides
    if both_sides:
        codes = {code for code, _ in grant.pairs}
        whole = {
            code for code in codes if all((code, s) in grant.pairs or s in sides for s in SIDES)
        }
        found = {(code, side) for code in whole for side in SIDES}
        return found | ({(ANY_PROGRAMME, side) for side in SIDES} if sides == SIDES else set())
    return {(ANY_PROGRAMME, side) for side in sides} | set(grant.pairs)


def _without(pairs: set[Pair], taken: set[Pair]) -> set[Pair]:
    """``pairs`` that ``taken`` does not say already."""
    whole = {side for code, side in taken if code == ANY_PROGRAMME}
    return {pair for pair in pairs if pair not in taken and pair[1] not in whole}


def _shorter(pairs: set[Pair]) -> set[Pair]:
    whole = {pair for pair in pairs if pair[0] == ANY_PROGRAMME}
    return whole | _without(pairs, whole)


def what_they_can_do(access: Access, *, arabic: bool) -> list[dict[str, str]]:
    """One line for each thing of the system: where the person changes it and where they
    only look. Made from the same roles and rules the checks use."""
    own_words = "طلابه" if arabic else "own students"
    found = []
    for thing in catalogue.THINGS:
        if thing.key in catalogue.SERVICE_THINGS and not settings.EXTENSIONS_ENABLED:
            continue
        areas: dict[str, set[Pair]] = {"edit": set(), "view": set()}
        own = {"edit": False, "view": False}
        for level, ability in (("edit", thing.edit), ("view", thing.view)):
            for grant in access.with_ability(ability) if ability else ():
                if level == "view" and thing.seen_whole:
                    areas[level] |= {(ANY_PROGRAMME, side) for side in SIDES}
                else:
                    areas[level] |= _area_of(grant, both_sides=thing.both_sides and level == "edit")
                    own[level] |= str(grant.role) in catalogue.OWN_STUDENTS_ROLES
        edit = _shorter(areas["edit"])
        view = _shorter(_without(areas["view"], edit))
        words = {}
        for level, pairs in (("edit", edit), ("view", view)):
            parts = [describe(pairs, arabic=arabic)] if pairs else []
            if own[level] and not (level == "view" and own["edit"]):
                parts.insert(0, own_words)
            words[level] = ("، " if arabic else ", ").join(parts)
        found.append({"key": thing.key, "name": thing.name_ar if arabic else thing.name, **words})
    return found


def _whole_words(spec: RoleSpec, *, names: Mapping[str, str] | None = None, arabic: bool) -> str:
    """Where, and until when. With the ``names`` of the departments as a screen says it."""
    places = [
        place_in_words(
            area.kind, area.code, area.side, name=(names or {}).get(area.code, ""), arabic=arabic
        )
        for area in spec.areas
    ]
    text = ("، " if arabic else ", ").join(places)
    if spec.ends_on:
        day = spec.ends_on.isoformat()
        if names is not None:
            day = days_said.day(spec.ends_on, "ar" if arabic else "en")
        until = f"حتى {day}" if arabic else f"until {day}"
        text = f"{text}{('، ' if arabic else ', ') if text else ''}{until}"
    return text


def spec_words(spec: RoleSpec, *, arabic: bool) -> str:
    """``Head of department: CS department, until 2027-01-31``."""
    name, where = role_name(spec.role, arabic=arabic), _whole_words(spec, arabic=arabic)
    return f"{name}: {where}" if where else name


def changes(checked: writer.Review, *, arabic: bool) -> list[dict[str, str]]:
    """What a review says for each role: given, ended or changed, before and after."""
    before = {spec.role: spec for spec in checked.before}
    after = {spec.role: spec for spec in checked.after}
    names = dict(Department.objects.values_list("code", "name_ar" if arabic else "name"))
    found = []
    for role in catalogue.BUNDLES:
        old, new = before.get(role), after.get(role)
        if old == new:
            continue
        kind = "given" if old is None else "ended" if new is None else "changed"
        found.append(
            {
                "kind": kind,
                "role": role_name(role, arabic=arabic),
                "before": _whole_words(old, names=names, arabic=arabic) if old else "",
                "after": _whole_words(new, names=names, arabic=arabic) if new else "",
            }
        )
    return found


def history(user_id: int, *, arabic: bool) -> list[dict[str, Any]]:
    """Every role this account holds or held, the latest first."""
    rows = (
        RoleAssignment.objects.filter(user_id=user_id)
        .prefetch_related(_areas())
        .order_by("-granted_at", "-pk")[:_HISTORY_ROWS]
    )
    return [
        {
            **_role_line(row, arabic=arabic),
            "given_at": row.granted_at,
            "given_by": row.granted_by_username,
            "ended_at": row.ended_at,
            "ended_by": row.ended_by_username,
            "note": row.note,
        }
        for row in rows
    ]


#: Where a name came from: (English, Arabic).
_FROM = {
    people_names.PORTAL: ("Student portal", "بوابة الطلاب"),
    people_names.ADVISOR_SCREEN: ("Advisor Admin", "إدارة المرشدين"),
    people_names.TEACHER_SCREEN: ("Instructors", "هيئة التدريس"),
    people_names.ACCOUNT: ("New account", "حساب جديد"),
    "college_page": ("College page", "صفحة الكلية"),
    "teacher_import": ("File of teachers", "ملف الأساتذة"),
    "apart": ("People and roles", "الحسابات والأدوار"),
}


def names_of(person: Person, *, arabic: bool) -> list[dict[str, Any]]:
    """Every name this person is known by, the oldest first."""
    return [
        {
            "key": one.key,
            "name": one.spelling,
            "from": _FROM.get(one.source, (one.source, one.source))[int(arabic)],
            "by": one.confirmed_by,
            "since": one.confirmed_at,
        }
        for one in person.names.order_by("pk")
    ]


def username_of(person: Person) -> str:
    if person.user_id is None:
        return ""
    users = User.objects.filter(pk=person.user_id)
    return users.values_list("username", flat=True).first() or ""


def who_they_are(
    people: Sequence[Person] | QuerySet[Person], *, arabic: bool
) -> list[dict[str, Any]]:
    """People to choose from, each with what they are here."""
    found = records([one.pk for one in people], arabic=arabic)
    account = "حساب" if arabic else "Account"
    return [
        {
            "id": one.pk,
            "name": one.name,
            "is": [
                *(f"{row['name']} ({row['places'][0]})" for row in found.get(one.pk, [])),
                *([f"{account} {username_of(one)}"] if one.user_id else []),
            ],
        }
        for one in people
    ]


def account_choices(user_ids: Iterable[int], *, arabic: bool) -> list[dict[str, Any]]:
    """Accounts to choose from, each with its roles and whether it is off."""
    users = User.objects.in_bulk(list(user_ids))
    off = "موقوف" if arabic else "switched off"
    return [
        {
            "id": user.pk,
            "username": user.username,
            "is": [
                *(spec_words(spec, arabic=arabic) for spec in writer.held_by(user)),
                *([] if user.is_active else [off]),
            ],
        }
        for user in users.values()
    ]


def also_linked(advisor_id: str, user_id: int) -> list[str]:
    """The other accounts linked to the same advisor record."""
    if not advisor_id:
        return []
    rows = UserScope.objects.filter(advisor_id=advisor_id).exclude(user_id=user_id)
    return sorted(rows.values_list("user__username", flat=True))
