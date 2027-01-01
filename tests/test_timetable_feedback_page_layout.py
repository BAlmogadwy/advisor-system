"""What the feedback pages put first, and the marks that say where a case stands.

The student's progress line and the order of their case page; the status pill on
their list; on the staff side, a case untouched for over two days marked in the
queue, the composer's forms, and the rarer moves behind disclosures that open
when one of them was refused. The browser behaviour (tabs, the bulk bar) is in
test_timetable_feedback_staff_browser.py.
"""

from __future__ import annotations

import re
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone
from django.utils.html import escape

from core.models import TimetableFeedback
from core.services import timetable_feedback_copy as copy
from core.services import timetable_feedback_staff_copy as scopy
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR
from core.student_timetable_feedback_views import _progress
from tests.test_timetable_feedback_staff import staff_user
from tests.test_timetable_feedback_student_views import (
    LIST,
    PROG,
    SID,
    _client,
    _detail_url,
    _get,
    _html,
    _send,
    make_world,
    set_flags,
)

pytestmark = pytest.mark.django_db

ADV = "ADV-7"  # make_world's advisor id for every student
QUEUE = "/ops/timetable-feedback/"


@pytest.fixture(autouse=True)
def _flags(settings, monkeypatch):
    set_flags(settings, monkeypatch)


@pytest.fixture
def world(db):
    return make_world()


def _sent(world, **changes):
    student = _client()
    _send(student, world, note="It clashes with my lab.")
    case = TimetableFeedback.objects.get(student_id=SID)
    if changes:
        TimetableFeedback.objects.filter(pk=case.pk).update(**changes)
        case.refresh_from_db()
    return student, case


def _steps(status, language="en"):
    return [
        (step["label"], step["done"], step["current"], step["waiting"])
        for step in _progress(status, language)
    ]


# ---------------------------------------------------------------------------
# The student's case
# ---------------------------------------------------------------------------


def _label(code, language="en"):
    return copy.status_label(code, language)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (
            "SUBMITTED",
            [
                ("SUBMITTED", False, True),
                ("IN_REVIEW", False, False),
                ("ANSWERED", False, False),
                ("CLOSED", False, False),
            ],
        ),
        (
            "IN_REVIEW",
            [
                ("SUBMITTED", True, False),
                ("IN_REVIEW", False, True),
                ("ANSWERED", False, False),
                ("CLOSED", False, False),
            ],
        ),
        # The middle step says more than "being reviewed" when there is more to say.
        (
            "NEEDS_INFORMATION",
            [
                ("SUBMITTED", True, False),
                ("NEEDS_INFORMATION", False, True),
                ("ANSWERED", False, False),
                ("CLOSED", False, False),
            ],
        ),
        (
            "FORWARDED",
            [
                ("SUBMITTED", True, False),
                ("FORWARDED", False, True),
                ("ANSWERED", False, False),
                ("CLOSED", False, False),
            ],
        ),
        (
            "ANSWERED",
            [
                ("SUBMITTED", True, False),
                ("IN_REVIEW", True, False),
                ("ANSWERED", False, True),
                ("CLOSED", False, False),
            ],
        ),
        # Closed is every step done, none still to come.
        (
            "CLOSED",
            [
                ("SUBMITTED", True, False),
                ("IN_REVIEW", True, False),
                ("ANSWERED", True, False),
                ("CLOSED", True, False),
            ],
        ),
    ],
)
def test_the_progress_line_marks_where_a_case_has_got_to(status, expected):
    steps = _steps(status)
    assert [(label, done, current) for label, done, current, _ in steps] == [
        (_label(code), done, current) for code, done, current in expected
    ]
    # Waiting on the student is its own mark, on the step it is at.
    assert [waiting for *_, waiting in steps] == [
        status == "NEEDS_INFORMATION" and current for _code, _done, current in expected
    ]


def test_a_withdrawn_case_has_no_progress_line():
    assert _progress("WITHDRAWN", "en") == []


def test_the_progress_line_reads_in_arabic():
    assert [step["label"] for step in _progress("IN_REVIEW", "ar")] == [
        _label(code, "ar") for code in ("SUBMITTED", "IN_REVIEW", "ANSWERED", "CLOSED")
    ]


def test_the_case_page_draws_the_line_and_puts_the_conversation_first(world):
    student, case = _sent(world, status="NEEDS_INFORMATION")
    html = _html(_get(student, _detail_url(case.reference)))
    line = html.split('id="ttfProgress"')[1].split("</ol>")[0]
    assert f'aria-label="{escape(copy.strings("en")["detail_progress"])}"' in html
    # One step is current, and it is the one the case is at.
    assert line.count('aria-current="step"') == 1
    current = re.search(r'aria-current="step">.*?ttf-step-label">([^<]+)<', line).group(1)
    assert current == _label("NEEDS_INFORMATION")
    assert "is-waiting" in line
    # The conversation, where the reply goes, before what was sent.
    assert html.index('id="ttfThreadTitle"') < html.index('id="ttfPointsTitle"')


