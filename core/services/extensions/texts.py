"""What people type, made ready to be kept and printed.

A line typed here can stand on a signed letter. So the marks that nobody sees go: a direction
mark can turn the words of a line around, and a space of no width can hide in a name.

ARABIC AND LATIN IN ONE LINE. A company is often written in both, as in شركة المثال (Example Co.).
Left alone, its full stop and its brackets jump to the wrong side. ``runs`` cuts a line where the
direction changes, for the paper; ``mixed`` does the same for a page.
"""

from __future__ import annotations

import re
import unicodedata

from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.services.extensions.base import Refused
from core.services.timetable_feedback_copy import bdi

#: Letters and marks of the Arabic script, with the hyphen of a double name.
_ARABIC_NAME = re.compile(r"^[\u0621-\u063A\u0640-\u0652\u0670-\u06D3\- ]+$")


def _bare(text: object) -> str:
    """Without marks that show nothing: control, format, and characters no font has."""
    return "".join(
        ch
        for ch in unicodedata.normalize("NFC", str(text or ""))
        if ch in "\n\t" or unicodedata.category(ch) not in {"Cc", "Cf", "Cs", "Co", "Cn"}
    )


def line(text: object, *, most: int) -> str:
    """One line with single spaces, or a refusal: empty is "" and never refused here."""
    found = " ".join(_bare(text).split())
    if len(found) > most:
        raise Refused("TOO_LONG", status=400, most=most)
    return found


def note(text: object, *, most: int) -> str:
    """Some lines, each trimmed, with no more than one empty line between them."""
    lines = [" ".join(part.split()) for part in _bare(text).replace("\r", "").split("\n")]
    found = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(found) > most:
        raise Refused("TOO_LONG", status=400, most=most)
    return found


def says_something(text: str) -> bool:
    """A letter or a digit at least: a line of dots is no name."""
    return any(ch.isalnum() for ch in text)


def arabic_name(text: object) -> str:
    """A person's full name in Arabic letters: two names at least, or a refusal."""
    found = line(text, most=80).replace("\u0640", "")
    if not found:
        raise Refused("NEEDED", status=400)
    if not _ARABIC_NAME.match(found):
        raise Refused("NAME_NOT_ARABIC", status=400)
    if len(found.split()) < 2:
        raise Refused("NAME_TOO_SHORT", status=400)
    return found


# ── Two directions in one line ──────────────────────────────────

_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN = re.compile(r"[A-Za-z]")
_PHONE = re.compile(r"\+?\d[\d \u00a0\-]{6,}\d")
_LEFT_TO_RIGHT = re.compile(
    rf"{_PHONE.pattern}"
    r"|[A-Za-z0-9][A-Za-z0-9._%+\-/:@#&'’]*(?: [A-Za-z0-9&][A-Za-z0-9._%+\-/:@#&'’,]*)*"
)
#: Latin words whose full stop is their own and not the end of the Arabic sentence.
_KEEP_STOP = frozenset({"co.", "ltd.", "inc.", "corp.", "est.", "no.", "ext.", "dr.", "mr.", "st."})
_BRACKETS = (("(", ")"), ("[", "]"))


def _latin_pieces(text: str) -> list[tuple[int, int]]:
    """Where the Latin words and telephone numbers of an Arabic line begin and end."""
    found: list[tuple[int, int]] = []
    for match in _LEFT_TO_RIGHT.finditer(text):
        words = match.group()
        if not _PHONE.fullmatch(words):
            if not _LATIN.search(words):
                continue  # a number alone stands right by itself
            while words[-1] in ".,:-/'’" and words.rsplit(" ", 1)[-1].lower() not in _KEEP_STOP:
                words = words[:-1]
        start, end = match.start(), match.start() + len(words)
        if found and not re.search(r"\w", text[found[-1][1] : start]):
            start = found.pop()[0]  # only marks between two pieces: one piece
        for opening, closing in _BRACKETS:
            open_ones = text.count(opening, start, end) - text.count(closing, start, end)
            if open_ones > 0 and text[end : end + 1] == closing:
                end += 1
            elif open_ones < 0 and text[start - 1 : start] == opening:
                start -= 1
        found.append((start, end))
    return found


def runs(text: str) -> list[tuple[str, str]]:
    """``text`` in pieces of one direction each: ("rtl", words) or ("ltr", words). A telephone
    number stays on one line."""
    text = _PHONE.sub(lambda one: one.group().replace(" ", "\u00a0"), text)
    if not text:
        return []
    if not _ARABIC.search(text):
        return [("ltr" if _LATIN.search(text) or _PHONE.search(text) else "rtl", text)]
    found: list[tuple[str, str]] = []
    done = 0
    for start, end in _latin_pieces(text):
        if start > done:
            found.append(("rtl", text[done:start]))
        found.append(("ltr", text[start:end]))
        done = end
    if done < len(text):
        found.append(("rtl", text[done:]))
    return found


def mixed(text: object) -> SafeString:
    """The same for a page: escaped, and at home in an English and in an Arabic line."""
    said = str(text or "")
    if not _ARABIC.search(said):
        return bdi(said)
    pieces = ((bdi(words) if way == "ltr" else words,) for way, words in runs(said))
    return format_html('<bdi dir="rtl">{}</bdi>', format_html_join("", "{}", pieces))


__all__ = ["arabic_name", "line", "mixed", "note", "runs", "says_something"]
