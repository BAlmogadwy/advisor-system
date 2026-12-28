"""Every word of a timetable request, for the student and for staff, in English and Arabic.

Four things are checked. The decks are complete: every code the models and the services can
produce has words on the side that meets it (the codes are read from the source, so one added
later fails here). The words keep the house rules: both languages, no command that addresses
only a man, nouns that agree with their number, Latin codes in left-to-right runs, and typed
text escaped. The sentences that depend on a request say what really happened to it, name
whoever answers it, and offer nothing that would be refused. And the staff page's "this is in
order" lines never vouch for what was not checked.
"""

from __future__ import annotations

import ast
import inspect
import re
import string
import warnings
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from core.models import (
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TimetableRequest,
    TimetableRequestAnswer,
    TimetableRequestAnswerReason,
    TimetableRequestChange,
    TimetableRequestChangeKind,
    TimetableRequestCloseReason,
    TimetableRequestEventKind,
    TimetableRequestStatus,
)
from core.services import (
    course_need_page,
    course_needs,
    course_sections,
    real_sections,
    registration_day,
)
from core.services import timetable_feedback_copy as shared
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as copy
from core.services import timetable_request_staff as service
from core.services import timetable_request_staff_copy as scopy
from core.services import timetable_request_where as where
from core.services.academic_settings import save_defaults
from core.services.timetable_request_wait import WITH_STAFF
from tests import student_planner_support as sp
from tests import timetable_request_support as rs

pytestmark = pytest.mark.django_db

SERVICES = Path(__file__).resolve().parents[1] / "core/services"
ARABIC_LETTER = re.compile("[" + chr(0x0621) + "-" + chr(0x064A) + "]")
LANGUAGES = ("en", "ar")
S = TimetableRequestStatus
TYPED = "<b>&SP"


def _pairs(module) -> list[tuple[str, str, tuple[str, str]]]:
    """Every (English, Arabic) pair of a module, wherever it stands, so that a table added
    later is checked too."""
    found = []

    def walk(name: str, value: object) -> None:
        if isinstance(value, tuple) and len(value) == 2 and all(isinstance(v, str) for v in value):
            found.append((module.__name__.rsplit(".", 1)[-1], name, value))
        elif isinstance(value, tuple):
            for n, item in enumerate(value):
                walk(f"{name}.{n}", item)
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(f"{name}.{key}", item)

    for name, value in vars(module).items():
        if name.isupper():
            walk(name, value)
    return found


def _each(pairs: list[tuple[str, str, tuple[str, str]]]):
    return pytest.mark.parametrize(
        ("deck", "key", "pair"), pairs, ids=lambda v: v if isinstance(v, str) else "words"
    )


STUDENT_PAIRS, STAFF_PAIRS = _pairs(copy), _pairs(scopy)
#: What both read of the seats and the other sections of a course.
SECTION_PAIRS = _pairs(course_sections)
#: What a student reads of the courses they need.
NEED_PAIRS = _pairs(course_need_page)
PAIRS = _each(STUDENT_PAIRS + STAFF_PAIRS)
EVERY_PAIR = _each(STUDENT_PAIRS + STAFF_PAIRS + SECTION_PAIRS + NEED_PAIRS)
#: Punctuation and placeholders in both languages.
NOT_WORDS = {
    "STRINGS.list_separator",
    "STRINGS.week_facts",
    "EVENT.ANSWERED",
}


def _placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def _refusals(module: str, *, within: str = "") -> list[tuple[str, set[str]]]:
    """(code, the names passed with it) of each refusal a service module raises, both halves of
    a conditional code included. ``within`` reads one function only."""
    tree: ast.AST = ast.parse((SERVICES / module).read_text(encoding="utf-8"))
    if within:
        tree = next(
            n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == within
        )
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in {
            "RequestRefused",
            "WorkflowRefused",
        }:
            first = node.args[0]
            options = [first.body, first.orelse] if isinstance(first, ast.IfExp) else [first]
            assert all(isinstance(o, ast.Constant) for o in options), ast.unparse(node)
            found += [(o.value, {k.arg for k in node.keywords}) for o in options]
    assert found, f"the scan found no refusal in {module} {within}"
    return found


STUDENT_REFUSALS = _refusals("timetable_request.py") + _refusals(
    "timetable_feedback_workflow.py", within="clean_student_text"
)
STAFF_REFUSALS = (
    _refusals("timetable_request_staff.py")
    + _refusals("timetable_request.py", within="claim")
    + _refusals("timetable_feedback_staff.py", within="clean_staff_text")
    + _refusals("timetable_feedback_staff.py", within="check_may_act")
)


def _outside_bdi(html: str) -> str:
    """What is read outside the left-to-right runs, without any markup."""
    return re.sub("<[^>]+>", "", re.sub(r"<bdi dir=\"ltr\"[^>]*>.*?</bdi>", "", html))


@pytest.fixture(autouse=True)
def _switched_on(settings):
    rs.switch_on(settings)


@pytest.fixture
def world():
    world = sp.build_world()
    world.people = rs.make_people()
    return world


