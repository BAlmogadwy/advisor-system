"""One timetable request as STAFF see it and act on it, through the real URLs, views and templates:
who gets in, what each person is offered in each status, what a press or a refusal gives back,
marks saved by the page's script, the history, messages, week, facts and links beside them, the
audit log, and that whatever a person typed stays text.

The rules underneath (scopes, moves, checks, wording) have their own modules. Words are taken
from the copy decks, and people are made up.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from django.test import Client
from django.urls import reverse

from core.models import (
    AuditLog,
    Student,
    TermSection,
    TermSectionMeeting,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestEvent,
)
from core.services import course_sections, days_said, student_otp
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as copy
from core.services import timetable_request_demand_copy as demand_copy
from core.services import timetable_request_staff as service
from core.services import timetable_request_staff_copy as scopy
from core.services.academic_settings import save_defaults
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.services.readable_names import course_name
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.request_demand_support import uploaded
from tests.test_timetable_request_send import every_kind_of_change, hold_a_lab
from tests.test_timetable_request_staff import SIDS, STATUSES, everything, row

pytestmark = pytest.mark.django_db

LANGUAGES = pytest.mark.parametrize("language", ["en", "ar"])
Event = TimetableRequestEvent.Kind
EVERY_ACTION = {*service.STAFF_ACTIONS}
#: Words nobody's page may run, end early or swallow.
HOSTILE = "</script><script>alert(\"x\")</script> & 'q' <b>"


# ── helpers ──────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _switched_on(settings, monkeypatch):
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch)


@pytest.fixture
def world() -> SimpleNamespace:
    return sp.build_world()


@pytest.fixture
def people(world) -> SimpleNamespace:
    return tr.make_people()


@pytest.fixture
def case(people) -> TimetableRequest:
    """Register SP211 and SP212, move SP202 to M2 and drop SP203, sent with a few words."""
    page, body, option = every_kind_of_change()
    return tr.send(page, body, option, note="I work in the evening.")


@pytest.fixture
def rows(people):
    """Makes a request of this advisor's student in any status, with one change to make."""
    Student.objects.create(
        student_id=SIDS["mine"], name="SAMPLE ROW", program=sp.PROGRAM, advisor_id=tr.ADVISOR
    )
    return row


def url_of(reference: str, *, action: bool = False) -> str:
    name = "staff_timetable_request" + ("_action" if action else "")
    return reverse(name, args=[reference])


def soup_of(response) -> BeautifulSoup:
    return BeautifulSoup(response.content.decode(), "html.parser")


def read(user, one, language: str = "en", *, client: Client | None = None) -> BeautifulSoup:
    """The request's page as ``user`` opens it."""
    response = (client or tr.client_of(user)).get(
        url_of(one.reference), headers={"accept-language": language}
    )
    assert response.status_code == 200
    page = soup_of(response)
    assert page.html["lang"] == language
    return page


def marked(one: TimetableRequest, **answers: str) -> dict[str, str]:
    """Marks as the form posts them: ``SP211="NOT_POSSIBLE:FULL"``."""
    return {
        f"{field}-{pk}": value
        for pk, mark in tr.marks(one, **answers).items()
        for field, value in zip(("answer", "reason"), mark, strict=True)
    }


def press(user, one, action: str, language: str = "en", *, client=None, script=False, **fields):
    """A button of the form pressed, or with ``script`` the page's script saving a mark."""
    headers = {"accept-language": language, **({"accept": "application/json"} if script else {})}
    if "version" not in fields:
        fields["version"] = TimetableRequest.objects.values_list("version", flat=True).get(
            pk=one.pk
        )
    return (client or tr.client_of(user)).post(
        url_of(one.reference, action=True), {"action": action, **fields}, headers=headers
    )


def taken(user, one, action: str, **fields) -> None:
    assert press(user, one, action, **fields).status_code == 302
    one.refresh_from_db()


def words(node) -> str:
    return " ".join(node.get_text(" ").split())


def same_words(markup: object) -> str:
    """A sentence of the copy deck as a reader has it."""
    return words(BeautifulSoup(str(markup), "html.parser"))


def offers(page) -> set[str]:
    return {button["value"] for button in page.select("#ttrForm button[name=action]")}


def shown_marks(page) -> dict[str, str]:
    """Each course and the mark its row carries in the form."""
    found = {}
    for job in page.select(".rq-job"):
        on = job.select_one("input[type=radio][checked]")
        why = job.select_one("select option[selected]")
        found[job["data-code"]] = ":".join(filter(None, (on and on["value"], why and why["value"])))
    return found


def stored_marks(page) -> dict[str, str]:
    """What the page tells its script is stored, whatever the form shows."""
    return {job["data-code"]: job["data-stored"].rstrip(":") for job in page.select(".rq-job")}


def shown_answers(page) -> dict[str, str]:
    """Each course and its answer in words, where nothing can be marked."""
    told = {job["data-code"]: job.select_one(".rq-told") for job in page.select(".rq-job")}
    return {code: words(answer) for code, answer in told.items() if answer}


def job_of(page, code: str):
    return page.select_one(f'.rq-job[data-code="{code}"]')


def history(page) -> list[str]:
    """What happened, and who did it where that is said; when stands after it."""
    found = []
    for line in page.select("#ttrHistory li"):
        assert line.select_one("small > time")
        found.append(" · ".join(words(one) for one in line.select("p, small > span")))
    return found


def lines_of_week(page, key: str = "ttrWeek") -> dict[str, str]:
    """A week in words: by itself what follows from the answers, or the one of another ``key``."""
    return {
        line.select_one(".plb-cd").text.strip(): words(line.small)
        for line in page.select(f"#{key}Lines li")
    }


def classes_of(page, key: str = "ttrWeek") -> list[dict]:
    return json.loads(page.select_one(f"#{key}").string)


# ── who gets in ──────────────────────────────────────────────────


@LANGUAGES
@pytest.mark.parametrize("who", ["other", "elsewhere"])
def test_a_request_outside_the_scope_reads_exactly_like_one_that_does_not_exist(
    people, case, who, language
):
    client = tr.client_of(getattr(people, who))
    before, missing = everything(case), "TTR-1999-00001"
    headers = {"accept-language": language}

    def body(response) -> str:
        assert response.status_code == 404
        # The address itself is on the page (the language form returns to it), and a token.
        html = response.content.decode().replace(case.reference, "REF").replace(missing, "REF")
        return re.sub(r'name="csrfmiddlewaretoken" value="\w+"', "", html)

    seen = [body(client.get(url_of(ref), headers=headers)) for ref in (case.reference, missing)]
    assert seen[0] == seen[1]
    told = BeautifulSoup(seen[0], "html.parser")
    assert words(told.select_one("#ttrUnavailable")) == str(
        scopy.refusal("CASE_NOT_FOUND", language)
    )
    for accept in ("text/html", "application/json"):
        posted = [
            body(
                client.post(
                    url_of(ref, action=True),
                    {"action": "save", "version": 0, **marked(case, SP211="DONE")},
                    headers={**headers, "accept": accept},
                )
            )
            for ref in (case.reference, missing)
        ]
        assert posted[0] == posted[1]
    assert everything(case) == before


def test_students_and_the_committee_are_refused_and_a_visitor_is_sent_to_sign_in(people, case):
    before = everything(case)
    student = Client()
    student.force_login(student_otp.provision_student_user(sp.SID))
    for client, status in (
        (student, 403),
        (tr.client_of(people.committee), 403),
        (Client(), 302),
    ):
        for response in (
            client.get(url_of(case.reference)),
            client.post(url_of(case.reference, action=True), {"action": "save", "version": 0}),
        ):
            assert response.status_code == status
            assert status == 403 or response.url.startswith(reverse("login"))
    assert everything(case) == before


