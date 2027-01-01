"""A person's roles in words, and the page they start on."""

from __future__ import annotations

from django.conf import settings

from core.models import RoleArea
from core.services.access import catalogue as can
from core.services.access.catalogue import OWN_STUDENTS_ROLES, ROLE_TEXT
from core.services.access.refusals import describe
from core.services.access.resolver import ANY_PROGRAMME, SIDES, Access, Grant

#: The first of these the person may open is their home page.
_HOMES = (
    (can.STUDENTS_VIEW, "dashboard"),
    (can.TIMETABLE_VIEW, "timetable_workspace_page"),
    (can.EXAMS_VIEW, "exam_timetable_page"),
    (can.TRAINING_VIEW, "training_letters"),
)


def home_of(access: Access) -> str:
    """The address name of the page a member of staff starts on."""
    # The page of the letters is there only while the site has student services.
    homes = _HOMES if settings.EXTENSIONS_ENABLED else _HOMES[:-1]
    return next((page for ability, page in homes if access.has(ability)), "profile_page")


def role_name(role: str, *, arabic: bool = False) -> str:
    """The role in words. One that this version does not know, as after a way back to it, has
    only the name it is stored by."""
    text = ROLE_TEXT.get(role)
    if text is None:
        stored = role.replace("_", " ")
        return f"دور من إصدار أحدث: {stored}" if arabic else f"Role of a newer version: {stored}"
    return text.name_ar if arabic else text.name


_SIDES = {"M": (" (men)", " (الطلاب)"), "F": (" (women)", " (الطالبات)")}


def place_in_words(kind: str, code: str, side: str, *, name: str = "", arabic: bool = False) -> str:
    """``CS department (men)``, with its ``name`` ``Computer Science (men)``; ``Whole college``."""
    if kind == RoleArea.Kind.COLLEGE:
        where = "الكلية كاملة" if arabic else "Whole college"
    elif kind == RoleArea.Kind.DEPARTMENT:
        where = name or (f"قسم {code}" if arabic else f"{code} department")
    else:
        where = f"برنامج {code}" if arabic else f"{code} programme"
    return where + _SIDES.get(side, ("", ""))[int(arabic)]


def role_for(access: Access, ability: str) -> str:
    """The role somebody uses ``ability`` in: the first of theirs that has it."""
    return next((grant.role for grant in access.grants if ability in grant.abilities), "")


def _where(grant: Grant, arabic: bool) -> str:
    sides = SIDES if grant.everything else grant.college_sides
    if grant.everything or grant.college_sides or grant.pairs:
        whole = {(ANY_PROGRAMME, side) for side in sides}
        # A side held for the whole college says nothing more programme by programme.
        rest = {pair for pair in grant.pairs if pair[1] not in sides}
        return describe(whole | rest, arabic=arabic)
    if grant.role in OWN_STUDENTS_ROLES:
        return "طلابه" if arabic else "own students"
    # A department whose programmes all went elsewhere.
    return "لا برامج" if arabic else "no programme"


def role_list(access: Access, *, arabic: bool = False) -> list[dict[str, str]]:
    """The person's roles for "My roles", each with where it works."""
    return [
        {"name": role_name(grant.role, arabic=arabic), "where": _where(grant, arabic)}
        for grant in access.grants
    ]


def roles_in_words(access: Access, *, arabic: bool = False) -> str:
    """``Head of department: CS and CS2 (men); Advisor: own students``."""
    parts = [f"{one['name']}: {one['where']}" for one in role_list(access, arabic=arabic)]
    return ("؛ " if arabic else "; ").join(parts)
