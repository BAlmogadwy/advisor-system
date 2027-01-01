"""Nothing of the dashboard is left in English for whoever reads it in Arabic.

The server writes the panels in both languages, and `page-dashboard.js` has a table of its own for
what it says after that. Here the Arabic page is read as a person reads it: each panel as it opens
and with its answer, each hint on a control, and every word of the table, whether a test makes the
page say it or not.
"""

from __future__ import annotations

import re

from core.services.readable_names import course_name, person_name
from tests import test_dashboard_panels_browser as panels
from tests.test_timetable_request_browser import expect

ARABIC = re.compile(r"[\u0600-\u06ff]")
LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z0-9.+_-]*")
#: The code of a course or a programme, an acronym, a key of the keyboard; a file, or what the log
#: of changes calls an action.
CODE = re.compile(r"[A-Z]+[0-9]*|\w+[._][\w.]+")
#: An address, a path or a file; and the (1/d) of a formula.
NOTATION = re.compile(r"\S+@\S+|\S*/\S+\.\w+|\(1/d\)")
#: What the department says untranslated.
ALLOWED = {"Oracle", "Ctrl", "Esc"}
#: What the plan calls its courses, and the students their own names: data, not words of the page.
NAMES = sorted(
    {*map(course_name, panels.COURSES), *map(person_name, panels.PEOPLE)}, key=len, reverse=True
)

#: Every text of the page and every hint on a control. The log of the scraper is a program's own.
READ = r"""() => {
  const said = [], not = 'script, style, svg, noscript, template, #appSidebar, #scrapeOut';
  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const words = texts.currentNode.nodeValue.replace(/\s+/g, ' ').trim();
    if (words && !texts.currentNode.parentElement.closest(not)) said.push(words);
  }
  for (const name of ['placeholder', 'title', 'aria-label', 'data-label'])
    for (const el of document.querySelectorAll(`[${name}]`))
      if (!el.closest(not)) said.push(el.getAttribute(name));
  return said;
}"""

#: Every word of the script's table with its name there. What is made for a number is made for
#: none, one, two, a few and many; what is made for terms or for a code gets those.
WORDS = r"""() => {
  const said = [], numbers = [0, 1, 2, 3, 11, 100].map((n) => [n, n + 2, n + 3, n + 4, n + 5]);
  const asked = [...numbers, [['1448/1', '1448/2']], ['CS111', 'CS112', 'CS113', 'CS114', 'CS115'], ['MISSING']];
  const walk = (name, one) => {
    if (typeof one === 'string') said.push([name, one]);
    else if (typeof one !== 'function') Object.entries(one).forEach(([part, words]) => walk(`${name}.${part}`, words));
    else {
      const made = asked.map((words) => { try { return String(one(...words)); } catch { return ''; } });
      said.push([name, made.filter((words) => words && !/undefined|NaN/.test(words)).join(' | ')]);
    }
  };
  Object.entries(T).forEach(([name, one]) => walk(name, one));
  return said;
}"""


def _lone_letter_after_number(text: str, match: re.Match[str]) -> bool:
    """Is this run a single letter that belongs to the number before it?

    A run starts at a letter, so the "s" inside "5s" and the "x" of "3 x 100" are runs of their
    own. Those are units and multipliers, not English left untranslated beside Arabic.
    """
    if len(match.group()) != 1:
        return False
    before = text[: match.start()].rstrip()
    return bool(before) and before[-1].isdigit()


def english_in(text: str) -> list[str]:
    """The words of ``text`` that whoever reads Arabic should not meet."""
    for name in NAMES:
        text = text.replace(name, " ")
    text = NOTATION.sub(" ", re.sub(r"<[^>]+>", " ", text))
    return [
        word
        for run in LATIN_RUN.finditer(text)
        if (word := run.group().rstrip(".")) not in ALLOWED
        and not CODE.fullmatch(word)
        and not _lone_letter_after_number(text, run)
    ]


def test_what_counts_as_english() -> None:
    """No page has every shape of these today, so nothing else would notice the rule break."""
    assert english_in("تشغيل a scrape to see history here") == [
        "a", "scrape", "to", "see", "history", "here",
    ]  # fmt: skip
    assert english_in("نسخ Link") == ["Link"]
    assert english_in("100 students") == ["students"]
    # A unit or a multiplier belongs to the number before it; with none before it, it is a word.
    assert english_in("5s") == english_in("3 x 100") == []
    assert english_in("a") == ["a"]
    # Codes, kinds of files, addresses and names are the same in both languages.
    for same in (
        "تنزيل CSV",
        "المقرر CS101",
        "اختر ملف Oracle.",
        "مثل advisor@uni.edu",
        "data/students_list.csv",
        "batch_scrape.log",
        "policy.student_scope",
        "تناقص قياسي (1/d)",
        f"{NAMES[0]}، {NAMES[-1]}",
        "<b>3</b> من 5",
    ):
        assert english_in(same) == [], same


