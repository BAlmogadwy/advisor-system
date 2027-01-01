"""The department's side of training letters through the real addresses: who sees which request, what
each press does, and what is said when it cannot be done."""

from __future__ import annotations

import html
import re
from urllib.parse import parse_qsl

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.urls import reverse
from django.utils.html import strip_tags

from core.models import (
    AuditLog,
    OfficialLetter,
    ServiceRequest,
    ServiceRequestEvent,
    Student,
    StudentArabicName,
)
from core.services.extensions import letters, signatures
from core.services.training import rules, service, setup
from core.sidebar_context import get_sidebar_context
from core.training_staff_views import PAGE_SIZE
from tests import access_kit
from tests import training_kit as kit

pytestmark = pytest.mark.django_db

S = ServiceRequest.Status
LIST = "/ops/training/"
WOMAN, MAN, OTHER = 4400001, 4400002, 4400003


@pytest.fixture(autouse=True)
def _site(settings):
    settings.EXTENSIONS_ENABLED = True
    settings.ACCESS_ROLES_ENABLED = True
    settings.PUBLIC_SITE_URL = "https://letters.example.org"


@pytest.fixture
def head():
    return kit.ready()


@pytest.fixture
def desk(head):
    """The committee's desk: a member for women and men, two students, and who is signed in."""
    kit.student(WOMAN, name="SARA AHMED EXAMPLE")
    kit.student(MAN, "DS", "M", name="OMAR SAMPLE", passed=("DS331",))
    return kit.client(kit.member())


def tabs(answer) -> dict[str, tuple[str, bool]]:
    """What each tab counts, and which one is open."""
    found = re.findall(r'<a([^>]*)id="tab-(\w+)"([^>]*)>(.*?)</a>', answer.content.decode(), re.S)
    return {
        name: (strip_tags(inside).split()[-1], 'aria-current="page"' in before + after)
        for before, name, after, inside in found
    }


def listed(answer) -> list[str]:
    """The requests of the list, from the top."""
    found = re.findall(r'<tr[^>]*\bid="(TRN-[0-9-]+)"', answer.content.decode())
    return list(dict.fromkeys(found))


def do(client, case, action: str, **typed):
    case.refresh_from_db()
    return client.post(
        reverse("training_request_action", args=[case.reference]),
        {"version": case.version, "action": action, **typed},
    )


def state(case) -> str:
    case.refresh_from_db()
    return case.status


# ── The list ────────────────────────────────────────────────────


def test_the_list_opens_on_the_work_and_counts_every_tab(desk, head):
    first, second = kit.send(WOMAN), kit.send(MAN, **kit.named(due_on=kit.day(2).isoformat()))
    assert do(desk, kit.send(MAN), "send_back", code="name").status_code == 302
    done = kit.send(WOMAN, **kit.named("شركة أخرى"))
    assert do(desk, done, "approve").status_code == 302

    answer = desk.get(LIST)
    found = tabs(answer)
    assert {name: count for name, (count, _) in found.items()} == {
        "approve": "2",
        "decide": "0",
        "student": "1",
        "done": "1",
        "all": "4",
    }
    assert [name for name, (_, is_open) in found.items() if is_open] == ["approve"]
    # What a company takes soonest stands on top, then what waits longest.
    assert listed(answer) == [second.reference, first.reference]
    # A name kept in capitals is written as a name.
    assert "in 2 days" in kit.words(answer) and "Omar Sample" in kit.words(answer)
    assert "no-store" in answer["Cache-Control"]

    assert listed(desk.get(LIST, {"tab": "done"})) == [done.reference]
    assert "The Arabic name needs a correction" in kit.words(desk.get(LIST, {"tab": "student"}))
    assert len(listed(desk.get(LIST, {"tab": "all"}))) == 4
    # Something nobody knows opens the first tab with work.
    assert tabs(desk.get(LIST, {"tab": "<b>"}))["approve"][1]


def test_an_empty_list_says_so(desk):
    answer = desk.get(LIST)
    assert answer.status_code == 200 and not listed(answer)
    assert "Nothing waits for approval." in kit.words(answer, "trainingEmpty")