# ---------------------------------------------------------------------------
# Every code has words
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("table", "codes"),
    [
        # While staff have it the heading says who, and an answered one what came of it.
        (copy.STATUS, set(S.values) - WITH_STAFF - {S.FINISHED}),
        (copy.EXPLAINED_CLOSED, TimetableRequestCloseReason.values),
        (copy.STEPS_DONE, set(S.values) - {S.WITHDRAWN}),
        (copy.OUTCOME, ("ALL", "SOME", "NONE")),
        (copy.KIND, TimetableRequestChangeKind.values),
        (copy.DONE, TimetableRequestChangeKind.values),
        (copy.REASON, TimetableRequestAnswerReason.values),
        (copy.REFUSAL, {code for code, _ in STUDENT_REFUSALS}),
        (scopy.STATUS, S.values),
        (scopy.REASON, TimetableRequestAnswerReason.values),
        (scopy.PROBLEM, checks.PROBLEMS),
        (scopy.EVENT, TimetableRequestEventKind.values),
        (scopy.REFUSAL, {code for code, _ in STAFF_REFUSALS}),
    ],
    ids=[
        "student-status",
        "student-closed",
        "student-steps",
        "student-outcome",
        "student-kind",
        "student-done",
        "student-reason",
        "student-refusal",
        "staff-status",
        "staff-reason",
        "staff-problem",
        "staff-event",
        "staff-refusal",
    ],
)
def test_the_table_has_words_for_exactly_the_codes_there_are(table, codes):
    assert set(table) == set(codes)


def test_every_reason_not_to_take_the_word_of_a_student_has_words():
    asked = ast.parse(inspect.getsource(course_needs.why_not))
    codes = {
        n.value.value
        for n in ast.walk(asked)
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)
    } - {""}
    assert len(codes) > 5 and set(course_need_page.REFUSED) == codes


def test_every_answer_has_words_on_both_sides():
    for answer in ("", *TimetableRequestAnswer.values):
        change = TimetableRequestChange(kind="ADD", told_answer=answer)
        for language in LANGUAGES:
            assert copy.answer_label(change, language)
            assert scopy.mark_text(answer, language)


def test_every_action_leaves_a_notice_and_no_notice_is_stale():
    student = {
        "send": "SENT",
        "reply": "REPLY_SENT",
        "follow_up": "MESSAGE_SENT",
        "withdraw": "WITHDRAWN",
        "confirm": "CONFIRMED",
        "reopen": "REOPENED",
    }
    staff = {
        "save": "SAVED",
        "ask": "ASKED",
        "finish": "FINISHED",
        "forward": "FORWARDED",
        "give_back": "GIVEN_BACK",
        "change": "CHANGING",
    }
    assert set(student) == {"send", *requests._CHECKS} and set(student.values()) == set(copy.NOTICE)
    assert set(staff) == set(service.STAFF_ACTIONS) and set(staff.values()) == set(scopy.NOTICE)


def test_every_tab_and_every_reason_to_see_nothing_has_words():
    source = (SERVICES / "timetable_feedback_staff.py").read_text(encoding="utf-8")
    body = next(
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.FunctionDef) and n.name == "why_nothing_is_visible"
    )
    reasons = {
        n.value.value
        for n in ast.walk(body)
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)
    } - {"", "NOT_STAFF"}
    assert reasons
    tabs = {*service.TABS, *service.DEPARTMENT_TABS, *service.READER_TABS}
    wanted = {f"{kind}_{tab}" for tab in tabs for kind in ("tab", "empty")}
    assert wanted | {f"empty_{reason}" for reason in reasons} <= set(scopy.STRINGS)


@pytest.mark.parametrize(
    ("table", "raised"),
    [(copy.REFUSAL, STUDENT_REFUSALS), (scopy.REFUSAL, STAFF_REFUSALS)],
    ids=["student", "staff"],
)
def test_a_refusal_whose_words_name_something_is_raised_with_it(table, raised):
    """Or the sentence would show an empty course, number or wait."""
    needs = {"course": "course", "reference": "reference", "wait": "retry_after"}
    for code, given in raised:
        for placeholder in _placeholders(table[code][0]) & set(needs):
            assert needs[placeholder] in given, (code, placeholder)


# ---------------------------------------------------------------------------
# Both languages, by the house rules
# ---------------------------------------------------------------------------


@EVERY_PAIR
def test_an_entry_has_both_languages_with_the_same_placeholders(deck, key, pair):
    english, arabic = pair
    assert english.strip() and arabic.strip()
    if key not in NOT_WORDS:
        assert not ARABIC_LETTER.search(english)
        assert ARABIC_LETTER.search(arabic)
    assert _placeholders(english) == _placeholders(arabic)


#: Commands to one man, with or without a joined «و» or «ف».
COMMAND = re.compile(
    r"(?:^|[\s«(])[وف]?"
    r"(?:اختر|أضف|اضغط|انقر|راجع|اكتب|أخبر|تحقّق|تحقق|تأكد|تأكّد|ارجع|أرسل|اسحب|انسخ|احذف|أغلق"
    r"|أحل|اسأل|سجّل|افتح|احفظ|أعد|انتظر|حدّد|حدد|عدّل|عدل|أكمل|جرّب|جرب|اطلب|اقرأ|انظر|ابدأ"
    r"|أجب|حاول|اطلع|اطّلع|تواصل)"
    r"(?=$|[\s،.؛:؟»)])"
)