def test_a_write_is_a_post_with_a_token_and_no_page_of_it_is_cached(people, case, settings):
    client = Client(enforce_csrf_checks=True)
    client.force_login(people.advisor)
    before = everything(case)
    assert press(people.advisor, case, "save", client=client).status_code == 403
    # Asked for by itself, as when the language is changed on a refused page: the request.
    opened = client.get(url_of(case.reference, action=True))
    assert (opened.status_code, opened.url) == (302, url_of(case.reference))
    assert everything(case) == before
    token = soup_of(client.get(url_of(case.reference))).select_one(
        "#ttrForm [name=csrfmiddlewaretoken]"
    )["value"]
    with_token = {"csrfmiddlewaretoken": token}
    assert press(people.advisor, case, "save", client=client, **with_token).status_code == 302
    client = tr.client_of(people.advisor)
    responses = [
        client.get(url_of(case.reference)),
        press(people.advisor, case, "ask", client=client),
        client.get(url_of("TTR-1999-00001")),
    ]
    settings.TIMETABLE_REQUESTS_ENABLED = False
    responses.append(client.get(url_of(case.reference)))
    assert [response.status_code for response in responses] == [200, 400, 404, 404]
    assert all("no-store" in response["Cache-Control"] for response in responses)
    # Switched off, a press writes nothing either.
    stored = everything(case)
    assert (
        press(people.advisor, case, "save", **marked(case, SP211="DONE"), client=client).status_code
        == 404
    )
    assert everything(case) == stored


# ── what is offered ──────────────────────────────────────────────


@pytest.mark.parametrize("who", ["advisor", "department", "admin"])
@pytest.mark.parametrize("status", STATUSES)
def test_a_page_offers_exactly_what_would_be_taken_and_pressing_it_works(rows, people, status, who):
    user = getattr(people, who)
    one = rows(status=status)
    page = read(user, one)
    offered = {name for name, on in service.offered(tr.staff(user), one).items() if on}
    assert offers(page) == offered
    # A field to write in stands only where its button does, and marks only where they are kept.
    assert bool(page.select_one("#ttrMessage")) == bool(offered & {"ask", "finish"})
    assert bool(page.select_one("#ttrNote")) == bool(offered & {"forward", "give_back"})
    assert bool(page.select(".rq-job input")) == ("save" in offered)
    assert bool(page.select_one("#ttrChecks")) == requests.is_open(one)
    assert len(page.select("#ttrRoot .btn-primary")) <= 1
    one.delete()
    for action in EVERY_ACTION:
        fresh = rows(status=status)
        said = {**marked(fresh, SP211="DONE"), "message": "Which one?", "note": "It is full."}
        response = press(user, fresh, action, **said)
        assert response.status_code == (302 if action in offered else 409), action
        fresh.delete()


@LANGUAGES
def test_the_page_is_whole_in_one_language_with_codes_and_times_isolated(people, case, language):
    """Whatever is neither a name, typed, nor isolated is in the page's own language."""
    taken(people.advisor, case, "save", **marked(case, SP211="NOT_POSSIBLE:FULL", SP202="DONE"))
    taken(people.advisor, case, "forward", note="Please open M1.")
    save_defaults(1448, 2, 1448, 2)
    pages = [read(people.department, case, language)]
    refused = press(people.department, case, "finish", language)
    assert refused.status_code == 400
    pages.append(soup_of(refused))
    tr.finish(case, people.department, SP212="DONE", SP203="NOT_POSSIBLE:LATER")
    pages.append(read(people.department, case, language))
    foreign = r"[A-Za-z]" if language == "ar" else r"[\u0600-\u06ff]"
    for page in pages:
        copied = page.select_one("#ttrCopy")["data-text"]
        assert re.search(r"[\u0600-\u06ff]", copied) is None or language == "ar"
        for node in page.select("[dir=auto], bdi[dir=ltr], time, .avatar, #ttrRoot script"):
            node.extract()
        parts = [page.title, *page.select(".page-header, .page-note, #ttrRoot")]
        said = " ".join(words(part) for part in parts)
        said = said.replace(case.reference, "")
        assert not re.search(foreign, said), re.findall(rf"\S*{foreign}\S*", said)
        assert not re.search(r"SP\d|\d\d:\d\d|\d{4}-\d\d|144\d", said), said


#: Marks for some of the changes, and for all of them.
SOME = {"SP211": "DONE", "SP212": "NOT_POSSIBLE:FULL"}
ALL = {**SOME, "SP202": "DONE", "SP203": "DONE"}


# ── what to read first, and whose it is ──────────────────────────


NOTE = "I work in the evening."
#: What the student, their advisor (first) and the department do to a request.
STEPS = {
    "mark": lambda case, people: taken(people.advisor, case, "save", **marked(case, SP211="DONE")),
    "ask": lambda case, people: taken(people.advisor, case, "ask", message="Would M2 do?"),
    "pass": lambda case, people: taken(people.advisor, case, "forward", note="It is full."),
    "finish": lambda case, people: tr.finish(case, people.advisor, **ALL),
    "finish, with words": lambda case, people: tr.finish(
        case, people.advisor, message="All done.", **ALL
    ),
    "department asks": lambda case, people: taken(
        people.department, case, "ask", message="Which day?"
    ),
    "return": lambda case, people: taken(
        people.department, case, "give_back", note="A seat is open."
    ),
    "reply": lambda case, people: requests.reply(
        student_id=sp.SID, reference=case.reference, body="Either."
    ),
    "add": lambda case, people: requests.follow_up(
        student_id=sp.SID, reference=case.reference, body="One more thing."
    ),
    "send back": lambda case, people: requests.reopen(
        student_id=sp.SID, reference=case.reference, version=case.version, body="Not there."
    ),
}


def after(case, people, steps) -> None:
    for step in steps:
        STEPS[step](case, people)
        case.refresh_from_db()


@LANGUAGES
@pytest.mark.parametrize(
    ("steps", "who", "expected", "whole"),
    [
        # Nothing by itself: what came with the request is the first of the messages.
        ([], "advisor", [], False),
        (["mark", "add"], "advisor", [], False),
        # An answer, after the question it answers.
        (
            ["ask", "reply"],
            "advisor",
            [("advisor", "Would M2 do?"), ("STUDENT_REPLY", "Either.")],
            False,
        ),
        (
            ["pass", "department asks", "reply"],
            "department",
            [("department", "Which day?"), ("STUDENT_REPLY", "Either.")],
            False,
        ),
        # An answer to somebody else's question is read with all that came before it.
        (
            ["mark", "department asks", "reply"],
            "advisor",
            [
                ("STUDENT_FOLLOWUP", NOTE),
                ("department", "Which day?"),
                ("STUDENT_REPLY", "Either."),
            ],
            True,
        ),
        (["finish", "send back"], "advisor", [("REOPENED", "Not there.")], False),
        (["finish, with words", "send back"], "advisor", [("REOPENED", "Not there.")], False),
        # What a colleague wrote as they passed it on.
        (["pass"], "department", [("STUDENT_FOLLOWUP", NOTE), ("advisor", "It is full.")], True),
        (["pass", "return"], "advisor", [("department", "A seat is open.")], False),
        (["pass", "return", "pass"], "department", [("advisor", "It is full.")], False),
    ],
)
def test_what_was_written_since_the_reader_did_their_part_is_read_first(
    people, case, steps, who, expected, whole, language
):
    after(case, people, steps)
    page = read(getattr(people, who), case, language)
    names = {name: getattr(people, name).get_full_name() for name in ("advisor", "department")}
    assert [
        (words(line.select_one(".talk-by [dir=auto]")), words(line.select_one(".talk-words")))
        for line in page.select("#ttrFirst li")
    ] == [
        (names.get(by) or same_words(scopy.event_text(by, language)), said) for by, said in expected
    ]
    # Above the changes, and not twice on one page when it is all there is.
    assert bool(page.select("#ttrFirst ~ section #ttrJobs")) == bool(expected)
    assert bool(page.select("#ttrMessages li")) != whole
    assert bool(page.select('#ttrFirst a[href="#ttrMessages"]')) == bool(expected and not whole)
    # One that came back still has the marks it was finished with, which the page then says.
    first = page.select_one("#ttrFirst")
    kept = bool(first) and scopy.strings(language)["first_sent_back"] in words(first)
    assert kept == ("send back" in steps) == (shown_marks(page) == ALL)
    assert page.select_one("#ttrElsewhere") is None
    # A tag says what nothing above the changes does.
    tags = {tag["data-tag"] for tag in page.select(".rq-named [data-tag]")}
    assert tags == ({"wrote"} if "add" in steps else set())


