"""Training letters from the first request to the withdrawn letter, without a page."""

from __future__ import annotations

import io
import json
from datetime import date, timedelta

import pypdf
import pytest
from django.utils import timezone

from core.models import (
    OfficialLetter,
    ServiceRequest,
    ServiceRequestEvent,
    Student,
    StudentArabicName,
    StudentCourse,
)
from core.services.access.catalogue import Role
from core.services.extensions import letters, requests, signatures, switches
from core.services.extensions.base import Refused
from core.services.training import paper, rules, service, setup
from core.services.training.extension import TRAINING, missing
from tests import access_kit
from tests import training_kit as kit

pytestmark = pytest.mark.django_db

S = ServiceRequest.Status
Desk = ServiceRequest.Desk
Asks = ServiceRequest.Asks


@pytest.fixture(autouse=True)
def _site(settings):
    settings.EXTENSIONS_ENABLED = True
    settings.ACCESS_ROLES_ENABLED = True


def refused(call, *args, **options) -> Refused:
    with pytest.raises(Refused) as caught:
        call(*args, **options)
    return caught.value


def fields(call, *args, **options) -> dict:
    found = refused(call, *args, **options)
    assert found.code == "CHECK_FIELDS"
    return dict(found.said["fields"])


# ── The switch ──────────────────────────────────────────────────


def test_a_department_is_on_only_when_nothing_is_missing():
    kit.plans()
    head, where = kit.head(), kit.department()
    assert [one.part for one in missing(where)] == ["dates", "rules", "text", "signature"]
    for part, typed in (("dates", kit.dates()), ("rules", kit.rules()), ("text", kit.text())):
        row = switches.row_of(setup.KEY, where)
        found = refused(
            switches.switch, kit.actor(head), TRAINING, where, on=True, version=row.version
        )
        assert found.code == "NOT_READY"
        kit.save(part, typed)
    kit.sign(head)
    assert missing(where) == []
    row = switches.row_of(setup.KEY, where)
    row = switches.switch(kit.actor(head), TRAINING, where, on=True, version=row.version)
    assert row.is_on and row.switched_by_username == "head"
    assert [one.extension for one in switches.on_in("ai ")] == ["training"]
    assert switches.on_in("CS") == []


def test_an_old_page_does_not_switch():
    head = kit.ready()
    where = kit.department()
    row = switches.row_of(setup.KEY, where)
    kit.save("work", {"note": "x"})
    found = refused(
        switches.switch, kit.actor(head), TRAINING, where, on=False, version=row.version
    )
    assert found.code == "CHANGED"


def test_the_site_switch_is_over_every_department(settings):
    kit.ready()
    kit.student()
    settings.EXTENSIONS_ENABLED = False
    assert switches.on_in("AI") == []
    assert refused(kit.send).code == "NOT_OFFERED"


# ── Sending ─────────────────────────────────────────────────────


def test_a_letter_to_anybody_goes_to_the_committee():
    kit.ready()
    kit.student()
    case = kit.send(**kit.form(name_ar="  سارة   أحمد\u200f المثال "))
    assert (case.status, case.waits_on, case.asks) == (S.WAITING, Desk.COMMITTEE, "")
    assert case.asked == {"name_ar": kit.NAME_AR, "to": "anybody", "organisation": ""}
    assert case.subject == "إلى من يهمه الأمر"
    assert (case.programme, case.side, case.department.code) == ("AI", "F", "AIDS")
    assert case.reference.startswith(f"TRN-{kit.day().year}-")
    assert case.facts["conditions"] == [
        {"key": "hours", "state": "met", "have": 108, "need": 100, "course": ""}
    ]
    assert not StudentArabicName.objects.exists(), "nobody has read the name yet"


def test_a_named_organisation_keeps_its_name_and_its_day():
    kit.ready()
    kit.student()
    case = kit.send(**kit.named("  شركة   المثال ", due_on=kit.day(4).isoformat()))
    assert case.subject == "شركة المثال" and case.due_on == kit.day(4)