@EVERY_PAIR
def test_no_arabic_entry_commands_one_gender(deck, key, pair):
    # «أرسل الطالب» is "the student sent" and «لم أعد» is "I no longer": no commands.
    assert not COMMAND.search(pair[1].replace("أرسل الطالب", "").replace("لم أعد ", ""))


@pytest.mark.parametrize("text", ["اختر شعبة", "ثم أضف المقرر.", "وراجع الجدول"])
def test_the_command_pattern_finds_a_command(text):
    assert COMMAND.search(text)


@_each(STUDENT_PAIRS)
def test_the_student_reads_the_students_glossary(deck, key, pair):
    english, arabic = pair
    assert "ملاحظ" not in arabic, "what a student writes in a request is a «رسالة»"
    # Their advisor, never "the advisor" or a member of staff.
    assert "المرشد" not in arabic and "موظف" not in arabic
    assert not re.search(r"\b(staff|the advisor|feedback)\b", english, re.IGNORECASE)


#: The place a request has, by its name, and what only the one can have done with it. Where each
#: is told: `test_timetable_request_facts`.
OF_ONE_OF_THEM = {
    f"STRINGS.{key}"
    for key in (
        "department_named",
        "department_named_first",
        "has_advisor",
        "has_advisor_named",
        "with_advisor",
        "with_advisor_named",
        "since_passed_on",
        "since_with_them",
        "since_given_back",
        "next_department",
    )
}


@_each(STUDENT_PAIRS)
def test_who_answers_is_named_by_one_table_alone(deck, key, pair):
    """A student whose advisor has no account here is answered by the department. A sentence that
    names one of the two by itself would be wrong for the students of the other."""
    english, arabic = (re.sub(r"\{\w+\}", "", text) for text in pair)
    named = re.search(r"advisor|department", english, re.I) or re.search("مرشد|القسم", arabic)
    assert bool(named) == (key.startswith("WHO.") or key in OF_ONE_OF_THEM)
    # The Arabic «ل» would join the name: «لـ{who}» reads «لالقسم».
    assert not re.search(r"\S\{[wW]ho\}", pair[1])


@PAIRS
def test_no_entry_promises_a_seat(deck, key, pair):
    assert not re.search(r"\b(seats?|reserved?|guarantee[ds]?|held for you)\b", pair[0], re.I)
    assert not re.search("مقعد|حجز|محجوز|مضمون|نضمن", pair[1])


@_each(SECTION_PAIRS)
def test_where_seats_are_told_the_portal_is_named(deck, key, pair):
    english, arabic = pair
    assert ("seat" in english) == ("university portal" in english), english
    assert bool(re.search("مقعد|مقاعد", arabic)) == ("بوابة الجامعة" in arabic), arabic


def test_a_comment_for_colleagues_is_marked_as_staff_only():
    for key in ("forward_label", "give_back_label", "internal"):
        english, arabic = scopy.STRINGS[key]
        assert "staff only" in english.lower() and "للموظفين فقط" in arabic, key


# ---------------------------------------------------------------------------
# Filling them
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("deck", [copy, scopy], ids=["student", "staff"])
@pytest.mark.parametrize("language", LANGUAGES)
def test_templates_get_exactly_the_strings_without_placeholders(deck, language):
    given = deck.strings(language)
    assert set(given) == {key for key, pair in deck.STRINGS.items() if not _placeholders(pair[0])}
    assert all("{" not in text for text in given.values())


@pytest.mark.parametrize("deck", [copy, scopy], ids=["student", "staff"])
def test_every_page_string_is_filled_and_what_fills_it_is_escaped(deck):
    for key, pair in deck.STRINGS.items():
        names = _placeholders(pair[0])
        for language in LANGUAGES:
            html = deck.text(key, language, **dict.fromkeys(names, TYPED))
            assert "{" not in html and "<b>" not in html, key
            assert html.count("&lt;b&gt;&amp;SP") == len(names), key


def test_plain_text_is_filled_without_markup():
    for deck in (copy, scopy):
        assert deck.plain("kicker", "en", reference="TTR-2026-00012") == "Request TTR-2026-00012"
        assert deck.plain("kicker", "ar", reference="TTR-2026-00012") == "الطلب TTR-2026-00012"
    assert scopy.raw("count_some", "en").startswith("{n} of {all}")


def _refusal_texts(language: str) -> list[tuple[str, str]]:
    registration_day.set_day(real_sections.planned(), date(2026, 1, 8))
    student = {"course": TYPED, "reference": TYPED, "retry_after": 300}
    return [
        (code, copy.refusal(code, language, **student, department=yes, can_send=yes))
        for code in copy.REFUSAL
        for yes in (False, True)
    ] + [(code, scopy.refusal(code, language, course=TYPED)) for code in scopy.REFUSAL]


def _event_texts(language: str) -> list[tuple[str, str]]:
    return [
        (kind, scopy.event_text(kind, language, course=TYPED, mark="NOT_POSSIBLE:FULL"))
        for kind in scopy.EVENT
    ]