@pytest.mark.parametrize(
    "typed",
    [
        "{reference}",
        "{lower}",
        "4400002",
        "omar",
        "شركة الهدف",
        "الهدف",
        "ساره",
        "  OMAR   SAMPLE ",
    ],
)
def test_a_request_is_found_by_whatever_names_it(desk, typed):
    kit.send(WOMAN)
    case = kit.send(MAN, **kit.named("شركة الهدف (Target Co.)", name_ar="ساره عمر المثال"))
    wanted = typed.format(reference=case.reference, lower=case.reference.lower().replace("-", " "))
    answer = desk.get(LIST, {"q": wanted})
    assert listed(answer) == [case.reference], wanted
    assert tabs(answer)["all"][0] == "1"


@pytest.mark.parametrize("typed", ["nobody", "%", "_", "\x00", "9" * 40, "٤٤٠٠٠٠١", "<script>"])
def test_a_search_for_nothing_finds_nothing_and_breaks_nothing(desk, typed):
    kit.send(WOMAN)
    answer = desk.get(LIST, {"q": typed})
    assert answer.status_code == 200 and 'value="<' not in answer.content.decode()
    if typed.strip("\x00"):
        assert not listed(answer)
        assert "Nothing was found." in kit.words(answer, "trainingEmpty")


def test_the_list_is_narrowed_to_a_programme_and_a_side_of_ones_own(desk, head):
    woman, man = kit.send(WOMAN), kit.send(MAN)
    assert listed(desk.get(LIST, {"programme": "DS"})) == [man.reference]
    assert listed(desk.get(LIST, {"side": "F"})) == [woman.reference]
    # What is not in the area is no filter, so nobody learns of it that way.
    for wrong in ({"programme": "CS"}, {"side": "X"}, {"programme": "' OR 1=1"}):
        assert len(listed(desk.get(LIST, wrong))) == 2
    one_side = kit.client(kit.member("women", side="F"))
    page = one_side.get(LIST).content.decode()
    assert 'name="side"' not in page and 'name="programme"' not in page


def test_what_narrows_the_list_is_said_and_taken_off_alone(desk):
    kit.send(MAN)
    chosen = {"tab": "all", "programme": "DS", "side": "M", "q": "omar"}
    assert "trainingChips" not in desk.get(LIST, {"tab": "all", "q": "omar"}).content.decode()
    answer = desk.get(LIST, chosen)
    assert (
        kit.words(answer, "trainingChips")
        == "DSTake this filter off: DSMenTake this filter off: Men"
    )
    links = re.findall(r'href="\?([^"]*)"', kit.part(answer, "trainingChips"))
    left = [dict(parse_qsl(html.unescape(one))) for one in links]
    assert left == [
        {"tab": "all", "side": "M", "q": "omar"},
        {"tab": "all", "programme": "DS", "q": "omar"},
    ]


def test_a_long_list_goes_on_to_the_next_page(desk):
    for number in range(PAGE_SIZE + 1):
        kit.row(4401000 + number, f"شركة {number}", side="F")
    first = desk.get(LIST)
    assert len(listed(first)) == PAGE_SIZE and "Page 1 of 2" in kit.words(first)
    second = desk.get(LIST, {"page": "2", "tab": "approve"})
    assert len(listed(second)) == 1 and not set(listed(first)) & set(listed(second))
    for odd in ("0", "99", "x", "-1"):
        assert desk.get(LIST, {"page": odd}).status_code == 200


# ── Whose requests ──────────────────────────────────────────────


def test_a_request_outside_ones_area_does_not_exist(desk, head):
    case = kit.send(MAN)
    do(desk, case, "approve")
    waiting = kit.send(MAN, **kit.named())
    strangers = {
        "the women's side": kit.member("women", side="F"),
        "another department": kit.head("other-head", "CS"),
    }
    for who, user in strangers.items():
        client = kit.client(user)
        assert not listed(client.get(LIST, {"tab": "all"})), who
        nobody = client.get(reverse("training_request", args=["TRN-2020-00001"]))
        for name in ("training_request", "training_letter_picture", "training_letter_file"):
            answer = client.get(reverse(name, args=[case.reference]))
            assert answer.status_code == 404, (who, name)
            assert kit.words(answer) == kit.words(nobody), "the words for one that does not exist"
        assert do(client, waiting, "approve").status_code == 404
        picked = client.post(
            reverse("training_letters_approve"), {"pick": f"{waiting.reference}.0", "sure": "1"}
        )
        assert picked.status_code == 302 and state(waiting) == S.WAITING


