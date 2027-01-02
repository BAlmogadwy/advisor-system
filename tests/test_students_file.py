"""A file of students that a person hands in (``core/services/students_file.py``)."""

from __future__ import annotations

import codecs

import pytest

from core.models import Student
from core.services import students_file
from core.services.students_file import NotAStudentsFile, beside_the_site, read_students_file

HEAD = "student_id,program,section\n"
ONE = {"student_id": "4990101", "program": "CS2", "section": "M"}
TWO = {"student_id": "4990102", "program": "AI", "section": "F"}
LINES = "4990101,CS2,M\n4990102,AI,F\n"


def _why(text: str, *, arabic: bool = False) -> str:
    with pytest.raises(NotAStudentsFile) as refused:
        read_students_file(text.encode())
    return refused.value.said(arabic=arabic)


@pytest.mark.parametrize(
    "raw",
    [
        (HEAD + LINES).encode(),
        codecs.BOM_UTF8 + (HEAD + LINES).encode(),
        (HEAD + LINES).replace("\n", "\r\n").encode("utf-16"),
        (HEAD + LINES).replace(",", ";").encode(),
        (HEAD + LINES).replace(",", "\t").encode(),
        # Other columns beside them, in another order, with an Arabic name and a comma in it.
        (
            "Name,Section,Student ID,Program\n"
            '"طالب, الأول",M,4990101,CS2\n"طالبة, الثانية",F,4990102,AI\n'
        ).encode("cp1256"),
        # As people write them: empty lines, spaces, small letters, a sum, and a student twice.
        b"\n student_id , Program,SECTION,n\n,,,\n 4990101 , cs2,m ,1\n\n4990102,ai,f,1\n"
        b"4990101,CS2,M,1\n,,,3\n",
        # Spaces that do not break, as a list copied from a page of the web has them.
        (HEAD + "4990101\xa0,CS2,M\xa0\n\xa0,\xa0,\xa0\n\xa04990102,AI,F,\xa0\n").encode(),
        (HEAD + "4990101\xa0,CS2,M\xa0\n\xa0,\xa0,\xa0\n\xa04990102,AI,F,\xa0\n").encode("cp1256"),
        # Empty cells after the last column.
        (HEAD + LINES).replace("CS2,M", "CS2,M,,").encode(),
    ],
    ids=[
        "plain",
        "utf-8",
        "utf-16",
        "semicolons",
        "tabs",
        "more-columns",
        "by-hand",
        "hard-spaces",
        "hard-spaces-of-excel",
        "empty-cells",
    ],
)
def test_the_files_that_people_have_are_read(raw: bytes) -> None:
    assert read_students_file(raw) == [ONE, TWO]


@pytest.mark.parametrize(
    ("line", "english", "arabic"),
    [
        ("499010,CS2,M", "a student number has 7 digits.", "رقم الطالب من 7 أرقام."),
        ("49901010,CS2,M", "a student number has 7 digits.", "رقم الطالب من 7 أرقام."),
        ("٤٩٩٠١٠١,CS2,M", "a student number has 7 digits.", "رقم الطالب من 7 أرقام."),
        (",CS2,M", "a student number has 7 digits.", "رقم الطالب من 7 أرقام."),
        ("4990101,,M", "the program is missing.", "البرنامج غير مذكور."),
        (
            "4990101,LAW,M",
            "the program is not one of those that are read from the portal.",
            "البرنامج ليس من البرامج التي تُقرأ من البوابة.",
        ),
        ("4990101,CS2,", "the section has to be M or F.", "يجب أن يكون الشطر M أو F."),
        ("4990101,CS2,F1", "the section has to be M or F.", "يجب أن يكون الشطر M أو F."),
        (
            "4990101,CS2,M,x",
            "it has more columns than the first line.",
            "أعمدته أكثر من أعمدة السطر الأول.",
        ),
        (
            "4990102,AI2,F",
            "the student of line 2, with another program or section.",
            "هو طالب السطر 2، ببرنامج أو شطر آخر.",
        ),
    ],
)
def test_a_line_that_is_wrong_is_named(line: str, english: str, arabic: str) -> None:
    text = f"{HEAD}4990102,AI,F\n\n{line}\n"
    assert _why(text) == f"Line 4: {english}"
    assert _why(text, arabic=True) == f"السطر 4: {arabic}"


