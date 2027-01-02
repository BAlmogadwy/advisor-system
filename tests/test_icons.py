"""The small parts that every page's template can write: an icon, an information sign, a term."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from django.template import Context, Template
from django.utils import translation

from core.templatetags.icons import DIRECTIONAL, ICONS

ROOT = Path(__file__).resolve().parents[1]


def _drawn(text: str, language: str = "en", **values: object) -> BeautifulSoup:
    with translation.override(language):
        html = Template("{% load icons terms %}" + text).render(Context(values))
    return BeautifulSoup(html, "html.parser")


def test_an_icon_is_a_drawing_that_no_reader_hears():
    svg = _drawn('{% icon "send" 20 "extra" %}').svg
    assert svg["class"] == ["ic", "ic-dir", "extra"] and svg["aria-hidden"] == "true"
    assert (svg["width"], svg["height"], svg["viewbox"]) == ("20", "20", "0 0 24 24")
    assert svg.find(True) is not None
    assert "ic-dir" not in _drawn('{% icon "book" %}').svg["class"]
    with pytest.raises(KeyError):
        _drawn('{% icon "no-such-icon" %}')


def test_the_scripts_draw_the_same_icons():
    script = (ROOT / "static/js/icons.js").read_text(encoding="utf-8")
    drawn = dict(re.findall(r"^    '([a-z-]+)': safeHtml`(.*)`,$", script, flags=re.MULTILINE))
    assert drawn == ICONS
    listed = re.search(r"DIRECTIONAL = new Set\((\[.*?\])\)", script)
    assert listed and set(json.loads(listed[1].replace("'", '"'))) == set(DIRECTIONAL)


@pytest.mark.parametrize(("language", "name"), [("en", "Explanation"), ("ar", "توضيح")])
def test_an_information_sign_has_its_words_behind_it(language, name):
    page = _drawn('{% info "why" %}Because <b>so</b>.{% endinfo %}', language)
    sign = page.button
    assert sign["aria-label"] == name and sign["type"] == "button"
    words = page.find(id=sign["aria-describedby"])
    assert words.has_attr("hidden") and words.decode_contents() == "Because <b>so</b>."
    # Nobody is left without them where no script shows the sign's words.
    assert page.noscript.decode_contents() == "Because <b>so</b>."


def test_a_term_and_hours_in_the_language_of_the_page():
    text = '{% term_name "1448" 2 %}|{% hours_name 1 %}|{% hours_name 2 %}|{% hours_name 3 %}'
    assert _drawn(text).get_text() == "Term 2, 1448|1 hour|2 hours|3 hours"
    assert _drawn(text, "ar").get_text() == "الفصل 2، 1448|ساعة واحدة|ساعتان|3 ساعات"