def test_every_wrong_field_is_named_at_once():
    kit.ready()
    kit.student()
    typed = {"name_ar": "Sara", "to": "named", "organisation": " ... ", "due_on": "2020-01-01"}
    assert fields(kit.send, **typed) == {
        "name_ar": "NAME_NOT_ARABIC",
        "organisation": "NEEDED",
        "due_on": "DAY_PAST",
    }
    assert fields(kit.send, name_ar="سارة", to="") == {"name_ar": "NAME_TOO_SHORT", "to": "NEEDED"}
    assert not ServiceRequest.objects.exists()


def test_outside_the_dates_nothing_is_sent():
    kit.ready()
    kit.student()
    kit.save("dates", kit.dates(opens_on=kit.day(3).isoformat()))
    assert service.place_of_student(4400001).window() == service.NOT_YET
    assert refused(kit.send).code == "LETTERS_CLOSED"
    kit.save("dates", kit.dates(closes_on=kit.day(-1).isoformat()))
    assert service.place_of_student(4400001).window() == service.CLOSED
    assert refused(kit.send).code == "LETTERS_CLOSED"


def test_a_programme_that_does_not_take_part_is_not_offered():
    kit.ready()
    kit.student(4400002, "AI2")
    assert refused(kit.send, 4400002).code == "NOT_OFFERED"
    kit.student(4400003, "CS")
    assert refused(kit.send, 4400003).code == "NOT_OFFERED"
    assert refused(kit.send, 999).code == "NOT_OFFERED"


def test_the_same_letter_is_asked_for_once():
    kit.ready()
    kit.student()
    first = kit.send(**kit.named("شركة المثال"))
    again = refused(kit.send, **kit.named("شركة  المثال"))
    assert (again.code, again.said["reference"]) == ("SAME_LETTER", first.reference)
    service.cancel(4400001, first.reference, first.version)
    assert kit.send(**kit.named("شركة المثال")).status == S.WAITING


# ── Conditions ──────────────────────────────────────────────────


def terms(monkeypatch, year: str, term: str) -> None:
    from core.services import real_sections

    monkeypatch.setattr(real_sections, "running", lambda: real_sections.Term(year, term))


def period_year() -> int:
    return setup.year_of(kit.dates()["period"])


def test_what_the_terms_before_the_summer_can_bring_stops_nobody(monkeypatch):
    kit.ready()
    year = period_year()
    kit.student(earned=70, registered=14)
    terms(monkeypatch, str(year), "1")
    assert kit.send().facts["conditions"][0] | {"need": 0} == {
        "key": "hours",
        "state": "soon",
        "have": 84,
        "need": 0,
        "course": "",
    }


def test_missing_hours_need_a_reason_and_go_where_they_belong(monkeypatch):
    kit.ready()
    terms(monkeypatch, str(period_year()), "2")
    kit.student(earned=70, registered=14)
    assert fields(kit.send) == {"asks": "NEEDED", "reason": "NEEDED"}
    assert fields(kit.send, **kit.form(asks=Asks.CORRECTION, reason="قصير")) == {
        "reason": "SAY_MORE"
    }
    portal = kit.send(**kit.form(asks=Asks.CORRECTION, reason="البوابة تعرض 101 ساعة"))
    assert (portal.asks, portal.waits_on) == (Asks.CORRECTION, Desk.COMMITTEE)
    wish = kit.send(**kit.named(asks=Asks.EXCEPTION, reason="أحتاج إلى التدريب هذا الصيف"))
    assert (wish.asks, wish.waits_on) == (Asks.EXCEPTION, Desk.HEAD)


def test_a_course_of_the_plan_is_a_condition(monkeypatch):
    kit.ready()
    terms(monkeypatch, str(period_year()), "2")
    kit.student(4400005, "DS")
    place = service.place_of_student(4400005)
    assert [(one.key, one.state) for one in service.standing_of(place).conditions] == [
        ("hours", "met"),
        ("course", "missing"),
    ]
    kit.student(4400006, "DS", studying=("DS331",))
    assert service.standing_of(service.place_of_student(4400006)).is_met


def test_somebody_who_passed_the_course_can_only_ask_for_an_exception():
    kit.ready()
    kit.student(passed=("AI490",))
    typed = kit.form(asks=Asks.CORRECTION, reason="أود التدريب مرة أخرى")
    assert fields(kit.send, **typed) == {"asks": "NEEDED"}
    assert kit.send(**{**typed, "asks": Asks.EXCEPTION}).waits_on == Desk.HEAD