def test_of_many_wrong_lines_three_are_named_and_the_others_counted() -> None:
    three = "\n".join(f"Line {line}: the program is missing." for line in (2, 3, 4))
    for lines, english, arabic in (
        (3, three, ""),
        (4, f"{three}\n1 more line is wrong too.", "\nأسطر أخرى فيها أخطاء: 1."),
        (9, f"{three}\n6 more lines are wrong too.", "\nأسطر أخرى فيها أخطاء: 6."),
    ):
        text = HEAD + "4990101,,M\n" * lines
        assert _why(text) == english
        assert _why(text, arabic=True).endswith(arabic or "السطر 4: البرنامج غير مذكور.")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("", "Not there: student_id, program, section."),
        ("4990101,CS2,M\n", "Not there: student_id, program, section."),
        ("student_id,program\n4990101,CS2\n", "Not there: section."),
        ("student_id,program,section,program\n", "The first line names a column twice: program."),
        (HEAD, "There is no student in the file."),
        (HEAD + ",,\n,,\n", "There is no student in the file."),
    ],
    ids=["empty", "no-names", "a-column-less", "a-column-twice", "nobody", "blank"],
)
def test_what_is_no_file_of_students_says_what_it_needs(text: str, said: str) -> None:
    assert said in _why(text)
    assert _why(text, arabic=True) != _why(text)


@pytest.mark.parametrize("begins", [b"PK\x03\x04", b"\xd0\xcf\x11\xe0"], ids=["xlsx", "xls"])
def test_a_workbook_of_excel_says_how_it_becomes_one(begins: bytes) -> None:
    with pytest.raises(NotAStudentsFile, match="In Excel, save it as CSV"):
        read_students_file(begins + bytes(range(256)))


@pytest.mark.parametrize("cell", ["AHMAD", "4990177", "علوم الحاسب"])
def test_nothing_of_the_file_is_repeated_in_what_is_said(cell: str) -> None:
    """It may be the name or the number of a student, in a column where nobody expects it."""
    for line in (
        f"4990101,{cell},M",
        f"{cell}0,CS2,M",
        f"4990101,CS2,{cell}",
        f"{cell},{cell},M,1",
    ):
        for arabic in (False, True):
            assert cell not in _why(f"{HEAD}{line}\n", arabic=arabic)


@pytest.mark.parametrize(
    "rest",
    [
        # To the end of the file, as far as the next mark, and a cell larger than there can be.
        '"x\n4990102,AI,F,y\n4990103,CS2,M,z\n',
        '"x\n4990102,AI,F,y\n4990103,CS2,M,"z\n',
        '"x"y"\n4990102,AI,F,y\n',
        '"' + "x" * 200_000,
    ],
    ids=["never-closed", "closed-later", "one-too-many", "without-end"],
)
def test_no_line_is_lost_behind_a_quotation_mark(rest: str) -> None:
    text = f"student_id,program,section,n\n4990104,CS2,M,\n4990101,CS2,M,{rest}"
    assert _why(text) == "Line 3: a quotation mark is missing, or there is one too many."
    assert _why(text, arabic=True) == "السطر 3: فيه علامة اقتباس ناقصة أو زائدة."


def test_a_cell_may_have_two_lines_and_the_numbers_stay_those_of_the_file() -> None:
    text = 'n,student_id,program,section\n"one\r\ntwo",4990101,CS2,M\n\n"a ""b""",4990102,AI,F\n'
    assert read_students_file(text.encode()) == [ONE, TWO]
    wrong = text + '"one\ntwo",4990103,AI,\nx,4990104,AI,\n'
    assert _why(wrong) == "\n".join(
        f"Line {line}: the section has to be M or F." for line in (6, 8)
    )


def test_a_file_that_is_too_large_is_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = (HEAD + LINES).encode()
    monkeypatch.setattr(students_file, "MOST_BYTES", len(raw))
    assert len(read_students_file(raw)) == 2
    with pytest.raises(NotAStudentsFile, match="larger than 5 MB"):
        read_students_file(raw + b" ")


@pytest.mark.django_db
def test_beside_the_site_it_says_who_is_new_and_who_moves() -> None:
    def here(number: int, program: str | None, section: str) -> None:
        Student.objects.create(student_id=number, program=program, section=section)

    here(4990101, "CS2", "M")
    here(4990102, "AI", "M")
    here(4990103, None, "F")
    here(4990104, " cs2 ", "m")
    # Not in the file.
    here(4990105, "AI", "F")
    lines = "4990103,AI,F\n4990104,CS2,M\n4990106,DS,F\n4990107,DS,F\n"
    students = read_students_file((HEAD + LINES + lines).encode())
    assert beside_the_site(students) == {"students": 6, "new": 2, "moved": 2}
