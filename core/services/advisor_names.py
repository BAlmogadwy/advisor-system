"""Advisor-name hygiene shared by the scraper, seeding, the student delta and the UI.

Pure text functions with no Django imports, so the portal HTML parser can use them.
"""

import re

_ASCII_DIGITS = re.compile(r"[0-9]+")

# Spreadsheet imports have stored a missing name as the literal text "null"
# (advisor 40 in the 2026-11 data), and the portal itself prints "null" as the
# advisor of a student who has none (6 students in the 2026-12-03 scrape). These
# are placeholders, never a name.
PLACEHOLDER_ADVISOR_NAMES = frozenset({"", "null", "none", "nan", "n/a", "-"})


def advisor_display_name(raw: object) -> str:
    """The advisor's name, or "" when the stored value is a placeholder."""
    text = str(raw if raw is not None else "").strip()
    return "" if text.lower() in PLACEHOLDER_ADVISOR_NAMES else text


def is_numeric_advisor_id(value: str) -> bool:
    """An advisor id this database assigned (seed_advisors numbers advisors 1, 2, 3...).

    Any other ``Student.advisor_id`` value is read as a NAME by seed_advisors and
    the student delta, so only plain ASCII digits count as an id.
    """
    return _ASCII_DIGITS.fullmatch(value) is not None


def clean_advisor_name(raw: object) -> str:
    """A name as it is stored and compared: inner whitespace collapsed, "" for a placeholder."""
    return advisor_display_name(" ".join(str(raw if raw is not None else "").split()))
