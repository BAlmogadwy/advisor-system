"""Every word of the pages that add the timetable requests up, in English and Arabic.

The deck keeps the house rules of `test_timetable_request_words`; every word a template asks for
is there (a missing one is drawn as nothing, and nobody is told); every finding of the checks has
a line; counted nouns agree with their number; and a sentence that was filled in holds for one,
two and many.
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest

from core.services import open_sections
from core.services import timetable_request_checks as checks
from core.services import timetable_request_demand as demand
from core.services import timetable_request_demand_copy as copy
from core.services import timetable_request_demand_page as pages
from core.services import timetable_request_wait as wait
from tests.test_timetable_request_words import (
    ARABIC_LETTER,
    COMMAND,
    LANGUAGES,
    TYPED,
    _pairs,
    _placeholders,
)

CORE = Path(__file__).resolve().parents[1] / "core"
TEMPLATES = CORE / "templates/core"
#: Names that the code puts together from a value.
MADE = {"side_M", "side_F", "view_student", "view_course"}
#: Nothing but placeholders and signs in both languages.
NOT_WORDS = {"STRINGS.with_side", "STRINGS.list_separator"}
#: The deck as it is written, which names every word itself.
DECK = re.search(
    r"^STRINGS: .*?^}$",
    (CORE / "services/timetable_request_demand_copy.py").read_text(encoding="utf-8"),
    re.M | re.S,
)[0]
PAIRS = pytest.mark.parametrize(
    ("key", "pair"),
    # Of the rows left out the English one and many stand side by side: they have a test below.
    [(key, pair) for _deck, key, pair in _pairs(copy) if not key.startswith("_MORE.")],
    ids=lambda value: value if isinstance(value, str) else "words",
)
NUMBERS = (0, 1, 2, 3, 10, 11, 25, 100, 103, 111)


def plain(html: object) -> str:
    """A sentence as it reads."""
    return unescape(re.sub("<[^>]+>", "", str(html)))


# ---------------------------------------------------------------------------
# The deck
# ---------------------------------------------------------------------------


@PAIRS
def test_an_entry_has_both_languages_with_the_same_placeholders(key, pair):
    english, arabic = pair
    assert english.strip() and arabic.strip()
    assert not ARABIC_LETTER.search(english)
    assert bool(ARABIC_LETTER.search(arabic)) is (key not in NOT_WORDS)
    assert _placeholders(english) == _placeholders(arabic)
    assert "—" not in english + arabic


@PAIRS
def test_no_arabic_entry_commands_one_gender(key, pair):
    assert not COMMAND.search(pair[1])


def test_the_pages_and_the_deck_name_the_same_words():
    """A name that is written differently in the two is a gap on the page of whoever comes there."""
    sums = {
        TEMPLATES / "timetable_request_demand.html",
        TEMPLATES / "partials/dashboard/_asks.html",
        *TEMPLATES.glob("partials/rqd_*.html"),
    }
    # On the list "t" is the list's own deck, and "words" this one.
    shared = {TEMPLATES / "partials/rqd_person.html", TEMPLATES / "partials/rqd_by_course.html"}
    lists = {TEMPLATES / "staff_timetable_requests.html", *shared}
    in_templates = {
        name
        for paths, called in ((sums - shared, "t"), (lists, "words"))
        for path in paths
        for name in re.findall(rf"\b{called}\.(\w+)", path.read_text(encoding="utf-8"))
    }
    code = "".join(
        path.read_text(encoding="utf-8")
        for path in [
            CORE / "timetable_request_demand_views.py",
            CORE / "staff_timetable_request_views.py",
            *CORE.glob("services/timetable_request_demand*.py"),
        ]
    ).replace(DECK, "")
    in_code = {key for key in copy.STRINGS if f'"{key}"' in code}
    assert in_templates | in_code | MADE == set(copy.STRINGS)
    assert MADE <= set(copy.STRINGS)
    for language in LANGUAGES:
        words = copy.strings(language)
        assert len(in_templates) > 40 and in_templates <= set(words)
        assert set(words) == {k for k, pair in copy.STRINGS.items() if not _placeholders(pair[0])}


def test_every_finding_of_the_checks_has_a_line():
    ours = {demand.CLEAR, demand.ASKED, demand.SENT_BACK, demand.MARKED, demand.UNTIMED}
    lines = {copy.way_line(code) for code in {*checks.PROBLEMS, *ours}}
    assert lines == set(copy.WAY)
    for language in LANGUAGES:
        words = [copy.way_label(code, language) for code in copy.WAY]
        assert all(words) and len(set(words)) == len(words)


def test_what_fills_a_sentence_is_escaped():
    for key, pair in copy.STRINGS.items():
        wanted = _placeholders(pair[0])
        for language in LANGUAGES:
            html = copy.text(key, language, **dict.fromkeys(wanted, TYPED))
            assert "{" not in html and "<b>" not in html, key
            assert html.count("&lt;b&gt;&amp;SP") == len(wanted), key
    assert copy.course_name("<b>", "", "ar") == "<bdi>&lt;b&gt;</bdi>"


# ---------------------------------------------------------------------------
# Counted things
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "students", "of_students", "requests", "of_requests", "sections", "departments", "seats"),
    [
        (
            1,
            "طالب واحد",
            "طالب واحد",
            "طلب واحد",
            "طلب واحد",
            "شعبة واحدة",
            "قسم واحد",
            "مقعد واحد",
        ),
        (2, "طالبان", "طالبين", "طلبان", "طلبين", "شعبتين", "قسمين", "مقعدين"),
        (3, "3 طلاب", "3 طلاب", "3 طلبات", "3 طلبات", "3 شعب", "3 أقسام", "3 مقاعد"),
        (11, "11 طالبًا", "11 طالبًا", "11 طلبًا", "11 طلبًا", "11 شعبة", "11 قسمًا", "11 مقعدًا"),
        (100, "100 طالب", "100 طالب", "100 طلب", "100 طلب", "100 شعبة", "100 قسم", "100 مقعد"),
        (
            103,
            "103 طلاب",
            "103 طلاب",
            "103 طلبات",
            "103 طلبات",
            "103 شعب",
            "103 أقسام",
            "103 مقاعد",
        ),
    ],
)
def test_a_noun_agrees_with_its_number(
    n, students, of_students, requests, of_requests, sections, departments, seats
):
    arabic = {
        copy.students_text: students,
        copy.of_students: of_students,
        copy.requests_text: requests,
        copy.of_requests: of_requests,
        copy.in_sections: sections,
        copy.from_departments: departments,
        copy.seats_more: seats,
    }
    nouns = ("student", "student", "request", "request", "section", "department", "more seat")
    for (count, wanted), noun in zip(arabic.items(), nouns, strict=True):
        assert count(n, "ar") == wanted
        assert count(n, "en") == f"{n} {noun}{'' if n == 1 else 's'}"


def test_two_seats_take_the_form_their_sentence_asks_for():
    assert (copy.seats_text(2, "ar"), copy.seats_more(2, "ar")) == ("مقعدان", "مقعدين")
    assert [copy.seats_text(n, "en") for n in (1, 2)] == ["1 seat", "2 seats"]
    for n in (1, 3, 11, 100, 103):
        assert copy.seats_text(n, "ar") == copy.seats_more(n, "ar")


def test_so_do_two_courses():
    assert (copy.courses_text(2, "ar"), copy.in_courses(2, "ar")) == ("مقرران", "مقررين")
    assert [copy.in_courses(n, "en") for n in (1, 2)] == ["1 course", "2 courses"]
    for n in (1, 3, 11, 100, 103):
        assert copy.courses_text(n, "ar") == copy.in_courses(n, "ar")


def test_what_students_meet_in_a_course_without_a_seat_has_words():
    met = {
        open_sections.SEAT,
        open_sections.SEATS_UNKNOWN,
        open_sections.ALL_FULL,
        open_sections.NO_SECTION,
    }
    assert set(copy.WALLS) == met
    for language in LANGUAGES:
        assert len({copy.wall_label(one, language) for one in met}) == len(met)


def test_the_courses_with_one_student_each_are_counted_in_words():
    arabic = {4: "4 مقررات", 10: "10 مقررات", 11: "11 مقررًا", 100: "100 مقرر"}
    for n, courses in arabic.items():
        said = {
            language: plain(copy.text("singles", language, courses=copy.courses_text(n, language)))
            for language in LANGUAGES
        }
        assert said["en"] == f"{n} courses with one student each"
        assert said["ar"] == f"{courses}، لكل منها طالب واحد"


def test_a_section_and_how_many_stand_on_one_line():
    """In a list of them, "F27 (1)" is not cut in two."""
    html = copy.counted("F27", 1)
    assert plain(html) == "F27 (1)" and html.startswith('<span class="stp-nb">')
    assert "&lt;b&gt;" in copy.counted("<b>", 2)


@pytest.mark.parametrize(
    ("what", "english", "one", "two", "few", "many"),
    [
        ("course", "more course", "مقرر آخر", "مقرران آخران", "3 مقررات أخرى", "11 مقررًا آخر"),
        ("section", "more section", "شعبة أخرى", "شعبتان أخريان", "3 شعب أخرى", "11 شعبة أخرى"),
        (
            "group",
            "more group",
            "مجموعة أخرى",
            "مجموعتان أخريان",
            "3 مجموعات أخرى",
            "11 مجموعة أخرى",
        ),
        ("advisor", "more advisor", "مرشد آخر", "مرشدان آخران", "3 مرشدين آخرين", "11 مرشدًا آخر"),
        (
            "swap",
            "more possible swap",
            "تبادل آخر ممكن",
            "تبادلان آخران ممكنان",
            "3 تبادلات أخرى ممكنة",
            "11 تبادلًا آخر ممكنًا",
        ),
    ],
)
def test_the_rows_left_out_are_counted_in_words(what, english, one, two, few, many):
    assert [copy.more_text(what, n, "ar") for n in (1, 2, 3, 11)] == [one, two, few, many]
    assert [copy.more_text(what, n, "en") for n in (1, 2)] == [f"1 {english}", f"2 {english}s"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_sentence_holds_for_every_number(language):
    """Nothing is left unfilled, no word stands twice, and no English number is without its noun."""
    course, name = copy.bdi("CS323"), copy.person("Omar")
    for n in NUMBERS:
        students, requests = copy.students_text(n, language), copy.requests_text(n, language)
        sentences = [
            copy.text("departments_most", language, name=name, students=students),
            copy.text("course_most", language, course=course, students=students),
            copy.text(
                "course_most_from",
                language,
                course=course,
                students=students,
                departments=copy.from_departments(n, language),
            ),
            copy.text(
                "course_most_final",
                language,
                course=course,
                students=students,
                final=copy.of_them(n, language),
            ),
            copy.text(
                "asked_short", language, students=students, seats=copy.seats_more(n, language)
            ),
            copy.text("asked_short_known", language, students=students, n=copy.bdi(n)),
            copy.text("elsewhere", language, requests=requests),
            copy.text("list_elsewhere", language, requests=requests),
            copy.text("waiting_note", language, requests=copy.of_requests(n, language)),
            copy.text(
                "waiting_note_withdrawn",
                language,
                requests=copy.of_requests(n, language),
                n=copy.bdi(1),
            ),
            copy.text("open_ours", language, requests=copy.of_requests(n, language), course=course),
            copy.text(
                "together_yours", language, course=course, students=copy.of_students(n, language)
            ),
            copy.text("together", language, course=course, students=copy.of_students(n, language)),
            copy.text("swap", language, a=copy.bdi("M1"), b=copy.bdi("M2"), students=students),
            copy.text("short_note", language, sections=copy.in_sections(n, language)),
            copy.text("short_note_known", language, sections=copy.in_sections(n, language)),
            copy.text("needing_note", language, courses=copy.in_courses(n, language)),
            copy.text("needing_most", language, course=course, students=students),
            copy.text("needing_there", language, n=copy.bdi(n)),
            copy.text("needing_of_course", language, n=copy.bdi(n)),
            copy.text("asked_by_nobody", language, students=students),
            copy.text("served", language, n=copy.bdi(n)),
            copy.text("advisors_never", language, students=students),
            copy.text("singles", language, courses=copy.courses_text(n, language)),
        ]
        for sentence in map(plain, sentences):
            assert "{" not in sentence and "  " not in sentence, sentence
            words = re.findall(r"\w+", sentence)
            assert not [a for a, b in zip(words, words[1:], strict=False) if a == b], sentence


def test_the_two_parts_of_a_bar_are_named_without_the_one_that_is_empty():
    assert copy.split_text(17, 2, "en") == "Not in the course yet: 17, Want another section: 2"
    assert copy.split_text(3, 0, "en") == "Not in the course yet: 3"
    assert copy.split_text(0, 1, "ar") == "يريدون شعبة أخرى: 1"
    assert "، " in copy.split_text(1, 1, "ar")


def test_a_course_is_called_as_the_reader_reads():
    assert copy.course_name("ALGORITHMS", "الخوارزميات", "ar") == "<bdi>الخوارزميات</bdi>"
    # A plan that is stored in capitals is read as people write.
    assert copy.course_name("ALGORITHMS", "الخوارزميات", "en") == "<bdi>Algorithms</bdi>"
    # The plan has no Arabic name for it: the one it has.
    assert copy.course_name("ALGORITHMS", "", "ar") == "<bdi>Algorithms</bdi>"


def test_the_number_in_the_words_is_the_one_the_sums_go_by():
    """The Arabic noun after it is that of 3 to 10, and the days are working days."""
    assert 3 <= wait.LONG_WAIT_DAYS <= 10
    for key in ("long", "col_long"):
        for language, days in (("en", "working days"), ("ar", "أيام عمل")):
            shown = plain(copy.text(key, language, days=wait.LONG_WAIT_DAYS))
            assert f"{wait.LONG_WAIT_DAYS} {days}" in shown
    assert pages.LONG_WAIT_DAYS is wait.LONG_WAIT_DAYS