@LANGUAGES
@pytest.mark.parametrize(
    ("steps", "who", "elsewhere"),
    [
        ([], "department", "with_advisor"),
        (["ask"], "department", "with_advisor"),
        (["pass", "return"], "department", "with_advisor"),
        (["pass"], "advisor", "with_department"),
        (["pass", "department asks"], "advisor", "with_department"),
        # Taken up without being passed on, it cannot be given back.
        (["department asks"], "advisor", "department_took_up"),
        (["department asks", "reply"], "advisor", "department_took_up"),
        # It waits on the student, or on nobody.
        (["ask"], "advisor", ""),
        (["pass", "department asks"], "department", ""),
        (["finish"], "advisor", ""),
        (["finish"], "department", ""),
    ],
)
def test_one_that_somebody_else_has_is_said_to_be_theirs_and_gives_no_instruction(
    people, case, steps, who, elsewhere, language
):
    after(case, people, steps)
    page = read(getattr(people, who), case, language)
    assert page.select_one("#ttrFirst") is None and page.select_one("#ttrMessages li")
    t = scopy.strings(language)
    said = page.select_one("#ttrElsewhere")
    assert (words(said) if said else "") == (t[elsewhere] if elsewhere else "")
    assert (words(page.select_one("#ttrWorkTitle")) == t["col_changes"]) == bool(elsewhere)


def test_the_request_of_a_student_without_an_advisor_waits_on_the_department(people, case):
    Student.objects.filter(student_id=sp.SID).update(advisor_id="")
    page = read(people.department, case)
    assert words(page.select_one("#ttrMessages .talk-words")) == NOTE
    assert page.select_one("#ttrElsewhere") is None


@LANGUAGES
def test_where_nothing_was_written_there_is_nothing_to_read_first(people, rows, language):
    page = read(people.advisor, rows(), language)
    assert page.select_one("#ttrFirst") is None
    assert scopy.strings(language)["messages_empty"] in words(page.select_one("#ttrMessages"))


@LANGUAGES
@pytest.mark.parametrize("status", STATUSES)
def test_the_field_says_what_it_is_for_and_when_it_is_needed(rows, people, status, language):
    page = read(people.advisor, rows(status=status), language)
    label = page.select_one("label[for=ttrMessage]")
    assert bool(label) == bool(offers(page) & {"ask", "finish"})
    if label:
        t = scopy.strings(language)
        asks = "ask" in offers(page)
        wanted = t["message_label" if asks else "message_only_label"]
        assert words(label) == page.select_one("#ttrMessage")["placeholder"] == wanted
        assert (t["message_needed"] in words(page.select_one("#ttrMessageHint"))) == asks


@LANGUAGES
def test_what_is_not_possible_is_said_to_be_left_out_of_the_checks(people, case, language):
    """Beside the answers they say so themselves; who sees the checks alone is told."""
    said = scopy.text("check_without", language, courses=scopy.listed(["SP212"], language))

    def alone() -> str:
        response = tr.client_of(people.advisor).get(
            f"{url_of(case.reference)}?beside=1", headers={"accept-language": language}
        )
        return words(soup_of(response).select_one('[aria-labelledby="ttrBesideChecks"]'))

    assert same_words(said) not in alone()
    taken(people.advisor, case, "save", **marked(case, **SOME))
    assert same_words(said) in alone()
    page = read(people.advisor, case, language)
    assert page.select_one("#ttrChecksWithout") is None
    # Drawn as stored: there is nothing for the script to save.
    assert stored_marks(page) == shown_marks(page) == {**dict.fromkeys(ALL, ""), **SOME}


@LANGUAGES
def test_a_full_section_is_told_with_the_day_of_the_numbers(people, case, world, language):
    page = read(people.advisor, case, language)
    before = [words(line) for line in page.select("#ttrChecks [data-r=look]")]
    assert page.select_one("#ttrChecksSeats") is None
    section = world.sections["SP212", "M1"]
    TermSection.objects.filter(pk=section.pk).update(available_capacity=20, registered_count=20)
    page = read(people.advisor, case, language)
    (told,) = [
        line
        for line in (words(one) for one in page.select("#ttrChecks [data-r=look]"))
        if line not in before
    ]
    full = scopy.problem_text(checks.Problem(checks.SECTION_FULL, "SP212", "M1"), language)
    assert told == same_words(f"{full} {course_sections.text('instead_none', language)}")
    assert words(page.select_one("#ttrChecksSeats")) == same_words(
        demand_copy.text("seats_undated", language)
    )
    uploaded("M", "2026-12-21T09:00:00+00:00", term=(case.academic_year, case.term))
    page = read(people.advisor, case, language)
    assert words(page.select_one("#ttrChecksSeats")) == same_words(
        demand_copy.text("seats_on", language, date=days_said.day(date(2026, 12, 21), language))
    )


def _at_one_time(world, case: TimetableRequest) -> None:
    """The section of SP212 that is asked for meets when the one of SP211 does, as it was sent and
    by now."""
    stored = case.asked["meetings"]
    others = [one for one in stored if one["code"] != "SP212"]
    there = [{**one, "code": "SP212"} for one in stored if one["code"] == "SP211"]
    case.asked = {**case.asked, "meetings": [*others, *there]}
    case.save(update_fields=["asked"])
    wanted = {
        code: world.sections[code, case.changes.get(course_code=code).to_section]
        for code in ("SP211", "SP212")
    }
    times = wanted["SP211"].meetings.order_by("pk").values("day", "start_time", "end_time")
    for meeting, time in zip(wanted["SP212"].meetings.order_by("pk"), list(times), strict=True):
        TermSectionMeeting.objects.filter(pk=meeting.pk).update(**time)


@LANGUAGES
def test_two_classes_at_one_time_are_said_first_with_what_would_undo_it(
    people, world, case, language
):
    """Said and never refused: the person who answers may still find a place for both."""
    assert read(people.advisor, case, language).select_one(".rq-clash") is None
    _at_one_time(world, case)
    page = read(people.advisor, case, language)
    (box,) = page.select("#ttrChecks .rq-clash")
    assert box["role"] == "alert"
    first = page.select_one("#ttrFound").find(["div", "ul", "p"])
    assert first is box, "before anything else that the checks found"
    assert words(box.b) == scopy.strings(language)["clash_one"]
    ways = {button["data-refuse"]: words(button) for button in box.select("button")}
    assert ways == {
        str(case.changes.get(course_code=code).pk): same_words(
            scopy.text("refuse", language, course=code)
        )
        for code in ("SP211", "SP212")
    }
    # Both at one time: the week draws them so, and the words the student will read say it too.
    done = {code: "DONE" for code in ALL}
    taken(people.advisor, case, "save", **marked(case, **done))
    page = read(people.advisor, case, language)
    (told,) = page.select("#ttrRead .rq-same")
    assert all(code in words(told) for code in ("SP211", "SP212"))
    # One of them is not possible: nothing meets at one time any more.
    taken(people.advisor, case, "save", **marked(case, **{**done, "SP212": "NOT_POSSIBLE:FULL"}))
    page = read(people.advisor, case, language)
    assert page.select(".rq-clash, .rq-same") == []


@LANGUAGES
@pytest.mark.parametrize("together", [False, True], ids=["apart", "two at one time"])
def test_the_words_before_finishing_are_those_the_student_reads_after_it(
    people, world, case, language, together
):
    if together:
        _at_one_time(world, case)
    answers = {**dict.fromkeys(ALL, "DONE"), "SP203": "NOT_POSSIBLE:PORTAL_REFUSED"}
    taken(people.advisor, case, "save", **marked(case, **answers))
    before = read(people.advisor, case, language).select_one("#ttrRead")
    student = sp.student_client(headers={"accept-language": language})
    address = reverse("student_timetable_request", args=[case.reference])
    assert words(before.b) not in words(soup_of(student.get(address)).main)
    taken(people.advisor, case, "finish", **marked(case, **answers))
    page = soup_of(student.get(address))
    assert words(page.select_one("#ttrTitle")) == words(before.b)
    told = dict(words(line).split(": ", 1) for line in before.select("li .pill-status"))
    assert len(told) == len(ALL)
    assert {section.split()[0]: said for section, said in told.items()} == {
        row["data-change"]: words(row.select_one(".pill-status"))
        for row in page.select("#asked [data-change]")
    }
    # That two classes meet at one time is said on both sides, or on neither.
    at_one_time = [words(line) for line in before.select(".rq-same")]
    assert len(at_one_time) == together
    assert [words(line) for line in page.select("#asked .rq-same")] == at_one_time


