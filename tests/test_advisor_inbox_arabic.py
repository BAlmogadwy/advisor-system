"""The escalated cases in Arabic, and the same pages in English.

The labels come from one closed vocabulary (`advisor_inbox_copy`): every code
the models can store has an English entry, the model's own label with "advisor"
as the site spells it, and an Arabic entry, so no model label leaks into an
Arabic page. A code added to the models without a copy entry fails here.
"""

from __future__ import annotations

import json
import re

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.urls import reverse

from core.models import (
    AdvisorConversation,
    AdvisorEscalation,
    AdvisorEscalationEvent,
    AdvisorMessage,
    FinalDisposition,
    Student,
)
from core.services import advisor_inbox_copy as copy
from core.services.advisor_outcome import ReasonCode
from core.services.rbac import ROLE_ADVISOR, ensure_role_groups, set_user_scope

pytestmark = pytest.mark.django_db

STUDENT = 9502001

#: Page words that must not survive into the Arabic pages.
INBOX_ENGLISH = (
    "Escalated cases",
    "Questions the virtual advisor could not safely resolve",
    ">Mine<",
    ">Filters<",
    ">Why<",
    ">Programme<",
    ">Any<",
    ">Apply<",
    ">Reference<",
    ">Question<",
    ">With<",
    "The chosen case",
    "No cases match these filters.",
    "No case has been escalated to you yet.",
    "Clear the filters",
)
CASE_ENGLISH = (
    "Back to the cases",
    ">With: <",
    "Nobody yet",
    "Assign to me",
    "Mark ",
    "It cannot be opened again",
    "Student question",
    "Their note",
    "The virtual advisor’s answer",
    "Sources shown with that answer",
    "Why it was escalated",
    "Sent to a person because",
    "The answer itself",
    "What limited it",
    "Recorded as missing",
    "Generated summary",
    "Internal note",
    "the student never sees this",
    "Add note",
    "Reply to the student",
    "shown in their conversation",
    "Save reply",
    ">History<",
    "edition <bdi>",
    "page <bdi>",
)


def _adviser() -> User:
    ensure_role_groups()
    user = User.objects.create_user("adv-ar", password="x")
    user.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(user.id, advisor_id="A1", departments="")
    return user


def _case(*, status: str = AdvisorEscalation.Status.OPEN) -> AdvisorEscalation:
    Student.objects.update_or_create(
        student_id=STUDENT,
        defaults={"name": "S-AR", "program": "CS", "advisor_id": "A1"},
    )
    conversation = AdvisorConversation.objects.create(student_id=STUDENT)
    asked = AdvisorMessage.objects.create(
        conversation=conversation, role=AdvisorMessage.ROLE_STUDENT, content="سؤال"
    )
    answered = AdvisorMessage.objects.create(
        conversation=conversation,
        role=AdvisorMessage.ROLE_ASSISTANT,
        in_reply_to=asked,
        content="جواب",
        final_disposition=FinalDisposition.ABSTAIN,
        reason_codes=[ReasonCode.PROHIBITED_FOR_DECISION],
    )
    case = AdvisorEscalation.objects.create(
        conversation=conversation,
        source_message=answered,
        student_id=STUDENT,
        reason_code=ReasonCode.PROHIBITED_FOR_DECISION,
        status=status,
        student_note="ملاحظة",
        generated_summary="ملخص",
        evidence_snapshot={
            "question": "سؤال",
            "assistant_answer": "جواب",
            "final_disposition": FinalDisposition.ABSTAIN,
            "reason_codes": [
                ReasonCode.PROHIBITED_FOR_DECISION,
                ReasonCode.STUDENT_DATA_MISSING,
            ],
            "citations": [
                {
                    "document_title": "الدليل",
                    "edition": "1447",
                    "page": "24",
                    "policy_id": "TU.WITHDRAWAL.MAXIMUM",
                }
            ],
            "missing_information": [{"code": "GPA", "label_ar": "المعدل"}],
        },
    )
    AdvisorEscalationEvent.objects.create(
        escalation=case,
        actor_label="A1",
        kind=AdvisorEscalationEvent.Kind.STATUS_CHANGED,
        from_status=AdvisorEscalation.Status.OPEN,
        to_status=AdvisorEscalation.Status.ASSIGNED,
    )
    return case


def _client(client, language: str):
    client.force_login(_adviser())
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
    return client


# ── the vocabulary ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("table", "choices"),
    [
        (copy.STATUS, AdvisorEscalation.Status.choices),
        (copy.REASON, AdvisorEscalation.Reason.choices),
        (copy.EVENT, AdvisorEscalationEvent.Kind.choices),
        (copy.DISPOSITION, FinalDisposition.choices),
    ],
    ids=["status", "reason", "event", "disposition"],
)
def test_every_code_has_both_languages_and_english_is_the_model_label(table, choices):
    assert set(table) == {value for value, _label in choices}
    for value, label in choices:
        english, arabic = table[value]
        assert english == label.replace("adviser", "advisor"), value
        assert arabic.strip(), value
        assert not any("a" <= ch.lower() <= "z" for ch in arabic), (value, arabic)


