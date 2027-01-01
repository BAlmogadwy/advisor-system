"""Run the script of a section's page in a DOM, on the pages the server really gives.

A section is opened by its view in English and in Arabic, and so is every address that the
script is made to ask for: they are taken from the links of those pages. Then
``tests/frontend/section-moves.test.cjs`` runs ``static/js/page-section-moves.js`` and
``static/js/plan-week.js`` unmodified in jsdom. Nobody in it exists. No browser, server or
network is used. Install the locked development dependencies with ``npm ci`` first.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
from bs4 import BeautifulSoup
from django.test import Client

from tests import section_moves_support as mv
from tests.test_student_planner_frontend import _run

SUITE = "tests/frontend/section-moves.test.cjs"

pytestmark = pytest.mark.django_db


def _asked(address: str) -> str:
    """An address as the suite looks it up: its fields in the order of the alphabet."""
    url = urlsplit(address)
    fields = "&".join(f"{key}={value}" for key, value in sorted(parse_qsl(url.query)))
    return f"{url.path}?{fields}"


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_page_of_a_section_as_it_is_used(tmp_path: Path, language: str) -> None:
    world = mv.build_world()
    # Eleven gain, so that three of them wait behind "show all".
    mv.more_like(world, mv.GAIN, 8)
    client = Client(headers={"accept-language": language})
    client.force_login(mv.make_staff().head)
    section = mv.url(world.sections["CS901 M1"])
    pages: dict[str, str] = {}

    def keep(address: str, *links: str) -> None:
        """The page at ``address``, and those that these links of it lead to."""
        if (key := _asked(address)) not in pages:
            response = client.get(address)
            assert response.status_code == 200
            pages[key] = response.content.decode("utf-8")
        page = BeautifulSoup(pages[key], "html.parser")
        assert page.html["lang"] == language
        for link in links:
            keep(page.select_one(link)["href"])

    second = ".mv-list tbody tr:nth-of-type(2) a"
    keep(section, second, "#mvGroup-lose", "#mvGroup-cannot", ".mv-more a", ".mv-else a")
    keep(f"{section}?limit=9", second)
    keep(f"{section}?limit=abc")
    keep(f"{section}?to={world.sections['CS901 M3'].pk}")
    keep(f"{section}?need=x", "#mvNeedClear")
    keep(f"{section}?limit=9&need={mv.FITS_M1}", "#mvSay > a", second)
    keep(f"{section}?limit=2&need={mv.FITS_ANY}", "#mvWay-3", "#mvBar a")
    keep(f"{section}?limit=2&need={mv.FITS_ANY}&show=leave")

    data = {
        "language": language,
        "section": section,
        "pages": pages,
        "only": str(world.sections["CS901 M3"].pk),
        "needs": {"fits": str(mv.FITS_M1), "any": str(mv.FITS_ANY)},
    }
    (tmp_path / "pages.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    _run(SUITE, {"MV_DIR": str(tmp_path)})
