"""The one drawing of a student's week, measured in a real browser.

static/js/plan-week.js draws it and static/css/plan-week.css says what it looks like, for every page
that shows a student's week. Here it stands on a page of its own, with the classes that are hardest
to draw: the shortest, the longest codes, every mark, two at the same hour, a week of seven days.
A change to the drawing is tried here first; the pages' own checks ask what each puts in it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_design_contrast_browser import MEASURE
from tests.test_student_planner_browser import LETTERS_CAME, WIDE_FONTS
from tests.week_support import WEEK_FAULTS

sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

STATIC = Path(__file__).resolve().parents[1] / "static"
SITE = "http://localhost/"
PAGE = """<!doctype html><html lang="{language}" dir="{direction}"><head><meta charset="utf-8">
<link rel="stylesheet" href="/css/global.css"><link rel="stylesheet" href="/css/bootstrap-compat.css">
<link rel="stylesheet" href="/css/plan-week.css">
<script src="/js/plan-week.js"></script></head><body></body></html>"""

#: The width of a week: beside a list on a computer, in Telegram's picture and in the chat, about
#: each step at which its layout changes, in a page of a phone, and on the narrowest phone there is,
#: in a page and in the chat.
WIDTHS = (1100, 760, 740, 674, 632, 570, 550, 360, 344, 338, 322, 318, 290, 288, 282, 259)
#: A small one stands beside another, or alone on a phone.
SMALL_WIDTHS = (420, 340, 314, 308, 294, 288)
#: A place of a set height, which the week fills: beside the timetables in the window of a computer,
#: from the smallest to the largest, and narrower and lower still.
PLACES = [
    (width, height)
    for width in (364, 366, 371, 400, 440, 474, 505, 540, 600, 700, 814, 900, 1100, 1240)
    for height in (296, 359, 430, 520, 640, 765, 900)
]
#: From this height on the week of a long day needs no scrolling.
HIGH_ENOUGH = 520


def _class(code, day, start, end, kind=None, *, section="M28", online=False, room="172GBCL001"):
    return {
        "code": code,
        "section": section,
        "day": day,
        "start": start,
        "end": end,
        "kind": kind,
        "online": online,
        "room": room,
        "name": "PROBABILITY AND STATISTICS FOR ENGINEERS",
    }


#: The longest codes have seven letters, the longest section three, the shortest class 50 minutes.
WEEK = [
    _class("STAT201", "SUN", "08:00", "08:50", "own"),
    _class("ENGL214", "SUN", "09:00", "10:00", "new"),
    _class("MATH101", "SUN", "10:15", "11:30", "chg"),
    _class("CS322", "SUN", "11:45", "13:25", "same", section="M1"),
    _class("ENGL214", "MON", "11:50", "12:40", "chg"),
    _class("STAT201", "MON", "12:40", "13:30", "new"),
    _class("PHYS103", "MON", "13:30", "16:00", "own"),
    _class("ENGL214", "TUE", "09:00", "10:15", "alt"),
    _class("STAT201", "TUE", "12:00", "12:50", "alt"),
    _class("GS104", "TUE", "17:40", "19:20", "own", online=True),
    _class("ISLS101", "TUE", "19:30", "21:10", "new", online=True),
    _class("COE1241", "WED", "09:05", "09:55"),
    _class("AI342", "WED", "10:00", "11:15", section="F9"),
    _class("ENGL214", "THU", "13:00", "14:40", "own"),
]
#: Two at one hour stand side by side, half a day each. A real code has room there on a computer.
CLASH = [
    _class("AI331", "MON", "09:00", "10:15", "own", section="M6"),
    _class("CS301", "MON", "09:30", "11:10", "new", section="M2"),
]
#: Friday and Saturday are drawn only for a week that has them. No student's has one today, so the
#: seven days are asked of a computer alone.
SEVEN = [*WEEK, _class("AI331", "FRI", "09:00", "10:15", section="M6")]
SEVEN += [_class("AI331", "SAT", "13:10", "14:25", section="M6")]

#: The shortest class a real student has: 40 minutes of an evening.
SHORTEST = [
    _class("MATH204", "SUN", "08:00", "08:40", "chg"),
    _class("CS322", "TUE", "09:00", "10:40", section="M1"),
    _class("AI342", "THU", "20:00", "20:40", "new", section="F9"),
]
#: Where a course was, behind the classes of another timetable: its beginning is covered, or its
#: end, or all but the ten minutes between two classes, or all of it.
BEHIND = [
    _class("CS322", "SUN", "08:00", "09:40", "own"),
    _class("ENGL214", "SUN", "09:00", "10:40", "alt"),
    _class("ENGL215", "MON", "09:00", "10:40", "alt"),
    _class("CS322", "MON", "10:00", "11:15", "own"),
    _class("CS322", "TUE", "09:00", "09:50", "own"),
    _class("ENGL216", "TUE", "09:15", "10:40", "alt"),
    _class("STAT201", "TUE", "10:00", "11:15", "new"),
    _class("CS322", "WED", "09:00", "10:00", "own"),
    _class("ENGL217", "WED", "09:50", "11:05", "alt"),
    _class("STAT201", "WED", "10:00", "11:15", "new"),
]

#: The classes whose lines do not fit: a line of digits may end a pixel lower than its class.
TOO_LONG = """() => [...document.querySelectorAll('.wk-b')].flatMap((box) => {
  const foot = box.getBoundingClientRect().bottom;
  const lines = [...box.querySelectorAll('.wk-cd, .wk-nm, .wk-b3, .wk-rm')].filter((one) => one.checkVisibility());
  const over = Math.max(...lines.map((one) => one.getBoundingClientRect().bottom)) - foot;
  return over > 1.1 ? [`${box.clientHeight} high: ${over.toFixed(1)}`] : [];
})"""

#: The codes that are broken in two, but for those of a class that has half a day.
CODES_IN_TWO = """() => [...document.querySelectorAll('.wk-b:not([data-half]) .wk-cd')].flatMap((code) => {
  const range = document.createRange();
  range.selectNodeContents(code);
  const tops = new Set([...range.getClientRects()].map((part) => Math.round(part.top)));
  return tops.size > 1 ? [`${code.textContent}: ${[...tops]}`] : [];
})"""


def _lengths(**more):
    """The usual lengths of a class, and a long evening."""
    ends = {"SUN": "08:50", "MON": "09:15", "TUE": "09:40", "WED": "10:30", "THU": "11:10"}
    return [
        {**_class("CS322", day, "08:00", end, section="M1"), **more} for day, end in ends.items()
    ]


DRAW = """(weeks) => document.body.replaceChildren(...weeks.map(([width, classes, options]) => {
  const host = document.createElement('div');
  host.style.cssText = `inline-size: ${width}px; margin-block-end: 24px`;
  document.body.append(host);
  PlanWeek.render(host, classes.map((item, i) => ({ ...item, hue: i % 10 + 1 })),
    { language: document.documentElement.lang, ...options });
  return host;
}))"""

FILL = """(places) => document.body.replaceChildren(...places.map(([width, height, classes]) => {
  const place = document.createElement('div');
  place.className = 'place';
  place.style.cssText = `container: wk-room / size; inline-size: ${width}px; block-size: ${height}px; margin-block-end: 24px`;
  const [frame, key, host] = ['section', 'div', 'div'].map((name) => document.createElement(name));
  frame.className = 'wk';
  key.className = 'wk-lg';
  key.append(Object.assign(document.createElement('h3'), { textContent: 'Your week' }),
    ...PlanWeek.key({ new: 'added', chg: 'another section', own: 'as registered now' }, document.documentElement.lang, classes));
  PlanWeek.render(host, classes.map((item, i) => ({ ...item, hue: i % 10 + 1 })), { language: document.documentElement.lang });
  frame.append(key, host);
  place.append(frame);
  document.body.append(place);
  return place;
}))"""
#: Of each place: what of the week is out of sight, whether anything but the drawing scrolls, and
#: how high an hour is.
FILLED = """() => [...document.querySelectorAll('.place')].map((place) => {
  const drawing = place.querySelector('.wk-grid').parentElement;
  const [eight, nine] = [...place.querySelectorAll('.wk-hl')].map((node) => node.getBoundingClientRect().top);
  return { size: [place.clientWidth, place.clientHeight], kept: drawing.scrollHeight - drawing.clientHeight,
    aside: drawing.scrollWidth - drawing.clientWidth, over: place.scrollHeight - place.clientHeight, hour: nine - eight };
})"""

#: The lines of each name, as they are read. A soft hyphen is seen only where a line ends with it.
NAME_LINES = """() => [...document.querySelectorAll('.wk-nm')].map((name) => {
  const text = name.firstChild, range = document.createRange(), lines = [];
  let top = -Infinity;
  for (let i = 0; i < text.length; i += 1) {
    range.setStart(text, i);
    range.setEnd(text, i + 1);
    const box = [...range.getClientRects()].filter((one) => one.width).pop();
    if (box && box.top > top + 6) { lines.push(''); top = box.top; }
    lines[lines.length - 1] += text.data[i];
  }
  return lines.map((line) => line.trim());
})"""

UNREADABLE = (
    "() => {"
    + MEASURE
    + r"""
  const weak = new Set(); let checked = 0;
  for (const el of document.querySelectorAll('.wk-grid *')) {
    if (!ownText(el) || !shown(el)) continue;
    checked += 1;
    const found = contrastOf(el);
    if (found === null || found < 4.5) weak.add(`${label(el)}: ${found}:1`);
  }
  return { weak: [...weak], checked };
}"""
)

# OKLab from an sRGB colour the browser resolved, and the least distance between any two.
OKLAB_MIN = """(tokens) => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const probe = document.createElement('span');
  document.body.append(probe);
  const lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const lab = (token) => {
    probe.style.background = `var(${token})`;
    cx.clearRect(0, 0, 1, 1); cx.fillStyle = getComputedStyle(probe).backgroundColor; cx.fillRect(0, 0, 1, 1);
    const [r, g, b] = [...cx.getImageData(0, 0, 1, 1).data].slice(0, 3).map(lin);
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
      1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
      0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s];
  };
  const points = tokens.map(lab);
  probe.remove();
  let least = Infinity;
  for (let i = 0; i < points.length; i += 1) for (let j = i + 1; j < points.length; j += 1) {
    least = Math.min(least, Math.hypot(...points[i].map((v, k) => v - points[j][k])));
  }
  return least;
}"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def open_page(browser):
    contexts = []

    def _open(language="en", *, wide=False, theme="light"):
        context = browser.new_context(viewport={"width": 1200, "height": 900}, color_scheme=theme)
        contexts.append(context)

        def answer(route):
            path = STATIC / route.request.url.removeprefix(SITE)
            if path == STATIC:
                direction = "rtl" if language == "ar" else "ltr"
                html = PAGE.format(language=language, direction=direction)
                route.fulfill(content_type="text/html", body=html)
            else:
                route.fulfill(path=path)

        page = context.new_page()
        page.route(f"{SITE}**", answer)
        if wide:
            page.add_init_script(WIDE_FONTS)
        page.goto(SITE)
        page.evaluate("(theme) => { document.documentElement.dataset.theme = theme; }", theme)
        return page

    yield _open
    for context in contexts:
        context.close()