def test_every_reason_has_few_words_for_the_list_and_no_two_are_alike():
    """One line under the state of a case, and a choice in the filter: the whole sentence
    stands on the case."""
    assert set(copy.REASON_SHORT) == set(copy.REASON)
    for place, latin in ((0, True), (1, False)):
        said = [pair[place] for pair in copy.REASON_SHORT.values()]
        assert len(set(said)) == len(said)
        for words in said:
            assert 0 < len(words) <= 32, words
            assert any("a" <= ch.lower() <= "z" for ch in words) is latin, words
    assert copy.reason_short("", "en") == "" and copy.reason_short("NEW", "ar") == "NEW"


def test_every_limit_of_an_answer_has_both_languages():
    """All the codes that the runtime may record, not only those that open a case: two of
    them reached the page as SEMANTIC_PLAN_INCOMPLETE and CAPABILITY_UNSUPPORTED."""
    assert set(copy.LIMIT) == ReasonCode.ALL
    for code, (english, arabic) in copy.LIMIT.items():
        assert english.strip() and english.isascii(), code
        assert arabic.strip() and not any("a" <= ch.lower() <= "z" for ch in arabic), code


def test_every_message_has_both_languages_with_the_same_placeholders():
    import string

    fields = string.Formatter()
    for key, (english, arabic) in copy.MESSAGES.items():
        assert english.strip() and arabic.strip(), key
        names_en = {f for _t, f, _s, _c in fields.parse(english) if f}
        names_ar = {f for _t, f, _s, _c in fields.parse(arabic) if f}
        assert names_en == names_ar, key


def test_an_unknown_code_falls_back_to_itself():
    assert copy.status_label("NOT_A_CODE", "ar") == "NOT_A_CODE"
    assert copy.reason_label("", "en") == ""


# ── the pages in Arabic ──────────────────────────────────────────


def test_the_arabic_inbox_shows_arabic_labels(client):
    _case()
    page = _client(client, "ar").get(reverse("advisor_inbox")).content.decode()

    assert "الحالات المحالة" in page
    for value, _label in AdvisorEscalation.Status.choices:
        assert copy.status_label(value, "ar") in page
    for value, _label in AdvisorEscalation.Reason.choices:
        assert copy.reason_short(value, "ar") in page
        assert copy.reason_short(value, "en") not in page
    for english in INBOX_ENGLISH:
        assert english not in page, english


def test_the_arabic_empty_inbox_says_so_in_arabic(client):
    arabic = _client(client, "ar")
    # Nothing passed to this person yet: said so, not blamed on filters.
    page = arabic.get(reverse("advisor_inbox")).content.decode()
    assert "لم تُحَل إليك أي حالة بعد." in page
    assert "لا توجد حالات تطابق عوامل التصفية هذه." not in page
    # Filters that leave nothing: said so, with a way to clear them.
    filtered = arabic.get(reverse("advisor_inbox"), {"status": "CLOSED"}).content.decode()
    assert "لا توجد حالات تطابق عوامل التصفية هذه." in filtered
    assert re.search(
        f'<a class="[^"]*" href="{reverse("advisor_inbox")}">مسح عوامل التصفية</a>', filtered
    )
    for english in INBOX_ENGLISH:
        assert english not in page and english not in filtered, english


def test_the_arabic_case_page_shows_arabic_labels(client):
    case = _case()
    page = _client(client, "ar").get(reverse("advisor_inbox_case", args=[case.reference]))
    body = page.content.decode()

    assert page.status_code == 200
    assert copy.status_label("OPEN", "ar") in body
    assert copy.reason_label("PROHIBITED_FOR_DECISION", "ar") in body
    assert copy.disposition_label("ABSTAIN", "ar") in body
    assert copy.event_label("STATUS_CHANGED", "ar") in body
    assert copy.event_label("VIEWED", "ar") in body
    assert "مفتوحة ← مُسندة" in body
    # Every move the case may make, as a button carrying its code and Arabic words.
    assert 'data-ai-status="ASSIGNED"' in body
    assert "تغيير الحالة إلى: مُسندة" in body
    assert "لا تظهر للطالب أبدًا" in body
    assert "يظهر في محادثة الطالب" in body
    for english in CASE_ENGLISH:
        assert english not in body, english
    for _value, label in AdvisorEscalationEvent.Kind.choices:
        assert f">{label}<" not in body, label


@pytest.mark.parametrize("language", ["en", "ar"])
def test_no_code_is_printed_where_a_word_belongs(client, language):
    case = _case()
    case.evidence_snapshot["reason_codes"] = sorted(ReasonCode.ALL)
    case.status = AdvisorEscalation.Status.ASSIGNED
    case.save()
    page = _client(client, language).get(reverse("advisor_inbox_case", args=[case.reference]))
    shown = re.sub(r"<[^>]+>", " ", page.content.decode().split('id="ai-actions"', 1)[1])
    for code in ReasonCode.ALL:
        assert code not in shown, code
        assert copy.limit_label(code, language) in shown, code
    for code in ("ABSTAIN", "ASSIGNED", "needs_information", "NEEDS_INFORMATION"):
        assert code not in shown, code
    if language == "en":
        assert "Mark needs information" in shown