def _problem_texts(language: str) -> list[tuple[str, str]]:
    not_on_file = [
        (code, scopy.problem_text(checks.Problem(code, course=TYPED, section=section), language))
        for code, section in ((checks.SECTION_MOVED, TYPED), (checks.REGISTERED_SINCE, ""))
    ]
    assert {code for code, _ in not_on_file} == set(scopy.PROBLEM_NOT_ON_FILE)
    return not_on_file + [
        (
            code,
            scopy.problem_text(
                checks.Problem(
                    code,
                    course=TYPED,
                    section=TYPED,
                    others=(TYPED, "SP102"),
                    days=("SUN", "TUE"),
                    hours=22,
                    limit=19,
                    times=({"day": "SUN", "start": "09:00", "end": "10:15", "online": True},),
                ),
                language,
            ),
        )
        for code in checks.PROBLEMS
    ]


@pytest.mark.parametrize("texts", [_refusal_texts, _event_texts, _problem_texts])
def test_a_coded_sentence_is_filled_escaped_and_isolates_latin_codes(texts):
    with warnings.catch_warnings():
        # format_html() with nothing to fill is an error in Django 6.
        warnings.simplefilter("error")
        for language in LANGUAGES:
            for code, html in texts(language):
                assert html.strip() and "{" not in html and "<b>" not in html, code
                assert html == html.strip() and '<bdi dir="ltr"></bdi>' not in html, code
                if language == "ar":
                    assert not re.search("[A-Za-z]", _outside_bdi(html)), (code, html)


def test_a_term_names_its_year_in_its_own_run():
    assert copy.term_text(1448, 1, "ar") == 'الفصل 1، <bdi dir="ltr">1448</bdi>'
    assert copy.term_text(1448, 1, "en") == 'Term 1, <bdi dir="ltr">1448</bdi>'


def test_notices_are_filled_and_escaped():
    for language in LANGUAGES:
        for yes in (False, True):
            sent = copy.notice("SENT", language, reference=TYPED, department=yes)
            assert '<bdi dir="ltr">&lt;b&gt;&amp;SP</bdi>' in sent
            assert copy.WHO[yes][LANGUAGES.index(language)] in sent
            assert not any(
                "{" in copy.notice(c, language, reference="TTR", department=yes)
                for c in copy.NOTICE
            )
        assert all("{" not in scopy.notice(c, language) for c in scopy.NOTICE)


def test_the_limits_in_refusals_are_the_services_own(monkeypatch, settings):
    monkeypatch.setattr(requests, "MAX_FOLLOW_UPS", 7)
    monkeypatch.setattr(requests, "STUDENT_TEXT_MAX_CHARS", 777)
    monkeypatch.setattr(service, "STAFF_TEXT_MAX_CHARS", 888)
    settings.TIMETABLE_REQUESTS_REOPEN_DAYS = 3
    for language in LANGUAGES:
        assert '<bdi dir="ltr">7</bdi>' in copy.refusal("TOO_MANY_FOLLOW_UPS", language)
        assert '<bdi dir="ltr">777</bdi>' in copy.refusal("BODY_TOO_LONG", language)
        assert '<bdi dir="ltr">888</bdi>' in scopy.refusal("BODY_TOO_LONG", language)
    assert "3 days" in copy.refusal("REOPEN_WINDOW_PASSED", "en")
    assert "3 أيام" in copy.refusal("REOPEN_WINDOW_PASSED", "ar")
    assert "5 minutes" in copy.refusal("RATE_LIMITED", "en", retry_after=300)


@pytest.mark.parametrize("deck", [copy, scopy], ids=["student", "staff"])
@pytest.mark.parametrize("language", LANGUAGES)
def test_an_unknown_refusal_shows_its_code_so_it_can_be_reported(deck, language):
    html = deck.refusal("<NEW>", language)
    assert '<bdi dir="ltr">(&lt;NEW&gt;)</bdi>' in html and html[0] != "<"


# ---------------------------------------------------------------------------
# Counted nouns
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "hours", "days", "hours_en"),
    [
        (0, "لا توجد ساعات", "لا توجد أيام حضور", "0 hours"),
        (1, "ساعة واحدة", "يوم حضور واحد", "1 hour"),
        (2, "ساعتان", "يوما حضور", "2 hours"),
        (3, "3 ساعات", "3 أيام حضور", "3 hours"),
        (10, "10 ساعات", "10 أيام حضور", "10 hours"),
        (11, "11 ساعة", "11 يوم حضور", "11 hours"),
        (100, "100 ساعة", "100 يوم حضور", "100 hours"),
        (101, "101 ساعة", "101 يوم حضور", "101 hours"),
        (103, "103 ساعات", "103 أيام حضور", "103 hours"),
    ],
)
def test_hours_and_days_agree_with_their_number(n, hours, days, hours_en):
    assert copy.credits_text(n, "ar") == hours
    assert copy.campus_days_text(n, "ar") == days
    assert copy.credits_text(n, "en") == hours_en
    assert copy.campus_days_text(n, "en") == f"{n} day{'' if n == 1 else 's'} on campus"