def test_five_letters_and_no_more_without_an_exception():
    kit.ready()
    kit.student()
    for number in range(5):
        kit.send(**kit.named(f"جهة {number}"))
    assert fields(kit.send, **kit.named("جهة أخرى")) == {"asks": "NEEDED", "reason": "NEEDED"}
    more = kit.named("جهة أخرى", asks=Asks.EXCEPTION, reason="رفضت الجهات السابقة")
    assert kit.send(**more).waits_on == Desk.HEAD


def test_an_exception_that_is_not_needed_is_not_kept():
    kit.ready()
    kit.student()
    case = kit.send(**kit.form(asks=Asks.EXCEPTION, reason="بلا سبب واضح"))
    assert (case.asks, case.reason, case.waits_on) == ("", "", Desk.COMMITTEE)


# ── The answer ──────────────────────────────────────────────────


def approve(user, case, *, looked_up=False):
    return service.approve(
        kit.actor(user), case.reference, case.version, looked_up=looked_up, site=kit.SITE
    )


def test_one_press_issues_the_letter():
    kit.ready()
    kit.student()
    member = kit.member()
    case = kit.send(**kit.named())
    letter = approve(member, case)
    case.refresh_from_db()
    assert (case.status, case.waits_on, case.handled_by_username) == (S.APPROVED, "", "member")
    assert case.told_at and requests.unseen(4400001).count() == 1
    assert letter.number == case.reference and bytes(letter.file.content).startswith(b"%PDF-")
    assert letters.find(letters.dashed(letter.check_code).lower()) == letter
    assert letters.state_of(letter) == letters.GENUINE
    assert dict(letter.content["facts"])["الرقم الجامعي"] == "4400001"
    assert StudentArabicName.objects.get().confirmed_by_username == "member"
    assert [one.kind for one in case.events.order_by("created_at", "pk")] == ["SENT", "APPROVED"]
    requests.mark_seen(4400001, "training")
    assert not requests.unseen(4400001).exists()


def test_two_people_cannot_both_answer():
    kit.ready()
    kit.student()
    member = kit.member()
    case = kit.send()
    approve(member, case)
    assert refused(approve, member, case).code == "CHANGED"
    case.refresh_from_db()
    assert refused(approve, member, case).code == "NOT_WAITING"
    assert OfficialLetter.objects.count() == 1


def test_the_committee_cannot_grant_an_exception_and_the_head_can(monkeypatch):
    head = kit.ready()
    terms(monkeypatch, str(period_year()), "2")
    kit.student(earned=60, registered=0)
    case = kit.send(**kit.form(asks=Asks.EXCEPTION, reason="أحتاج إلى التدريب هذا الصيف"))
    found = refused(approve, kit.member(), case)
    assert (found.code, found.status) == ("HEAD_DECIDES", 403)
    assert approve(head, case).request_id == case.pk


def test_the_portal_has_to_be_looked_up_first(monkeypatch):
    kit.ready()
    terms(monkeypatch, str(period_year()), "2")
    kit.student(earned=60, registered=0)
    case = kit.send(**kit.form(asks=Asks.CORRECTION, reason="البوابة تعرض 101 ساعة"))
    member = kit.member()
    assert refused(approve, member, case).code == "LOOK_UP_FIRST"
    assert approve(member, case, looked_up=True)


def test_the_conditions_are_checked_again_when_it_is_approved(monkeypatch):
    kit.ready()
    terms(monkeypatch, str(period_year()), "2")
    kit.student()
    case = kit.send()
    Student.objects.filter(student_id=4400001).update(total_earned_credits=50)
    assert refused(approve, kit.member(), case).code == "LOOK_UP_FIRST"


def test_a_change_of_programme_is_looked_up_before_the_letter_is_signed():
    """The letter names the programme that the student asked from."""
    kit.ready()
    kit.student()
    member, case = kit.member(), kit.send()
    Student.objects.filter(student_id=4400001).update(program="CS")
    assert refused(approve, member, case).code == "LOOK_UP_FIRST"
    assert approve(member, case, looked_up=True).programme == "AI"


