"""What the feedback pages put first, and the marks that say where a case stands.

Where the student's case stands and the order of its page; on the staff side, a
case untouched for over two days marked in the queue, the composer's forms, and
the rarer moves behind disclosures that open when one of them was refused. The browser behaviour (tabs, the bulk bar) is in
test_timetable_feedback_staff_browser.py.
"""

from __future__ import annotations

import re
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone
from django.utils.html import escape

from core.models import TimetableFeedback, TimetableFeedbackMessage
from core.services import timetable_feedback_copy as copy
from core.services import timetable_feedback_staff_copy as scopy
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR
from tests.test_timetable_feedback_staff import staff_user
from tests.test_timetable_feedback_student_views import (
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


# ---------------------------------------------------------------------------
# The student's case
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize(
    "status", ["SUBMITTED", "IN_REVIEW", "NEEDS_INFORMATION", "FORWARDED", "ANSWERED", "WITHDRAWN"]
)
def test_a_case_opens_with_where_it_stands(world, status, language):
    student, case = _sent(world, status=status, answered_at=timezone.now())
    html = _html(_get(student, _detail_url(case.reference), language))
    assert f'id="ttfCaseTitle">{escape(copy.status_label(status, language))}</h2>' in html


def test_of_a_closed_case_the_reason_is_said_first(world):
    student, case = _sent(
        world, status="CLOSED", close_reason="DUPLICATE", closed_at=timezone.now()
    )
    html = _html(_get(student, _detail_url(case.reference)))
    assert f'id="ttfCaseTitle">{escape(copy.close_reason_label("DUPLICATE", "en"))}</h2>' in html


def test_the_case_page_goes_from_where_it_stands_to_what_the_student_can_say(world):
    """Where it stands, what was sent, what was said, and the answer to it, which stays at the foot;
    the week beside it all."""
    student, case = _sent(world, status="ANSWERED", answered_at=timezone.now())
    TimetableFeedbackMessage.objects.create(
        case=case, audience="STUDENT_VISIBLE", author_kind="ADVISOR", body="Try M2."
    )
    html = _html(_get(student, _detail_url(case.reference)))
    order = ["ttfCaseTitle", "ttfPointsTitle", "ttfThreadTitle", "ttfActions", "ttfAnswer"]
    places = [html.index(f'id="{part}"') for part in [*order, "ttfNow"]]
    assert places == sorted(places)
    foot = html.split('class="pane-foot')[1].split("</div>")[0]
    assert 'id="ttfAnswer"' in foot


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
    assert '<input type="checkbox" id="ttfsSelectAll" data-pick-all autocomplete="off">' in tools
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