@pytest.mark.parametrize("wide", [False, True], ids=["fonts", "wide-fonts"])
@pytest.mark.parametrize("language", ["en", "ar"])
def test_every_class_is_whole_at_every_width(open_page, language, wide):
    page = open_page(language, wide=wide)
    weeks = [[width, WEEK, {}] for width in WIDTHS]
    weeks += [[width, WEEK, {"size": "mini"}] for width in SMALL_WIDTHS]
    weeks += [[1100, CLASH, {}], [740, CLASH, {}], [1100, SEVEN, {}]]
    page.evaluate(DRAW, weeks)
    found = page.evaluate(WEEK_FAULTS)
    assert found["weeks"] == len(weeks)
    assert found["faults"] == [], json.dumps(found["faults"], ensure_ascii=False, indent=1)
    # A code is one piece, also where another font came after the week was drawn.
    page.add_style_tag(content=".wk-cd { font-size: 20px !important; }")
    assert page.evaluate(CODES_IN_TWO) == []


@pytest.mark.parametrize("wide", [False, True], ids=["fonts", "wide-fonts"])
@pytest.mark.parametrize("language", ["en", "ar"])
def test_a_week_fills_a_place_of_any_size_and_every_class_is_whole(open_page, language, wide):
    page = open_page(language, wide=wide)
    places = [[width, height, WEEK] for width, height in PLACES]
    places += [[width, height, CLASH] for width in (814, 1100) for height in (300, 640)]
    places += [[width, height, SEVEN] for width in (700, 900, 1240) for height in (430, 765)]
    page.evaluate(FILL, places)
    page.evaluate("() => document.fonts.ready")
    found = page.evaluate(WEEK_FAULTS)
    assert found["weeks"] == len(places)
    assert found["faults"] == [], json.dumps(found["faults"], ensure_ascii=False, indent=1)
    filled = page.evaluate(FILLED)
    assert [one for one in filled if one["over"] > 0 or one["aside"] > 0] == []
    high = [one for one in filled if one["size"][1] >= HIGH_ENOUGH]
    assert [one for one in high if one["kept"] > 0] == []
    # The hours take the height there is: a higher place draws them larger.
    hours = {tuple(one["size"]): one["hour"] for one in filled[: len(PLACES)]}
    assert 19 < hours[814, 359] < hours[814, 520] < hours[814, 765] < hours[814, 900] <= 121


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_shortest_class_says_its_course_in_the_lowest_place(open_page, language):
    page = open_page(language)
    page.evaluate(FILL, [[width, height, SHORTEST] for width, height in PLACES])
    found = page.evaluate(WEEK_FAULTS)
    assert found["weeks"] == len(PLACES)
    assert found["faults"] == [], json.dumps(found["faults"], ensure_ascii=False, indent=1)


