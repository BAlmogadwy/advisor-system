"""The student's page of training letters, and what the rest of the site shows of it, through the
real addresses."""

from __future__ import annotations

import html
import re

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.models import OfficialLetter, ServiceRequest, Student, UserScope
from core.services import rate_limit
from core.services.extensions import letters, requests, switches
from core.services.training import rules, service, setup
from core.services.training.extension import TRAINING
from tests import access_kit
from tests import training_kit as kit

pytestmark = pytest.mark.django_db

S = ServiceRequest.Status
SID, OTHER = 4400001, 4400002
PAGE = "/student/training/"


@pytest.fixture(autouse=True)
def _site(settings):
    settings.EXTENSIONS_ENABLED = True
    settings.ACCESS_ROLES_ENABLED = True


@pytest.fixture
def head():
    return kit.ready()


@pytest.fixture
def student(head):
    kit.student(SID)
    return kit.student_client(SID)


def part(answer, where: str) -> str:
    """The element with this id, up to the next one that has an id of its kind."""
    page = answer.content.decode()
    found = re.search(rf'<(\w+)[^>]*\bid="{re.escape(where)}".*?</\1>', page, re.S)
    assert found, where
    return found[0]


def fields(answer) -> dict[str, str]:
    """What is wrong, by the names of the fields."""
    found = re.findall(r'id="\S+?-(\w+)-wrong">([^<]+)<', answer.content.decode())
    return {name: html.unescape(said) for name, said in found}


def decide(user, case, what: str, **more):
    case.refresh_from_db()
    actor = kit.actor(user)
    if what == "approve":
        return service.approve(
            actor, case.reference, case.version, looked_up=False, site=kit.SITE, **more
        )
    if what == "withdraw":
        return service.withdraw(actor, case.reference, case.version, **more)
    return service.answer(actor, case.reference, case.version, status=what, **more)


# ── Asking ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "language, title, met, send",
    [
        ("en", "Training letters", "The conditions are met", "Send the request"),
        ("ar", "خطابات التدريب", "الشروط مكتملة", "إرسال الطلب"),
    ],
)
def test_the_page_opens_with_the_conditions_and_the_form(student, language, title, met, send):
    answer = student.get(PAGE, headers={"accept-language": language})
    said = kit.words(answer)
    assert answer.status_code == 200 and "no-store" in answer["Cache-Control"]
    assert f">{title}<" in answer.content.decode()
    assert met in said and send in said and "108" in said and "SARA AHMED EXAMPLE" in said
    assert 'id="trainingWindow" data-state="open"' in answer.content.decode()


def test_a_request_is_sent_once_and_the_page_says_its_number(student):
    answer = student.post(PAGE, kit.named(due_on=kit.day(3).isoformat()))
    assert (answer.status_code, answer["Location"]) == (302, PAGE)
    case = ServiceRequest.objects.get()
    assert (case.student_id, case.subject) == (SID, "شركة المثال (Example IT Co.)")
    first, second = student.get(PAGE), student.get(PAGE)
    assert f"Sent. Its number is {case.reference}." in kit.words(first)
    assert 'id="extNotice"' not in second.content.decode(), "a notice is read once"
    card = part(second, case.reference)
    assert 'data-state="COMMITTEE"' in card
    # The form of the next letter is there, folded, and has the name already.
    assert '<details class="side-sec ext-fold" id="trainingAsk">' in second.content.decode()
    assert f'value="{kit.NAME_AR}"' in second.content.decode()


def test_two_presses_send_one_request(student):
    typed = kit.form()
    assert [student.post(PAGE, typed).status_code for _ in range(2)] == [302, 302]
    assert ServiceRequest.objects.count() == 1
    # Later the same letter is a question, and the page names the one that is there.
    ServiceRequest.objects.update(created_at=kit.day(-1).isoformat() + "T09:00:00Z")
    answer = student.post(PAGE, typed)
    assert answer.status_code == 409
    assert ServiceRequest.objects.get().reference in part(answer, "extProblem")


def test_a_refused_form_keeps_what_was_typed_and_names_each_field(student):
    typed = kit.named("...", name_ar="Sara Ahmed", due_on="2020-01-01")
    answer = student.post(PAGE, typed)
    assert answer.status_code == 400 and not ServiceRequest.objects.exists()
    assert fields(answer) == {
        "name_ar": "Please use Arabic letters only.",
        "organisation": "This is needed.",
        "due_on": "This day has passed.",
    }
    page = answer.content.decode()
    for value in ("Sara Ahmed", "...", "2020-01-01"):
        assert f'value="{value}"' in page
    assert re.search(r'value="named" checked', page)
    assert "Please check the marked fields." in part(answer, "extProblem")


