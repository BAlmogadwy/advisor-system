"""How a page writes a name that is recorded in capitals (core/services/readable_names.py)."""

from __future__ import annotations

import pytest

from core.services.readable_names import course_name, person_name


@pytest.mark.parametrize(
    ("recorded", "written"),
    [
        ("PROBABILITY AND STATISTICS FOR ENGINEERS", "Probability and Statistics for Engineers"),
        # A number of a series, and words that are letters.
        ("LINEAR ALGEBRA I", "Linear Algebra I"),
        ("FREE ELECTIVE COURSE II", "Free Elective Course II"),
        ("IT SYSTEMS COMPONENTS", "IT Systems Components"),
        ("ENTREPRENEURSHIP FOR DATA SCIENCE AND AI", "Entrepreneurship for Data Science and AI"),
        # A small word that begins a part of the name.
        ("THE HOLY QUR'AN", "The Holy Qur'an"),
        ("CIVICS: THE STATE (AN OUTLINE)", "Civics: The State (An Outline)"),
        ("FEATURES OF THE PROPHET\u2019S BIOGRAPHY", "Features of the Prophet\u2019s Biography"),
        # Signs inside a word.
        ("CO-OP TRAINING", "Co-op Training"),
        ("E-COMMERCE", "E-Commerce"),
        ("FIELD EXPERIENCE/INTERNSHIP", "Field Experience/Internship"),
        # Lines and spaces of the registrar's table.
        ("INTRO. TO\n ENGINEERING DESIGN", "Intro. to Engineering Design"),
        # Not in capitals, or not in these letters: as it is.
        ("Data Mining", "Data Mining"),
        ("Big DATA", "Big DATA"),
        ("\u0639\u0644\u0648\u0645 \u0627\u0644\u0623\u0637\u0639\u0645\u0629",) * 2,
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