# ── a refused press ──────────────────────────────────────────────


LONG = "x" * (service.STAFF_TEXT_MAX_CHARS + 1)


@LANGUAGES
@pytest.mark.parametrize(
    ("action", "answers", "text", "code", "at"),
    [
        ("ask", SOME, " \n ", "BODY_REQUIRED", "message"),
        ("finish", ALL, LONG, "BODY_TOO_LONG", "message"),
        ("ask", SOME, "bad" + chr(1), "BODY_INVALID", "message"),
        ("forward", SOME, "", "BODY_REQUIRED", "note"),
        ("give_back", SOME, "", "BODY_REQUIRED", "note"),
        ("finish", SOME, "Kept words.", "NOT_ALL_MARKED", "SP202"),
        ("finish", {**ALL, "SP212": "NOT_POSSIBLE"}, "Kept words.", "REASON_REQUIRED", "SP212"),
        ("finish", {**ALL, "SP212": "NOT_POSSIBLE:OTHER"}, "", "MESSAGE_REQUIRED", "message"),
        ("save", {**SOME, "SP203": "PERHAPS"}, "Kept words.", "ANSWER_UNKNOWN", "SP203"),
        ("explode", SOME, "Kept words.", "NOT_ALLOWED", ""),
    ],
    ids=[
        "no question",
        "too long",
        "not storable",
        "no note",
        "no note back",
        "not all marked",
        "no reason",
        "other reason, no words",
        "unknown answer",
        "unknown action",
    ],
)
def test_a_refusal_says_why_on_top_and_at_its_field_and_keeps_what_was_typed(
    people, case, action, answers, text, code, at, language
):
    user = people.advisor
    if action == "give_back":
        taken(people.advisor, case, "forward", note="It is full.")
        user = people.department
    before = everything(case)
    field = "note" if action in ("forward", "give_back") else "message"
    response = press(user, case, action, language, **marked(case, **answers), **{field: text})
    assert response.status_code == 400
    assert everything(case) == before
    page = soup_of(response)
    course = at if at.startswith("SP") else "SP212" if code == "MESSAGE_REQUIRED" else ""
    sentence = same_words(scopy.refusal(code, language, course=course, action=action))
    (error,) = page.select("#ttfErrors p")
    assert words(error) == sentence
    assert page.select_one("#ttfErrors")["role"] == "alert"

    wrong = page.select("[aria-invalid=true]")
    if at:
        (control,) = wrong
        assert control["name"] == at or control in job_of(page, at).select("select")
        assert error["id"] in control["aria-describedby"].split()
        assert sentence in [words(said) for said in page.select(".ux-field-error")]
    else:
        assert not wrong
    ids = Counter(node["id"] for node in page.select("[id]"))
    assert max(ids.values()) == 1
    for node in page.select("#ttrRoot [aria-describedby], #ttrRoot [aria-labelledby]"):
        named = f"{node.get('aria-describedby', '')} {node.get('aria-labelledby', '')}"
        assert set(named.split()) <= set(ids)
    assert at != "note" or page.select_one("#ttrHandOver").has_attr("open")

    kept = page.select_one(f"textarea[name={field}]").text
    assert kept.strip() == text.strip()
    expected = {"SP211": "", "SP212": "", "SP202": "", "SP203": "", **answers}
    assert shown_marks(page) == {
        code: "" if mark == "PERHAPS" else mark for code, mark in expected.items()
    }
    assert set(stored_marks(page).values()) == {""}, "nothing of a refused press is stored"


@LANGUAGES
def test_a_request_somebody_else_changed_is_drawn_as_it_is_now_with_who_and_when(
    people, case, language
):
    old = case.version
    taken(people.department, case, "save", **marked(case, SP211="NOT_POSSIBLE:FULL"))
    when = read(people.admin, case, language).select("#ttrHistory time")[-2].text
    before = everything(case)
    response = press(
        people.advisor,
        case,
        "ask",
        language,
        version=old,
        message="Would M2 do?",
        note="For the head.",
        **marked(case, SP211="DONE", SP212="DONE"),
    )
    assert response.status_code == 409
    assert everything(case) == before
    page = soup_of(response)
    said = words(page.select_one("#ttfErrors p"))
    by = scopy.text(
        "changed_by",
        language,
        name=scopy.person(people.department.get_full_name()),
        time=scopy.person(when),
    )
    assert said == f"{same_words(scopy.refusal('CASE_CHANGED', language))} {same_words(by)}"
    assert f"<bdi>{people.department.get_full_name()}</bdi>" in response.content.decode()
    assert page.select_one("#ttrMessage").text == "Would M2 do?"
    assert page.select_one("#ttrNote").text == "For the head."
    assert shown_marks(page) == {
        "SP211": "NOT_POSSIBLE:FULL",
        "SP212": "",
        "SP202": "",
        "SP203": "",
    }
    # Read again, it can be acted on: the page names the version it shows, and Safari, coming
    # back, would put the one it was left with there.
    version = page.select_one("#ttrVersion")
    assert (version["value"], version["autocomplete"]) == (str(case.version), "off")


def test_a_refusal_is_not_drawn_for_someone_who_has_just_lost_the_request(
    people, case, monkeypatch
):
    def moved_then_refused(*_args, **_fields):
        Student.objects.filter(student_id=sp.SID).update(advisor_id=tr.OTHER_ADVISOR)
        raise requests.RequestRefused("BODY_REQUIRED", status=400)

    monkeypatch.setattr(service, "ask", moved_then_refused)
    response = press(people.advisor, case, "ask")
    assert response.status_code == 404
    assert str(sp.SID) not in response.content.decode()


@pytest.mark.parametrize("script", [False, True])
@pytest.mark.parametrize(
    ("action", "english", "arabic"),
    [
        ("ask", "your question to the student", "السؤال إلى الطالب"),
        ("forward", "what the department should do", "المطلوب من القسم"),
        ("give_back", "what was done or decided", "ما تم أو تقرر"),
    ],
)
def test_an_empty_field_is_refused_by_what_belongs_in_it(
    people, case, action, english, arabic, script
):
    user = people.advisor
    if action == "give_back":
        taken(user, case, "forward", note="It is full.")
        user = people.department
    for language, wanted in (("en", english), ("ar", arabic)):
        response = press(user, case, action, language, script=script)
        assert response.status_code == 400
        found = (
            response.json()["error"]
            if script
            else words(soup_of(response).select_one("#ttfErrors"))
        )
        assert wanted in found


def test_a_student_who_wrote_meanwhile_is_named_as_the_student(people, case):
    old = case.version
    requests.follow_up(student_id=sp.SID, reference=case.reference, body="One more thing.")
    page = soup_of(press(people.advisor, case, "save", version=old))
    assert scopy.strings("en")["history_student"] in words(page.select_one("#ttfErrors p"))


def test_a_stale_page_with_another_mistake_shows_what_a_colleague_marked(people, case):
    """Refused for its missing words first, the page would carry the new version with the old
    marks, and the next press would write them over the colleague's."""
    old = case.version
    taken(people.department, case, "save", **marked(case, SP211="NOT_POSSIBLE:FULL"))
    stale = marked(case, SP211="", SP212="DONE")
    response = press(people.advisor, case, "ask", version=old, message=" ", **stale)
    assert (response.status_code, shown_marks(soup_of(response))["SP211"]) == (
        409,
        "NOT_POSSIBLE:FULL",
    )


@pytest.mark.parametrize(("field", "meanwhile"), [("message", "finish"), ("note", "forward")])
def test_words_typed_are_kept_when_the_page_no_longer_has_their_field(
    people, case, field, meanwhile
):
    old, said = case.version, f"Twenty minutes of careful words.\n{HOSTILE}"
    twin = tr.staff_user("ttr-page-twin", "ADVISOR", advisor_id=tr.ADVISOR)
    fields = {**marked(case, **ALL), "note": "It is full."}
    taken(twin, case, meanwhile, **fields)
    action = "ask" if field == "message" else "forward"
    response = press(people.advisor, case, action, version=old, **{field: said})
    assert response.status_code == 409
    page = soup_of(response)
    kept = page.select_one("#ttrUnsent .rq-words")
    assert [line.strip() for line in kept.strings if line.strip()] == said.split("\n")
    assert not page.select(f"[name={field}]")