def test_typed_words_are_never_markup(student):
    typed = kit.named('"><script>alert(1)</script>', name_ar="<b>سارة</b>")
    page = student.post(PAGE, typed).content.decode()
    assert "<script>alert(1)" not in page and "<b>سارة" not in page
    student.post(PAGE, kit.named("<img src=x onerror=alert(1)>"))
    page = student.get(PAGE).content.decode()
    assert "&lt;img src=x" in page and "<img src=x" not in page


def test_a_missing_condition_folds_the_form_and_asks_why(head, monkeypatch):
    monkeypatch.setattr(rules, "terms_left", lambda period: 0)
    kit.student(SID, earned=70, registered=10)
    student = kit.student_client(SID)
    answer = student.get(PAGE)
    assert "A condition is missing" in kit.words(answer) and "80 of 100 hours" in kit.words(answer)
    assert re.search(r'id="trainingAnyway">', answer.content.decode()), "folded"
    answer = student.post(PAGE, kit.form())
    assert set(fields(answer)) == {"asks", "reason"}
    assert re.search(r'id="trainingAnyway" open>', answer.content.decode())
    typed = kit.form(asks="EXCEPTION", reason="I graduate after this summer.")
    assert student.post(PAGE, typed).status_code == 302
    assert ServiceRequest.objects.get().waits_on == "HEAD"
    assert "With the head of department" in kit.words(student.get(PAGE))


def test_too_many_tries_wait(student, monkeypatch):
    monkeypatch.setitem(rate_limit.LIMITS, rate_limit.SERVICE_REQUEST, (2, 3600))
    answers = [student.post(PAGE, {"to": "anybody"}).status_code for _ in range(3)]
    assert answers == [400, 400, 429]
    assert "Too many tries" in part(student.post(PAGE, kit.form()), "extProblem")


# ── A request that is there ─────────────────────────────────────


def test_a_request_is_cancelled_with_one_question(student):
    case = kit.send()
    address = reverse("student_training_cancel", args=[case.reference])
    assert address in part(student.get(PAGE), case.reference)
    old = student.post(address, {"version": case.version + 1})
    assert old.status_code == 409 and "This changed while the page was open" in kit.words(old)
    assert student.post(address, {"version": case.version}).status_code == 302
    page = student.get(PAGE)
    assert "The request is cancelled." in part(page, "extNotice")
    assert case.reference in part(page, "trainingEarlier")


def test_a_refused_cancel_leaves_the_forms_as_they_were(student):
    case = kit.send(**kit.named())
    address = reverse("student_training_cancel", args=[case.reference])
    page = student.post(address, {"version": "x"}).content.decode()
    assert f'value="{kit.NAME_AR}"' in page and 'value="anybody" checked' in page


def test_what_came_back_is_corrected_on_its_own_card(student, head):
    case = kit.send(**kit.named(due_on=kit.day(5).isoformat()))
    decide(head, case, S.SENT_BACK, code="organisation", note="Is it <Example> Holding?")
    page = student.get(PAGE)
    card = part(page, case.reference)
    assert "The name of the company needs a correction" in card
    assert "Is it &lt;Example&gt; Holding?" in card
    body = page.content.decode()
    assert 'value="شركة المثال (Example IT Co.)"' in body
    case.refresh_from_db()
    address = reverse("student_training_again", args=[case.reference])
    wrong = student.post(address, kit.named("", version=str(case.version)))
    assert wrong.status_code == 400 and set(fields(wrong)) == {"organisation"}
    done = student.post(address, kit.named("شركة المثال القابضة", version=str(case.version)))
    assert done.status_code == 302
    case.refresh_from_db()
    assert (case.status, case.subject) == (S.WAITING, "شركة المثال القابضة")
    # A second press of the same button finds that it changed.
    again = student.post(address, kit.named("شركة المثال القابضة", version="1"))
    assert again.status_code == 409


def test_what_came_back_is_finished_after_the_last_day_and_after_the_switch(student, head):
    case = kit.send(**kit.named())
    decide(head, case, S.SENT_BACK, code="organisation", note="")
    case.refresh_from_db()
    kit.save("dates", kit.dates(closes_on=kit.day(-1).isoformat()))
    where = kit.department()
    version = switches.row_of(setup.KEY, where).version
    switches.switch(kit.actor(head), TRAINING, where, on=False, version=version)
    page = student.get(PAGE)
    assert 'id="trainingForm-new"' not in page.content.decode()
    address = reverse("student_training_again", args=[case.reference])
    shown = kit.form_on(page, address)
    assert shown["organisation"] == "شركة المثال (Example IT Co.)"
    # The picture beside the form is of this request: there is none for a new letter.
    preview = reverse("student_training_preview")
    assert student.post(preview, shown).content.startswith(b"\x89PNG")
    for about in ("", "\x00", "TRN-2020-99999"):
        assert student.post(preview, {**shown, "about": about}).status_code == 404
    assert student.post(address, shown).status_code == 302
    assert "Sent again." in kit.words(student.get(PAGE), "extNotice")