class DashboardArabicTests(panels._OfThePlan):
    """The dashboard of the super administrator, who has every panel."""

    def _ready(self, page, path: str) -> None:
        scraper = {
            "status": panels.a_run_of_the_scraper("failed"),
            "source-summary": {"ok": True, "database": panels.ScrapeTests.ROSTER},
        }
        page.route(
            "**/ops/scrape/**",
            lambda route: route.fulfill(json=scraper[route.request.url.split("/")[-2]]),
        )
        super()._ready(page, path)

    def _arabic(self, path: str):
        return self._open(path, language="ar")

    def test_nothing_on_the_page_is_in_english(self) -> None:
        wait_for = lambda panel, part: (  # noqa: E731
            lambda page: page.locator(
                f"#{panel} .db-after:not([aria-busy]) {part}"
            ).first.wait_for()
        )

        def reasons(page) -> None:
            panels.DebugTests()._many(page)
            page.locator("#dbgTable tbody tr").nth(5).click()

        def who_may(code: str):
            return lambda page: panels.EligibilityTests()._check(page, code)

        def keys(*pressed: str):
            return lambda page: [page.keyboard.press(one) for one in pressed]

        looks = (
            ("/", None),
            (f"/?student_id={panels.MIDDLE}#student", lambda page: page.click("#sdTab-all")),
            (f"/?student_id={panels.FAILED}#student", lambda page: page.click("#sdTab-locked")),
            ("/#batch", panels.BatchTests()._run),
            ("/#prereq", wait_for("prereq", ".pg-node")),
            ("/#plan", wait_for("plan", ".pq-course")),
            ("/#scrape", lambda page: page.locator("#scrapeHistory > li").nth(3).wait_for()),
            ("/#debug", reasons),
            ("/#conflictmatrix", panels.ConflictMatrixTests()._run),
            ("/#eligibility", who_may(panels.EligibilityTests.OPEN)),
            ("/#eligibility", who_may("XX999")),
            ("/#advisoradmin", lambda page: page.click("#advSave")),
            ("/#exports", None),
            ("/#highpriority", panels.HighPriorityTests()._all_kinds),
            ("/", keys("Control+k")),
            ("/", keys("?")),
        )
        wrong = []
        for path, before in looks:
            page = self._arabic(path)
            if before:
                before(page)
            # The name of the account is in the log of changes.
            texts = [text for text in page.evaluate(READ) if text != "panels"]
            self.assertGreater(len(texts), 300, path)
            self.assertGreater(sum(bool(ARABIC.search(text)) for text in texts), 200, path)
            found = {text: english_in(text) for text in texts}
            wrong += [f"{path}: {text!r}: {words}" for text, words in found.items() if words]
            self._close()
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_word_of_the_script_is_in_the_language_of_the_page(self) -> None:
        said = {}
        for language in ("en", "ar"):
            page = self._open("/", language=language)
            said[language] = dict(page.evaluate(WORDS))
            self._close()
        self.assertGreater(len(said["ar"]), 180)
        self.assertEqual(list(said["en"]), list(said["ar"]))
        wrong = [name for name, words in said["en"].items() if not words or ARABIC.search(words)]
        wrong += [name for name, words in said["ar"].items() if not words or english_in(words)]
        # A word that is the same in both was not translated. Separators and numbers are.
        wrong += [
            name
            for name, words in said["ar"].items()
            if words == said["en"][name] and LATIN_RUN.search(words)
        ]
        self.assertEqual(wrong, [], [(name, said["en"][name], said["ar"][name]) for name in wrong])

    def test_a_panel_says_in_arabic_what_it_waits_for(self) -> None:
        for panel, words in (
            ("batch", "اضغط «تشغيل» لعرض المقررات الموصى بها لأكبر عدد من الطلاب"),
            ("conflictmatrix", "اضغط «تشغيل» لعرض المقررات التي يشترك فيها الطلاب أنفسهم"),
            ("debug", "اضغط «تشغيل» لعرض سبب التوصية بكل مقرر"),
            ("eligibility", "اكتب رمز المقرر لعرض من يمكنه تسجيله"),
            ("highpriority", "شغّل التقرير لعرض من تنقصهم مقررات عالية الأولوية"),
        ):
            page = self._arabic(f"/#{panel}")
            expect(page.locator(f"#{panel} .db-before")).to_have_text(words)
            expect(page.locator(f"#{panel} .db-before")).to_be_visible()
            self._close()

    def test_the_reasons_colour_each_need_by_its_state(self) -> None:
        """A passed prerequisite is green, one being studied blue, a missing one red, whatever the
        language says of it."""
        page = self._arabic("/#debug")
        panels.DebugTests()._many(page)
        page.locator("#dbgTable tbody tr").nth(5).click()
        states = page.locator("#dbgTrace .da-why > li").nth(2).locator(".pill-status")
        expect(states).to_have_text(["مُجتاز", "قيد الدراسة", "ناقص"])
        for state, tone in zip(states.all(), "gbr", strict=True):
            expect(state).to_have_class(f"pill-status pill-{tone}")