@pytest.mark.parametrize(("action", "field"), [("ask", "message"), ("forward", "note")])
def test_words_the_page_has_a_field_for_are_in_it_and_nowhere_else(people, case, action, field):
    words_typed = "Too many words. " * 200
    page = soup_of(press(people.advisor, case, action, **{field: words_typed}))
    assert page.select_one(f"[name={field}]").text.strip() == words_typed.strip()
    assert not page.select("#ttrUnsent")


def test_marks_of_another_version_are_never_drawn_whatever_was_wrong(people, case, monkeypatch):
    """A colleague's mark lands between the refusal and the page it comes back with."""
    real = service.ask

    def ask(*args, **kwargs):
        try:
            return real(*args, **kwargs)
        finally:
            taken(people.department, case, "save", **marked(case, SP211="NOT_POSSIBLE:FULL"))

    monkeypatch.setattr(service, "ask", ask)
    response = press(people.advisor, case, "ask", message=" ", **marked(case, SP211="DONE"))
    page = soup_of(response)
    assert (response.status_code, shown_marks(page)["SP211"]) == (409, "NOT_POSSIBLE:FULL")
    assert page.select_one("#ttrVersion")["value"] == str(case.version)
    assert same_words(scopy.refusal("CASE_CHANGED", "en")) in words(page.select_one("#ttfErrors"))


def test_an_unknown_action_of_a_stale_page_does_not_draw_its_marks_either(people, case):
    old, stale = case.version, marked(case, SP211="DONE")
    taken(people.department, case, "save", **marked(case, SP211="NOT_POSSIBLE:FULL"))
    response = press(people.advisor, case, "dance", version=old, **stale)
    assert shown_marks(soup_of(response))["SP211"] == "NOT_POSSIBLE:FULL"


# ── marks ────────────────────────────────────────────────────────


def test_only_a_mark_that_is_posted_changes_one(people, rows, case):
    """Not posted keeps it, posted empty takes it off, a reason alone is no answer, and a change
    of another request is nobody's here."""
    strange = rows()
    taken(
        people.advisor,
        case,
        "save",
        **marked(case, SP211="DONE", SP212="NOT_POSSIBLE:FULL", SP203="DONE"),
    )
    reason_alone = {
        f"reason-{pk}": reason
        for pk, (_, reason) in tr.marks(
            case, SP202="NOT_POSSIBLE:FULL", SP203="NOT_POSSIBLE:LATER"
        ).items()
    }
    taken(
        people.advisor,
        case,
        "save",
        **marked(case, SP211=""),
        **reason_alone,
        **marked(strange, SP211="DONE"),
    )
    kept = {"SP211": "", "SP212": "NOT_POSSIBLE:FULL", "SP202": "", "SP203": "DONE"}
    assert tr.answers_of(case) == kept
    assert tr.answers_of(strange) == {"SP211": ""}
    page = read(people.advisor, case)
    assert shown_marks(page) == kept
    assert words(page.select_one("#ttrCount")) == scopy.plain("count_some", "en", n=2, all=4)
    taken(people.advisor, case, "save", **marked(case, SP211="DONE", SP202="DONE"))
    counted = words(read(people.advisor, case).select_one("#ttrCount"))
    assert counted == scopy.strings("en")["will_read"]


@LANGUAGES
def test_the_count_says_which_answer_has_no_reason_rather_than_that_all_is_done(
    people, case, language
):
    """Every change is marked, and still it cannot be finished."""

    def count_after(**marks: str) -> str:
        taken(people.advisor, case, "save", **marked(case, **marks))
        return words(read(people.advisor, case, language).select_one("#ttrCount"))

    counted = count_after(SP211="NOT_POSSIBLE:FULL", SP212="NOT_POSSIBLE", SP202="DONE")
    assert counted == scopy.plain("count_some", language, n=3, all=4)
    counted = count_after(SP203="NOT_POSSIBLE")
    assert counted == scopy.plain("count_reason", language, course="SP212")
    refused = press(people.advisor, case, "finish", language)
    assert refused.status_code == 400
    assert counted == words(soup_of(refused).select_one("#ttrCount"))


@LANGUAGES
@pytest.mark.parametrize(
    ("before", "who", "warned"),
    [
        ("save", "advisor", False),
        ("save", "department", True),
        ("save", "admin", True),
        ("forward", "department", False),
        ("", "department", False),
        # It can be finished and not asked about: a question is waiting already.
        ("ask", "department", False),
    ],
)
def test_whoever_asks_is_told_when_the_answer_goes_to_the_advisor(
    people, case, before, who, warned, language
):
    """The question would be asked, and the reply never seen where it was asked."""
    if before:
        said = {
            "save": marked(case, SP211="DONE"),
            "forward": {"note": "It is full."},
            "ask": {"message": "Which section?"},
        }
        taken(people.advisor, case, before, **said[before])
    hint = read(getattr(people, who), case, language).select_one("#ttrMessageFor")
    assert (scopy.strings(language)["reply_to_advisor"] in words(hint)) == warned


@LANGUAGES
def test_the_script_saves_a_mark_and_leaves_no_notice(people, case, language):
    client = tr.client_of(people.advisor)
    save = marked(case, SP211="DONE")
    response = press(people.advisor, case, "save", language, client=client, script=True, **save)
    case.refresh_from_db()
    told = response.json()
    parts = BeautifulSoup(told.pop("parts"), "html.parser")
    assert (response.status_code, told) == (
        200,
        {
            "version": case.version,
            "status": scopy.status_label("IN_REVIEW", language, mine=True),
            "status_code": "IN_REVIEW",
        },
    )
    # With it comes what now follows from the answers, each part as the page itself draws it.
    page = read(people.advisor, case, language)
    places = [part["data-into"] for part in parts.select("[data-into]")]
    assert {"ttrFound", "ttrRead", "ttrWeekOf-answers"} <= set(places)
    for part in parts.select("[data-into]"):
        assert words(part) == words(page.select_one(f"#{part['data-into']}")), part["data-into"]
    assert tr.answers_of(case)["SP211"] == "DONE"
    assert not read(people.advisor, case, language, client=client).select("#ttfNotice")


@LANGUAGES
@pytest.mark.parametrize(
    ("action", "answer", "version", "code", "status"),
    [
        ("save", "PERHAPS", 0, "ANSWER_UNKNOWN", 400),
        ("save", "DONE", 7, "CASE_CHANGED", 409),
        ("change", "DONE", 0, "NOT_ALLOWED", 409),
        ("explode", "DONE", 0, "NOT_ALLOWED", 400),
    ],
)
def test_the_script_is_refused_in_plain_words_and_leaves_no_notice(
    people, case, action, answer, version, code, status, language
):
    client, before = tr.client_of(people.advisor), everything(case)
    response = press(
        people.advisor,
        case,
        action,
        language,
        client=client,
        script=True,
        version=version,
        **marked(case, SP211=answer),
    )
    markup = str(scopy.refusal(code, language, course="SP211"))
    sentence = BeautifulSoup(markup, "html.parser").get_text()
    assert (response.status_code, response.json()) == (status, {"error": sentence, "code": code})
    assert everything(case) == before
    page = read(people.advisor, case, language, client=client)
    assert not page.select("#ttfNotice, #ttfErrors")


def test_the_script_is_told_in_json_that_a_request_is_not_found(people, case):
    """The student moved to another advisor while the page was open."""
    Student.objects.filter(student_id=sp.SID).update(advisor_id=tr.OTHER_ADVISOR)
    response = press(people.advisor, case, "save", script=True, **marked(case, SP211="DONE"))
    assert response.status_code == 404
    assert response["Content-Type"].startswith("application/json")
    assert response.json()["code"] == "CASE_NOT_FOUND"