@pytest.mark.parametrize(
    ("n", "english", "arabic"),
    [
        (1, "1 term sooner", "أبكر بفصل واحد"),
        (2, "2 terms sooner", "أبكر بفصلين"),
        (3, "3 terms sooner", "أبكر بـ3 فصول"),
        (10, "10 terms sooner", "أبكر بـ10 فصول"),
        (11, "11 terms sooner", "أبكر بـ11 فصلًا"),
        (100, "100 terms sooner", "أبكر بـ100 فصل"),
        (101, "101 terms sooner", "أبكر بـ101 فصل"),
        (103, "103 terms sooner", "أبكر بـ103 فصول"),
    ],
)
def test_terms_sooner_agree_with_their_number(n, english, arabic):
    assert copy.sooner_text(n, "en") == english
    assert copy.sooner_text(n, "ar") == arabic


@pytest.mark.parametrize(
    ("n", "english", "arabic"),
    [
        (0, "today", "اليوم"),
        (1, "yesterday", "أمس"),
        (2, "2 days ago", "قبل يومين"),
        (3, "3 days ago", "قبل 3 أيام"),
        (10, "10 days ago", "قبل 10 أيام"),
        (11, "11 days ago", "قبل 11 يومًا"),
        (100, "100 days ago", "قبل 100 يوم"),
        (101, "101 days ago", "قبل 101 يوم"),
        (103, "103 days ago", "قبل 103 أيام"),
    ],
)
def test_days_ago_agree_with_their_number(n, english, arabic):
    assert scopy.ago_text(n, "en") == english
    assert scopy.ago_text(n, "ar") == arabic


# ---------------------------------------------------------------------------
# What a request says of itself
# ---------------------------------------------------------------------------


def _told(*answers: str) -> list[TimetableRequestChange]:
    return [
        TimetableRequestChange(
            kind="ADD", told_answer=answer, told_reason="FULL" if answer == "NOT_POSSIBLE" else ""
        )
        for answer in answers
    ]


def _stand(*, department: bool = False, begun: bool = False) -> where.Stand:
    day = datetime(2026, 1, 8, tzinfo=UTC)
    return where.Stand(where.State.WAITING, day, department=department, begun=begun)


#: How the heading reads before and after they have begun, of their advisor and the department.
HEADED = {
    False: (
        ("Waiting for your advisor", "بانتظار مرشدك"),
        ("Waiting for the department", "بانتظار القسم"),
    ),
    True: (
        ("Your advisor is on it", "يعمل مرشدك على طلبك"),
        ("The department is on it", "يعمل القسم على طلبك"),
    ),
}


@pytest.mark.parametrize("status", [s for s in S.values if s != S.FINISHED])
@pytest.mark.parametrize("begun", [False, True])
def test_an_unfinished_or_closed_request_is_headed_by_its_status_and_who_is_on_it(status, begun):
    # Whatever the marks are: they are not the student's to read yet.
    for n, language in enumerate(LANGUAGES):
        for department in (False, True):
            words = copy.STATUS.get(status) or HEADED[begun][department]
            for answers in ([], ["DONE"], ["DONE", "NOT_POSSIBLE"]):
                case, changes = TimetableRequest(status=status), _told(*answers)
                stand = _stand(department=department, begun=begun)
                assert copy.headline(case, changes, language, stand=stand) == words[n]


def test_the_step_a_request_waits_in_names_whoever_has_it():
    read = [
        copy.step_label(1, language, department=department)
        for department in (False, True)
        for language in LANGUAGES
    ]
    assert read == ["With your advisor", "لدى مرشدك", "With the department", "لدى القسم"]


@pytest.mark.parametrize(
    ("answers", "outcome", "english", "arabic"),
    [
        (["DONE"], "ALL", "The change you asked for was made", "أُجري التغيير الذي طلبته"),
        (
            ["DONE", "DONE"],
            "ALL",
            "All the changes you asked for were made",
            "أُجريت جميع التغييرات التي طلبتها",
        ),
        (
            ["DONE", "NOT_POSSIBLE", "NOT_POSSIBLE"],
            "SOME",
            "1 of 3 changes was made",
            "التغييرات التي أُجريت: 1 من 3",
        ),
        (
            ["DONE", "NOT_POSSIBLE", "DONE"],
            "SOME",
            "2 of 3 changes were made",
            "التغييرات التي أُجريت: 2 من 3",
        ),
        (
            ["NOT_POSSIBLE"],
            "NONE",
            "The change could not be made",
            "تعذّر إجراء التغيير الذي طلبته",
        ),
        (
            ["NOT_POSSIBLE", "NOT_POSSIBLE"],
            "NONE",
            "The changes could not be made",
            "تعذّر إجراء التغييرات التي طلبتها",
        ),
    ],
    ids=["all-1", "all-2", "one-of-3", "two-of-3", "none-1", "none-2"],
)
def test_a_finished_request_is_headed_by_what_came_of_it(answers, outcome, english, arabic):
    case, changes = TimetableRequest(status=S.FINISHED), _told(*answers)
    assert copy.outcome(changes) == outcome
    for department in (False, True):
        stand = _stand(department=department)
        assert copy.headline(case, changes, "en", stand=stand) == english
        assert copy.headline(case, changes, "ar", stand=stand) == arabic


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_request_that_is_over_is_explained_in_a_sentence_and_no_other_is(language):
    """Of any other the three facts are told, and nothing is said twice."""

    def said(status, close_reason=""):
        case = TimetableRequest(status=status, close_reason=close_reason)
        return copy.explained(case, language, can_send=False)

    for status in set(S.values) - {S.CLOSED, S.WITHDRAWN}:
        assert said(status) == ""
    assert said(S.WITHDRAWN) == shared._pick(copy.EXPLAINED_WITHDRAWN, language)
    for reason in TimetableRequestCloseReason.values:
        assert said(S.CLOSED, reason) == shared._pick(copy.EXPLAINED_CLOSED[reason], language)


