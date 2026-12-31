"""PostgreSQL only: two people who act on the same letter, or on the same department, at once.

A student may have the page open twice, two members of the committee may read the same request,
and a head of department may change the settings while a vice dean presses the switch. Whoever is
second waits for the first, and is then told what became of it. No letter is issued twice, no
request is sent twice, and nothing is written over.

The races are forced and proven with the feedback schema's helper: the first writer holds its
transaction until PostgreSQL shows the second blocked BY it. SQLite runs one writer at a time, so
these skip there and are required in the ``planner (PostgreSQL 16)`` job.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

import pytest
from django.db import connection

from core.models import DepartmentPaper, DepartmentSignature, OfficialLetter, ServiceRequest
from core.services.extensions import notices, signatures, switches
from core.services.extensions.base import Refused
from core.services.training import service, setup
from core.services.training.extension import TRAINING
from tests import training_kit as kit
from tests.test_timetable_feedback_postgres import _race

pytestmark = pytest.mark.django_db(transaction=True)

S = ServiceRequest.Status
SID, OTHER = 4400001, 4400002


@pytest.fixture(autouse=True)
def _postgresql_only():
    if connection.vendor == "postgresql":
        return
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
        pytest.fail(
            "PostgreSQL extension race tests were required, but Django is using "
            f"{connection.vendor!r}."
        )
    pytest.skip("Requires PostgreSQL row locks and concurrent unique-index checks.")


@pytest.fixture
def head(_postgresql_only, settings):
    settings.EXTENSIONS_ENABLED = True
    user = kit.ready()
    kit.student(SID)
    kit.student(OTHER)
    return kit.actor(user)


def racer(action: Callable[..., Any], *args: Any, **kwargs: Any) -> Callable[[], Any]:
    """``action`` as one side of a race: what it gives back, or what it was refused with."""

    def run() -> Any:
        try:
            found = action(*args, **kwargs)
        except Refused as refused:
            return ("refused", refused.code, str(refused.said.get("reference") or ""))
        return getattr(found, "reference", "") or getattr(found, "number", "") or "done"

    return run


def approving(case: ServiceRequest, actor: Any) -> Callable[[], Any]:
    return racer(
        service.approve, actor, case.reference, case.version, looked_up=False, site=kit.SITE
    )


def test_two_presses_of_approve_issue_one_letter(head):
    case = kit.send(SID)
    second = kit.actor(kit.member())
    first, then = _race(approving(case, head), approving(case, second))
    assert first == case.reference and then == ("refused", "CHANGED", "")
    letter = OfficialLetter.objects.get()
    assert letter.issued_by_username == "head"


def test_two_presses_of_send_leave_one_request(head):
    first, then = _race(racer(kit.send, SID, **kit.named()), racer(kit.send, SID, **kit.named()))
    assert then == ("refused", "SAME_LETTER", first)
    assert ServiceRequest.objects.get().reference == first


def test_two_students_at_once_get_two_numbers(head):
    first, then = _race(racer(kit.send, SID), racer(kit.send, OTHER))
    assert first != then and sorted(ServiceRequest.objects.values_list("reference", flat=True)) == [
        first,
        then,
    ]


@pytest.mark.parametrize("cancels_first", [True, False])
def test_a_request_is_cancelled_or_approved_and_never_both(head, cancels_first):
    case = kit.send(SID)
    cancel = racer(service.cancel, SID, case.reference, case.version)
    approve = approving(case, head)
    first, then = _race(*((cancel, approve) if cancels_first else (approve, cancel)))
    case.refresh_from_db()
    assert first == case.reference and then == ("refused", "CHANGED", "")
    assert case.status == (S.CANCELLED if cancels_first else S.APPROVED)
    assert OfficialLetter.objects.count() == (0 if cancels_first else 1)


def test_a_name_is_corrected_before_the_letter_or_not_at_all(head):
    case = kit.send(SID)
    correct = racer(
        service.correct, head, case.reference, case.version, {"name_ar": "سارة علي المثال"}
    )
    _first, then = _race(correct, approving(case, head))
    assert then == ("refused", "CHANGED", "") and not OfficialLetter.objects.exists()


def test_two_parts_saved_at_once_lose_neither(head):
    """Also for a department that never saved anything: its row is made by the first of them."""
    where = kit.department("CS")

    def saving(part: str, values: dict[str, Any]) -> Callable[[], Any]:
        return racer(switches.save_part, setup.KEY, where, part, lambda _kept: values, version=0)

    first, then = _race(saving("dates", {"period": "1448/3"}), saving("work", {"note": "x"}))
    assert (first, then) == ("done", ("refused", "CHANGED", ""))
    assert switches.row_of(setup.KEY, where).setup == {"dates": {"period": "1448/3"}}


def test_the_switch_and_the_settings_do_not_write_over_each_other(head):
    where = kit.department()
    version = switches.row_of(setup.KEY, where).version
    off = racer(switches.switch, head, TRAINING, where, on=False, version=version)
    save = racer(
        switches.save_part, setup.KEY, where, "work", lambda _kept: {"note": "x"}, version=version
    )
    first, then = _race(off, save)
    row = switches.row_of(setup.KEY, where)
    assert (first, then) == ("done", ("refused", "CHANGED", ""))
    assert not row.is_on and "work" not in row.setup


def test_two_threads_that_find_the_same_answer_send_one_email(head, monkeypatch):
    approving(kit.send(SID), head)()  # the notices are off here, so no thread of theirs is about
    sent: list[str] = []
    monkeypatch.setattr(notices, "send_transactional_email", lambda to, *_: sent.append(to))
    telling = lambda: notices._tell(SID)  # noqa: E731
    assert _race(telling, telling) == ("", "nothing_new") and len(sent) == 1


def test_a_department_has_one_signature_and_one_paper(head):
    where = kit.department()
    owner = kit.User.objects.get(username="head")
    first, then = _race(racer(kit.sign, owner), racer(kit.sign, owner, name="د. الثاني"))
    assert (first, then) == ("done", "done")
    assert signatures.current(where).name == "د. الثاني"
    assert DepartmentSignature.objects.filter(ended_at__isnull=True).count() == 1

    paper = racer(signatures.save_paper, head, where, kit.paper())
    assert _race(paper, paper) == ("done", "done")
    assert DepartmentPaper.objects.filter(ended_at__isnull=True).count() == 1