def test_the_answer_sits_after_the_conversation_and_before_what_was_sent(world):
    student, case = _sent(world, status="ANSWERED", answered_at=timezone.now())
    html = _html(_get(student, _detail_url(case.reference)))
    thread, answer, points = (
        html.index('id="ttfThreadTitle"'),
        html.index('id="ttfAnswer"'),
        html.index('id="ttfPointsTitle"'),
    )
    assert thread < answer < points


def test_the_list_shows_each_case_status_as_a_pill(world):
    student, case = _sent(world)
    html = _html(_get(student, LIST))
    assert (
        f'<span class="ttf-status" data-status="{case.status}">{_label(case.status)}</span>' in html
    )


# ---------------------------------------------------------------------------
# The staff side
# ---------------------------------------------------------------------------


@pytest.fixture
def advisor(db):
    return staff_user("layout-adv", ROLE_ADVISOR, advisor_id=ADV)


def _as(user):
    client = Client()
    client.force_login(user)
    return client


def _row(html, reference):
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S):
        if f"/ops/timetable-feedback/{reference}/" in row:
            return row
    raise AssertionError(f"{reference} is not in the queue")


#: How long a case is open, where nobody has touched it for over two days: in its own colour, and said.
UNTOUCHED = f'<span class="visually-hidden">{escape(scopy.strings("en")["kpi_untouched"])}</span>'


def test_a_case_nobody_touched_for_over_two_days_is_marked_in_the_queue(world, advisor):
    _student, case = _sent(world)
    old = timezone.now() - timedelta(days=3)
    client = _as(advisor)

    TimetableFeedback.objects.filter(pk=case.pk).update(created_at=old)
    assert UNTOUCHED in _row(_html(client.get(QUEUE, {"tab": "all"})), case.reference)
    # Acted on: no longer untouched, however old.
    TimetableFeedback.objects.filter(pk=case.pk).update(first_staff_action_at=timezone.now())
    assert UNTOUCHED not in _row(_html(client.get(QUEUE, {"tab": "all"})), case.reference)
    # Not yet two days old: not marked.
    TimetableFeedback.objects.filter(pk=case.pk).update(
        first_staff_action_at=None, created_at=timezone.now() - timedelta(days=1)
    )
    assert UNTOUCHED not in _row(_html(client.get(QUEUE, {"tab": "all"})), case.reference)
    # Waiting on the student, not on staff: not marked either.
    TimetableFeedback.objects.filter(pk=case.pk).update(created_at=old, status="NEEDS_INFORMATION")
    assert UNTOUCHED not in _row(_html(client.get(QUEUE, {"tab": "all"})), case.reference)


def test_the_bulk_actions_stand_under_the_list_and_count_what_is_ticked(world, advisor):
    _sent(world)
    html = _html(_as(advisor).get(QUEUE, {"tab": "all"}))
    foot = html.split('<fieldset class="list-foot')[1].split("</fieldset>")[0]
    assert html.index('id="ttfsQueue"') < html.index('<fieldset class="list-foot')
    # The count waits for the page's script, which is what counts.
    assert 'id="ttfsBulkCount" hidden' in foot and "data-selected-count" in foot
    for action in ("answer", "close"):
        assert f'name="bulk" value="{action}"' in foot, action
    # Nothing is ticked, so nothing to act on is no reason to send: Enter in the list does nothing.
    assert html.split('id="ttfsBulkForm"')[1].index("<button") < html.split('id="ttfsBulkForm"')[
        1
    ].index("<table")
    assert '<button type="submit" disabled hidden></button>' in html


def test_the_list_keeps_its_roles_where_it_is_drawn_as_blocks(world, advisor):
    _student, case = _sent(world)
    html = _html(_as(advisor).get(QUEUE, {"tab": "all"}))
    row = _row(html, case.reference)
    # Still a table to a screen reader once its rows are laid out as blocks.
    table = html.split('id="ttfsQueue"')[1].split("</table>")[0]
    assert table.startswith(' role="table"') and table.count('role="rowgroup"') == 2
    assert row.count('role="cell"') == 6 and row.count('role="rowheader"') == 1
    # As many named columns as the row has cells, and the row is named by its case.
    assert table.count('role="columnheader"') == 7
    assert case.reference in row.split('role="rowheader"')[1].split("</th>")[0]