@pytest.mark.parametrize("wide", [False, True], ids=["fonts", "wide-fonts"])
@pytest.mark.parametrize("language", ["en", "ar"])
def test_where_a_class_has_no_room_to_say_the_line_is_the_names(open_page, language, wide):
    page = open_page(language, wide=wide)
    name = {"en": {}, "ar": {"name": "مقدمة في الاحتمالات والإحصاء للمهندسين وعلوم الحاسب"}}[
        language
    ]
    with_rooms = [{**one, **name} for one in WEEK]
    without = [{**one, "room": ""} for one in with_rooms]
    page.evaluate(DRAW, [[1100, with_rooms, {}], *[[width, without, {}] for width in WIDTHS]])
    found = page.evaluate(WEEK_FAULTS)
    assert found["faults"] == [], json.dumps(found["faults"], ensure_ascii=False, indent=1)
    lines = """(i) => [...document.querySelectorAll('.wk-grid')[i].querySelectorAll('.wk-nm')]
      .map((name) => Math.round(name.clientHeight / parseFloat(getComputedStyle(name).lineHeight)))"""
    some, more = page.evaluate(lines, 0), page.evaluate(lines, 1)
    assert all(one <= other for one, other in zip(some, more, strict=True)), (some, more)
    assert sum(more) > sum(some), (some, more)
    # And at every height: a line is there only where it fits, and keeps clear of its sign.
    for week in (_lengths(room="", kind="new", **name), _lengths(kind="new", **name)):
        widths = (556, 620, 1100)
        every = [[width, height, week] for height in range(300, 760, 9) for width in widths]
        page.evaluate(FILL, every)
        found = page.evaluate(WEEK_FAULTS)
        assert found["faults"] == [], json.dumps(found["faults"], ensure_ascii=False, indent=1)
        assert page.evaluate(TOO_LONG) == []


