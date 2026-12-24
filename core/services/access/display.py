"""A person's roles in words, and the page they start on."""

from __future__ import annotations

from core.services.access import catalogue as can
from core.services.access.catalogue import ROLE_TEXT
from core.services.access.refusals import describe
from core.services.access.resolver import ANY_PROGRAMME, SIDES, Access, Grant

#: The first of these the person may open is their home page.
_HOMES = (
    (can.STUDENTS_VIEW, "dashboard"),
    (can.TIMETABLE_VIEW, "timetable_workspace_page"),
    (can.EXAMS_VIEW, "exam_timetable_page"),
)


def home_of(access: Access) -> str:
    """The address name of the page a member of staff starts on."""
    return next((page for ability, page in _HOMES if access.has(ability)), "profile_page")


def role_name(role: str, *, arabic: bool = False) -> str:
    text = ROLE_TEXT[role]
    return text.name_ar if arabic else text.name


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
    return "طلابه" if arabic else "own students"


def roles_in_words(access: Access, *, arabic: bool = False) -> str:
    """``Head of department: CS and CS2 (men); Advisor: own students``."""
    parts = [
        f"{role_name(grant.role, arabic=arabic)}: {_where(grant, arabic)}"
        for grant in access.grants
    ]
    return ("؛ " if arabic else "; ").join(parts)