@pytest.mark.parametrize("language", LANGUAGES)
def test_another_timetable_is_offered_only_where_this_one_is_over_and_it_can_be_sent(language):
    another = shared._pick(copy.SEND_ANOTHER, language)
    offered = {
        (status, reason)
        for status in S.values
        for reason in (TimetableRequestCloseReason.values if status == S.CLOSED else ("",))
        for can_send in (False, True)
        if another
        in copy.explained(
            TimetableRequest(status=status, close_reason=reason), language, can_send=can_send
        )
        and (can_send or pytest.fail(f"{status} offers what would be refused"))
    }
    assert offered == {(S.WITHDRAWN, ""), (S.CLOSED, "CONFIRMED")}
    late = [copy.refusal("REOPEN_WINDOW_PASSED", language, can_send=x) for x in (False, True)]
    assert [another in sentence for sentence in late] == [False, True]


def test_an_answer_reads_by_the_kind_of_change_and_a_reason_only_when_there_is_one():
    read = {
        kind: copy.answer_label(TimetableRequestChange(kind=kind, told_answer="DONE"), "en")
        for kind in TimetableRequestChangeKind.values
    }
    assert read == {"ADD": "Registered", "CHANGE": "Section changed", "DROP": "Dropped"}
    assert copy.reason_label("FULL", "en") == "The section is full"
    assert copy.reason_label("", "en") == scopy.reason_label("", "en") == ""


def test_the_students_words_change_only_when_the_advisor_finishes(world):
    """A mark being made, or corrected after the answer, is nowhere in what they read."""

    def words():
        case.refresh_from_db()
        changes = list(case.changes.all())
        heading = copy.headline(case, changes, "en", stand=where.stand_of(case))
        return [copy.answer_label(c, "en") for c in changes], heading

    advisor = rs.staff(world.people.advisor)
    case = rs.sent_request("SP211")
    service.save(advisor, case.reference, version=case.version, marks=rs.marks(case, SP211="DONE"))
    assert words() == (["Waiting"], "Your advisor is on it")

    rs.finish(case, world.people.advisor, SP211="DONE")
    assert words() == (["Registered"], "The change you asked for was made")

    service.change_answers(advisor, case.reference, version=case.version)
    case.refresh_from_db()
    service.save(
        advisor, case.reference, version=case.version, marks=rs.marks(case, SP211="NOT_POSSIBLE")
    )
    assert words() == (["Registered"], "Your advisor is on it")


def test_the_students_words_name_nobody_but_the_advisor_who_has_it_and_a_department():
    forbidden = re.compile("username|advisor_id|author|actor|handled|staff|label$")
    for name, function in inspect.getmembers(copy, inspect.isfunction):
        if function.__module__ == copy.__name__:
            assert not [p for p in inspect.signature(function).parameters if forbidden.search(p)], (
                name
            )
    read = {
        node.attr
        for node in ast.walk(ast.parse(inspect.getsource(copy)))
        if isinstance(node, ast.Attribute)
    }
    # `author_label` names the part a writer has, their advisor or the department, and no more.
    assert not {
        name
        for name in read - {"author_label"}
        if re.search("username|advisor_id|author|actor|handled", name)
    }
    named = {
        key: _placeholders(pair[0]) & {"name", "advisor", "id"} for _, key, pair in STUDENT_PAIRS
    }
    assert {key: names for key, names in named.items() if names} == {
        f"STRINGS.{key}": {"name"}
        for key in (
            "has_advisor_named",
            "with_advisor_named",
            "department_named",
            "department_named_first",
        )
    }


# ---------------------------------------------------------------------------
# What staff read of a request
# ---------------------------------------------------------------------------


def test_a_request_the_reader_started_says_so_only_while_it_is_in_progress():
    assert scopy.status_label(S.IN_REVIEW, "en", mine=True) == "You started it"
    assert scopy.status_label(S.IN_REVIEW, "en") == "In progress"
    assert scopy.status_label(S.FORWARDED, "en", mine=True) == "With the department"


@pytest.mark.parametrize(
    ("mark", "english", "arabic"),
    [
        ("DONE", "Done", "تم"),
        ("NOT_POSSIBLE", "Not possible", "تعذّر"),
        ("NOT_POSSIBLE:FULL", "Not possible (The section is full)", "تعذّر (الشعبة ممتلئة)"),
        ("", "Not answered yet", "لم يُسجَّل الرد بعد"),
    ],
)
def test_a_mark_in_the_history_reads_as_words(mark, english, arabic):
    assert scopy.mark_text(mark, "en") == english
    assert scopy.mark_text(mark, "ar") == arabic