@pytest.mark.parametrize(
    ("who", "action", "status"),
    [
        ("advisor", "ask", "NEEDS_INFORMATION"),
        ("advisor", "forward", "FORWARDED"),
        ("department", "give_back", "IN_REVIEW"),
        ("advisor", "finish", "FINISHED"),
        ("advisor", "change", "IN_REVIEW"),
    ],
)
def test_a_script_is_told_the_version_and_status_the_action_left(people, case, who, action, status):
    if action == "give_back":
        taken(people.advisor, case, "forward", note="It is full.")
    if action == "change":
        taken(people.advisor, case, "finish", **marked(case, **ALL))
    fields = {**marked(case, **ALL), "message": "Would M2 do?", "note": "Please look."}
    response = press(getattr(people, who), case, action, script=True, **fields)
    case.refresh_from_db()
    told = response.json()
    assert (told["version"], told["status_code"]) == (case.version, case.status)
    assert case.status == status


def test_a_notice_is_said_only_of_the_request_it_is_about(people, case, rows):
    """The answer to the press was lost on its way, and another request is opened."""
    other = rows("mine")
    client = tr.client_of(people.advisor)
    pressed = press(None, case, "save", client=client, **marked(case, SP211="DONE"))
    assert pressed.status_code == 302
    assert not read(None, other, client=client).select("#ttfNotice")


# ── after a press ────────────────────────────────────────────────


HAND_ON = {
    "ask": ("advisor", "SUBMITTED", "ASKED"),
    "finish": ("advisor", "SUBMITTED", "FINISHED"),
    "forward": ("advisor", "SUBMITTED", "FORWARDED"),
    "give_back": ("department", "FORWARDED", "GIVEN_BACK"),
}


@LANGUAGES
@pytest.mark.parametrize("action", HAND_ON)
def test_a_request_handed_on_is_said_once_and_leads_to_the_next_that_waits(
    people, rows, action, language
):
    who, status, notice = HAND_ON[action]
    user, client = getattr(people, who), tr.client_of(getattr(people, who))
    Student.objects.create(student_id=SIDS["elsewhere"], program="ZZZ", advisor_id="9009")
    rows("elsewhere", status)  # Older, and not this person's to open.
    one, following = rows(status=status), rows(status=status)
    said = {"message": "Which one?", "note": "It is full."}
    for current, after in ((one, following), (following, None)):
        response = press(
            user, current, action, language, client=client, **marked(current, SP211="DONE"), **said
        )
        assert (response.status_code, response.url) == (302, url_of(current.reference))
        page = read(user, current, language, client=client)
        shown = page.select_one("#ttfNotice")
        link = shown.select_one("#ttrNext")
        none = "" if after else f" {scopy.strings(language)['none_next']}"
        assert words(shown.p) == f"{scopy.notice(notice, language)}{none}"
        assert (link and link["href"]) == (after and url_of(after.reference))
        if after:
            assert client.get(link["href"]).status_code == 200
        assert not read(user, current, language, client=client).select("#ttfNotice")


def test_a_request_that_comes_straight_back_is_not_its_own_next(people, rows):
    """Given back to an advisor who has no account, it waits on the department again."""
    one = rows(status="FORWARDED")
    Student.objects.filter(student_id=one.student_id).update(advisor_id="9009")
    client = tr.client_of(people.department)
    press(people.department, one, "give_back", client=client, note="M1 is open now.")
    assert service.action_count(tr.staff(people.department)) == 1
    assert not read(people.department, one, client=client).select("#ttrNext")


@pytest.mark.parametrize(
    ("action", "status", "notice"),
    [("save", "SUBMITTED", "SAVED"), ("change", "FINISHED", "CHANGING")],
)
def test_what_stays_with_this_person_offers_no_next_request(people, rows, action, status, notice):
    client = tr.client_of(people.advisor)
    one, _waiting = rows(status=status), rows()
    assert (
        press(people.advisor, one, action, client=client, **marked(one, SP211="DONE")).status_code
        == 302
    )
    shown = read(people.advisor, one, client=client).select_one("#ttfNotice")
    assert words(shown) == str(scopy.notice(notice, "en"))


def test_every_opening_and_every_action_is_audited_without_what_was_typed(people, case):
    typed = "SENTINEL words"
    said = {"message": typed, "note": typed}
    log = AuditLog.objects.filter(action__startswith="timetable_request.").order_by("id")
    start = log.count()
    read(people.advisor, case)
    read(people.advisor, case)
    press(people.advisor, case, "finish", **said, **marked(case, SP211="DONE"))
    press(people.advisor, case, typed, **said)
    press(people.advisor, case, "save", script=True, version=99, **said)
    press(people.advisor, case, "save", script=True, **said, **marked(case, SP211="DONE"))
    press(people.advisor, case, "ask", **said)
    written = list(log)[start:]
    assert [(entry.action.partition(".")[2], entry.status) for entry in written] == [
        ("case_view", "allow"),
        ("case_view", "allow"),
        ("finish", "deny"),
        ("unknown", "deny"),
        ("save", "deny"),
        ("save", "success"),
        ("ask", "success"),
    ]
    for entry in written:
        assert json.loads(entry.details_json)["reference"] == case.reference
        assert entry.actor_username == people.advisor.username
        assert "SENTINEL" not in f"{entry.details_json}{entry.error_text}{entry.endpoint}"
    codes = [json.loads(entry.details_json).get("reason_code") for entry in written]
    assert codes[2:5] == ["NOT_ALL_MARKED", "NOT_ALLOWED", "CASE_CHANGED"]


def test_the_one_the_list_shows_by_itself_is_not_opened_by_anybody(people, case):
    """Its student reads whether somebody has opened it: that takes a press."""
    client = tr.client_of(people.advisor)

    def beside(how: str):
        response = client.get(f"{url_of(case.reference)}?beside={how}")
        assert response.status_code == 200
        return soup_of(response), case.events.filter(kind=Event.VIEWED).count()

    by_itself, opened = beside("first")
    assert opened == 0
    pressed, opened = beside("1")
    assert opened == 1
    for page in (by_itself, pressed):
        # The part alone, for the frame that stands beside the list.
        assert page.find(["html", "main", "nav"]) is None
        (part,) = page.find_all(recursive=False)
        assert part.has_attr("data-beside-part")
        assert part.select("form, textarea, input") == [], "it is answered on its own page"
        assert part.select(f'a[href="{url_of(case.reference)}"]')
    log = AuditLog.objects.filter(action="timetable_request.case_view")
    assert log.count() == 2, "whoever reads of a student is on file either way"


@LANGUAGES
def test_the_ones_that_wait_lead_to_each_other(people, rows, language):
    """In the order of the list. Somebody who has one alone is not told that it is 1 of 1."""
    one = rows()
    assert read(people.advisor, one, language).select_one("#ttrQueue") is None
    waiting = [one, rows(), rows()]
    done = rows(status="FINISHED")
    order = list(
        service.in_tab(tr.staff(people.advisor), "action").values_list("reference", flat=True)
    )
    assert sorted(order) == sorted(each.reference for each in waiting)
    for n, reference in enumerate(order):
        queue = read(people.advisor, TimetableRequest(reference=reference), language).select_one(
            "#ttrQueue"
        )
        assert words(queue.span) == same_words(scopy.text("queue", language, n=n + 1, all=3))
        # There is none before the first and none after the last.
        beside = [order[n - 1] if n else None, order[n + 1] if n < 2 else None]
        assert [link.get("href") for link in queue.select("a")] == [
            url_of(other) if other else None for other in beside
        ]
    assert read(people.advisor, done, language).select_one("#ttrQueue") is None


# ── what the page says of the request ────────────────────────────


@LANGUAGES
def test_the_history_shows_of_one_persons_marks_in_a_row_the_last_for_each_course(
    people, case, language
):
    def save(user, **answers):
        taken(user, case, "save", **marked(case, **answers))

    save(people.advisor, SP211="DONE")
    save(people.advisor, SP212="DONE")
    save(people.advisor, SP211="NOT_POSSIBLE:FULL")
    save(people.department, SP211="DONE")
    save(people.advisor, SP211="")
    taken(people.advisor, case, "ask", message="Would M2 do?")
    requests.reply(student_id=sp.SID, reference=case.reference, body="Yes.")
    save(people.advisor, SP212="NOT_POSSIBLE:LATER")

    def line(user, kind, course="", mark=""):
        said = same_words(scopy.event_text(kind, language, course=course, mark=mark))
        return f"{said} · {user.get_full_name()}" if user else said

    advisor, department = people.advisor, people.department
    assert history(read(advisor, case, language)) == [
        line(None, "SUBMITTED"),
        line(advisor, "ANSWERED", "SP212", "DONE"),
        line(advisor, "ANSWERED", "SP211", "NOT_POSSIBLE:FULL"),
        line(department, "ANSWERED", "SP211", "DONE"),
        line(advisor, "ANSWERED", "SP211"),
        line(advisor, "STAFF_MESSAGE"),
        line(None, "STUDENT_REPLY"),
        line(advisor, "ANSWERED", "SP212", "NOT_POSSIBLE:LATER"),
        line(advisor, "VIEWED"),
    ]