def test_a_vice_dean_reads_and_answers_nothing(desk):
    case = kit.send(WOMAN)
    dean = kit.client(access_kit.person("dean", access_kit.role("vice_dean", access_kit.college())))
    page = dean.get(reverse("training_request", args=[case.reference]))
    assert "Your role can read this request only." in kit.words(page, "caseWhyNot")
    assert 'id="caseDo"' not in page.content.decode()
    assert 'name="pick"' in desk.get(LIST).content.decode()
    assert 'name="pick"' not in dean.get(LIST).content.decode(), "there is nothing to tick for"
    for action in ("approve", "correct", "send_back", "refuse", "withdraw"):
        assert do(dean, case, action, code="name", withdraw_reason="x").status_code == 403
    assert state(case) == S.WAITING


# ── Beside the list ─────────────────────────────────────────────


def beside(client, case, press: str = "1"):
    return client.get(reverse("training_request", args=[case.reference]), {"beside": press})


def test_a_request_opens_beside_the_list_as_a_part_of_its_own_page(desk, head):
    case = kit.send(WOMAN)
    page = beside(desk, case)
    said, part = kit.words(page), page.content.decode()
    assert page.status_code == 200 and "<html" not in part and "no-store" in page["Cache-Control"]
    assert "Sara Ahmed Example" in said and "108 of 100 hours" in said
    assert 'id="caseApprove"' in part and f'href="/ops/training/{case.reference}/"' in part
    # The same rules as its page: another department learns of nothing.
    stranger = kit.client(kit.head("other-head", "CS"))
    assert beside(stranger, case).status_code == 404
    opened = AuditLog.objects.filter(action="training.view")
    assert [one.actor_username for one in opened] == ["member"]


def test_an_answer_beside_the_list_leads_back_to_the_list_as_it_was(desk):
    first, second = kit.send(MAN), kit.send(MAN, **kit.named())
    there = "?tab=approve&q=omar&programme=DS&side=M&page=1"
    answer = do(desk, first, "approve", list=there)
    assert answer["Location"] == f"{LIST}{there}"
    assert f"{first.reference} is issued." in kit.words(desk.get(answer["Location"]), "extNotice")
    # A name that was put right is not an answer: the request opens again beside the list.
    typed = {"name_ar": "عمر علي المثال", "organisation": "شركة المثال"}
    answer = do(desk, second, "correct", **typed, list="?tab=approve")
    assert answer["Location"] == f"{LIST}?tab=approve&open={second.reference}"


@pytest.mark.parametrize(
    "typed",
    [
        "//evil.example/?tab=approve",
        "https://evil.example",
        "?next=//evil.example&open=x",
        "?" * 9999,
    ],
)
def test_the_way_back_is_to_the_list_whatever_was_sent(desk, typed):
    answer = do(desk, kit.send(MAN), "approve", list=typed)
    path, _, asked = answer["Location"].partition("?")
    assert path == LIST and "evil" not in asked and "open" not in asked and len(asked) < 1000
    assert desk.get(answer["Location"]).status_code == 200


# ── Approving ───────────────────────────────────────────────────


