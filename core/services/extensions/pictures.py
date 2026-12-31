"""What is done to a picture before it is kept.

A signature and a stamp come from a phone or a scanner: ink on white paper, in a shadow, turned
on its side. What is kept is the ink alone, on nothing, so that it can stand over a line of the
letter. The picture is always drawn anew, so nothing of the file that was sent stays: no place,
no camera, no second content.

The department's paper is one A4 page, drawn anew too. Every letter carries it, so a heavy scan
is kept as a lighter picture. The room between its head and its foot is found by looking for the
widest empty band.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageFilter, ImageOps, UnidentifiedImageError

from core.models import StoredFile
from core.services.extensions import files
from core.services.extensions.base import Refused

logger = logging.getLogger(__name__)

#: The largest file taken, and the largest picture opened: a small file can hold a huge picture.
MAX_BYTES = 6 * 1024 * 1024
MAX_PIXELS = 40_000_000
#: The longest side of a signature or a stamp as it is kept: 42 mm at more than 500 dots an inch.
_INK_SIDE = 900
#: How much darker than its paper a point has to be to count as ink, from none of it to all.
_FAINT, _FULL = 0.10, 0.38

A4_MM = (210, 297)
#: The least room a letter needs between the head and the foot of a paper.
MIN_ROOM_MM = 170
#: A page of a PDF that weighs more is a scan, and is kept as a picture.
_HEAVY = 400 * 1024


def _open(content: bytes) -> Image.Image:
    if not content:
        raise Refused("FILE_NEEDED", status=400)
    if len(content) > MAX_BYTES:
        raise Refused("FILE_TOO_LARGE", status=400, most=MAX_BYTES // (1024 * 1024))
    try:
        with Image.open(io.BytesIO(content), formats=("PNG", "JPEG", "WEBP")) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise Refused("PICTURE_TOO_LARGE", status=400)
            return ImageOps.exif_transpose(opened).convert("RGBA")
    except Refused:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as error:
        raise Refused("NOT_A_PICTURE", status=400) from error
    except Image.DecompressionBombError as error:
        raise Refused("PICTURE_TOO_LARGE", status=400) from error


def _png(image: Image.Image) -> bytes:
    kept = io.BytesIO()
    image.save(kept, format="PNG", optimize=True)
    return kept.getvalue()


def _paper_under(gray: Image.Image) -> Image.Image:
    """How light the paper is at every point, without what is written on it. A shadow lies over
    paper and ink alike, so one number for the whole picture would take the shadow for ink."""
    small = gray.resize((max(8, gray.width // 8), max(8, gray.height // 8)), Image.Resampling.BOX)
    for _ in range(4):
        small = small.filter(ImageFilter.MaxFilter(5))
    small = small.filter(ImageFilter.GaussianBlur(3))
    return small.resize(gray.size, Image.Resampling.BILINEAR)


def ink(content: bytes) -> bytes:
    """A signature or a stamp as a PNG with nothing but its ink, cut to its edges."""
    image = _open(content)
    image.thumbnail((_INK_SIDE * 2, _INK_SIDE * 2), Image.Resampling.LANCZOS)
    alpha = image.getchannel("A")
    if not any(alpha.histogram()[:251]):  # no see-through part: it stands on paper
        darkest = ImageChops.darker(
            ImageChops.darker(image.getchannel("R"), image.getchannel("G")), image.getchannel("B")
        )
        paper = _paper_under(darkest)
        lacking = ImageChops.subtract(paper, darkest)
        table = [
            round(255 * min(1.0, max(0.0, (step / 255 - _FAINT) / (_FULL - _FAINT))))
            for step in range(256)
        ]
        alpha = lacking.point(table)
    solid = alpha.point(lambda value: 255 if value > 60 else 0)
    edges = solid.filter(ImageFilter.MedianFilter(3)).getbbox()
    if edges is None or min(edges[2] - edges[0], edges[3] - edges[1]) < 12:
        raise Refused("PICTURE_EMPTY", status=400)
    covered = solid.crop(edges).histogram()[255] / ((edges[2] - edges[0]) * (edges[3] - edges[1]))
    if covered > 0.75:
        raise Refused("PICTURE_NOT_INK", status=400)
    image.putalpha(alpha)
    margin = 6
    image = image.crop(
        (
            max(0, edges[0] - margin),
            max(0, edges[1] - margin),
            min(image.width, edges[2] + margin),
            min(image.height, edges[3] + margin),
        )
    )
    image.thumbnail((_INK_SIDE, _INK_SIDE), Image.Resampling.LANCZOS)
    return _png(image)


@dataclass(frozen=True)
class Paper:
    """A department's paper as it is kept, and the room found on it."""

    content: bytes
    content_type: str
    top_mm: int
    bottom_mm: int