def test_what_came_back_too_late_says_why_and_can_only_be_cancelled(student, head):
    case = kit.send()
    decide(head, case, S.SENT_BACK, code="name", note="")
    kit.save("dates", kit.next_summer(closes_on=kit.day(-1).isoformat()))
    card = kit.part(student.get(PAGE), case.reference)
    assert "Letters cannot be asked for now." in card and "Cancel the request" in card
    assert reverse("student_training_again", args=[case.reference]) not in card
    # The new summer opens: the card says which one it is for now.
    kit.save("dates", kit.next_summer())
    page = student.get(PAGE)
    assert reverse("student_training_again", args=[case.reference]) in page.content.decode()
    year = int(kit.next_summer()["period"].partition("/")[0])
    assert f"Now it is for Summer {year} ({year + 579})." in kit.words(page, case.reference)


def test_what_came_back_from_another_programme_can_only_be_cancelled(student, head):
    case = kit.send()
    decide(head, case, S.SENT_BACK, code="name", note="")
    Student.objects.filter(student_id=SID).update(program="DS")
    page, address = student.get(PAGE), reverse("student_training_again", args=[case.reference])
    card = kit.words(page, case.reference)
    assert "the programme you were in before" in card and "Cancel the request" in card
    assert address not in page.content.decode()
    # The form for a new letter stands under it.
    assert 'id="trainingForm-new"' in page.content.decode()
    case.refresh_from_db()
    refused = student.post(address, kit.form(version=str(case.version)))
    assert refused.status_code == 409
    assert "the programme you were in before" in kit.words(refused, "extProblem")
    case.refresh_from_db()
    assert case.status == S.SENT_BACK


def test_the_letter_opens_as_a_private_file(student, head):
    case = kit.send()
    decide(head, case, "approve")
    address = reverse("student_training_letter", args=[case.reference])
    assert address in part(student.get(PAGE), case.reference)
    answer = student.get(address)
    assert answer.status_code == 200 and answer.content.startswith(b"%PDF-")
    assert answer["Content-Type"] == "application/pdf"
    assert answer["Content-Disposition"] == f'inline; filename="{case.reference}.pdf"'
    assert "no-store" in answer["Cache-Control"] and answer["X-Content-Type-Options"] == "nosniff"


def test_a_letter_that_does_not_count_is_not_handed_out(student, head):
    case = kit.send()
    decide(head, case, "approve")
    address = reverse("student_training_letter", args=[case.reference])
    OfficialLetter.objects.update(valid_until=kit.day(-1))
    assert student.get(address).status_code == 404
    OfficialLetter.objects.update(valid_until=kit.day(9))
    decide(head, case, "withdraw", reason="The company closed.")
    assert student.get(address).status_code == 404
    page = student.get(PAGE)
    assert "The company closed." in kit.words(page) and address not in page.content.decode()


def test_nobody_touches_the_request_of_somebody_else(student, head):
    kit.student(OTHER, name="ANOTHER EXAMPLE")
    case = kit.send(OTHER)
    decide(head, case, "approve")
    case.refresh_from_db()
    letter = reverse("student_training_letter", args=[case.reference])
    assert student.get(letter).status_code == 404
    for name in ("student_training_cancel", "student_training_again"):
        typed = kit.form(version=str(case.version))
        answer = student.post(reverse(name, args=[case.reference]), typed)
        assert answer.status_code == 404
        assert "ANOTHER" not in answer.content.decode()
    assert kit.student_client(OTHER).get(letter).status_code == 200


# ── The picture of the letter ───────────────────────────────────


def test_the_picture_follows_whatever_is_typed(student):
    address = reverse("student_training_preview")
    empty, typed = student.post(address, {}), student.post(address, kit.named("x" * 5000))
    for answer in (empty, typed, student.post(address, {"to": "named", "name_ar": "\u202e<>"})):
        assert answer.status_code == 200 and answer.content.startswith(b"\x89PNG")
        assert "no-store" in answer["Cache-Control"]
    assert empty.content != typed.content
    assert not ServiceRequest.objects.exists() and not OfficialLetter.objects.exists()
    assert student.get(address).status_code == 405, "no name stands in an address"