def test_one_press_issues_the_letter_and_opens_the_next(desk):
    case, following = kit.send(WOMAN), kit.send(MAN)
    page = desk.get(reverse("training_request", args=[case.reference]))
    assert "108 of 100 hours" in kit.words(page) and kit.NAME_AR in page.content.decode()
    picture = desk.get(reverse("training_letter_picture", args=[case.reference]))
    assert picture["Content-Type"] == "image/png" and picture.content.startswith(b"\x89PNG")

    answer = do(desk, case, "approve")
    assert answer["Location"] == reverse("training_request", args=[following.reference])
    letter = OfficialLetter.objects.get()
    assert (letter.number, letter.issued_by_username) == (case.reference, "member")
    assert (state(case), case.handled_by_username) == (S.APPROVED, "member")
    assert StudentArabicName.objects.get().confirmed_by_username == "member"
    page = desk.get(answer["Location"])
    assert f"{case.reference} is issued." in kit.words(page, "extNotice")
    # The last one leads back to the list.
    assert do(desk, following, "approve")["Location"] == LIST

    opened = desk.get(reverse("training_letter_file", args=[case.reference]))
    assert opened["Content-Type"] == "application/pdf" and opened.content.startswith(b"%PDF-")
    assert opened["Content-Disposition"] == f'inline; filename="{case.reference}.pdf"'


def test_a_letter_names_the_public_address_of_the_site(desk):
    """The page a letter is approved on may be another one, and its address is printed."""
    case = kit.send(WOMAN)
    do(desk, case, "approve")
    letter = OfficialLetter.objects.get()
    assert letter.content["title"]
    code = letters.dashed(letter.check_code)
    assert f"https://letters.example.org/check/{code}/".encode() in _links(letter)


def _links(letter) -> bytes:
    """The addresses a reader of the PDF can press."""
    import zlib

    content = bytes(letter.file.content)
    found = [content]
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", content, re.S):
        try:
            found.append(zlib.decompress(stream))
        except zlib.error:
            continue
    return b"\n".join(found)


def test_a_second_press_changes_nothing_and_says_so(desk):
    case = kit.send(WOMAN)
    case.refresh_from_db()
    typed = {"version": case.version, "action": "approve"}
    address = reverse("training_request_action", args=[case.reference])
    assert desk.post(address, typed).status_code == 302
    again = desk.post(address, typed)
    assert again.status_code == 409 and "This changed while the page was open" in kit.words(again)
    assert OfficialLetter.objects.count() == 1


def test_several_letters_are_named_once_and_then_issued(desk):
    cases = [kit.send(WOMAN), kit.send(MAN), kit.send(MAN, **kit.named())]
    picks = [f"{one.reference}.{one.version}" for one in cases]
    approve = reverse("training_letters_approve")
    sure = desk.post(approve, {"pick": picks})
    assert "Issue 3 letters?" in kit.words(sure) and not OfficialLetter.objects.exists()
    for name in ("Sara Ahmed Example", "Omar Sample", "شركة المثال"):
        assert name in kit.words(sure, "trainingSure")
    for pick in picks:
        assert f'value="{pick}"' in sure.content.decode()

    # One of them changes before the second press: it stays, and the page says why.
    do(desk, cases[1], "correct", name_ar="عمر علي المثال")
    report = desk.post(approve, {"pick": picks, "sure": "1"})
    assert "2 letters issued." in kit.words(report, "extNotice")
    left = kit.words(report, "trainingLeft")
    assert cases[1].reference in left and "This changed while the page was open" in left
    assert [state(one) for one in cases] == [S.APPROVED, S.WAITING, S.APPROVED]

    cases[1].refresh_from_db()
    pick = f"{cases[1].reference}.{cases[1].version}"
    done = desk.post(approve, {"pick": pick, "sure": "1"})
    assert done.status_code == 302
    assert "1 letter issued." in kit.words(desk.get(done["Location"]), "extNotice")


@pytest.mark.parametrize("picks", [[], ["x"], ["TRN-2026-00001.x"], ["TRN-2020-99999.0"], ["."]])
def test_nothing_chosen_is_said_and_nothing_is_done(desk, picks):
    kit.send(WOMAN)
    for sure in ({}, {"sure": "1"}):
        answer = desk.post(reverse("training_letters_approve"), {"pick": picks, **sure})
        assert answer.status_code == 302
        assert "Choose at least one letter." in kit.words(desk.get(answer["Location"]), "extNotice")
    assert not OfficialLetter.objects.exists()


