"""How a page writes a name that is recorded in capitals (core/services/readable_names.py)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from core.services.readable_names import CAPITALS, SMALL, course_name, person_name

ROOT = Path(__file__).resolve().parents[1]


#: The names and what a script makes of them: [stored, shown], a line each.
SCRIPT_CASES = re.findall(
    r"^  \['(.*)', '(.*)'\],",
    (ROOT / "tests" / "frontend" / "course-display-name.test.cjs").read_text(encoding="utf-8"),
    re.MULTILINE,
)


def test_the_script_has_cases_to_compare_with() -> None:
    assert len(SCRIPT_CASES) > 30


@pytest.mark.parametrize(("recorded", "written"), SCRIPT_CASES)
def test_a_page_and_a_script_write_the_same_name(recorded: str, written: str) -> None:
    recorded = recorded.replace("\\t", "\t")
    assert course_name(recorded) == written
    assert course_name(written) == written


def test_the_words_that_stay_in_capitals_and_the_small_ones_are_the_same() -> None:
    script = (ROOT / "static" / "js" / "shared-utils.js").read_text(encoding="utf-8")

    def listed(name: str) -> set[str]:
        block = script.split(f"const {name} = new Set([", 1)[1].split("]);", 1)[0]
        return set(re.findall(r"'([^']+)'", block))

    assert listed("COURSE_NAME_CAPITALS") == CAPITALS
    assert listed("COURSE_NAME_SMALL_WORDS") == SMALL


@pytest.mark.parametrize(
    ("recorded", "written"),
    [
        ("FREE ELECTIVE COURSE II", "Free Elective Course II"),
        ("THE HOLY QUR'AN", "The Holy Qur'an"),
        ("FIELD EXPERIENCE/INTERNSHIP", "Field Experience/Internship"),
        # Lines and spaces of the registrar's table.
        ("INTRO. TO\n ENGINEERING DESIGN", "Intro. to Engineering Design"),
        ("", ""),
        (None, ""),
    ],
)
def test_the_name_of_a_course(recorded: object, written: str) -> None:
    assert course_name(recorded) == written


@pytest.mark.parametrize(
    ("recorded", "written"),
    [
        ("LAYAN ADEL A AL-BUKHARI", "Layan Adel A Al-Bukhari"),
        ("  LAYAN   BUKHARI ", "Layan Bukhari"),
        ("Layan bint Adel", "Layan bint Adel"),
        ("\u0644\u064a\u0627\u0646 \u0639\u0627\u062f\u0644",) * 2,
        (None, ""),
    ],
)
def test_the_name_of_a_person(recorded: object, written: str) -> None:
    assert person_name(recorded) == written