def test_another_department_or_side_sees_nothing():
    kit.ready()
    kit.student()
    case = kit.send()
    for username, code, side in (("cs", "CS", "B"), ("men", "AIDS", "M")):
        user = kit.member(username, code, side)
        assert not requests.visible_to(kit.actor(user).access, TRAINING).exists()
        assert refused(approve, user, case).code == "NOT_FOUND"
    women = kit.member("women", side="F")
    assert requests.waiting_for(kit.actor(women).access, TRAINING) == 1
    assert approve(women, case)


def test_a_wrong_word_is_put_right_without_sending_it_back():
    kit.ready()
    kit.student()
    member = kit.member()
    case = kit.send(**kit.named("شركة المثل"))
    typed = {"name_ar": "سارة أحمد عبدالله المثال", "organisation": "شركة المثال"}
    case = service.correct(kit.actor(member), case.reference, case.version, typed)
    assert (case.subject, case.asked["name_ar"]) == ("شركة المثال", typed["name_ar"])
    event = case.events.get(kind=ServiceRequestEvent.Kind.CORRECTED)
    assert event.data["changed"]["organisation"] == ["شركة المثل", "شركة المثال"]
    letter = approve(member, case)
    assert letter.addressee == "شركة المثال"
    assert dict(letter.content["facts"])["اسم الطالبة"] == typed["name_ar"]


def test_a_reason_is_needed_and_the_other_reason_needs_words():
    kit.ready()
    kit.student()
    member = kit.actor(kit.member())
    case = kit.send()

    def back(code: str, note: str = ""):
        return service.answer(
            member, case.reference, case.version, status=S.SENT_BACK, code=code, note=note
        )

    assert fields(back, "") == {"code": "NEEDED"}
    assert fields(back, "conditions") == {"code": "NEEDED"}, "that one is for a refusal"
    assert fields(back, "other") == {"note": "NEEDED"}
    assert back("name").answer_code == "name"


def test_what_came_back_is_corrected_and_waits_again():
    kit.ready()
    kit.student()
    member = kit.member()
    case = kit.send(**kit.named("Company"))
    service.answer(
        kit.actor(member),
        case.reference,
        case.version,
        status=S.SENT_BACK,
        code="organisation",
        note="يُرجى كتابة الاسم الكامل",
    )
    case.refresh_from_db()
    again = service.send_again(
        4400001, case.reference, case.version, kit.named("شركة المثال المحدودة")
    )
    assert (again.status, again.answer_code, again.answer_note) == (S.WAITING, "", "")
    assert again.reference == case.reference and again.subject == "شركة المثال المحدودة"
    assert (
        refused(service.send_again, 4400001, again.reference, again.version, kit.named("جهة")).code
        == "NOT_SENT_BACK"
    )


def sent_back(member, case, code: str = "organisation") -> ServiceRequest:
    service.answer(
        kit.actor(member), case.reference, case.version, status=S.SENT_BACK, code=code, note=""
    )
    case.refresh_from_db()
    return case


def again(case) -> ServiceRequest:
    return service.send_again(4400001, case.reference, case.version, kit.form())


def switch_off(head) -> None:
    where = kit.department()
    row = switches.row_of(setup.KEY, where)
    switches.switch(kit.actor(head), TRAINING, where, on=False, version=row.version)


def test_what_was_sent_in_time_is_finished_after_the_last_day_and_after_the_switch():
    """The committee took its time: the student does not pay for it."""
    head = kit.ready()
    kit.student()
    member = kit.member()
    case = sent_back(member, kit.send(**kit.named()))
    kit.save("dates", kit.dates(closes_on=kit.day(-1).isoformat()))
    assert refused(kit.send).code == "LETTERS_CLOSED"
    case = sent_back(member, again(case))
    switch_off(head)
    assert refused(kit.send).code == "NOT_OFFERED"
    assert approve(member, again(case)).number == case.reference