def test_a_case_that_is_mine_offers_no_button_to_take_it(client):
    """And whoever has no advisor number cannot take one: the button only refused them."""
    take = 'data-ai-action="assign_to_me"'
    case = _case()
    page = reverse("advisor_inbox_case", args=[case.reference])
    assert take in _client(client, "en").get(page).content.decode()
    done = client.post(
        reverse("advisor_inbox_case_action", args=[case.reference]),
        data=json.dumps({"action": "assign_to_me"}),
        content_type="application/json",
    )
    assert done.status_code == 200
    mine = client.get(page).content.decode()
    assert take not in mine and 'data-ai-action="add_note"' in mine

    AdvisorEscalation.objects.update(assigned_adviser_id="A2")
    assert take in client.get(page).content.decode(), "a colleague's case can be taken over"
    client.force_login(User.objects.create_superuser("no-number", password="x"))
    assert take not in client.get(page).content.decode()


def test_an_arabic_refusal_is_in_arabic(client):
    case = _case(status=AdvisorEscalation.Status.ASSIGNED)
    response = _client(client, "ar").post(
        reverse("advisor_inbox_case_action", args=[case.reference]),
        data=json.dumps({"action": "set_status", "status": "RESOLVED"}),
        content_type="application/json",
    )
    assert response.status_code == 409
    assert response.json()["error"] == copy.message("reply_before_resolving", "ar")


def test_an_arabic_illegal_move_names_both_states_in_arabic(client):
    case = _case(status=AdvisorEscalation.Status.CLOSED)
    response = _client(client, "ar").post(
        reverse("advisor_inbox_case_action", args=[case.reference]),
        data=json.dumps({"action": "set_status", "status": "OPEN"}),
        content_type="application/json",
    )
    assert response.status_code == 409
    assert response.json()["error"] == "لا يمكن تغيير الحالة من «مغلقة» إلى «مفتوحة»."


# ── the pages in English ─────────────────────────────────────────


def test_the_english_inbox_shows_english_labels(client):
    _case()
    english_client = _client(client, "en")
    page = english_client.get(reverse("advisor_inbox")).content.decode()
    empty = english_client.get(reverse("advisor_inbox"), {"status": "CLOSED"}).content.decode()

    assert "No cases match these filters." in empty
    assert re.search(
        f'<a class="[^"]*" href="{reverse("advisor_inbox")}">Clear the filters</a>', empty
    )
    for english in INBOX_ENGLISH:
        # The empty-list sentences show only on an empty list.
        if english not in (
            "No cases match these filters.",
            "No case has been escalated to you yet.",
            "Clear the filters",
        ):
            assert english in page, english
    for _value, label in AdvisorEscalation.Status.choices:
        assert f'>{label}<span class="ux-tab-count">' in page, label
    for value, _label in AdvisorEscalation.Reason.choices:
        assert f">{copy.reason_short(value, 'en')}</option>" in page, value
    assert "الحالات المحالة" not in page
    assert "مفتوحة" not in page


def test_an_empty_english_inbox_says_nothing_has_been_escalated_yet(client):
    # With no filter on, an empty list is not "no cases match these filters".
    english = _client(client, "en")
    page = english.get(reverse("advisor_inbox")).content.decode()
    assert "No case has been escalated to you yet." in page
    assert "No cases match these filters." not in page and "Clear the filters" not in page
    # "Mine" is a filter too.
    mine = english.get(reverse("advisor_inbox"), {"mine": "1"}).content.decode()
    assert "No cases match these filters." in mine


def test_the_english_case_page_shows_english_labels(client):
    case = _case()
    body = (
        _client(client, "en")
        .get(reverse("advisor_inbox_case", args=[case.reference]))
        .content.decode()
    )

    for english in CASE_ENGLISH:
        assert english in body, english
    assert "Mark assigned" in body
    assert "edition <bdi>1447</bdi></span>, <span>page <bdi>24</bdi>" in body
    assert "<dd>Declined to answer</dd>" in body
    # Why it came to a person is said once, and beside it only what that does not say already.
    assert body.count("The regulation reserves this decision to a person") == 1
    assert "<dd><span>Required student facts were unavailable</span></dd>" in body
    assert "Open → Assigned" in body
    assert "Status changed" in body
    assert "Opened by an advisor" in body
    assert "dviser" not in re.sub(r"<[^>]+>", " ", body.split("<main", 1)[1])
    assert "تغيير الحالة" not in body
    assert "سبب الإحالة" not in body


def test_an_english_refusal_is_the_services_own_sentence(client):
    case = _case(status=AdvisorEscalation.Status.CLOSED)
    response = _client(client, "en").post(
        reverse("advisor_inbox_case_action", args=[case.reference]),
        data=json.dumps({"action": "set_status", "status": "OPEN"}),
        content_type="application/json",
    )
    assert response.json()["error"] == "A CLOSED case cannot become OPEN."