def test_a_page_that_cannot_be_drawn_says_so(student, monkeypatch):
    def broken(*_args, **_options):
        raise letters.LetterFailed

    monkeypatch.setattr(letters, "preview", broken)
    answer = student.post(reverse("student_training_preview"), kit.form())
    assert answer.status_code == 503 and "could not be drawn" in html.unescape(
        answer.content.decode()
    )


# ── The rest of the site ────────────────────────────────────────


def test_the_list_of_requests_offers_a_letter_and_says_what_is_new(student, head):
    """A letter is asked for where everything else is asked for; an answer is told on the home page
    and counted in the menu until the page has been read."""
    home, mine = reverse("student_home"), reverse("student_requests")
    assert f'href="{PAGE}"' in student.get(mine).content.decode()
    case = kit.send(**kit.named())
    assert "student-home-training-banner" not in student.get(home).content.decode()
    decide(head, case, "approve")
    page = student.get(home).content.decode()
    banner = page[page.index('id="student-home-training-banner"') :][:900]
    assert "Your training letter is ready" in banner and f'href="{PAGE}"' in banner
    menu = page[page.index(f'href="{mine}"') :]
    assert "(New: 1)" in menu[: menu.index("</a>")]
    assert student.get(PAGE).status_code == 200  # read
    page = student.get(home).content.decode()
    assert "student-home-training-banner" not in page and "New: 1" not in page


def test_off_takes_the_page_away_but_never_a_letter(student, head):
    case = kit.send()
    where = kit.department()
    version = switches.row_of(setup.KEY, where).version
    switches.switch(kit.actor(head), TRAINING, where, on=False, version=version)
    page = student.get(PAGE)
    assert page.status_code == 200 and case.reference in page.content.decode()
    assert 'data-state="off"' in page.content.decode()
    assert "trainingForm-new" not in page.content.decode()
    assert student.post(PAGE, kit.named()).status_code == 404
    kit.student(OTHER)
    other = kit.student_client(OTHER)
    answer = other.get(PAGE)
    assert answer.status_code == 404
    assert f'href="{PAGE}"' not in answer.content.decode()
    assert f'href="{PAGE}"' not in other.get(reverse("student_requests")).content.decode()


def test_a_department_that_never_switched_it_on_shows_nothing(student):
    kit.student(OTHER, "CS")
    other = kit.student_client(OTHER)
    assert other.get(PAGE).status_code == 404
    for page in ("student_home", "student_requests"):
        assert f'href="{PAGE}"' not in other.get(reverse(page)).content.decode(), page


def test_only_students_of_an_offered_programme_are_offered_a_letter():
    """The new plan of AI trains later: its students are told of nothing yet."""
    kit.ready()
    link = 'href="/student/training/"'
    for number, programme, sees in ((4400011, "AI", True), (4400012, "AI2", False)):
        kit.student(number, programme)
        client = kit.student_client(number)
        assert (link in client.get("/student/requests/").content.decode()) is sees, programme
        # Without an answer that waits for them, the home page says nothing of letters.
        assert link not in client.get("/student/").content.decode(), programme


def test_the_switch_of_the_site_takes_everything_away(student, settings):
    kit.send()
    settings.EXTENSIONS_ENABLED = False
    assert student.get(PAGE).status_code == student.post(PAGE, kit.form()).status_code == 404
    assert student.post(reverse("student_training_preview"), {}).status_code == 404
    for name in ("student_home", "student_requests"):
        page = student.get(reverse(name))
        assert page.status_code == 200 and f'href="{PAGE}"' not in page.content.decode(), name


def test_the_page_belongs_to_a_student():
    kit.ready()
    assert Client().get(PAGE)["Location"].startswith("/student/login/")
    staff = kit.client(access_kit.person("reader", access_kit.role("head", access_kit.college())))
    assert staff.get(PAGE).status_code in (302, 403)
    lost = User.objects.create_user("4400009")
    UserScope.objects.update_or_create(user=lost, defaults={"student_id": None})
    answer = kit.client(lost).get(PAGE)
    assert answer.status_code in (302, 403, 409)


def test_a_student_without_a_programme_meets_a_plain_answer(head):
    for number, program in ((SID, ""), (OTHER, "ZZZ")):
        kit.student(number, program)
        client = kit.student_client(number)
        assert client.get(PAGE).status_code == 404
        assert client.get(reverse("student_home")).status_code == 200


def test_reading_the_page_marks_the_answers_as_read(student, head):
    case = kit.send()
    decide(head, case, S.REFUSED, code="conditions", note="")
    assert requests.unseen(SID).exists()
    page = student.get(PAGE)
    # New answers stand open; once read, a closed request folds away.
    assert case.reference in part(page, "trainingLetters")
    assert not requests.unseen(SID).exists()
    assert case.reference in part(student.get(PAGE), "trainingEarlier")
