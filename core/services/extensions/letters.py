"""Official letters: drawn, issued, withdrawn, and checked by whoever holds one.

The extension writes the words (``Body``). This module draws them on one page, on the paper of
the department if it has one, and adds what belongs to every letter: the number, the day in both
calendars, the signature and the stamp, and the code by which anybody can check it.

ISSUED ONCE. A letter is kept as the file it was. It is never drawn again, so a new text, name or
signature changes nothing that was already sent.

A PREVIEW has the same page with the word "preview" across it, no number, no code and no
signature: nobody can use it as the letter. Each of them has its place there, so a text that fits
on a preview fits on the letter.

TYPED WORDS ARE DATA. They reach the drawing engine as JSON and are printed as they are; nothing
in them can act. A text that does not fit on one page is refused, never cut.
"""

from __future__ import annotations

import io
import json
import logging
import re
import secrets
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from functools import cache
from pathlib import Path
from typing import Any, Literal

import segno
import typst
from django.db import transaction
from django.utils import timezone

from core.models import (
    Department,
    DepartmentPaper,
    DepartmentSignature,
    OfficialLetter,
    ServiceRequest,
    StoredFile,
)
from core.services.extensions import files, signatures, texts
from core.services.extensions.base import Refused
from core.services.extensions.dates import gregorian_on_paper, hijri_on_paper
from core.services.extensions.people import Actor, place_of
from core.services.extensions.texts import runs

logger = logging.getLogger(__name__)

_HERE = Path(__file__).resolve().parent / "letter"
#: The sizes of the letters tried, from the largest: a long text gets smaller ones.
_SIZES = (14.5, 14, 13.5, 13, 12.5, 12, 11.5, 11)
#: What a page refuses by itself, in the words of its ``assert``.
_REFUSED = ("LETTER_TOO_LONG", "PAPER_NOT_A4")
#: The edges of the page without a department's paper, in millimetres.
_TOP, _BOTTOM = 18, 14

PREVIEW_MARK = "معاينة"
UNSIGNED = "التوقيع والختم بعد الموافقة"
UNCHECKED = "يظهر هنا رمز التحقق من الخطاب بعد الموافقة."

#: The 32 characters of a code: no I, L, O or U, which are read as others.
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CODE_LENGTH = 16
_READ_AS = str.maketrans({"I": "1", "L": "1", "O": "0"})

#: What a page is drawn as: the file itself, or a picture of it.
Kind = Literal["pdf", "png"]

GENUINE, OVER, WITHDRAWN = "GENUINE", "OVER", "WITHDRAWN"


class LetterFailed(Exception):
    """The engine could not draw the page. The reason is in the log."""


@dataclass(frozen=True)
class Body:
    """Every word of a letter that its extension writes."""

    #: The name of the document, as a reader of PDFs shows it.
    title: str
    #: Printed at the top where the department has no paper of its own.
    heading: tuple[str, ...]
    to: str
    #: At the other end of the same line, as المحترمين; empty for a letter to anybody.
    to_after: str
    greeting: str
    before: tuple[str, ...]
    facts: tuple[tuple[str, str], ...]
    after: tuple[str, ...]
    #: What the check page shows, by the names of its lines.
    shown: Mapping[str, str] = field(default_factory=dict)


# ── Drawing ─────────────────────────────────────────────────────


@cache
def _fonts() -> Any:
    # The fonts of the app and none of the machine's: a letter looks the same everywhere.
    return typst.Fonts(
        include_system_fonts=False, include_embedded_fonts=True, font_paths=[str(_HERE)]
    )


def _compile(folder: Path, main: str, kind: Kind, ppi: int) -> bytes:
    """One page from the files of a folder. ``LetterFailed`` for whatever goes wrong inside."""
    try:
        compiler = typst.Compiler(str(folder / main), root=str(folder), font_paths=_fonts())
        options: dict[str, Any] = {"ppi": ppi} if kind == "png" else {}
        made = compiler.compile(format=kind, **options)
    except typst.TypstError as error:
        for code in _REFUSED:
            if code in str(error):
                raise Refused(code, status=400) from error
        logger.warning("letters: the page could not be drawn: %s", str(error)[:400])
        raise LetterFailed from error
    except Exception as error:
        logger.exception("letters: the page could not be drawn")
        raise LetterFailed from error
    except BaseException as error:
        # A fault inside the engine arrives as a panic, which is no ``Exception``.
        if type(error).__name__ != "PanicException":
            raise
        logger.exception("letters: the engine stopped")
        raise LetterFailed from error
    page = made[0] if isinstance(made, list) else made
    if not page:
        raise LetterFailed
    return page


def _suffix(content_type: str) -> str:
    return {files.PDF: "pdf", files.PNG: "png", "image/jpeg": "jpg"}[content_type]


