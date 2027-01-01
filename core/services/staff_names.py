"""The staff behind an account or an advisor's number, by the name colleagues know them by.

An account often has no name on it, and an advisor is then only a number: the name the college has
for that advisor stands for both.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from core.models import UserScope
from core.services.access.people import advisor_names
from core.services.advisor_names import advisor_display_name, is_numeric_advisor_id


def names_of_advisors(ids: Iterable[object]) -> dict[str, str]:
    """Each advisor's number with their name, or with the number again where no name is on file."""
    wanted = {str(one).strip() for one in ids if str(one or "").strip()}
    on_file = advisor_names(wanted)
    return {one: advisor_display_name(on_file.get(one)) or one for one in wanted}


def names_of_accounts(users: Iterable[Any]) -> dict[Any, str]:
    """Each account with the name on it, else the name of the advisor whose number it holds, else
    its username."""
    accounts = {user.pk: user for user in users if user is not None}
    nameless = [pk for pk, user in accounts.items() if not user.get_full_name().strip()]
    numbers = {
        user_id: str(advisor or "").strip()
        for user_id, advisor in UserScope.objects.filter(user_id__in=nameless).values_list(
            "user_id", "advisor_id"
        )
    }
    known = names_of_advisors(numbers.values())
    return {
        pk: user.get_full_name().strip()
        or known.get(numbers.get(pk, ""), "")
        or str(user.get_username())
        for pk, user in accounts.items()
    }


def names_of_labels(labels: Iterable[object]) -> dict[str, str]:
    """Each label kept on a message or in a history, with the name in place of a bare number."""
    kept = {str(one).strip() for one in labels if str(one or "").strip()}
    numbers = [one for one in kept if is_numeric_advisor_id(one)]
    return {**{one: one for one in kept}, **names_of_advisors(numbers)}


__all__ = ["names_of_accounts", "names_of_advisors", "names_of_labels"]