def test_a_list_puts_the_joining_word_before_the_last_item_only():
    assert scopy.listed([], "en", last=" and ") == ""
    one, two, three = (f'<bdi dir="ltr">{x}</bdi>' for x in "ABC")
    assert scopy.listed("A", "en", last=" and ") == one
    assert scopy.listed("AB", "en", last=" and ") == f"{one} and {two}"
    assert scopy.listed("ABC", "ar", last=" و") == f"{one}، {two} و{three}"


def test_class_times_name_the_day_isolate_the_hours_and_say_when_online():
    times = [
        {"day": "SUN", "start": "09:00", "end": "10:15", "online": False},
        {"day": "THU", "start": "19:00", "end": "20:40", "online": True},
    ]
    assert _plain(scopy.times_html(times, "en")) == "Sun 09:00–10:15 · Thu 19:00–20:40 (online)"
    assert (
        _plain(scopy.times_html(times, "ar")) == "الأحد 09:00–10:15 · الخميس 19:00–20:40 (عن بُعد)"
    )
    for language in LANGUAGES:
        assert '<bdi dir="ltr">09:00–10:15</bdi>' in scopy.times_html(times, language)


def test_the_days_of_one_hour_are_named_together_in_the_order_of_the_week():
    def at(day: str, start: str) -> dict:
        return {"day": day, "start": start, "end": "23:00", "online": False}

    times = [at("WED", "09:00"), at("THU", "08:00"), at("MON", "09:00")]
    assert _plain(scopy.times_html(times, "en")) == "Mon, Wed 09:00–23:00 · Thu 08:00–23:00"
    assert _plain(scopy.times_html([], "en")) == "No times on file"


def test_an_hour_gate_reads_as_hours_and_not_as_a_course():
    problem = checks.Problem(checks.PREREQUISITES, "SP401", others=("24(HOURS)", "SP302"))
    assert _plain(scopy.problem_text(problem, "en")) == (
        "SP401 needs 24 hours and SP302 passed first"
    )
    assert "24 ساعة" in scopy.problem_text(problem, "ar")


def _plain(html: str) -> str:
    return re.sub("<[^>]+>", "", html)


#: The start of each "this is in order" line.
FINE = {
    "Every prerequisite of": "prerequisites",
    "No two classes clash": "clash",
    "The sections asked for have": "sections",
    "The registration on file is as": "registration",
}


def _fine(report: checks.Report) -> set[str]:
    """Which things the page says are in order, by name; the hours line as it reads."""
    english = [_plain(line) for line in scopy.fine_lines(report, "en")]
    arabic = scopy.fine_lines(report, "ar")
    assert len(arabic) == len(english) and all(ARABIC_LETTER.search(line) for line in arabic)
    return {
        next((name for start, name in FINE.items() if line.startswith(start)), line)
        for line in english
    }


def _report(*codes: str, **changes) -> checks.Report:
    """A request with nothing wrong, except as named."""
    return checks.Report(
        **{
            "problems": tuple(checks.Problem(code, "SP211") for code in codes),
            "already": frozenset(),
            "untimed": (),
            "no_clash": True,
            "cleared": ("SP211",),
            "this_term_first": (),
            "sections_hold": True,
            "hours_now": 8,
            "hours_after": 11,
            "limit": 19,
            "unmoved": True,
            **changes,
        }
    )


ALL_FINE = {
    "prerequisites",
    "clash",
    "sections",
    "registration",
    "11 hours, within the limit of 19",
}


def test_a_request_with_nothing_wrong_says_each_thing_that_was_checked(world):
    report = checks.check(rs.sent_request("SP211"))
    assert report.problems == () and _fine(report) == ALL_FINE


def _section_of(case: TimetableRequest) -> TermSection:
    return TermSection.objects.get(pk=case.changes.get(course_code="SP211").to_section_ids[0])


def _withdraw_the_section(case, world):
    _section_of(case).delete()


def _move_the_section(case, world):
    _section_of(case).meetings.all().update(start_time="16:00", end_time="17:15")


def _move_a_held_class_onto_it(case, world):
    new = _section_of(case).meetings.first()
    world.sections["SP203", "M1"].meetings.all().update(
        day=new.day, start_time=new.start_time, end_time=new.end_time
    )


def _take_back_a_passed_course(case, world):
    StudentCourse.objects.filter(student_id=sp.SID, course__course_code="SP101").delete()


def _pass_the_course(case, world):
    sp.record("SP211", "passed")


def _close_the_section(case, world):
    _section_of(case).program_links.update(program="ZZZ")


def _register_something_else(case, world):
    sp.hold(world.sections["SP301", "M1"])


@pytest.mark.parametrize(
    ("event", "silenced"),
    [
        (_pass_the_course, "prerequisites"),
        (_withdraw_the_section, "sections"),
        (_close_the_section, "sections"),
        (_move_the_section, "sections"),
        (_move_a_held_class_onto_it, "clash"),
        (_take_back_a_passed_course, "prerequisites"),
        (_register_something_else, "registration"),
    ],
)
def test_what_has_gone_wrong_since_is_no_longer_said_to_be_in_order(world, event, silenced):
    case = rs.sent_request("SP211")
    event(case, world)
    report = checks.check(case)
    assert report.problems and silenced not in _fine(report)