def test_a_word_too_long_for_its_class_goes_on_like_a_word(open_page):
    page = open_page("en")
    page.add_script_tag(url="/js/shared-utils.js")
    one = _class("MGT405", "SUN", "13:00", "14:40", section="M7", room="")
    week = [{**one, "name": "Leadership and Entrepreneurship"}]
    page.evaluate(DRAW, [[600, week, {}]])
    in_two = ["Leadership and", "Entrepreneur\u00ad", "ship"]
    page.wait_for_function(f"(lines) => String(({NAME_LINES})()[0]) === String(lines)", arg=in_two)
    # And as the week gets wider or narrower again, without being drawn again.
    for width, lines in ((680, ["Leadership and", "Entrepreneurship"]), (600, in_two)):
        page.evaluate("(w) => { document.body.firstChild.style.inlineSize = `${w}px`; }", width)
        page.wait_for_function(
            f"(lines) => String(({NAME_LINES})()[0]) === String(lines)", arg=lines
        )
    # Narrower letters that come after the page, in a class that is as large as before.
    page.add_style_tag(content=".wk-nm { letter-spacing: -1px !important; }")
    page.evaluate(LETTERS_CAME)
    assert page.evaluate(NAME_LINES)[0] == ["Leadership and", "Entrepreneurship"]


