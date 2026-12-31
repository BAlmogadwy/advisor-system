"""The words of the student services: complete in both languages, there for every refusal, and in
the right direction where Arabic and Latin stand in one line."""

from __future__ import annotations

import ast
import re
import string
from pathlib import Path

import pytest

from core.services.extensions import texts
from core.services.extensions.base import Refused
from core.services.extensions.registry import EXTENSIONS
from core.services.extensions.words import SHARED, Deck
from core.services.training import service
from core.services.training.words import WORDS, days_said, letters_said

ROOT = Path(__file__).resolve().parents[1]
ARABIC = re.compile(r"[\u0600-\u06FF]")
#: Written in the other language on purpose: the link that changes the language, and the invented
#: student, whose names are the ones of a letter.
OTHER_WAY = {"check_language", "example_name", "example_name_ar"}
CODE = [
    *sorted((ROOT / "core/services/extensions").glob("*.py")),
    *sorted((ROOT / "core/services/training").glob("*.py")),
    *(ROOT / "core" / name for name in ("extension_pages.py", "extension_views.py")),
    *sorted((ROOT / "core").glob("training_*_views.py")),
    ROOT / "core/letter_check_views.py",
]
TEMPLATES = ROOT / "core/templates/core"
#: Templates that are drawn with the shared words alone.
OF_ALL = ("extensions.html", "letter_check.html", "extension_unavailable.html")


def _said(sentence: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(sentence) if name}


# ── The decks ───────────────────────────────────────────────────


def test_every_sentence_is_there_in_both_languages_with_the_same_values():
    assert len(WORDS.words) > 250
    wrong = []
    for key, (english, arabic) in WORDS.words.items():
        if not english.strip() or not arabic.strip() or _said(english) != _said(arabic):
            wrong.append(key)
        if key not in OTHER_WAY and (ARABIC.search(english) or not ARABIC.search(arabic)):
            wrong.append(key)
    assert not wrong


def test_an_extension_describes_itself_in_both_languages():
    for one in EXTENSIONS.values():
        for english, arabic in (one.name, one.about):
            assert english and not ARABIC.search(english) and ARABIC.search(arabic)


def test_a_sentence_is_written_for_women_and_men_alike():
    """A request is «يُرجى» with a verbal noun: no order to a man, no feminine beside it."""
    order = re.compile(r"(?:^|[\s«])(?:اختر|أدخل|اكتب|أرسل|اضغط|افتح|حدد|راجع|تأكد|انتظر|أعد)\b")
    assert not [key for key, (_, arabic) in WORDS.words.items() if order.search(arabic)]


def _constants(node: ast.AST) -> list[str]:
    return [
        one.value
        for one in ast.walk(node)
        if isinstance(one, ast.Constant) and isinstance(one.value, str) and one.value.isupper()
    ]


def _codes() -> tuple[set[str], set[str]]:
    """The codes the services refuse with, and those they put at a field."""
    refused, fields = set(), set()
    for path in CODE:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Refused":
                refused |= set(_constants(node.args[0]))
            if isinstance(node, ast.Assign) and any(
                isinstance(to, ast.Subscript) and getattr(to.value, "id", "") == "wrong"
                for to in node.targets
            ):
                fields |= set(_constants(node.value))
    return refused, fields


def test_every_refusal_has_its_words():
    refused, fields = _codes()
    assert {"CHANGED", "SAME_LETTER", "NO_SIGNATURE", "PICTURE_EMPTY"} <= refused
    assert {"NEEDED", "DAY_PAST", "COURSE_NOT_IN_PLAN", "SAY_MORE"} <= fields
    # What ``texts`` and ``pictures`` refuse with is put at the field it was typed in.
    typed = {"NEEDED", "TOO_LONG", "NAME_NOT_ARABIC", "NAME_TOO_SHORT"}
    files = {code for code in refused if code.startswith(("PICTURE", "PAPER", "FILE", "NOT_A_P"))}
    room = {"ROOM_OUT_OF_RANGE"}
    assert not {code for code in refused - typed if f"refused_{code}" not in WORDS.words}
    at_fields = fields | typed | files | room
    assert not {code for code in at_fields if f"field_{code}" not in WORDS.words}


def test_every_word_a_template_asks_for_is_there_without_a_value_to_fill_in():
    shared, whole = Deck(SHARED).strings("en"), WORDS.strings("en")
    asked = 0
    for path in [*TEMPLATES.glob("*.html"), *TEMPLATES.glob("partials/*.html")]:
        name = path.name
        if not name.startswith(("training_", "student_training", "ext")) and name not in OF_ALL:
            continue
        keys = set(re.findall(r"\bt\.([a-zA-Z_]+)", path.read_text(encoding="utf-8")))
        asked += len(keys)
        deck = shared if name in OF_ALL or name.startswith("ext_") else whole
        assert not {key for key in keys if key not in deck}, name
    assert asked > 120