@pytest.mark.parametrize(
    ("changes", "line"),
    [
        ({"hours_after": 19}, "19 hours, within the limit of 19"),
        (
            {"hours_after": 20, "hours_now": 21},
            "20 hours. The limit is 19, and 21 are registered already",
        ),
        ({"limit": None}, "11 hours. No limit is set here for a summer term"),
    ],
)
def test_the_hours_are_said_against_the_limit_only_where_there_is_one(changes, line):
    assert line in _fine(_report(**changes))


def test_too_many_hours_are_a_problem_and_not_also_a_line_in_order():
    fine = _fine(_report(checks.HOURS, hours_after=22))
    assert fine == {"prerequisites", "clash", "sections", "registration"}


@pytest.mark.parametrize(
    ("changes", "unsaid"),
    [
        ({"no_clash": False}, "clash"),
        ({"cleared": ()}, "prerequisites"),
        ({"sections_hold": False}, "sections"),
        ({"unmoved": False}, "registration"),
    ],
)
def test_a_thing_is_said_to_be_in_order_only_where_it_was_found_so(changes, unsaid):
    assert _fine(_report(**changes)) == ALL_FINE - {unsaid}


# ---------------------------------------------------------------------------
# What is not said, because nobody looked at it or it is not so
# ---------------------------------------------------------------------------


def test_registered_courses_that_clash_are_not_said_to_be_free_of_clashes(world):
    case = rs.sent_request("SP211")
    # Two courses the request does not touch now meet at one time.
    world.sections["SP203", "M1"].meetings.all().update(
        day="SUN", start_time="09:00", end_time="10:15"
    )
    report = checks.check(case)
    assert report.problems == (), "it is not the request's doing"
    assert "clash" not in _fine(report)


def test_a_request_that_only_drops_has_no_clash_and_no_section_to_vouch_for(world):
    """It places nothing, so neither was looked at."""
    case = rs.sent_request(drop=("SP203",))
    assert _fine(checks.check(case)) == {"6 hours, within the limit of 19", "registration"}


def test_a_section_registered_already_at_other_times_is_not_said_to_hold(world):
    case = rs.sent_request("SP211")
    sp.hold(_section_of(case))
    _move_the_section(case, world)
    report = checks.check(case)
    assert report.already == {"SP211"}
    assert "sections" not in _fine(report)


def test_a_section_the_student_keeps_is_not_one_that_is_asked_for(world):
    """Its class moved, but the request does not ask for it, and the words say only that."""
    case = rs.sent_request("SP211")
    world.sections["SP201", "M1"].meetings.all().update(start_time="17:00", end_time="18:15")
    lines = [_plain(line) for line in scopy.fine_lines(checks.check(case), "en")]
    assert "The sections asked for have the times the student chose" in lines


def test_prerequisites_are_not_said_to_be_passed_without_a_student_record(world):
    case = rs.sent_request("SP211")
    Student.objects.filter(student_id=sp.SID).delete()
    assert "prerequisites" not in _fine(checks.check(case))


def test_a_prerequisite_still_being_studied_is_expected_and_not_passed(world):
    case = rs.sent_request("SP211")
    # The request is for the coming term, and SP101 is being taken in this one.
    save_defaults(1448, 1, 1447, 2)
    sp.record("SP101", "studying")
    report = checks.check(case)
    fine = _fine(report)
    assert report.problems == () and "prerequisites" not in fine
    assert "SP211 needs SP101, expected by the end of the current term" in fine
    assert "يتطلب SP211 اجتياز SP101، ويُتوقع ذلك بنهاية الفصل الحالي" in [
        _plain(line) for line in scopy.fine_lines(report, "ar")
    ]


def test_a_section_that_lost_its_times_says_so(world):
    case = rs.sent_request("SP211")
    TermSectionMeeting.objects.filter(term_section=_section_of(case)).delete()
    (problem,) = checks.check(case).problems
    label = case.changes.get().to_section
    english, arabic = (_plain(scopy.problem_text(problem, language)) for language in LANGUAGES)
    assert english == f"SP211 {label} has no times on file now"
    assert arabic == f"لا تتوفر الآن مواعيد للشعبة {label} من SP211"


def test_a_registered_course_with_no_section_on_file_says_so(world):
    case = rs.sent_request("SP211")
    # The academic record still has both; the import brought no section for either.
    StudentTermSection.objects.filter(
        student_id=sp.SID, term_section=world.sections["SP202", "M1"]
    ).delete()
    sp.record("SP301", "studying")
    report = checks.check(case)
    # That SP202's section is not known is no other section: only the last line goes.
    (problem,) = report.problems
    assert "registration" not in _fine(report)
    assert _plain(scopy.problem_text(problem, "en")) == (
        "SP301 is registered already; its section is not on file"
    )


@pytest.mark.parametrize("deck", [copy, scopy], ids=["student", "staff"])
def test_an_unknown_refusal_does_not_speak_of_feedback(deck):
    assert "feedback" not in deck.refusal("NEW", "en")
    assert "ملاحظ" not in deck.refusal("NEW", "ar")