_PAPER = """\
#set page(paper: "a4", margin: 0pt)
#context {
  let own = measure(image("NAME"))
  assert(calc.abs(own.width / own.height - 210 / 297) < 0.035, message: "PAPER_NOT_A4")
}
#image("NAME", width: 100%, height: 100%, fit: "stretch")
"""


def draw_paper(content: bytes, content_type: str, *, kind: Kind = "png", ppi: int = 51) -> bytes:
    """The first page of a PDF, or a picture of a page, drawn anew on A4. Two dots a millimetre
    are enough to find the free room on a department's paper."""
    with tempfile.TemporaryDirectory(prefix="letter-") as made:
        folder = Path(made)
        name = f"paper.{_suffix(content_type)}"
        (folder / name).write_bytes(content)
        (folder / "main.typ").write_text(_PAPER.replace("NAME", name), encoding="utf-8")
        return _compile(folder, "main.typ", kind, ppi)


@dataclass(frozen=True)
class Stamp:
    """What makes a page the letter: its number, its days, its code and who signs."""

    number: str
    day: date
    valid_until: date
    code: str
    check_url: str


def _page(
    body: Body,
    *,
    folder: Path,
    signature: DepartmentSignature | None,
    paper: DepartmentPaper | None,
    stamp: Stamp | None,
    signed: bool,
) -> dict[str, Any]:
    """The JSON of the page, with its pictures written beside it."""
    page: dict[str, Any] = {
        "title": body.title,
        "author": body.heading[-2] if len(body.heading) > 1 else "",
        "top": paper.top_mm if paper else _TOP,
        "bottom": paper.bottom_mm if paper else _BOTTOM,
        "paper": None,
        "mark": None if stamp else PREVIEW_MARK,
        "heading": [] if paper else [runs(one) for one in body.heading],
        "dates": [],
        "to": runs(body.to),
        "to_after": runs(body.to_after),
        "greeting": runs(body.greeting),
        "before": [runs(one) for one in body.before],
        "facts": [[runs(label), runs(value)] for label, value in body.facts],
        "after": [runs(one) for one in body.after],
        "sign_title": runs(signature.title if signature else ""),
        "sign_name": runs(signature.name if signature else ""),
        "stamp": None,
        "signature": None,
        "unsigned": None if signed else runs(UNSIGNED),
        "qr": None,
        "check": [runs(UNCHECKED)],
        "check_url": "",
    }
    if paper:
        page["paper"] = f"paper.{_suffix(paper.file.content_type)}"
        (folder / page["paper"]).write_bytes(files.bytes_of(paper.file))
    if signature and signed:
        page["signature"] = "signature.png"
        (folder / "signature.png").write_bytes(files.bytes_of(signature.signature))
        if signature.stamp:
            page["stamp"] = "stamp.png"
            (folder / "stamp.png").write_bytes(files.bytes_of(signature.stamp))
    day = stamp.day if stamp else timezone.localdate()
    page["dates"] = [
        [runs("الرقم"), runs(stamp.number if stamp else "يظهر بعد الموافقة")],
        [runs("التاريخ"), runs(hijri_on_paper(day))],
        [runs("الموافق"), runs(gregorian_on_paper(day))],
    ]
    if stamp:
        page["qr"] = "check.svg"
        picture = io.BytesIO()
        segno.make(stamp.check_url, error="m").save(picture, kind="svg", border=0, scale=4)
        (folder / "check.svg").write_bytes(picture.getvalue())
        page["check"] = [
            runs(
                f"للتحقق من الخطاب يُرجى مسح الرمز أو فتح العنوان أدناه. رمز التحقق {dashed(stamp.code)}"
            ),
            runs(f"الخطاب صالح حتى {gregorian_on_paper(stamp.valid_until)}."),
        ]
        page["check_url"] = stamp.check_url
    return page


def draw(
    body: Body,
    *,
    department: Department,
    signature: DepartmentSignature | None,
    stamp: Stamp | None = None,
    signed: bool = False,
    kind: Kind = "pdf",
    ppi: int = 110,
) -> bytes:
    """The page, in the largest letters it fits in. Without a ``stamp`` it is a preview."""
    if stamp is not None and (signature is None or not signed):
        raise ValueError("a letter has a signature")
    with tempfile.TemporaryDirectory(prefix="letter-") as made:
        folder = Path(made)
        (folder / "letter.typ").write_bytes((_HERE / "letter.typ").read_bytes())
        page = _page(
            body,
            folder=folder,
            signature=signature,
            paper=signatures.paper_of(department),
            stamp=stamp,
            signed=signed,
        )
        for size in _SIZES:
            text = json.dumps({**page, "size": size}, ensure_ascii=False)
            (folder / "letter.json").write_text(text, encoding="utf-8")
            try:
                return _compile(folder, "letter.typ", kind, ppi)
            except Refused:
                if size == _SIZES[-1]:
                    raise
    raise AssertionError("unreachable")  # pragma: no cover