def test_a_missing_condition_is_looked_up_before_a_letter_is_issued(desk, monkeypatch):
    monkeypatch.setattr(rules, "terms_left", lambda period: 0)
    kit.student(OTHER, earned=70, registered=10)
    case = kit.send(OTHER, **kit.form(asks="CORRECTION", reason="The portal shows 101 hours."))
    page = desk.get(reverse("training_request", args=[case.reference]))
    assert "80 of 100 hours" in kit.words(page) and "The portal shows 101 hours." in kit.words(page)
    refused = do(desk, case, "approve")
    assert refused.status_code == 409 and "Look it up in the portal" in kit.words(refused)
    assert state(case) == S.WAITING
    assert do(desk, case, "approve", looked_up="1").status_code == 302
    assert state(case) == S.APPROVED


def test_a_change_of_programme_is_shown_to_whoever_answers(desk):
    case = kit.send(WOMAN)
    address, line = reverse("training_request", args=[case.reference]), "has changed to CS"
    assert line not in kit.words(desk.get(address))
    Student.objects.filter(student_id=WOMAN).update(program="CS")
    page = desk.get(address)
    assert line in kit.words(page) and 'name="looked_up"' in page.content.decode()
    # Nobody signs it in passing, among several.
    several = {"pick": [f"{case.reference}.{case.version}"], "sure": "1"}
    left = desk.post(reverse("training_letters_approve"), several)
    assert "Look it up in the portal" in kit.words(left) and state(case) == S.WAITING


def test_an_exception_belongs_to_the_head(desk, head, monkeypatch):
    monkeypatch.setattr(rules, "terms_left", lambda period: 0)
    kit.student(OTHER, earned=70, registered=10)
    case = kit.send(OTHER, **kit.form(asks="EXCEPTION", reason="I graduate after this summer."))
    page = desk.get(reverse("training_request", args=[case.reference]))
    assert "An exception is decided by the head of department." in kit.words(page, "caseWhyNot")
    # Nobody is led from their own work to a request they can only read.
    assert do(desk, kit.send(WOMAN), "approve")["Location"] == LIST
    assert do(desk, case, "approve", looked_up="1").status_code == 403
    boss = kit.client(head)
    opened = boss.get(LIST)
    assert tabs(opened)["decide"] == ("1", True)
    page = boss.get(reverse("training_request", args=[case.reference]))
    assert "Grant the exception and issue" in kit.words(page, "caseApprove")
    # What the hours mean is said beside the one request, not in every line of the list.
    assert [one.content.count(b'class="ux-info"') for one in (opened, page)] == [0, 1]
    assert do(boss, case, "approve").status_code == 302 and state(case) == S.APPROVED


def test_a_request_of_another_summer_can_only_go_back(desk):
    case, other = kit.send(MAN), kit.send(WOMAN)
    reason = '<option value="summer" selected>'
    address = reverse("training_request", args=[case.reference])
    page = desk.get(address)
    assert "caseStopped" not in page.content.decode() and "summer" not in page.content.decode()
    kit.save("dates", kit.next_summer())
    page = desk.get(address)
    assert "Send it back, so that it can be sent for the new one." in kit.words(page, "caseStopped")
    assert re.search(r'id="caseApprove"[^>]* disabled', page.content.decode())
    assert reason in page.content.decode()
    # From the list it is not issued either, and the answer says the same.
    picks = {"pick": f"{other.reference}.{other.version}", "sure": "1"}
    answer = desk.post(reverse("training_letters_approve"), picks)
    assert "Send it back, so that it can be sent for the new one." in kit.words(answer)
    assert do(desk, case, "send_back", code="summer").status_code == 302
    assert state(case) == S.SENT_BACK and not OfficialLetter.objects.exists()
    # It comes in again for the new summer, and its history says so.
    service.send_again(MAN, case.reference, case.version, kit.form())
    page = desk.get(address)
    year = setup.year_of(kit.next_summer()["period"])
    assert f"Summer {year} ({year + 579})" in kit.words(page, "caseHistory")
    assert "caseStopped" not in page.content.decode()
    assert do(desk, case, "approve").status_code == 302 and state(case) == S.APPROVED


# ── Without a signature ─────────────────────────────────────────