@LANGUAGES
def test_messages_say_who_wrote_and_which_only_staff_read(people, case, language):
    taken(people.advisor, case, "forward", note="Please open M1.")
    taken(people.department, case, "ask", message="Would M2 do?")
    t = scopy.strings(language)
    thread = [
        (
            words(message.select_one(".talk-by [dir=auto]")),
            words(message.select_one(".talk-words")),
            [words(tag) for tag in message.select(".talk-by > span")],
        )
        for message in read(people.advisor, case, language).select("#ttrMessages li")
    ]
    assert thread == [
        (t["from_student"], "I work in the evening.", []),
        (people.advisor.get_full_name(), "Please open M1.", [t["internal"]]),
        (people.department.get_full_name(), "Would M2 do?", []),
    ]


@LANGUAGES
def test_a_request_that_is_over_shows_what_the_student_was_told(people, case, language):
    tr.finish(case, people.advisor, **ALL)
    told = {
        "SP211": scopy.mark_text("DONE", language),
        "SP212": f"{scopy.strings(language)['not_possible']} {scopy.reason_label('FULL', language)}",
        "SP202": scopy.mark_text("DONE", language),
        "SP203": scopy.mark_text("DONE", language),
    }
    assert shown_answers(read(people.advisor, case, language)) == told
    # Opened again to be corrected, it carries the marks as they are now.
    taken(people.advisor, case, "change")
    taken(people.advisor, case, "save", **marked(case, SP211="NOT_POSSIBLE:LATER"))
    assert shown_marks(read(people.advisor, case, language)) == {
        **ALL,
        "SP211": "NOT_POSSIBLE:LATER",
    }
    tr.finish(case, people.advisor, SP211="DONE")
    requests.confirm(student_id=sp.SID, reference=case.reference, version=case.version)
    page = read(people.advisor, case, language)
    assert (offers(page), shown_answers(page)) == (set(), told)


def test_marks_the_student_was_never_told_are_no_answers_of_a_withdrawn_request(people, case):
    taken(people.advisor, case, "save", **marked(case, SP211="NOT_POSSIBLE:FULL"))
    taken(people.advisor, case, "ask", message="Would M2 do?")
    requests.withdraw(student_id=sp.SID, reference=case.reference)
    page = read(people.advisor, case)
    assert shown_answers(page) == {}
    assert words(page.select_one("#ttrWorkTitle")) == scopy.strings("en")["col_changes"]


@LANGUAGES
def test_the_students_figures_are_those_of_today(people, case, language):
    t = scopy.strings(language)
    total = sum(hours for _, _, hours, _, _ in sp.COURSES.values())
    passed = same_words(scopy.text("fact_passed_of", language, done=7, total=total))
    hours = same_words(scopy.text("fact_now", language, hours=copy.credits_text(8, language)))

    def facts() -> list[str]:
        return [words(one) for one in read(people.advisor, case, language).select(".rq-facts > *")]

    then = facts()
    assert then[:5] == [str(sp.SID), sp.PROGRAM, f"{t['fact_gpa']} 3.42", passed, hours]
    assert then[5].startswith(f"{t['fact_graduates']}: ") and len(then) == 6
    Student.objects.filter(student_id=sp.SID).update(gpa=None)
    assert facts() == [then[0], then[1], *then[3:]], "a figure nobody has is not there"
    tr.finish(case, people.advisor, **ALL)
    assert hours not in facts()


@LANGUAGES
def test_tags_and_the_note_about_another_term_are_said_only_when_true(people, case, language):
    t = scopy.strings(language)

    def tags() -> dict[str, str]:
        page = read(people.advisor, case, language)
        return {tag["data-tag"]: words(tag) for tag in page.select(".rq-named [data-tag]")}

    assert tags() == {}
    assert not read(people.advisor, case, language).select("#ttrOtherTerm")
    taken(people.advisor, case, "save", **marked(case, SP211="DONE"))
    requests.follow_up(student_id=sp.SID, reference=case.reference, body="One more thing.")
    Student.objects.filter(student_id=sp.SID).update(status=EXPECTED_GRADUATE_STATUS)
    assert tags() == {key: t[key] for key in ("wrote", "final_term")}
    case.refresh_from_db()
    tr.finish(case, people.advisor, **ALL)
    requests.reopen(
        student_id=sp.SID,
        reference=case.reference,
        version=case.version,
        body="It is not there.",
    )
    # That it came back, and with which words, stands above the changes.
    assert tags() == {"final_term": t["final_term"]}

    save_defaults(1448, 2, 1448, 2)
    note = read(people.advisor, case, language).select_one("#ttrOtherTerm")
    assert words(note) == same_words(
        scopy.text("other_term", language, term=copy.bdi(sp.TERM), year=copy.bdi(sp.YEAR))
    )


@LANGUAGES
def test_the_list_to_copy_is_the_student_then_a_line_of_plain_text_for_each_change(
    people, case, language
):
    def times(*days: str, hours: str) -> str:
        comma = copy.strings(language)["list_separator"]
        names = [copy.SHORT_DAY[day][language == "ar"] for day in days]
        return f"{comma.join(names)} {hours}"

    section = case.changes.get(course_code="SP211").to_section
    days = {"M1": ("SUN", "TUE"), "M2": ("MON", "WED")}[section]
    add, change, drop = (copy.kind_label(kind, language) for kind in ("ADD", "CHANGE", "DROP"))
    lines = read(people.advisor, case, language).select_one("#ttrCopy")["data-text"].split("\n")
    assert lines[0] == f"SAMPLE {sp.SID} ({sp.SID})"
    assert set(lines[1:3]) == {
        f"{add}: SP211 {section} ({times(*days, hours='10:30–11:45')})",
        f"{add}: SP212 M1 ({times('MON', 'WED', hours='09:00–10:15')})",
    }
    assert lines[3:] == [
        f"{change}: SP202 M1 > M2 ({times('MON', 'WED', hours='13:00–14:15')})",
        f"{drop}: SP203 M1",
    ]


def test_a_line_break_in_a_name_does_not_add_a_line_to_the_copied_list(people, case):
    """An import can leave one in a student's name."""
    Student.objects.filter(student_id=sp.SID).update(name="SAMPLE\nSTUDENT")
    copied = read(people.advisor, case).select_one("#ttrCopy")["data-text"]
    assert len(copied.split("\n")) == 1 + case.changes.count()


@pytest.mark.parametrize("who", ["advisor", "department", "admin"])
def test_the_record_and_the_planner_are_linked_and_open(people, case, who):
    client = tr.client_of(getattr(people, who))
    page = read(None, case, client=client)
    record, planner = (link["href"] for link in page.select(".rq-doors a"))
    assert record == reverse("advisor_portfolio_student_graduation_page", args=[sp.SID])
    assert planner == (
        f"{reverse('planner_page')}?student={sp.SID}&year={case.academic_year}&term={case.term}"
    )
    assert [client.get(link).status_code for link in (record, planner)] == [200, 200]


def test_without_a_student_record_nothing_is_linked_and_the_request_still_reads(people, case):
    Student.objects.filter(student_id=sp.SID).delete()
    page = read(people.admin, case)
    assert words(page.select_one("#ttrStudentTitle")) == scopy.strings("en")["unknown_student"]
    assert not page.select(".rq-doors a")
    assert page.select_one("#ttrCopy")["data-text"].split("\n")[0] == str(sp.SID)
    assert len(page.select(".rq-job")) == 4


# ── the weeks ────────────────────────────────────────────────────