def preview(body: Body, department: Department, *, signed: bool = False, ppi: int = 110) -> bytes:
    """The letter as it will look, as a picture. ``signed`` shows the signature too: for the
    settings, where its owner looks at it."""
    return draw(
        body,
        department=department,
        signature=signatures.current(department),
        signed=signed and signatures.current(department) is not None,
        kind="png",
        ppi=ppi,
    )


# ── Issuing and withdrawing ─────────────────────────────────────


def new_code() -> str:
    """80 random bits: nobody can guess the code of a letter they do not hold."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))


def dashed(code: str) -> str:
    """ABCD-EFGH-JKMN-PQRS"""
    return "-".join(code[start : start + 4] for start in range(0, len(code), 4))


@transaction.atomic
def issue(
    actor: Actor | None,
    case: ServiceRequest,
    body: Body,
    *,
    addressee: str,
    valid_until: date,
    site: str,
    path: Any,
) -> OfficialLetter:
    """Sign a letter for a request and keep it. The request gives it its number.

    ``site`` and ``path`` make the address of the check page: it is printed, so it has to be the
    public one.
    """
    today = timezone.localdate()
    if valid_until < today:
        raise Refused("LETTERS_OVER")
    signature = signatures.usable(case.department, place_of(case))
    code = new_code()
    stamp = Stamp(
        number=case.reference,
        day=today,
        valid_until=valid_until,
        code=code,
        check_url=f"{site.rstrip('/')}{path(dashed(code))}",
    )
    started = time.monotonic()
    try:
        content = draw(
            body, department=case.department, signature=signature, stamp=stamp, signed=True
        )
    except LetterFailed as error:
        raise Refused("LETTER_FAILED", status=500) from error
    logger.info("letters: %s drawn in %.0f ms", case.reference, (time.monotonic() - started) * 1000)
    return OfficialLetter.objects.create(
        number=case.reference,
        check_code=code,
        extension=case.extension,
        request=case,
        student_id=case.student_id,
        department=case.department,
        programme=case.programme,
        side=case.side,
        addressee=addressee,
        content=json.loads(json.dumps(asdict(body), ensure_ascii=False)),
        file=files.keep(StoredFile.Kind.LETTER, files.PDF, content),
        signature=signature,
        issued_by_id=actor.user_id if actor else None,
        issued_by_username=actor.username if actor else "",
        valid_until=valid_until,
    )


def picture_of(letter: OfficialLetter, ppi: int = 110) -> bytes:
    """An issued letter as a picture, from the very file that was issued."""
    return draw_paper(files.bytes_of(letter.file), letter.file.content_type, ppi=ppi)


def withdraw(actor: Actor, letter: OfficialLetter, *, reason: str, now: datetime) -> None:
    """From now on the check page says that it does not count. Inside the caller's transaction."""
    done = OfficialLetter.objects.filter(pk=letter.pk, withdrawn_at__isnull=True).update(
        withdrawn_at=now, withdrawn_by_username=actor.username, withdraw_reason=reason
    )
    if not done:
        raise Refused("ALREADY_WITHDRAWN")
    letter.refresh_from_db()


# ── Checking ────────────────────────────────────────────────────


def code_of(typed: object) -> str:
    """A code as people type or paste it, the way it is kept, or ''."""
    try:
        text = texts.line(str(typed or "")[:200], most=200).upper()
    except Refused:  # some letters become two when they are read
        return ""
    text = re.sub(r"[\s\-‐‑–—_.]", "", text).translate(_READ_AS)
    if len(text) != _CODE_LENGTH or any(ch not in _ALPHABET for ch in text):
        return ""
    return text


def find(typed: object) -> OfficialLetter | None:
    code = code_of(typed)
    if not code:
        return None
    return OfficialLetter.objects.filter(check_code=code).select_related("department").first()


def state_of(letter: OfficialLetter, day: date | None = None) -> str:
    """Whether a letter still counts."""
    if letter.withdrawn_at is not None:
        return WITHDRAWN
    return OVER if (day or timezone.localdate()) > letter.valid_until else GENUINE


def counts_now(letters: Sequence[OfficialLetter]) -> int:
    return sum(state_of(one) == GENUINE for one in letters)


__all__ = [
    "GENUINE",
    "OVER",
    "WITHDRAWN",
    "Body",
    "LetterFailed",
    "Stamp",
    "code_of",
    "counts_now",
    "dashed",
    "draw",
    "draw_paper",
    "find",
    "issue",
    "new_code",
    "picture_of",
    "preview",
    "runs",
    "state_of",
    "withdraw",
]