def test_without_a_signature_nothing_is_issued_and_the_page_says_why(desk, head):
    case = kit.send(WOMAN)
    signatures.end(kit.actor(head), kit.department())
    said = "Letters cannot be issued: the department has no signature yet."
    settings = reverse("training_settings", args=["aids"])
    for who, client in {"committee": desk, "head": kit.client(head)}.items():
        for page in (
            client.get(LIST),
            client.get(reverse("training_request", args=[case.reference])),
        ):
            assert said in kit.words(page), who
            # Only whoever can repair it is led there.
            assert (settings in page.content.decode()) == (who == "head")
    page = desk.get(reverse("training_request", args=[case.reference]))
    assert re.search(r'id="caseApprove" disabled', page.content.decode())
    refused = do(desk, case, "approve")
    assert refused.status_code == 409 and state(case) == S.WAITING
    assert not OfficialLetter.objects.exists()


def test_a_signature_ends_with_the_role_of_its_owner(desk, head):
    case = kit.send(WOMAN)
    access_kit.writer.set_roles(access_kit.ACTOR, head.pk, [access_kit.role("advisor")])
    assert "no longer the head" in kit.words(desk.get(LIST))
    assert do(desk, case, "approve").status_code == 409


# ── Correcting, sending back, refusing ──────────────────────────


def test_a_name_is_put_right_without_the_student(desk):
    case = kit.send(WOMAN, **kit.named("شركه المثال"))
    answer = do(desk, case, "correct", name_ar="سارة أحمد علي", organisation="شركة المثال")
    assert answer["Location"] == reverse("training_request", args=[case.reference])
    page = desk.get(answer["Location"])
    assert "The correction is saved." in kit.words(page, "extNotice")
    history = kit.words(page, "caseHistory")
    assert "شركه المثال" in history and "سارة أحمد علي" in history and "member" in history
    assert state(case) == S.WAITING
    assert (case.asked["name_ar"], case.subject) == ("سارة أحمد علي", "شركة المثال")


def test_a_wrong_correction_keeps_what_was_typed(desk):
    case = kit.send(WOMAN, **kit.named())
    answer = do(desk, case, "correct", name_ar="Sara", organisation="", note="<b>x")
    page = answer.content.decode()
    assert (
        answer.status_code == 400
        and '<details class="ext-ask" name="case-do" id="do-correct" open>' in page
    )
    assert "Please use Arabic letters only." in page and 'value="Sara"' in page
    assert "<b>x" not in page
    assert case.asked["name_ar"] == kit.NAME_AR


@pytest.mark.parametrize(
    "action, code, after, said",
    [
        ("send_back", "organisation", S.SENT_BACK, "went back to the student"),
        ("refuse", "conditions", S.REFUSED, "is closed without a letter"),
    ],
)
def test_an_answer_with_a_reason_leaves_the_desk(desk, action, code, after, said):
    case = kit.send(WOMAN, **kit.named())
    answer = do(desk, case, action, code=code, note="Please look at <the> name.")
    assert answer["Location"] == LIST and said in kit.words(desk.get(LIST), "extNotice")
    assert (state(case), case.answer_code, case.waits_on) == (after, code, "")
    page = desk.get(reverse("training_request", args=[case.reference]))
    assert "Please look at <the> name." in kit.words(page, "caseAnswer")
    assert 'id="caseDo"' not in page.content.decode()
    late = do(desk, case, "approve")
    assert late.status_code == 409 and "does not wait for an answer any more" in kit.words(late)


@pytest.mark.parametrize(
    "typed, field",
    [
        ({}, "Please choose one."),
        ({"code": "conditions"}, "Please choose one."),  # a reason of the other list
        ({"code": "other"}, "This is needed."),
        ({"code": "other", "note": " ... "}, "This is needed."),
        ({"code": "name", "note": "x" * 401}, "This is too long."),
    ],
)
def test_an_answer_without_its_reason_is_not_sent(desk, typed, field):
    case = kit.send(WOMAN)
    answer = do(desk, case, "send_back", **typed)
    assert answer.status_code == 400 and state(case) == S.WAITING
    assert 'id="do-send_back" open' in answer.content.decode()
    assert "Please check the marked fields." in kit.words(answer, "extProblem")