@pytest.mark.parametrize("language", ["en", "ar"])
def test_every_day_that_is_not_a_narrow_one_names_its_courses(open_page, language):
    page = open_page(language)
    page.evaluate(DRAW, [[width, _lengths(room=""), {}] for width in range(540, 640, 4)])
    days = """() => [...document.querySelectorAll('.wk-b')].filter((box) => box.clientHeight >= 57).map((box) => {
      const style = getComputedStyle(box);
      const sides = ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth'];
      const inside = sides.reduce((room, side) => room - parseFloat(style[side]), box.getBoundingClientRect().width);
      return [Math.round(inside * 100) / 100, box.querySelector('.wk-nm').checkVisibility()];
    })"""
    found = page.evaluate(days)
    assert {inside >= 88 for inside, _ in found} == {True, False}, found
    assert [one for one in found if one[1] != (one[0] >= 88)] == []


def test_a_class_only_just_high_enough_keeps_its_sign_clear_of_its_name(open_page):
    page = open_page("ar")
    words = ("مقدمة في الكيمياء", "مقدمة في الرياضيات", "التفسير الموضوعي")
    weeks = [
        [width, [{**_class("MATH101", "SUN", "08:00", "09:15", "new", room=""), "name": name}], {}]
        for name in (" ".join([one] * many) for one in words for many in (1, 2, 3, 4, 5))
        for width in (546, 556, 600, 640)
    ]
    page.evaluate(DRAW, weeks)
    as_high_as = """(height) => document.querySelectorAll('.wk-b').forEach((box) => {
      box.style.alignSelf = 'start';
      box.style.blockSize = `${height}px`;
    })"""
    # The lowest class with one line of its name, with two and with three.
    for lines, height in enumerate((55, 73, 91), 1):
        page.evaluate(as_high_as, height)
        clamps = page.evaluate(
            "() => [...document.querySelectorAll('.wk-nm')].map((n) => +getComputedStyle(n).webkitLineClamp)"
        )
        assert set(clamps) == {lines}
        assert page.evaluate(WEEK_FAULTS)["faults"] == [], height
        assert page.evaluate(TOO_LONG) == [], height


@pytest.mark.parametrize("language", ["en", "ar"])
def test_what_is_dashed_is_never_half_behind_a_class(open_page, language):
    page = open_page(language)
    widths = (1100, 740, 570, 360, 290)
    page.evaluate(DRAW, [[width, BEHIND, {}] for width in widths])
    found = page.evaluate(WEEK_FAULTS)
    assert found["weeks"] == len(widths)
    assert found["faults"] == [], json.dumps(found["faults"], ensure_ascii=False, indent=1)
    # It says its course where there is room for the words, and nothing where there is not.
    said = """() => [...document.querySelectorAll('.wk-grid')].map((grid) =>
      [...grid.querySelectorAll('[data-kind="alt"] .wk-cd')].map((code) =>
        code.checkVisibility({ visibilityProperty: true }) && code.textContent))"""
    assert page.evaluate(said) == [["ENGL214", "ENGL215", False, False]] * len(widths)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_word_can_be_read_on_every_colour(open_page, theme):
    page = open_page(theme=theme)
    # Each class in each of the ten colours.
    weeks = [[1100, WEEK[i:] + WEEK[:i], {}] for i in range(10)]
    page.evaluate(DRAW, [*weeks, [360, WEEK, {}], [1100, CLASH, {}]])
    found = page.evaluate(UNREADABLE)
    assert found["checked"] > 500
    assert found["weak"] == []


@pytest.mark.parametrize(("theme", "edges"), [("light", 0.09), ("dark", 0.07)])
def test_the_ten_colours_are_told_apart(open_page, theme, edges):
    """By their edge. The wash a class stands on is faint, so that its words come first: a course
    is told by its code, and its colour only ties its classes together (new look, 2027-01)."""
    page = open_page(theme=theme)
    ten = [f"--c{number}" for number in range(1, 11)]
    assert page.evaluate(OKLAB_MIN, ten) >= edges
    # And each from the colour of a clash, which no course has.
    for token in ten:
        assert page.evaluate(OKLAB_MIN, [token, "--clash"]) >= edges, token