def test_select_all_sits_above_the_list_and_waits_for_the_page_script(world, advisor):
    _sent(world)
    html = _html(_as(advisor).get(QUEUE, {"tab": "all"}))
    tools = html.split('id="ttfsQueueTools"')[1].split("</label>")[0]
    assert tools.startswith(" hidden>")
    assert '<input type="checkbox" id="ttfsSelectAll" autocomplete="off">' in tools
    assert f"<span>{escape(scopy.strings('en')['select_all'])}</span>" in tools
    # The only thing to reach in the heading row, which keeps it where the list is blocks.
    assert html.split('<thead role="rowgroup">')[1].split("</thead>")[0].count("<input") == 1


def _empty(html):
    """What stands in place of a list without a case."""
    return html.split('id="ttfsEmpty">')[1].split("</form>")[0]


@pytest.mark.parametrize("tab", ["action", "open", "student", "department", "closed", "all"])
def test_an_empty_tab_says_what_is_empty(world, advisor, tab):
    empty = _empty(_html(_as(advisor).get(QUEUE, {"tab": tab})))
    assert escape(scopy.strings("en")[f"empty_tab_{tab}"]) in empty
    assert "<a " not in empty  # nothing to clear


@pytest.mark.parametrize(
    "narrowing",
    [{"reason": "TIME_UNSUITABLE"}, {"from": "report", "term": "1447/2"}],
    ids=["the page's filters", "the report's"],
)
def test_filters_that_leave_nothing_say_so_and_offer_to_clear_them(world, advisor, narrowing):
    _sent(world)  # a time clash, this term
    words = scopy.strings("en")
    empty = _empty(_html(_as(advisor).get(QUEUE, {"tab": "all", **narrowing})))
    assert escape(words["empty_filtered"]) in empty
    assert re.search(rf'<a [^>]*href="\?tab=all">{escape(words["filter_clear"])}</a>', empty)


def _filters(html):
    """The button of the filters, the panel it opens, and what is set, each by itself."""
    button = html.split('id="ttfsFiltersBox"')[1].split("</summary>")[0]
    panel = html.split('id="ttfsFilters"')[1].split("</details>")[0]
    chips = html.split('id="ttfsChips"')[1].split("</ul>")[0] if 'id="ttfsChips"' in html else ""
    return button, panel, chips


def test_the_filters_say_how_many_are_on_and_each_can_be_taken_off(world, advisor):
    _sent(world)
    client = _as(advisor)
    button, panel, chips = _filters(_html(client.get(QUEUE)))
    assert '<span class="n">' not in button and chips == ""
    for name in ("reason", "programme", "registered", "new", "graduating"):
        assert f'name="{name}"' in panel, name
    button, panel, chips = _filters(_html(client.get(QUEUE, {"reason": "TIME_CLASH", "new": "1"})))
    assert '<span class="n">2</span>' in button
    # What is set stands over the list, and each part is taken off by itself.
    assert re.findall(r'<li><span>([^<]*)</span><a href="\?([^"]*)">', chips) == [
        (scopy.reason_label("TIME_CLASH", "en"), "tab=action&amp;new=1"),
        (scopy.strings("en")["filter_new"], "tab=action&amp;reason=TIME_CLASH"),
    ]


def _case_page(client, case, **data):
    url = f"/ops/timetable-feedback/{case.reference}/"
    if data:
        return _html(client.post(f"{url}action/", {"version": case.version, **data}))
    return _html(client.get(url))


def _opens(html):
    """The forms that the page's script opens by itself: the one that was refused."""
    return {
        re.search(r'id="(\w+)"', tag)[1]
        for tag in re.findall(r'<form [^>]*class="fbk-form"[^>]*>', html)
        if " data-refused" in tag
    }


def test_writing_is_a_composer_and_the_rarer_moves_wait_for_their_button(world, advisor):
    """Every move is a form of its own in the page, so that it works without the scripts; the script
    makes tabs of those that write and a button of each of the others."""
    _student, case = _sent(world)
    html = _case_page(_as(advisor), case)
    forms = {
        re.search(r'id="(\w+)"', tag)[1]: tag
        for tag in re.findall(r'<form [^>]*class="fbk-form"[^>]*>', html)
    }
    assert set(forms) == {
        "ttfsAnswerForm",
        "ttfsAskForm",
        "ttfsNoteForm",
        "ttfsForwardForm",
        "ttfsCloseForm",
    }
    assert {name for name, tag in forms.items() if " data-say" in tag} == {
        "ttfsAnswerForm",
        "ttfsAskForm",
        "ttfsNoteForm",
    }
    assert {name for name, tag in forms.items() if ' data-at="foot"' in tag} == {"ttfsCloseForm"}
    # Each has the short name its tab or button will carry.
    assert all(re.search(r' data-name="[^"]+"', tag) for tag in forms.values())
    assert 'data-label="' in html.split('id="ttfsActions"')[1].split(">")[0]
    assert _opens(html) == set()