def test_an_action_nobody_offers_is_not_there(desk):
    case = kit.send(WOMAN)
    for action in ("", "delete", "withdraw"):
        assert do(desk, case, action, withdraw_reason="x").status_code == 404
    assert desk.get(reverse("training_request_action", args=[case.reference])).status_code == 405


# ── Withdrawing ─────────────────────────────────────────────────


def test_a_withdrawn_letter_counts_no_more(desk):
    case = kit.send(WOMAN, **kit.named())
    do(desk, case, "approve")
    assert do(desk, case, "withdraw", withdraw_reason="  ").status_code == 400
    assert letters.state_of(OfficialLetter.objects.get()) == letters.GENUINE
    answer = do(desk, case, "withdraw", withdraw_reason="It names the wrong company.")
    page = desk.get(answer["Location"])
    assert "The letter is withdrawn." in kit.words(page, "extNotice")
    assert "It names the wrong company." in kit.words(page, "caseAnswer")
    assert 'id="do-withdraw"' not in page.content.decode()
    letter = OfficialLetter.objects.get()
    assert (
        letters.state_of(letter) == letters.WITHDRAWN and letter.withdrawn_by_username == "member"
    )
    # Whoever has to look still can.
    assert desk.get(reverse("training_letter_file", args=[case.reference])).status_code == 200
    again = do(desk, case, "withdraw", withdraw_reason="once more")
    assert again.status_code == 409


# ── What is kept of it ──────────────────────────────────────────


def test_every_opening_and_every_answer_is_a_line_in_the_audit_log(desk):
    case = kit.send(WOMAN, **kit.named())
    secret = "Words that belong to the student alone."
    desk.get(reverse("training_request", args=[case.reference]))
    do(desk, case, "refuse", code="other", note="")
    do(desk, case, "send_back", code="other", note=secret)
    lines = list(AuditLog.objects.filter(action__startswith="training.").order_by("pk"))
    assert [(one.action, one.status) for one in lines] == [
        ("training.view", "success"),
        ("training.refuse", "deny"),
        ("training.send_back", "success"),
    ]
    for one in lines:
        kept = one.details_json
        assert case.reference in kept and str(WOMAN) in kept
        assert secret not in kept and kit.NAME_AR not in kept and "شركة" not in kept


def test_the_history_names_each_step_once(desk):
    case = kit.send(WOMAN)
    do(desk, case, "approve")
    do(desk, case, "withdraw", withdraw_reason="A test.")
    kinds = ServiceRequestEvent.objects.filter(request=case).order_by("created_at")
    assert list(kinds.values_list("kind", flat=True)) == ["SENT", "APPROVED", "WITHDRAWN"]


def test_the_switch_of_the_site_closes_the_desk(desk, settings):
    case = kit.send(WOMAN)
    settings.EXTENSIONS_ENABLED = False
    assert desk.get(LIST).status_code == 404
    assert desk.get(reverse("training_request", args=[case.reference])).status_code == 404
    assert do(desk, case, "approve").status_code == 404
    assert state(case) == S.WAITING


def test_while_the_older_roles_decide_the_menu_leads_only_the_superuser_here(head, settings):
    """These pages go by the new roles alone, so nobody else would get in."""

    def led(user) -> tuple[list[str], bool]:
        request = RequestFactory().get("/")
        request.user = User.objects.get(pk=user.pk)
        menu = get_sidebar_context(request)
        return [one["url"] for one in menu["service_links"]], menu["can_extensions"]

    boss = access_kit.keep_superuser()
    assert led(head) == led(boss) == ([LIST], True)
    settings.ACCESS_ROLES_ENABLED = False
    assert led(head) == ([], False) and led(boss) == ([LIST], True)


def test_the_desk_reads_in_arabic_too(desk, head):
    case = kit.send(WOMAN, **kit.named())
    arabic = kit.client(kit.member("member_ar"), "ar")
    said = kit.words(arabic.get(LIST))
    assert "بانتظار الاعتماد" in said and "خطابات التدريب" in arabic.get(LIST).content.decode()
    page = arabic.get(reverse("training_request", args=[case.reference]))
    assert "اعتماد وإصدار" in kit.words(page, "caseApprove")
    assert "الشروط اليوم" in kit.words(page)