def test_two_classes_at_one_time_have_the_colour_of_a_clash_whatever_their_courses_have(open_page):
    """On campus side by side, and an online class with the one on campus at its hour."""
    page = open_page()
    evening = [
        _class("AI331", "MON", "18:00", "19:15", "own", section="M6"),
        _class("GS104", "MON", "19:00", "20:40", "new", online=True),
    ]
    free = [_class("STAT201", "WED", "09:00", "10:15", "own")]
    edges = """() => [...document.querySelectorAll('.wk-b')].map((box) => {
      const probe = document.createElement('i');
      const css = (token) => {
        probe.style.color = `var(${token})`;
        return getComputedStyle(probe).color;
      };
      box.append(probe);
      const found = [box.dataset.code, css('--wk-h') === css('--clash')];
      probe.remove();
      return found;
    })"""
    for pair in (CLASH, evening):
        # As the first two of the ten colours, and as the last two.
        for before in (0, 8):
            others = [
                _class(f"CS{n}", "THU", f"{9 + n:02}:00", f"{9 + n:02}:50") for n in range(before)
            ]
            page.evaluate(DRAW, [[1100, [*others, *pair, *free], {}]])
            found = dict(page.evaluate(edges))
            assert {code for code, clash in found.items() if clash} == {one["code"] for one in pair}


def test_a_class_stands_at_its_hour_and_the_days_run_the_readers_way(open_page):
    for language in ("en", "ar"):
        page = open_page(language)
        page.evaluate(DRAW, [[1100, WEEK, {}], [360, WEEK, {}]])
        for week in range(2):
            place = page.evaluate(
                """(i) => {
                  const grid = document.querySelectorAll('.wk-grid')[i];
                  const at = (node) => node.getBoundingClientRect();
                  const box = (code, start) => [...grid.querySelectorAll(`[data-code="${code}"]`)]
                    .find((node) => node.textContent.includes(start));
                  const [eight, nine] = [...grid.querySelectorAll('.wk-hl')].map((node) => at(node).top);
                  const minute = (nine - eight) / 60;
                  const one = at(box('CS322', '11:45'));
                  return {
                    top: one.top - (eight + 225 * minute), long: one.height - 100 * minute,
                    days: [...grid.querySelectorAll('.wk-dh')].map((node) => Math.round(at(node).left)),
                    axis: at(grid.querySelector('.wk-tm')).left,
                  };
                }""",
                week,
            )
            # A class leaves a pixel free above and below it.
            assert place["top"] == pytest.approx(1, abs=0.5), (language, week, place)
            assert place["long"] == pytest.approx(-2, abs=0.5), (language, week, place)
            days = place["days"] if language == "en" else place["days"][::-1]
            assert days == sorted(days) and len(days) == 5, (language, week, place)
            assert (place["axis"] < min(days)) == (language == "en"), (language, week, place)


def test_what_is_new_is_ringed_and_signed_at_every_width(open_page):
    page = open_page()
    page.evaluate(DRAW, [[1100, WEEK, {}], [740, WEEK, {}], [360, WEEK, {}]])
    marks = """() => [...document.querySelectorAll('.wk-grid')].map((grid) =>
      ['new', 'own'].map((kind) => {
        const box = grid.querySelector(`.wk-b[data-kind="${kind}"]`);
        return [getComputedStyle(box).outlineStyle, box.querySelector('.wk-b1 > svg').checkVisibility()];
      }))"""
    assert page.evaluate(marks) == [[["solid", True], ["none", True]]] * 3


#: Where the sentence begins and ends, and the lines that the class times in it take.
SENTENCE = """(language) => {
  const daily = ['SUN', 'MON', 'TUE', 'WED', 'THU'].map((day) => ({ day, start: '08:00', end: '08:50' }));
  const said = document.createElement('p');
  said.className = 'wk-said';
  said.style.inlineSize = '220px';
  said.append('(', ...PlanWeek.when(daily, language), ')');
  document.body.replaceChildren(said);
  const tops = (node) => {
    const range = document.createRange();
    range.selectNodeContents(node);
    return [...new Set([...range.getClientRects()].map((box) => Math.round(box.top / 4)))];
  };
  return { open: tops(said.firstChild), close: tops(said.lastChild), times: tops(said.querySelector('.wk-nb')),
    over: said.scrollWidth - said.clientWidth };
}"""


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_class_times_in_a_sentence_break_like_its_other_words(open_page, language):
    """In one piece five days would leave the bracket before them on a line of its own."""
    found = open_page(language).evaluate(SENTENCE, language)
    assert len(found["times"]) >= 2, "it is too short to break here"
    assert found["open"] == [min(found["times"])] and found["close"] == [max(found["times"])]
    assert found["over"] <= 0