@LANGUAGES
def test_the_week_asked_for_stays_and_the_one_after_the_answers_has_todays_times(
    people, world, case, language
):
    """The dropped course is in neither, but for the place it leaves. The checks tell too what
    has moved since."""
    before = read(people.advisor, case, language)
    weeks = [week["data-of"] for week in before.select(".rq-week")]
    assert weeks == ["before", "asked", "answers"]
    first = [pick["value"] for pick in before.select('input[name="week"][checked]')]
    assert first == ["answers"], "the one that follows from the answers is shown first"
    lines = lines_of_week(before, "ttrWeekAsked")
    assert {line.split()[0] for line in lines} == {"SP201", "SP202", "SP211", "SP212"}
    moved = case.changes.get(course_code="SP202")
    assert lines["SP202 M2"] == same_words(copy.times_html(moved.to_meetings, language))
    assert lines == lines_of_week(before), "nothing is marked and nothing has moved"
    drawn = classes_of(before, "ttrWeekAsked")
    assert {(one["code"], one["section"], one["kind"]) for one in drawn} == {
        ("SP201", "M1", ""),
        ("SP202", "M2", "chg"),
        ("SP202", "M1", "alt"),
        ("SP203", "M1", "alt"),
        ("SP211", case.changes.get(course_code="SP211").to_section, "new"),
        ("SP212", "M1", "new"),
    }
    names = {one["code"]: one["name"] for one in drawn}
    assert names == {code: course_name(sp.COURSES[code][language == "ar"]) for code in names}
    held = {(one["code"], one["section"]) for one in classes_of(before, "ttrWeekBefore")}
    assert held == {("SP201", "M1"), ("SP202", "M1"), ("SP203", "M1")}
    starts = {host["data-opens"] for host in before.select(".rq-week [data-week]")}
    assert len(starts) == 1, "weeks to compare begin together"

    section = world.sections["SP202", "M2"]
    TermSectionMeeting.objects.filter(term_section=section).update(start_time="08:00")
    after = read(people.advisor, case, language)
    asked = (lines_of_week(after, "ttrWeekAsked"), classes_of(after, "ttrWeekAsked"))
    assert asked == (lines, drawn)
    now = {one["start"] for one in classes_of(after) if one["kind"] == "chg"}
    assert now == {"08:00"}
    world.sections["SP212", "M1"].delete()
    after = read(people.advisor, case, language)
    assert len(after.select("#ttrChecks [data-r=look]")) > len(
        before.select("#ttrChecks [data-r=look]")
    )


@LANGUAGES
def test_a_change_that_is_refused_is_not_in_the_week_after_the_answers(people, case, language):
    """What is added is gone, what is moved stays where it was, and what is dropped is held."""
    refused = {"SP211": "NOT_POSSIBLE:FULL", "SP202": "NOT_POSSIBLE:PORTAL_REFUSED"}
    taken(people.advisor, case, "save", **marked(case, **refused, SP203="NOT_POSSIBLE:OTHER"))
    page = read(people.advisor, case, language)
    held = {(one["code"], one["section"]) for one in classes_of(page) if one["kind"] != "alt"}
    assert held == {("SP201", "M1"), ("SP202", "M1"), ("SP203", "M1"), ("SP212", "M1")}
    assert {line.split()[0] for line in lines_of_week(page)} == {code for code, _ in held}


@LANGUAGES
def test_two_sections_of_a_course_are_one_line_and_one_without_times_says_so(people, language):
    hold_a_lab("SP202")
    sp.hold(sp.add_section("SP213", "M1", ()))
    one = tr.sent_request("SP211")
    page = read(people.advisor, one, language)
    lines = lines_of_week(page)
    both = [m for m in one.asked["meetings"] if m["code"] == "SP202"]
    assert len(both) == 3
    assert lines["SP202 M1 + ML1"] == same_words(copy.times_html(both, language))
    assert lines["SP213 M1"] == copy.strings(language)["no_times"]
    untimed = same_words(copy.text("week_untimed", language, courses=copy.bdi("SP213")))
    assert untimed in words(page.select_one("#ttrWeekOf-answers .quiet"))
    assert "SP213" not in {drawn["code"] for drawn in classes_of(page)}


@LANGUAGES
def test_an_expected_timetable_is_said_to_be_one_and_nothing_to_be_registered(language):
    sp.build_world(source=sp.FORECAST)
    people, t = tr.make_people(), scopy.strings(language)
    page, body = tr.plan("SP211", any_section=["SP202"], drop=["SP203"])
    one = tr.send(page, body, tr.option_with(body, SP211="", SP202="M2"))
    page = read(people.advisor, one, language)
    assert words(page.select_one("#ttrNothingRegistered")) == t["nothing_registered"]
    notes = {
        code: [words(small) for small in job_of(page, code).select("small")][1:]
        for code in ("SP201", "SP202", "SP211")
    }
    assert notes == {
        "SP201": [t["as_expected"]],
        "SP202": [same_words(scopy.text("expected_in", language, section=copy.bdi("M1")))],
        "SP211": [],
    }
    left_out = scopy.text("not_dropped", language, courses=copy.bdi("SP203 M1"))
    assert words(page.select_one("#ttrNotDropped")) == same_words(left_out)


def test_a_student_with_nothing_has_only_what_they_ask_for():
    sp.build_world(source=None)
    people = tr.make_people()
    page = read(people.advisor, tr.sent_request("SP211"))
    assert [line.split()[0] for line in lines_of_week(page)] == ["SP211"]
    assert not page.select("#ttrNothingRegistered, #ttrNotDropped")


def test_a_student_with_a_registered_course_is_not_said_to_have_only_an_expected_timetable():
    """SP212 is registered beside a forecast, and the request drops it."""
    sp.build_world(source=sp.FORECAST, held=(("SP201", "M1"),))
    sp.record("SP212", "studying")
    people = tr.make_people()
    page, body = tr.plan("SP211", drop=["SP212"])
    one = tr.send(page, body, tr.option_with(body, SP211="", SP201=""))
    assert "DROP" in one.changes.values_list("kind", flat=True)
    assert not read(people.advisor, one).select("#ttrNothingRegistered")


# ── whatever was typed stays text ────────────────────────────────


@LANGUAGES
def test_names_labels_and_words_are_shown_as_text_everywhere(people, case, language):
    typed = f"{HOSTILE}\nsecond line"
    Student.objects.filter(student_id=sp.SID).update(name=HOSTILE)
    people.department.first_name, people.department.last_name = HOSTILE, ""
    people.department.save()
    TimetableRequestChange.objects.filter(case=case, course_code="SP202").update(
        course_name=HOSTILE, course_name_ar=HOSTILE, from_section=HOSTILE, to_section=HOSTILE
    )
    asked = case.asked
    for course in asked["courses"]:
        course.update(name=HOSTILE, name_ar=HOSTILE, section=HOSTILE)
    TimetableRequest.objects.filter(pk=case.pk).update(asked=asked)
    taken(people.advisor, case, "forward", note=typed)
    clean = len(read(people.advisor, case, language).select("script"))
    taken(people.department, case, "save", **marked(case, SP211="DONE"))
    response = press(people.advisor, case, "ask", language, version=0, message=typed, note=typed)
    assert response.status_code == 409
    page = soup_of(response)

    assert len(page.select("script")) == clean
    assert not [node for node in page.select("script") if (node.string or "").startswith("alert")]
    assert not re.search(r"</script>\s*<script>alert|q(&#x27;|') <b>", response.content.decode())
    flat = " ".join(HOSTILE.split())
    assert words(page.select_one("#ttrStudentTitle")) == flat
    assert flat in words(page.select_one("#ttfErrors p"))
    assert flat in history(page)[-1]
    row_shown = words(job_of(page, "SP202"))
    assert row_shown.count(flat) >= 3
    copied = page.select_one("#ttrCopy")["data-text"]
    assert copied.startswith(f"{HOSTILE} ({sp.SID})\n")
    assert f"SP202 {HOSTILE} > {HOSTILE} (" in copied
    asked_for = [one for one in classes_of(page, "ttrWeekAsked") if one["kind"] != "alt"]
    assert {(one["name"], one["section"]) for one in asked_for} == {(HOSTILE, HOSTILE)}
    note = page.select("#ttrMessages li")[-1].select_one(".talk-words")
    assert (note["dir"], len(note.select("br"))) == ("auto", 1)
    assert note.get_text("\n") == typed
    assert page.select_one("#ttrMessage").text == typed