def test_a_request_of_another_summer_is_sent_again_for_the_new_one():
    kit.ready()
    kit.student()
    member = kit.member()
    case = kit.send()
    before = case.period
    kit.save("dates", kit.next_summer())
    assert refused(approve, member, case).code == "OTHER_SUMMER"
    now = again(sent_back(member, case, "summer"))
    assert (now.reference, now.status) == (case.reference, S.WAITING)
    assert now.period == kit.next_summer()["period"] != before
    assert now.events.get(kind="SENT_AGAIN").data["period"] == now.period
    assert approve(member, now).content["shown"]["period"] == now.period


def ended(_head) -> None:
    row = switches.row_of(setup.KEY, kit.department())
    row.setup["dates"]["valid_until"] = kit.day(-1).isoformat()
    row.save()


@pytest.mark.parametrize(
    "happens, code",
    [
        (ended, "LETTERS_OVER"),
        # For a new summer it is asked for anew, so that one has to be open.
        (
            lambda _: kit.save("dates", kit.next_summer(closes_on=kit.day(-1).isoformat())),
            "LETTERS_CLOSED",
        ),
        (lambda head: (kit.save("dates", kit.next_summer()), switch_off(head)), "NOT_OFFERED"),
    ],
    ids=["ended", "next summer is closed", "next summer is off"],
)
def test_what_can_bring_no_letter_is_not_sent_again(happens, code):
    head = kit.ready()
    kit.student()
    case = sent_back(kit.member(), kit.send())
    happens(head)
    assert refused(again, case).code == code
    case.refresh_from_db()
    assert case.status == S.SENT_BACK
    # It can always be closed by the student.
    assert service.cancel(4400001, case.reference, case.version).status == S.CANCELLED


def test_who_is_in_another_programme_by_now_asks_there():
    """A letter of what came back would name the programme of before, so it is not sent again: not
    for this summer and not for the next one."""
    kit.ready()
    kit.student(studying=("DS331",))
    member = kit.member()
    case = sent_back(member, kit.send())
    Student.objects.filter(student_id=4400001).update(program="DS")
    for summer in (kit.next_summer(), kit.dates()):
        kit.save("dates", summer)
        assert refused(again, case).code == "OTHER_PROGRAMME"
    case.refresh_from_db()
    assert (case.status, case.programme) == (S.SENT_BACK, "AI")
    # The same letter from there is another letter.
    new = kit.send()
    assert (new.programme, new.status) == ("DS", S.WAITING)
    assert refused(kit.send).said["reference"] == new.reference
    assert approve(member, new).programme == "DS"


def test_a_student_touches_only_their_own_request():
    kit.ready()
    kit.student()
    kit.student(4400009, name="NOBODY ELSE")
    case = kit.send()
    assert refused(service.cancel, 4400009, case.reference, case.version).code == "NOT_FOUND"
    service.cancel(4400001, case.reference, case.version)
    case.refresh_from_db()
    assert case.status == S.CANCELLED
    assert refused(service.cancel, 4400001, case.reference, case.version).code == "ALREADY_DECIDED"


# ── The letter ──────────────────────────────────────────────────


def test_without_a_signature_that_works_nothing_is_issued():
    head = kit.ready()
    kit.student()
    case = kit.send()
    member = kit.member()
    signatures.end(kit.actor(head), kit.department())
    found = refused(approve, member, case)
    assert (found.code, found.said["why"]) == ("NO_SIGNATURE", "NONE")
    case.refresh_from_db()
    assert case.status == S.WAITING and not OfficialLetter.objects.exists()


def test_a_signature_stops_with_its_owners_role():
    head = kit.ready()
    kit.student()
    case = kit.send()
    access_kit.writer.set_roles(
        access_kit.ACTOR,
        head.pk,
        [access_kit.role(Role.TRAINING_COMMITTEE, access_kit.department("AIDS"))],
    )
    found = refused(approve, kit.member(), case)
    assert (found.code, found.said["why"]) == ("NO_SIGNATURE", "OWNER_LEFT")