def _as_page(image: Image.Image) -> bytes:
    """A picture of a whole A4 page, large enough to print and small enough for every letter."""
    if abs(image.width / image.height - A4_MM[0] / A4_MM[1]) > 0.035:
        raise Refused("PAPER_NOT_A4", status=400)
    flat = Image.new("RGB", image.size, "white")
    flat.paste(image, mask=image.getchannel("A"))
    flat = flat.resize((1654, 2339), Image.Resampling.LANCZOS)
    kept = io.BytesIO()
    flat.save(kept, format="JPEG", quality=86, optimize=True)
    return kept.getvalue()


def _first_page(content: bytes) -> tuple[bytes, str]:
    """The first page of a PDF and nothing else of the file: no script, no link, no other file."""
    from core.services.extensions import letters

    page = letters.draw_paper(content, files.PDF, kind="pdf")
    if len(page) <= _HEAVY:
        return page, files.PDF
    with Image.open(io.BytesIO(letters.draw_paper(content, files.PDF, ppi=200))) as drawn:
        return _as_page(drawn.convert("RGBA")), "image/jpeg"


def paper(content: bytes) -> Paper:
    """The paper of a department: a page of a PDF, or a picture of it."""
    from core.services.extensions import letters

    if not content:
        raise Refused("FILE_NEEDED", status=400)
    if len(content) > MAX_BYTES:
        raise Refused("FILE_TOO_LARGE", status=400, most=MAX_BYTES // (1024 * 1024))
    try:
        if content.lstrip()[:5] == b"%PDF-":
            kept, content_type = _first_page(content)
        else:
            kept, content_type = _as_page(_open(content)), "image/jpeg"
        drawn = letters.draw_paper(kept, content_type)
    except letters.LetterFailed as error:
        raise Refused("PAPER_UNREADABLE", status=400) from error
    top, bottom = room_on(drawn)
    return Paper(kept, content_type, top, bottom)


def room_on(drawn: bytes) -> tuple[int, int]:
    """Where the head ends and the foot begins, in millimetres from the top and from the bottom."""
    with Image.open(io.BytesIO(drawn)) as opened:
        page = opened.convert("L")
    # A pale mark in the middle of the page is meant to be written over.
    dark = page.point(lambda value: 255 if value < 190 else 0)
    inner = dark.crop((round(page.width * 0.06), 0, round(page.width * 0.94), page.height))
    rows = list(inner.resize((1, page.height), Image.Resampling.BOX).tobytes())
    best = start = 0
    best_start = 0
    for number, value in enumerate([*rows, 255]):
        if value > 1:  # more than one point in 255 is dark
            if number - start > best:
                best, best_start = number - start, start
            start = number + 1
    millimetre = page.height / A4_MM[1]
    if best / millimetre < MIN_ROOM_MM:
        raise Refused("PAPER_NO_ROOM", status=400, least=MIN_ROOM_MM)
    top = round(best_start / millimetre) + 5
    bottom = round((page.height - best_start - best) / millimetre) + 4
    return max(12, top), max(10, bottom)


def keep_ink(kind: str, content: bytes) -> StoredFile:
    return files.keep(kind, files.PNG, ink(content))


__all__ = ["MAX_BYTES", "Paper", "ink", "keep_ink", "paper", "room_on"]
