"""How a page writes the name of a course, and of a person.

The plans and the registrar have the English names in capitals: "PROBABILITY AND STATISTICS FOR
ENGINEERS". A page writes them like its other words: "Probability and Statistics for Engineers".

The registrar also stretches Arabic names, and puts spaces inside brackets: a page does neither.

For the eye alone. What looks a course up, or compares two names, takes the name as it is recorded.

``course_name`` is ``courseDisplayName`` of static/js/shared-utils.js, which the pages drawn by a
script have: the same words, the same rule. tests/test_readable_names.py holds the two together.
"""

from __future__ import annotations

import re

#: Numbers of a course in a series, and words that are letters: they stay in capitals.
CAPITALS = frozenset(
    "I II III IV V VI VII VIII IX X XI XII"
    " AI API CAD CPU ERP GIS GPU HCI ICT IOT IT KSA ML NLP OOP PC SQL UAE UI UK USA UX VR"
    " AR CMOS CRM CS CSS DB DBMS DNS DSP FPGA GPS HTML HTTP IP JSON LAN MATLAB MIS OS PHP RF"
    " SDLC TCP UML VLSI VPN WAN XML".split()
)

#: Words without a weight of their own, inside a name.
SMALL = frozenset("a an and as at by for from in into of on or the to via with".split())

#: A word is a run of letters, digits and apostrophes ("PROPHET\u2019S").
_WORD = re.compile(r"(?:[^\W_]|['\u2019])+")
#: After a colon, an opening bracket, or a dash between words, a small word opens a phrase.
_OPENS = re.compile(r"[:(]|\s[-\u2013\u2014]\s")
_CO = re.compile(r"(?:^|[\W_])CO-$")
_PART = re.compile(r"[A-Z]+(?:['\u2019][A-Z]+)*")


#: Lines that stretch a word: between two Arabic letters they say nothing. At the end of a word, as in
#: the short form for a Hijri year, the line stays.
_STRETCHED = re.compile(r"([\u0621-\u063a\u0641-\u064a])\u0640+(?=[\u0621-\u063a\u0641-\u064a])")
_BEFORE_A_BRACKET = re.compile(r"([\u0621-\u064a])\(")


def _tidy(name: object) -> str:
    """One space between words and none inside brackets; an Arabic word is not stretched."""
    text = _STRETCHED.sub(r"\1", " ".join(str(name or "").split()))
    return _BEFORE_A_BRACKET.sub(r"\1 (", text.replace("( ", "(").replace(" )", ")"))


def _in_capitals(text: str) -> bool:
    letters = [sign for sign in text if sign.isalpha()]
    return bool(letters) and all(sign.isupper() for sign in letters)


def person_name(name: object) -> str:
    """``name`` in a reader's letters where it is all in capitals; any other name tidied."""
    text = _tidy(name)
    if not _in_capitals(text):
        return text
    return _PART.sub(lambda found: found.group()[0] + found.group()[1:].lower(), text)


def course_name(name: object) -> str:
    """``name`` in a reader's letters where it is all in capitals; any other name tidied."""
    text = _tidy(name)
    if not _in_capitals(text):
        return text
    words = list(_WORD.finditer(text))
    written, end, named = "", 0, False
    for index, found in enumerate(words):
        word, between = found.group(), text[end : found.start()]
        opens = not named or bool(_OPENS.search(between))
        lower = word.lower()
        if word in CAPITALS or any(sign.isdigit() for sign in word):
            shown = word
        elif _CO.search(text[: found.start()]):
            # "CO-OP" is one word.
            shown = lower
        elif not opens and index < len(words) - 1 and lower in SMALL:
            shown = lower
        else:
            shown = lower[:1].upper() + lower[1:]
        named = named or any(sign.isalpha() for sign in word)
        written += between + shown
        end = found.end()
    return written + text[end:]
