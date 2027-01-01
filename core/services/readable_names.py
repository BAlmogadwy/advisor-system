"""How a page writes the name of a course, and of a person.

The plans and the registrar have the English names in capitals: "PROBABILITY AND STATISTICS FOR
ENGINEERS". A page writes them like its other words: "Probability and Statistics for Engineers".

A person's name in capitals is written the same way.

For the eye alone. What looks a course up, or compares two names, takes the name as it is recorded.
static/js/shared-utils.js has the same rules for the pages a script draws (``courseName``).
"""

from __future__ import annotations

import re

#: Words that are letters, and numbers of a course in a series: they stay as they are.
KEPT = frozenset("AI IT IOT SQL II III IV V VI VII VIII IX X".split())

#: Words without a weight of their own, inside a name.
SMALL = frozenset("a an and at by for from in of on or the to with".split())

_WORD = re.compile(r"[A-Z]+(?:['\u2019][A-Z]+)*")


def _in_capitals(text: str) -> bool:
    return not re.search(r"[a-z]", text) and bool(re.search(r"[A-Z]{2}", text))


def _capital_first(found: re.Match[str]) -> str:
    return found.group()[0] + found.group()[1:].lower()


def person_name(name: object) -> str:
    text = " ".join(str(name or "").split())
    return _WORD.sub(_capital_first, text) if _in_capitals(text) else text


def course_name(name: object) -> str:
    """``name`` in a reader's letters where it is all in capitals; any other name as it is."""
    text = " ".join(str(name or "").split())
    if not _in_capitals(text):
        return text

    def written(found: re.Match[str]) -> str:
        word, before = found.group(), text[: found.start()].rstrip()
        if word in KEPT:
            return word
        # "CO-OP" is one word.
        if text[: found.start()].endswith("CO-"):
            return word.lower()
        if word.lower() in SMALL and before and before[-1] not in ":(":
            return word.lower()
        return _capital_first(found)

    return _WORD.sub(written, text)