def test_every_reason_and_state_of_the_code_has_its_words():
    wanted = {f"back_{code}" for code in service.SEND_BACK_REASONS}
    wanted |= {f"refuse_{code}" for code in service.REFUSE_REASONS}
    assert wanted <= set(WORDS.words)


@pytest.mark.parametrize(
    "count, english, arabic, ruled",
    [
        (1, "1 letter", "خطاب واحد", "خطاب واحد"),
        (2, "2 letters", "خطابان", "خطابين"),
        (3, "3 letters", "3 خطابات", "3 خطابات"),
        (11, "11 letters", "11 خطابًا", "11 خطابًا"),
        (100, "100 letters", "100 خطاب", "100 خطاب"),
    ],
)
def test_letters_are_counted_as_each_language_counts(count, english, arabic, ruled):
    assert letters_said(count, "en") == english
    assert letters_said(count, "ar") == arabic
    assert letters_said(count, "ar", after=True) == ruled


def test_two_days_are_two_words_in_arabic():
    assert (days_said(2, "ar"), days_said(2, "ar", after=True)) == ("يومان", "يومين")
    assert (days_said(1, "en"), days_said(2, "en")) == ("1 day", "2 days")


def test_what_a_person_typed_is_no_markup():
    said = WORDS.text("staff_ISSUED", "en", reference="<b>x</b>")
    assert said == "&lt;b&gt;x&lt;/b&gt; is issued."


# ── What people type ────────────────────────────────────────────


@pytest.mark.parametrize(
    "typed, kept",
    [
        ("  سارة\u200f  أحمد \u200b المثال ", "سارة أحمد المثال"),
        ("سارة\tأحمد\nالمثال", "سارة أحمد المثال"),
        ("ســـارة أحمد", "سارة أحمد"),
        ("عبد‌الرحمن بن علي", "عبدالرحمن بن علي"),
        ("آل-سعد فهد", "آل-سعد فهد"),
    ],
)
def test_a_name_is_kept_without_the_marks_nobody_sees(typed, kept):
    assert texts.arabic_name(typed) == kept


@pytest.mark.parametrize(
    "typed, code",
    [
        ("", "NEEDED"),
        (" \u200f ", "NEEDED"),
        ("Sara Ahmed", "NAME_NOT_ARABIC"),
        ("سارة 2 أحمد", "NAME_NOT_ARABIC"),
        ("سارة أحمد!", "NAME_NOT_ARABIC"),
        ("سارة", "NAME_TOO_SHORT"),
        ("سارة " * 30, "TOO_LONG"),
    ],
)
def test_what_is_no_name_is_refused(typed, code):
    with pytest.raises(Refused) as caught:
        texts.arabic_name(typed)
    assert caught.value.code == code


def test_a_message_keeps_its_lines_and_no_more_than_one_empty_one():
    typed = "one  two \r\n\r\n\r\n\r\n three\u202e\n"
    assert texts.note(typed, most=100) == "one two\n\nthree"
    assert texts.says_something(" ٣ ") and not texts.says_something(" ... — ")


# ── Two directions in one line ──────────────────────────────────


@pytest.mark.parametrize(
    "text, pieces",
    [
        # The brackets of the Arabic line stay with it: they turn with it.
        (
            "شركة المثال (Example IT Co.) بالمدينة",
            [("rtl", "شركة المثال ("), ("ltr", "Example IT Co."), ("rtl", ") بالمدينة")],
        ),
        # A bracket inside the Latin words takes its other half with it.
        ("شركة A&B, Example/Co (KSA)", [("rtl", "شركة "), ("ltr", "A&B, Example/Co (KSA)")]),
        # The full stop of a short word is its own; the one that ends the sentence is not.
        (
            "مثال Example Co. للتدريب",
            [("rtl", "مثال "), ("ltr", "Example Co."), ("rtl", " للتدريب")],
        ),
        ("مقرر AI490.", [("rtl", "مقرر "), ("ltr", "AI490"), ("rtl", ".")]),
        # A number alone stands right by itself; a telephone number is one piece on one line.
        ("150 ساعة", [("rtl", "150 ساعة")]),
        ("هاتف +966 14 861 8888", [("rtl", "هاتف "), ("ltr", "+966\u00a014\u00a0861\u00a08888")]),
        ("EXAMPLE NAME", [("ltr", "EXAMPLE NAME")]),
        ("4490001", [("rtl", "4490001")]),
        ("", []),
    ],
)
def test_a_line_is_cut_where_the_direction_changes(text, pieces):
    assert texts.runs(text) == pieces
    assert "".join(words for _, words in pieces).replace("\u00a0", " ") == text


def test_a_mixed_line_on_a_page_is_escaped_and_marked():
    assert texts.mixed("شركة <b>") == ('<bdi dir="rtl">شركة &lt;<bdi dir="ltr">b</bdi>&gt;</bdi>')
    assert texts.mixed("<i>Example") == '<bdi dir="ltr">&lt;i&gt;Example</bdi>'
    assert texts.mixed(None) == '<bdi dir="ltr"></bdi>'