def test_a_withdrawn_letter_does_not_count():
    kit.ready()
    kit.student()
    member = kit.member()
    letter = approve(member, kit.send())
    case = ServiceRequest.objects.get()
    actor = kit.actor(member)
    assert fields(service.withdraw, actor, case.reference, case.version, reason=" .. ") == {
        "withdraw_reason": "NEEDED"
    }
    service.withdraw(actor, case.reference, case.version, reason="اسم الجهة غير صحيح")
    letter.refresh_from_db()
    case.refresh_from_db()
    assert letters.state_of(letter) == letters.WITHDRAWN
    assert (
        refused(service.withdraw, actor, case.reference, case.version, reason="مرة أخرى").code
        == "ALREADY_WITHDRAWN"
    )
    assert kit.send().status == S.WAITING, "the same letter can be asked for again"


def test_a_new_text_changes_no_letter_that_was_issued():
    kit.ready()
    kit.student()
    letter = approve(kit.member(), kit.send())
    before = bytes(letter.file.content)
    kit.save("text", {**kit.text(), "before": "نص جديد للخطاب"})
    letter.refresh_from_db()
    assert bytes(letter.file.content) == before
    assert "نص جديد" not in json.dumps(letter.content, ensure_ascii=False)


def test_a_letter_ends_after_its_last_day():
    kit.ready()
    kit.student()
    letter = approve(kit.member(), kit.send())
    assert letters.state_of(letter, letter.valid_until) == letters.GENUINE
    assert letters.state_of(letter, letter.valid_until + timedelta(days=1)) == letters.OVER


def test_issued_at_once_only_where_nobody_has_to_look():
    kit.ready(note="", at_once="1")
    kit.student()
    first = kit.send()
    assert first.status == S.WAITING, "nobody has read this name before"
    service.cancel(4400001, first.reference, first.version)
    named = kit.send(**kit.named())
    assert named.status == S.WAITING, "somebody has to read the name of a company"
    approve(kit.member(), named)
    second = kit.send()
    assert second.status == S.APPROVED and second.handled_by_username == ""
    assert second.letter.issued_by_username == ""


@pytest.mark.parametrize("no", ["withdrawn", "refused"])
def test_after_a_no_a_person_looks_first(no):
    """A letter that the department took back is not there again with one more press."""
    kit.ready(note="", at_once="1")
    kit.student()
    member = kit.member()
    first, second = (kit.send(**kit.named(name)) for name in ("شركة أولى", "شركة ثانية"))
    actor = kit.actor(member)
    if no == "withdrawn":
        approve(member, first)
        first.refresh_from_db()
        service.withdraw(actor, first.reference, first.version, reason="الاسم غير صحيح")
        assert service.known_arabic_name(4400001) == "", "the name can be what was wrong"
    else:
        service.answer(
            actor, first.reference, first.version, status=S.REFUSED, code="organisation", note=""
        )
    approve(member, second)
    assert service.known_arabic_name(4400001) == kit.NAME_AR
    assert kit.send().status == S.WAITING


def test_at_once_waits_like_any_other_when_the_letter_cannot_be_made():
    head = kit.ready(note="", at_once="1")
    kit.student()
    StudentArabicName.objects.create(
        student_id=4400001,
        name_ar=kit.NAME_AR,
        confirmed_at=timezone.now(),
        confirmed_by_username="member",
    )
    signatures.end(kit.actor(head), kit.department())
    assert kit.send().status == S.WAITING


def test_the_draft_shows_the_place_of_what_is_not_typed_yet():
    kit.ready()
    kit.student()
    place = service.place_of_student(4400001)
    body = service.draft_body(place, {"to": "named", "name_ar": "س" * 500})
    assert dict(body.facts)["اسم الطالبة"] == "………………" and "………………" in body.to
    picture = letters.preview(body, place.department)
    assert picture.startswith(b"\x89PNG")


def test_an_address_on_the_letter_stays_on_one_line():
    """Cut at a hyphen, nobody could tell whether the hyphen belongs to it. One that is longer than
    a line has to be cut, and then at a hyphen."""
    address = "training-of-students-ai@example.edu.sa"
    long = f"{'department-' * 5}ai@{'faculty-' * 4}example.edu.sa"
    body = letters.Body(
        title="خطاب",
        heading=("كلية المثال", "قسم المثال"),
        to="إلى من يهمه الأمر",
        to_after="",
        greeting="السلام عليكم",
        before=("نص قصير.",),
        facts=(("الاسم", "اسم المثال"),),
        # The address begins in another place of the line each time.
        after=tuple(f"{'كلمة ' * words}{address}، ثم كلمتان." for words in range(9, 16)) + (long,),
    )
    page = letters.draw(body, department=kit.department(), signature=None)
    said = pypdf.PdfReader(io.BytesIO(page)).pages[0].extract_text()
    assert said.count(address) == 7
    assert long not in said and long in said.replace("-\n", "-")