def test_a_refused_move_comes_back_open(world, advisor):
    _student, case = _sent(world)
    html = _case_page(_as(advisor), case, action="close", reason="", body="")
    assert _opens(html) == {"ttfsCloseForm"}
    assert 'id="ttfsErrors"' in html


@pytest.mark.parametrize(
    ("action", "form", "fields"),
    [
        ("forward", "ttfsForwardForm", {"body": "The department should see this."}),
        ("close", "ttfsCloseForm", {"reason": "DUPLICATE", "body": "Same as before."}),
    ],
)
def test_a_stale_version_brings_the_refused_move_back_open(world, advisor, action, form, fields):
    """CASE_CHANGED is no field's error, yet the form that was sent must be open,
    with what was typed in it."""
    _student, case = _sent(world)
    client = _as(advisor)
    url = f"/ops/timetable-feedback/{case.reference}/action/"
    html = _html(client.post(url, {"action": action, "version": case.version + 7, **fields}))
    assert 'id="ttfsErrors"' in html
    assert _opens(html) == {form}
    assert escape(fields["body"]) in html


def test_a_stale_assignment_comes_back_open_with_the_advisor_that_was_chosen(world, advisor):
    """To an advisor who exists, so the refusal is the stale version itself, no
    field's error: only the refused action can open the form."""
    department = staff_user("layout-dept", ROLE_GENERAL_ADVISOR, departments=PROG)
    _student, case = _sent(world)
    client = _as(department)
    html = _case_page(client, case)
    assert 'id="ttfsAssignForm"' in html and _opens(html) == set()
    chosen = f'<option value="{ADV}" selected>'
    assert chosen not in html
    url = f"/ops/timetable-feedback/{case.reference}/action/"
    html = _html(
        client.post(url, {"action": "assign", "version": case.version + 7, "advisor_id": ADV})
    )
    assert str(scopy.refusal("CASE_CHANGED", "en")) in html
    assert _opens(html) == {"ttfsAssignForm"}
    assert chosen in html


def test_a_refused_question_comes_back_in_its_own_form_for_the_composer_to_open(world, advisor):
    """A stale question keeps its text in the question's form: what the composer
    opens on (an empty one is a field's error, which it opens on too)."""
    _student, case = _sent(world)
    url = f"/ops/timetable-feedback/{case.reference}/action/"
    html = _html(
        _as(advisor).post(url, {"action": "ask", "version": case.version + 7, "body": "Which day?"})
    )
    form = html.split('id="ttfsAskForm"')[1].split("</form>")[0]
    assert "Which day?" in form
    assert "Which day?" not in html.split('id="ttfsAnswerForm"')[1].split("</form>")[0]


def test_each_step_says_its_state_and_the_line_stays_a_list(world):
    student, case = _sent(world, status="IN_REVIEW")
    html = _html(_get(student, _detail_url(case.reference)))
    line = html.split('id="ttfProgress"')[1].split("</ol>")[0]
    words = copy.strings("en")
    hidden = re.findall(r'<span class="visually-hidden">([^<]*)</span>', line)
    separator = words["list_separator"]
    assert hidden == [
        separator + words["detail_step_done"],
        separator + words["detail_step_current"],
        separator + words["detail_step_next"],
        separator + words["detail_step_next"],
    ]
    assert 'id="ttfProgress" role="list"' in html


def test_the_case_page_reads_from_the_student_to_the_answer(world, advisor):
    """Who it is, what they sent, what was said, and the answer; the week and the facts beside it."""
    _student, case = _sent(world)
    html = _case_page(_as(advisor), case)
    order = ["ttfsStudent", "ttfsPointsTitle", "ttfsThreadTitle", "ttfsActionsTitle", "ttfsFoot"]
    order += ["ttfsCurrentTitle", "ttfsFactsTitle", "ttfsHistoryTitle"]
    places = [html.index(f'id="{part}"') for part in order]
    assert places == sorted(places)
    assert (
        html.index('class="work-main"') < places[0]
        and places[4] < html.index('class="work-side"') < places[5]
    )


def test_on_the_case_page_a_meeting_keeps_its_day_and_its_times_together(world, advisor):
    """In what the student saw when they wrote, which is words; their week now is a drawing."""
    _student, case = _sent(world)
    html = _case_page(_as(advisor), case)
    seen = html.split('class="fbk-seen"')[1].split("</p>")[0]
    times = re.findall("[0-9]{2}:[0-9]{2}" + chr(0x2013) + "[0-9]{2}:[0-9]{2}", seen)
    kept = re.findall(
        '<span class="fbk-when">[^<]+ <bdi dir="ltr">[0-9:]{5}'
        + chr(0x2013)
        + "[0-9:]{5}</bdi></span>",
        seen,
    )
    assert times and len(kept) == len(times)
