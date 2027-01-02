"""A file of students that a person hands in, to have them read from the portal.

It is a CSV file whose first line names the columns. Three of them are read: ``student_id``,
``program`` and ``section``. *Read from the portal* (``portal_list.py``) and
``scrape_students --csv`` take the same files.
"""

from __future__ import annotations

import codecs
import csv
import io

from core.models import Student
from core.services.scrape_student_source import (
    PORTAL_PROGRAMS,
    PORTAL_STUDENT_ID_PATTERN,
    ScrapeStudentRow,
)

COLUMNS = ("student_id", "program", "section")
MOST_BYTES = 5 * 1024 * 1024
#: So many of the lines that are wrong are named. The others are counted.
_NAMED = 3
#: How the workbooks of Excel begin, the new ones and the old, whatever their name is.
_WORKBOOKS = (b"PK\x03\x04", b"\xd0\xcf\x11\xe0")


class NotAStudentsFile(ValueError):
    """The file cannot be used. It says why, in both languages, each thing on a line of its own. What
    stands in the file is never repeated: it may be the name or the number of a student."""

    def __init__(self, english: str, arabic: str) -> None:
        super().__init__(english)
        self._arabic = arabic

    def said(self, *, arabic: bool) -> str:
        return self._arabic if arabic else str(self)


def read_students_file(raw: bytes) -> list[ScrapeStudentRow]:
    """Every student of the file once, in its order. Raises :class:`NotAStudentsFile`."""
    if len(raw) > MOST_BYTES:
        raise NotAStudentsFile(
            "The file is larger than 5 MB.",
            "حجم الملف أكبر من 5 ميجابايت.",
        )
    if raw.startswith(_WORKBOOKS):
        raise NotAStudentsFile(
            "This is an Excel workbook. In Excel, save it as CSV and choose that file.",
            "هذا مصنّف Excel. احفظه من Excel بصيغة CSV، ثم اختر الملف الجديد.",
        )
    lines = _lines(_text(raw))
    heads = ["_".join(head.lower().split()) for head in lines[0][1]] if lines else []
    places = _places(heads)
    students: dict[str, ScrapeStudentRow] = {}
    first_in: dict[str, int] = {}
    wrong: list[tuple[str, str]] = []
    for line, cells in lines[1:]:
        number, program, section = (cells[at] if at < len(cells) else "" for at in places)
        if not (number or program or section):
            continue  # a line of other things, as the sum under a list
        one: ScrapeStudentRow = {
            "student_id": number,
            "program": program.upper(),
            "section": section.upper(),
        }
        trouble = _trouble(one)
        if any(cells[len(heads) :]):
            # Something has moved to the side, and then no column can be trusted.
            trouble = (
                "it has more columns than the first line.",
                "أعمدته أكثر من أعمدة السطر الأول.",
            )
        elif not trouble and students.setdefault(number, one) != one:
            trouble = (
                f"the student of line {first_in[number]}, with another program or section.",
                f"هو طالب السطر {first_in[number]}، ببرنامج أو شطر آخر.",
            )
        if trouble:
            wrong.append((f"Line {line}: {trouble[0]}", f"السطر {line}: {trouble[1]}"))
        else:
            first_in.setdefault(number, line)
    if wrong:
        raise _all_wrong(wrong)
    if not students:
        raise NotAStudentsFile("There is no student in the file.", "لا يوجد أي طالب في الملف.")
    return list(students.values())


def beside_the_site(students: list[ScrapeStudentRow]) -> dict[str, int]:
    """How many they are, how many of them the site does not have yet (``new``), and how many it has
    in another program or section (``moved``). Once they are read, it has them as the file says."""
    here = {
        str(number): ((program or "").strip().upper(), section.strip().upper())
        for number, program, section in Student.objects.values_list(
            "student_id", "program", "section"
        )
    }
    known = [one for one in students if one["student_id"] in here]
    return {
        "students": len(students),
        "new": len(students) - len(known),
        "moved": sum(here[one["student_id"]] != (one["program"], one["section"]) for one in known),
    }


def _text(raw: bytes) -> str:
    """Excel and PowerShell write UTF-8 only when they are asked to. Otherwise it is UTF-16, which
    says so, or the letters that an Arabic Windows has."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1256")


def _lines(text: str) -> list[tuple[int, list[str]]]:
    """The lines that have something in them, each with its number in the file. Where Windows is set
    to Arabic, Excel puts a semicolon between two columns."""
    first = next((line for line in text.splitlines() if line.strip()), "")
    separator = max(",;\t", key=first.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator, strict=True)
    lines: list[tuple[int, list[str]]] = []
    begins = 1
    try:
        for cells in reader:
            lines.append((begins, [cell.strip() for cell in cells]))
            begins = reader.line_num + 1
    except csv.Error as exc:
        # Without the closing mark all lines up to the next one would be lost in a single cell.
        raise NotAStudentsFile(
            f"Line {begins}: a quotation mark is missing, or there is one too many.",
            f"السطر {begins}: فيه علامة اقتباس ناقصة أو زائدة.",
        ) from exc
    return [(line, cells) for line, cells in lines if any(cells)]


def _places(heads: list[str]) -> list[int]:
    """Where the three columns stand."""
    missing = [name for name in COLUMNS if name not in heads]
    if missing:
        raise NotAStudentsFile(
            "The first line has to name the columns student_id, program and section. "
            f"Not there: {', '.join(missing)}.",
            "يجب أن يذكر السطر الأول أسماء الأعمدة student_id وprogram وsection. "
            f"ولا يوجد فيه: {'، '.join(missing)}.",
        )
    twice = [name for name in COLUMNS if heads.count(name) > 1]
    if twice:
        raise NotAStudentsFile(
            f"The first line names a column twice: {', '.join(twice)}.",
            f"في السطر الأول عمود مكرر: {'، '.join(twice)}.",
        )
    return [heads.index(name) for name in COLUMNS]


def _trouble(one: ScrapeStudentRow) -> tuple[str, str] | None:
    """What is wrong with this line by itself. The list of all students goes by the same rules."""
    if not PORTAL_STUDENT_ID_PATTERN.fullmatch(one["student_id"]):
        return "a student number has 7 digits.", "رقم الطالب من 7 أرقام."
    if not one["program"]:
        return "the program is missing.", "البرنامج غير مذكور."
    if one["program"] not in PORTAL_PROGRAMS:
        return (
            "the program is not one of those that are read from the portal.",
            "البرنامج ليس من البرامج التي تُقرأ من البوابة.",
        )
    if one["section"] not in {"M", "F"}:
        return "the section has to be M or F.", "يجب أن يكون الشطر M أو F."
    return None


def _all_wrong(wrong: list[tuple[str, str]]) -> NotAStudentsFile:
    english, arabic = ([*said[:_NAMED]] for said in zip(*wrong, strict=True))
    more = len(wrong) - _NAMED
    if more > 0:
        english.append(f"{more} more {'line is' if more == 1 else 'lines are'} wrong too.")
        arabic.append(f"أسطر أخرى فيها أخطاء: {more}.")
    return NotAStudentsFile("\n".join(english), "\n".join(arabic))