@pytest.mark.parametrize(
    "typed, line, after",
    [
        ("", "إلى من يهمه الأمر", ""),
        ("شركة المثال", "السادة/ شركة المثال", "المحترمين"),
        ("السادة/ شركة المثال", "السادة/ شركة المثال", "المحترمين"),
        ("السادة/شركة المثال", "السادة/شركة المثال", "المحترمين"),
        ("السادة شركة المثال المحترم", "السادة شركة المثال", "المحترمين"),
        ("سعادة مدير شركة المثال", "سعادة مدير شركة المثال", "المحترم"),
        ("سعادة مديرة شركة المثال", "سعادة مديرة شركة المثال", "المحترمة"),
        ("الدكتورة مثال المثال", "الدكتورة مثال المثال", "المحترمة"),
        ("رئيس مجلس الإدارة", "رئيس مجلس الإدارة", "المحترم"),
        # No title says it: whoever typed the word knows.
        ("سعادة مثال المثال المحترمة", "سعادة مثال المثال", "المحترمة"),
        ("د. مثال المثال", "د. مثال المثال", ""),
        # They begin like a title and are none.
        ("مديرية المثال", "السادة/ مديرية المثال", "المحترمين"),
        ("المهندسون المثاليون", "السادة/ المهندسون المثاليون", "المحترمين"),
        ("المهندس للمقاولات", "السادة/ المهندس للمقاولات", "المحترمين"),
        ("المحترم", "السادة/ المحترم", "المحترمين"),
    ],
)
def test_a_letter_greets_whoever_it_is_for(typed, line, after):
    assert paper.addressed(typed) == (line, after)


def test_hours_of_the_rule_and_of_the_letter_are_the_same_number():
    kit.ready()
    kit.save("rules", kit.rules(**{"AI-training_hours": "180", "AI-weeks": "10"}))
    kit.student()
    body = service.draft_body(service.place_of_student(4400001), kit.form())
    assert dict(body.facts)["مدة التدريب"] == "180 ساعة تدريب فعلية في 10 أسابيع على الأقل"


def test_the_terms_that_are_left_before_a_summer(monkeypatch):
    for year, term, left in (
        ("1448", "1", 1),
        ("1448", "2", 0),
        ("1447", "2", 2),
        ("1449", "1", 0),
    ):
        terms(monkeypatch, year, term)
        assert rules.terms_left("1448/3") == left, (year, term)


@pytest.mark.parametrize(
    "day, first, choices",
    [
        ("2026-12-31", "1448/3", ["1448/3", "1449/3"]),
        ("2027-06-10", "1448/3", ["1448/3", "1449/3"]),
        # It is too late to ask for this summer. A department can still choose it.
        ("2027-06-11", "1449/3", ["1448/3", "1449/3", "1450/3"]),
        ("2027-08-01", "1449/3", ["1449/3", "1450/3"]),
        # Nobody moved the running term on for years.
        ("2029-03-01", "1450/3", ["1450/3", "1451/3"]),
    ],
)
def test_the_summer_that_is_suggested_can_still_be_asked_for(monkeypatch, day, first, choices):
    terms(monkeypatch, "1448", "1")
    today = date.fromisoformat(day)
    assert setup.coming_summer(today) == first
    assert setup.next_summers(today) == choices
    days = setup.suggested_dates(first, today)
    assert days["opens_on"] <= today <= days["closes_on"] < days["valid_until"]


def test_a_failed_course_is_not_a_passed_one():
    kit.ready()
    kit.student(passed=("AI490",))
    StudentCourse.objects.update(status="failed")
    assert service.standing_of(service.place_of_student(4400001)).is_met
