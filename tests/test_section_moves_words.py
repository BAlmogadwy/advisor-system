"""Every word of the pages about moving a student to another section, in English and Arabic.

The deck is whole and keeps the house rules of `test_timetable_request_words`; every word a
template asks for is there (a missing one is drawn as nothing, and nobody is told); counted
nouns agree with their number; and what a move does to a week is said in full, once, and only
where somebody would notice it.
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest

from core.services import section_moves as moves
from core.services import section_moves_copy as copy
from core.services import section_moves_page as pages
from core.services.section_moves import Facts, Way
from core.services.section_register import DAYS
from tests import section_moves_support as mv
from tests.test_timetable_request_words import (
    ARABIC_LETTER,
    COMMAND,
    LANGUAGES,
    TYPED,
    _outside_bdi,
    _pairs,
    _placeholders,
)

CORE = Path(__file__).resolve().parents[1] / "core"
TEMPLATES = CORE / "templates/core"
#: Names that the code puts together from an answer: "group_gain", "bar_full_note".
MADE = {
    *(f"{kind}_{group}" for kind in ("group", "order") for group in moves.GROUPS),
    *(f"why_{why}" for why in (moves.NO_OTHER_SECTION, moves.ONLY_FULL)),
    *(f"days_free_{n}" for n in (1, 2, 3)),
    *(f"side_{side}" for side in ("all", "M", "F")),
    *(f"bar_{state}_note" for state in ("free", "full", "unknown")),
    "empty_NO_DEPARTMENTS",
    "own_title",
    "others_title",
}
#: Nothing but placeholders and signs in both languages.
NOT_WORDS = {"STRINGS.step_section"}
#: The deck as it is written, which names every word itself.
DECK = re.search(
    r"^STRINGS: .*?^}$",
    (CORE / "services/section_moves_copy.py").read_text(encoding="utf-8"),
    re.M | re.S,
)[0]
PAIRS = pytest.mark.parametrize(
    ("key", "pair"),
    [(key, pair) for _deck, key, pair in _pairs(copy)],
    ids=lambda value: value if isinstance(value, str) else "words",
)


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
    # An em dash is written nowhere on these pages, but where there is no time at all.
    assert "—" not in english + arabic


@PAIRS
def test_no_arabic_entry_commands_one_gender(key, pair):
    assert not COMMAND.search(pair[1])


def test_the_pages_and_the_deck_name_the_same_words():
    """A name that is written differently in the two is an error page for whoever comes there."""
    in_templates = {
        name
        for path in [*TEMPLATES.glob("section_move*.html"), *TEMPLATES.glob("partials/mv_*.html")]
        for name in re.findall(r"\bt\.(\w+)", path.read_text(encoding="utf-8"))
    }
    code = "".join(
        path.read_text(encoding="utf-8")
        for path in [CORE / "section_move_views.py", *CORE.glob("services/section_moves_*.py")]
    ).replace(DECK, "")
    in_code = {key for key in copy.STRINGS if f'"{key}"' in code}
    assert in_templates | in_code | MADE == set(copy.STRINGS)
    for language in LANGUAGES:
        words = copy.strings(language)
        assert len(in_templates) > 40 and in_templates <= set(words)
        assert set(words) == {k for k, pair in copy.STRINGS.items() if not _placeholders(pair[0])}


def test_what_fills_a_sentence_is_escaped():
    for key, pair in copy.STRINGS.items():
        names = _placeholders(pair[0])
        for language in LANGUAGES:
            html = copy.text(key, language, **dict.fromkeys(names, TYPED))
            assert "{" not in html and "<b>" not in html, key
            assert html.count("&lt;b&gt;&amp;SP") == len(names), key


def test_the_numbers_in_the_sentences_are_the_ones_the_pages_go_by():
    assert moves.CLEAR_WAITING == 30, "the words say half an hour"
    assert "half an hour" in copy.STRINGS["order_same"][0]
    assert str(pages._MAX_LIMIT) in copy.STRINGS["limit_wrong"][0]
    assert "one other course" in copy.STRINGS["order_cannot"][0]


# ---------------------------------------------------------------------------
# Counted things
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "students", "sections", "days", "english"),
    [
        (1, "طالب واحد", "شعبة واحدة", "يوم واحد", ("student", "section", "day")),
        (2, "طالبان", "شعبتين", "يومان", ("students", "sections", "days")),
        (3, "3 طلاب", "3 شعب", "3 أيام", ("students", "sections", "days")),
        (10, "10 طلاب", "10 شعب", "10 أيام", ("students", "sections", "days")),
        (11, "11 طالبًا", "11 شعبة", "11 يومًا", ("students", "sections", "days")),
        (100, "100 طالب", "100 شعبة", "100 يوم", ("students", "sections", "days")),
        (103, "103 طلاب", "103 شعب", "103 أيام", ("students", "sections", "days")),
    ],
)
def test_a_noun_agrees_with_its_number(n, students, sections, days, english):
    counted = (copy.students_text, copy.sections_text, copy.days_text)
    assert [count(n, "ar") for count in counted] == [students, sections, days]
    assert [count(n, "en") for count in counted] == [f"{n} {noun}" for noun in english]


@pytest.mark.parametrize(
    ("minutes", "english", "arabic"),
    [
        (0, "none", "لا يوجد"),
        (1, "1 min", "دقيقة"),
        (2, "2 min", "دقيقتان"),
        (5, "5 min", "5 دقائق"),
        (45, "45 min", "45 دقيقة"),
        (60, "1 h", "ساعة"),
        (65, "1 h 5 min", "ساعة و5 دقائق"),
        (120, "2 h", "ساعتان"),
        (170, "2 h 50 min", "ساعتان و50 دقيقة"),
        (180, "3 h", "3 ساعات"),
        (690, "11 h 30 min", "11 ساعة و30 دقيقة"),
    ],
)
def test_a_length_of_time_reads_as_hours_and_minutes(minutes, english, arabic):
    assert copy.duration(minutes, "en") == english
    assert copy.duration(minutes, "ar") == arabic


@pytest.mark.parametrize(
    ("status", "english", "arabic"),
    [
        ("ACTIVE", "", ""),
        (" graduation  expected ", "", ""),
        ("", "", ""),
        ("Active with academic warning 1", "Academic warning 1", "إنذار أكاديمي 1"),
        ("ACTIVE WITH LAST ACADEMIC WARNING", "Final academic warning", "إنذار أكاديمي أخير"),
        ("ON  LEAVE", "ON LEAVE", "ON LEAVE"),
    ],
)
def test_a_standing_is_named_where_it_is_out_of_the_ordinary(status, english, arabic):
    assert copy.standing(status, "en") == english
    assert copy.standing(status, "ar") == arabic


# ---------------------------------------------------------------------------
# What a move does to a week
# ---------------------------------------------------------------------------


def way(now: tuple, after: tuple) -> Way:
    """From (days, waiting, first, last) to another; the days as "SUN MON"."""

    def facts(days: str, waiting: int, first: int | None, last: int | None) -> Facts:
        return Facts(tuple(DAYS.index(day) for day in days.split()), waiting, first, last)

    return Way((), facts(*now), facts(*after))


NOW = ("SUN MON TUE WED", 100, 480, 900)


@pytest.mark.parametrize(
    ("after", "better", "worse"),
    [
        # Nothing that anybody would notice.
        (("SUN MON TUE WED", 114, 539, 914), [], []),
        (("SUN MON TUE WED", 86, 466, 841), [], []),
        (
            ("SUN MON TUE", 100, 480, 900),
            [("Wednesday free", "يوم فارغ: الأربعاء")],
            [],
        ),
        (
            ("MON WED", 100, 480, 900),
            [("Sunday and Tuesday free", "يومان فارغان: الأحد والثلاثاء")],
            [],
        ),
        (
            ("TUE", 100, 480, 900),
            [("Sunday, Monday and Wednesday free", "أيام فارغة: الأحد، الاثنين والأربعاء")],
            [],
        ),
        # Fewer days, and one of them another.
        (
            ("SUN THU", 100, 480, 900),
            [("2 days less on campus", "أيام الحضور أقل بيومين")],
            [
                (
                    "Thursday in place of Monday, Tuesday and Wednesday",
                    "الخميس بدل الاثنين، الثلاثاء والأربعاء",
                )
            ],
        ),
        (
            ("SUN MON TUE THU", 100, 480, 900),
            [],
            [("Thursday in place of Wednesday", "الخميس بدل الأربعاء")],
        ),
        (
            ("SUN MON TUE WED THU", 100, 480, 900),
            [],
            [("1 day more on campus: Thursday", "أيام الحضور أكثر بيوم: الخميس")],
        ),
        (
            ("SUN MON TUE WED", 85, 480, 900),
            [("15 min less waiting", "انتظار أقل بـ15 دقيقة")],
            [],
        ),
        (
            ("SUN MON TUE WED", 220, 480, 900),
            [],
            [("2 h more waiting", "انتظار أطول بساعتين")],
        ),
        (
            ("SUN MON TUE WED", 100, 540, 840),
            [
                ("First class 09:00, now 08:00", "أول محاضرة 09:00، والآن 08:00"),
                ("Done by 14:00, now 15:00", "تنتهي المحاضرات 14:00، والآن 15:00"),
            ],
            [],
        ),
        (
            ("SUN MON TUE WED", 100, 465, 915),
            [],
            [
                ("Last class ends 15:15, now 15:00", "تنتهي آخر محاضرة 15:15، والآن 15:00"),
                ("First class 07:45, now 08:00", "أول محاضرة 07:45، والآن 08:00"),
            ],
        ),
        # Nothing left on campus: there is no first class to compare.
        (
            ("", 0, None, None),
            [
                (
                    "Sunday, Monday, Tuesday and Wednesday free",
                    "أيام فارغة: الأحد، الاثنين، الثلاثاء والأربعاء",
                ),
                ("1 h 40 min less waiting", "انتظار أقل بساعة و40 دقيقة"),
            ],
            [],
        ),
    ],
)
def test_what_gets_better_and_worse_is_said_where_somebody_would_notice(after, better, worse):
    found = way(NOW, after)
    for said, expected in ((copy.better, better), (copy.worse, worse)):
        assert [plain(line) for line in said(found, "en")] == [english for english, _ in expected]
        assert [plain(line) for line in said(found, "ar")] == [arabic for _, arabic in expected]


def test_three_days_more_are_counted_after_the_arabic_preposition():
    found = way(("SUN", 0, 480, 600), ("SUN MON TUE WED", 660, 480, 600))
    assert [plain(line) for line in copy.worse(found, "ar")] == [
        "أيام الحضور أكثر بـ3 أيام: الاثنين، الثلاثاء والأربعاء",
        "انتظار أطول بـ11 ساعة",
    ]


def test_the_free_days_of_a_week():
    def free(days: str, language: str) -> str:
        return plain(copy.free_days_text(way((days, 0, 480, 600), NOW).now, language))

    assert free("SUN TUE", "en") == "Free: Monday, Wednesday and Thursday"
    assert free("SUN TUE", "ar") == "فارغ: الاثنين، الأربعاء والخميس"
    assert free("SUN MON TUE WED THU SAT", "en") == "No free day"
    assert free("SUN MON TUE WED THU", "ar") == "لا يوم فارغ"


# ---------------------------------------------------------------------------
# Sections and reasons
# ---------------------------------------------------------------------------


def test_the_times_of_a_section_have_a_line_for_each_hour():
    times = mv.in_memory("MON/WED 10:30-11:45; TUE 08:00-09:15; THU 19:00-20:40 online").times
    assert [plain(line) for line in copy.times_lines(times, "en")] == [
        "Mon, Wed 10:30–11:45",
        "Tue 08:00–09:15",
        "Thu 19:00–20:40 (online)",
    ]
    assert [plain(line) for line in copy.times_lines([], "ar")] == ["لا تتوفر مواعيد"]


def _verdict(why: str, *held: str) -> moves.Verdict:
    person = pages.Person(
        1, "", "", "M", "", {"CS901": tuple(mv.in_memory("", f"CS901 {label}") for label in held)}
    )
    return moves.Verdict(person, moves.facts_of([]), (), why)


@pytest.mark.parametrize(
    ("verdict", "only", "english", "arabic"),
    [
        (
            _verdict(moves.NO_OTHER_SECTION, "M1"),
            "",
            "No other section is open to them.",
            "لا توجد شعبة أخرى متاحة للطالب.",
        ),
        (
            _verdict(moves.NO_OTHER_SECTION, "M1"),
            "M2",
            "M2 is not open to them.",
            "M2 غير متاحة للطالب.",
        ),
        (
            _verdict(moves.ONLY_FULL, "M1"),
            "",
            "Every other section open to them is full.",
            "كل الشعب الأخرى المتاحة للطالب ممتلئة.",
        ),
        (_verdict(moves.ONLY_FULL, "M1"), "M2", "M2 is full.", "M2 ممتلئة."),
        (
            _verdict(moves.TWO_SECTIONS, "M1", "ML1"),
            "M2",
            "They are in two sections of the course: M1 and ML1.",
            "الطالب مسجّل في شعبتين من المقرر: M1 وML1.",
        ),
    ],
)
def test_why_a_student_stays(verdict, only, english, arabic):
    target = mv.in_memory("", f"CS901 {only}") if only else None
    assert plain(copy.why_not(verdict, "CS901", target, "en")) == english
    assert plain(copy.why_not(verdict, "CS901", target, "ar")) == arabic


def test_a_clash_names_the_courses_by_the_codes_people_know():
    blocked = moves.Blocked(mv.in_memory("", "CS901 M2"), ("CS902::SIGNALS", "CS905", "CS906"))
    assert plain(copy.clash_text(blocked, "en")) == "M2 clashes with CS902, CS905 and CS906"
    arabic = copy.clash_text(blocked, "ar")
    assert plain(arabic) == "M2 تتعارض مع CS902، CS905 وCS906"
    assert not re.search("[A-Za-z]", _outside_bdi(arabic)), "a code runs from left to right"
