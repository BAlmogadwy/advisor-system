"""Browser contracts for the Telegram timetable screenshot.

These are intentionally narrower than the adviser browser suite: the card is a
private, JavaScript-rendered document and the output students receive is a PNG.
An HTTP assertion can prove the data reached the page, but not that every class
is whole in the week, or that a section without a time is still said. The week
is the one all pages draw; tests/test_plan_week_browser.py measures it alone.
"""

from __future__ import annotations

import os
import struct
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, TypeAlias

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import LiveServerTestCase, override_settings

from core.models import AdvisorConversation, AdvisorMessage
from core.services.advisor_presentations import KIND_GRADUATION, KIND_TIMETABLE
from telegram_gateway.cards import sign_card, sign_renderer_request
from tests.test_student_planner_browser import WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, UNREADABLE
from tests.week_support import WEEK_FAULTS

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page, Playwright

StartResponse: TypeAlias = Callable[..., Callable[[bytes], object]]
WSGIApplication: TypeAlias = Callable[[dict[str, Any], StartResponse], Iterable[bytes]]

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright


#: The week of an option, whose courses have the long names of the catalogue.
CLASSES = (
    ("AI331", "APPLIED MACHINE LEARNING AND INTELLIGENT SYSTEMS", "M2", "SUN", "08:30", "10:10"),
    ("CS285", "SOFTWARE ENGINEERING PRINCIPLES AND PRACTICE", "M35", "MON", "09:00", "10:40"),
    ("STAT307", "STATISTICAL METHODS FOR ENGINEERS", "M1", "TUE", "10:30", "11:20"),
    ("ENGL102", "ENGLISH LANGUAGE II", "M12", "THU", "19:00", "20:40"),
)


def _option() -> dict[str, Any]:
    """An answer that says everything an option can say."""
    return {
        "kind": KIND_TIMETABLE,
        "planning_term": "1448/1",
        "mode": "certified_replacement",
        "baseline_kind": "EXPECTED_PLAN",
        "replacement": {
            "remove_course": {"course_code": "DS341", "credits": 3},
            "add_course": {"course_code": "CS285", "credits": 4},
            "outside_plan_addition": True,
            "academic_improvement": {"proven_improvement": True, "terms_saved": 1},
        },
        "alternatives": [
            {
                "planner_options": ["A1", "B2"],
                "scheduled_courses": 4,
                "target_courses": 6,
                "total_credit_hours": 13,
                "courses": [
                    {"course_code": code, "course_name": name, "section": section}
                    for code, name, section, *_ in CLASSES
                ],
                "meetings": [
                    dict(
                        zip(
                            ("course_code", "course_name", "section", "day", "start", "end"),
                            one,
                            strict=True,
                        )
                    )
                    for one in CLASSES
                ],
                "unplaced_courses": [
                    {
                        "course_code": "CS211",
                        "course_name": "ALGORITHMS AND DATA STRUCTURES",
                        "reason": "لا توجد شعبة لهذا المقرر في بياناتنا. راجع بوابة التسجيل.",
                    },
                    {
                        "course_code": "GSE1",
                        "course_name": "مقرر جامعي اختياري",
                        "reason": "Every section of this course clashes with one you keep.",
                    },
                ],
            }
        ],
    }


def _path(terms: int) -> dict[str, Any]:
    """A path of so many terms, a course in each, and three passed courses before it."""
    path = {f"AI{term}01": term for term in range(1, terms + 1)}
    passed = ["CS101", "CS102", "GS101"]
    needs = {"AI101": "CS102", "CS102": "CS101"}
    needs |= {f"AI{term}01": f"AI{term - 1}01" for term in range(2, terms + 1)}
    return {
        "kind": KIND_GRADUATION,
        "program": "AI",
        "simulation_completed": False,
        "max_credits_per_term": 18,
        "band_labels": {
            "0": "Completed before the scenario",
            "1": "Registered timetable 1448/1",
            **{
                str(term): f"Projected {1448 + (term - 1) // 2}/{2 - term % 2}"
                for term in range(2, terms + 1)
            },
        },
        "graph": {
            "items": [
                {"course_code": code, "prerequisite_course_code": need}
                for code, need in needs.items()
            ],
            "termOf": {**dict.fromkeys(passed, 0), **path},
            "nameOf": dict.fromkeys([*passed, *path], "ARTIFICIAL INTELLIGENCE TOPICS II"),
            "statusOf": {**dict.fromkeys(passed, "passed"), **dict.fromkeys(path, "open")},
            "extraNodes": [*passed, *path],
        },
        "unresolved_requirements": [
            {
                "code": "AI492",
                "name": "GRADUATION PROJECT II",
                "missing_prerequisites": ["AI491", "STAT307"],
                "credit_hour_gate": {"required": 120, "effective": 104, "remaining": 16},
            }
        ],
    }


class _NoStaticInterception:
    """Let Django route signed paths containing ':' on Windows.

    Django's test static handler runs every URL through ``nturl2path`` first;
    that parser treats the signature separators as malformed drive letters.
    Card assets already have their own authenticated Django route, so no test
    static-file interception is needed here.
    """

    def __init__(self, application: WSGIApplication) -> None:
        self.application = application

    def __call__(
        self,
        environ: dict[str, Any],
        start_response: StartResponse,
    ) -> Iterable[bytes]:
        return self.application(environ, start_response)


@override_settings(
    TELEGRAM_ADVISOR_ENABLED=True,
    TELEGRAM_SEND_TIMETABLE_IMAGES=True,
    TELEGRAM_SEND_GRADUATION_IMAGES=True,
    MEDIA_URL="/media/",
)
class TelegramCardBrowserTests(LiveServerTestCase):
    static_handler = _NoStaticInterception
    _pw: ClassVar[Playwright]
    browser: ClassVar[Browser]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def _open_card(
        self,
        presentation: dict[str, Any],
        *,
        option_index: int | None = None,
        content: str = "Here is your timetable.",
        wide: bool = False,
    ) -> Page:
        conversation = AdvisorConversation.objects.create(student_id=7990001)
        message = AdvisorMessage.objects.create(
            conversation=conversation,
            role=AdvisorMessage.ROLE_ASSISTANT,
            content=content,
            presentation=presentation,
            status=AdvisorMessage.STATUS_COMPLETED,
        )
        token = sign_card(message_id=message.pk, option_index=option_index)
        context = self.browser.new_context(
            viewport={"width": 760, "height": 900},
            device_scale_factor=2,
            extra_http_headers={"X-Telegram-Card-Renderer": sign_renderer_request()},
        )
        self.addCleanup(context.close)
        page = context.new_page()
        if wide:
            page.add_init_script(WIDE_FONTS)
        response = page.goto(f"{self.live_server_url}/telegram/card/{token}/")
        assert response is not None
        self.assertEqual(response.status, 200)
        page.wait_for_selector("#sa-card-root[data-card-ready='1']")
        self.assertIsNone(page.get_attribute("#sa-card-root", "data-card-error"))
        return page

    def test_an_option_is_whole_with_its_courses_and_what_was_left_out(self) -> None:
        presentation = {
            "kind": KIND_TIMETABLE,
            "baseline_kind": "EMPTY",
            "alternatives": [
                {
                    "planner_options": ["A1"],
                    "scheduled_courses": 2,
                    "target_courses": 4,
                    "total_credit_hours": 7,
                    "meetings": [
                        {
                            "course_code": "AI331",
                            "course_name": "Applied Machine Learning and Intelligent Systems",
                            "section": "M2",
                            "day": "SUN",
                            "start": "09:00",
                            "end": "10:15",
                        },
                        {
                            "course_code": "CS285",
                            "course_name": "Software Engineering Principles and Practice",
                            "section": "M3",
                            "day": "MON",
                            "start": "09:00",
                            "end": "10:40",
                        },
                    ],
                    "unplaced_courses": [
                        {
                            "course_code": "CS211",
                            "course_name": "Algorithms and Data Structures",
                            "reason": (
                                "No section for this course is recorded in our data. "
                                "Check the registration portal."
                            ),
                        },
                        {
                            "course_code": "GSE1",
                            "course_name": "University Elective Course I",
                            "reason": (
                                "No section for this course is recorded in our data. "
                                "Check the registration portal."
                            ),
                        },
                    ],
                }
            ],
        }

        page = self._open_card(presentation, option_index=0)

        self.assertEqual(page.evaluate(WEEK_FAULTS, "#sa-card-root"), {"weeks": 1, "faults": []})
        blocks = page.locator(".sa-tt-option .wk-b")
        self.assertEqual(blocks.count(), 2)
        self.assertIn("09:00–10:15", blocks.nth(0).inner_text())
        self.assertIn("09:00–10:40", blocks.nth(1).inner_text())
        colours = blocks.evaluate_all(
            "nodes => nodes.map(node => getComputedStyle(node).backgroundColor)"
        )
        self.assertEqual(len({*colours, "rgba(0, 0, 0, 0)"}), 3)

        courses = page.locator(".sa-tt-option .wk-list li")
        self.assertEqual(courses.count(), 2)
        self.assertIn(
            "Applied Machine Learning and Intelligent Systems", courses.nth(0).inner_text()
        )
        self.assertIn("Software Engineering Principles and Practice", courses.nth(1).inner_text())

        # Nobody can press a picture: an arrow would say that there is more.
        arrow = page.locator(".sa-tt-option > summary").evaluate(
            "node => getComputedStyle(node, '::after').content"
        )
        self.assertEqual(arrow, "none")

        unplaced = page.locator(".sa-tt-unplaced")
        unplaced_rows = unplaced.locator("li")
        self.assertEqual(unplaced_rows.count(), 2)
        self.assertIn("CS211", unplaced_rows.nth(0).inner_text())
        self.assertIn("Algorithms and Data Structures", unplaced_rows.nth(0).inner_text())
        self.assertIn("Check the registration portal.", unplaced_rows.nth(0).inner_text())
        # A reason keeps the direction of its own language, whatever that of the picture is.
        self.assertEqual(
            unplaced_rows.locator(".sa-tt-reason").evaluate_all(
                "nodes => nodes.map(node => node.firstChild.localName)"
            ),
            ["bdi", "bdi"],
        )
        row_heights = unplaced_rows.evaluate_all(
            "nodes => nodes.map(node => node.getBoundingClientRect().height)"
        )
        self.assertTrue(all(height <= 72 for height in row_heights))
        unplaced_box = unplaced.bounding_box()
        assert unplaced_box is not None
        self.assertLessEqual(unplaced_box["height"], 150)

        for selector in (
            "#sa-card-root",
            ".sa-timetable",
            ".sa-tt-option:not([hidden])",
            ".sa-tt-option .wk",
            ".sa-tt-option .wk-list",
            ".sa-tt-unplaced",
        ):
            dimensions = page.locator(selector).evaluate(
                "node => ({clientWidth: node.clientWidth, scrollWidth: node.scrollWidth})"
            )
            self.assertLessEqual(dimensions["scrollWidth"], dimensions["clientWidth"] + 1)

        root_box = page.locator("#sa-card-root").bounding_box()
        assert root_box is not None
        self.assertEqual(root_box["width"], 720)
        for selector in (
            ".sa-tt-option:not([hidden])",
            ".sa-tt-option .wk",
            ".sa-tt-option .wk-list",
            ".sa-tt-unplaced",
        ):
            box = page.locator(selector).bounding_box()
            assert box is not None
            self.assertGreaterEqual(box["x"], root_box["x"] - 1)
            self.assertGreaterEqual(box["y"], root_box["y"] - 1)
            self.assertLessEqual(box["x"] + box["width"], root_box["x"] + root_box["width"] + 1)
            self.assertLessEqual(box["y"] + box["height"], root_box["y"] + root_box["height"] + 1)

        png = page.locator("#sa-card-root").screenshot(type="png")
        png_width, png_height = struct.unpack(">II", png[16:24])
        self.assertEqual(png_width, 1440)
        self.assertLess(png_height, 1800)

    def test_graduation_card_renders_a_readable_prerequisite_tree_and_marks_itself_ready(
        self,
    ) -> None:
        completed = [
            "AI201",
            "AI221",
            "BIOL101",
            "CHEM101",
            "CS103",
            "CS111",
            "CS112",
            "ENGL101",
            "ENGL102",
            "ENGL103",
            "GS101",
            "GS102",
            "MATH101",
            "MATH203",
            "PHYS101",
            "PHYS103",
            "STAT101",
            "STAT201",
        ]
        projected = ["DS225", "DS341", "DS433", "DS487", "DS491", "FE1"]
        all_codes = completed + projected
        presentation = {
            "kind": KIND_GRADUATION,
            "program": "DS2",
            "planning_term": "1448/1",
            "simulation_completed": True,
            "lower_bound_terms_including_planning_baseline": 2,
            "max_credits_per_term": 18,
            "band_labels": {
                "0": "Completed before the scenario",
                "1": "Registered timetable 1448/1",
                "2": "Projected 1448/2",
                "3": "Projected 1449/1",
            },
            "graph": {
                "items": [
                    {
                        "course_code": "DS341",
                        "prerequisite_course_code": "DS225",
                    }
                ],
                "termOf": {
                    **dict.fromkeys(completed, 0),
                    "DS225": 1,
                    "DS341": 2,
                    "DS433": 2,
                    "DS487": 3,
                    "DS491": 3,
                    "FE1": 3,
                },
                "nameOf": {
                    **{code: f"مقرر مجتاز {code}" for code in completed},
                    "DS225": "تنقيب البيانات",
                    "DS341": "حوكمة البيانات",
                    "DS433": "تحليلات البيانات الضخمة",
                    "DS487": "مستودعات البيانات",
                    "DS491": "مشروع التخرج",
                    "FE1": "مقرر اختياري حر",
                },
                "statusOf": {
                    **dict.fromkeys(completed, "passed"),
                    "DS225": "studying",
                    **dict.fromkeys(projected[1:], "open"),
                },
                "extraNodes": all_codes,
            },
            "unresolved_requirements": [],
            "read_only": True,
        }

        page = self._open_card(presentation, content="هذا مسار تقديري لإكمال الخطة.")

        root = page.locator("#sa-card-root")
        self.assertEqual(root.get_attribute("data-card-ready"), "1")
        self.assertEqual(page.locator(".sa-graduation-map").count(), 1)
        self.assertEqual(page.locator(".sa-timetable").count(), 0)
        self.assertIn("DS341", page.locator(".sa-graduation-map").inner_text())
        self.assertTrue(page.locator(".sa-grad-desktop").is_visible())
        self.assertFalse(page.locator(".sa-grad-mobile").is_visible())
        self.assertFalse(page.locator(".sa-grad-expand").is_visible())
        self.assertFalse(page.locator(".sa-grad-toolbar .pg-modes").is_visible())
        tree = page.locator(".sa-grad-desktop .prereq-svg")
        self.assertEqual(tree.count(), 1)
        self.assertEqual(page.locator(".sa-grad-desktop .pg-node").count(), len(projected))
        self.assertEqual(page.locator(".sa-grad-desktop .pg-edge").count(), 1)
        self.assertEqual(page.locator(".sa-grad-desktop .pg-node", has_text="AI201").count(), 0)
        self.assertEqual(
            page.locator(".sa-card-grad-pruned").all_inner_texts(),
            ["مقررات مجتازة غير معروضة: 18"],
        )
        # The words of the conversation, for a term and for what a course is in this path.
        self.assertEqual(
            page.locator(".sa-grad-desktop .pg-band-lbl").all_inner_texts(),
            ["الفصل 1، 1448", "الفصل 2، 1448", "الفصل 1، 1449"],
        )
        self.assertEqual(
            page.locator(".sa-grad-desktop .pg-legend > span").all_inner_texts(),
            ["يُفترض اجتيازه", "مُدرج في فصل تقديري"],
        )
        first_course = page.locator(".sa-grad-desktop .pg-node .pg-code").first
        self.assertGreaterEqual(
            float(first_course.evaluate("node => parseFloat(getComputedStyle(node).fontSize)")),
            12.0,
        )
        self.assertIn(
            "تنقيب البيانات",
            page.locator(".sa-grad-desktop .pg-node[data-c='DS225'] .pg-name").text_content(),
        )
        label_boxes = page.locator(".sa-grad-desktop .pg-band-lbl").evaluate_all(
            "nodes => nodes.map(node => node.getBoundingClientRect())"
        )
        self.assertTrue(label_boxes)
        self.assertTrue(all(box["left"] >= 0 for box in label_boxes))
        dimensions = root.evaluate(
            "node => ({clientWidth: node.clientWidth, scrollWidth: node.scrollWidth})"
        )
        self.assertLessEqual(dimensions["scrollWidth"], dimensions["clientWidth"] + 1)
        png = root.screenshot(type="png")
        if capture_path := os.getenv("CODEX_CAPTURE_TELEGRAM_GRADUATION_CARD"):
            Path(capture_path).write_bytes(png)
        png_width, png_height = struct.unpack(">II", png[16:24])
        self.assertEqual(png_width, 1440)
        self.assertLess(png_height, 3000)

    def test_a_long_path_stands_as_cards_with_what_its_courses_need(self) -> None:
        """The lines between the courses have room for six terms."""
        page = self._open_card(_path(7))

        drawn = page.locator(".sa-grad-desktop .pg-node")
        # A passed course stands there when one that is left needs it itself, and the one that
        # course needed in its time does not.
        self.assertEqual(
            drawn.evaluate_all("nodes => nodes.map(node => node.dataset.c)"),
            ["CS102", *(f"AI{term}01" for term in range(1, 8))],
        )
        self.assertEqual(
            page.locator(".sa-card-grad-pruned").inner_text(), "Passed courses not shown: 2"
        )
        self.assertEqual(page.locator(".prereq-svg").count(), 0)
        self.assertEqual(page.locator(".pg-name:visible").count(), drawn.count())
        # A few terms in a row, no two heads on each other, and nothing beyond the picture.
        heads = page.locator(".pg-band-lbl > b").evaluate_all(
            """nodes => nodes.map(node => {
              const {left, right, top} = node.getBoundingClientRect();
              return [Math.round(top), left, right];
            })"""
        )
        self.assertEqual(len(heads), 8)
        self.assertGreater(len({top for top, _, _ in heads}), 1)
        for one, other in zip(heads, heads[1:], strict=False):
            self.assertTrue(one[0] < other[0] or one[2] < other[1], (one, other))
        self.assertLessEqual(max(right for _, _, right in heads), 720 - 24 + 1)
        self.assertLessEqual(
            page.locator("#sa-card-root").evaluate("node => node.scrollWidth - node.clientWidth"), 1
        )

    def test_nothing_in_a_picture_is_cut_and_every_word_can_be_read(self) -> None:
        """In both languages, and in letters as wide as CI's."""
        said = {"en": "Here is your answer.", "ar": "هذه إجابتك."}
        for name, presentation, option_index in (
            ("option", _option(), 0),
            ("path with its lines", _path(5), None),
            ("path as cards", _path(9), None),
        ):
            for language, content in said.items():
                for wide in (False, True):
                    with self.subTest(name, language=language, wide=wide):
                        page = self._open_card(
                            presentation, option_index=option_index, content=content, wide=wide
                        )
                        found = page.evaluate(LAYOUT, "#sa-card-root")["problems"]
                        # A week is measured by its own rule: a long name in it ends in dots.
                        self.assertEqual([fault for fault in found if "wk-" not in fault], [])
                        self.assertEqual(page.evaluate(WEEK_FAULTS, "#sa-card-root")["faults"], [])
                        seen = page.evaluate(UNREADABLE.replace("main *", "#sa-card-root *"))
                        self.assertEqual(seen["weak"], [])
                        self.assertGreater(seen["checked"], 12)
                        # The catalogue writes its names in capitals. No page does.
                        self.assertNotRegex(page.locator("#sa-card-root").inner_text(), "[A-Z]{9}")

    def test_replacement_card_keeps_swap_banner_and_outside_plan_caution(self) -> None:
        presentation = {
            "kind": KIND_TIMETABLE,
            "planning_term": "1448/1",
            "mode": "certified_replacement",
            "baseline_kind": "EXPECTED_PLAN",
            "replacement": {
                "remove_course": {"course_code": "DS341", "credits": 3},
                "add_course": {"course_code": "CS285", "credits": 4},
                "outside_plan_addition": True,
                "academic_improvement": {"proven_improvement": True, "terms_saved": 1},
            },
            "alternatives": [
                {
                    "planner_options": ["A1"],
                    "scheduled_courses": 1,
                    "target_courses": 1,
                    "total_credit_hours": 4,
                    "courses": [{"course_code": "CS285", "section": "M3", "credits": 4}],
                    "meetings": [
                        {
                            "course_code": "CS285",
                            "section": "M3",
                            "day": "MON",
                            "start": "10:30",
                            "end": "11:45",
                        }
                    ],
                    "unplaced_courses": [],
                }
            ],
        }

        page = self._open_card(presentation, option_index=0)

        banner = page.locator(".sa-tt-replacement")
        self.assertEqual(banner.count(), 1)
        self.assertIn("Replace DS341 with CS285", " ".join(banner.inner_text().split()))
        self.assertIn(
            "outside your recorded study plan",
            page.locator(".sa-tt-replacement-caution").inner_text(),
        )
        self.assertLessEqual(
            banner.evaluate("node => node.scrollWidth - node.clientWidth"),
            1,
        )

    def test_a_baseline_alone_is_open_and_says_what_has_no_time(self) -> None:
        presentation = {
            "kind": KIND_TIMETABLE,
            "baseline_kind": "REGISTERED",
            "baseline_sections": [
                {
                    "course_code": "AI331",
                    "course_name": "Machine Learning",
                    "section": "M2",
                    "meetings": ["SUN 09:00-10:15"],
                },
                {
                    "course_code": "CS999",
                    "course_name": "Training",
                    "section": "M1",
                    "meetings": [],
                },
                {
                    "course_code": "STAT307",
                    "course_name": "Statistics",
                    "section": "M4",
                    "meetings": ["Sunday at 11"],
                },
                {
                    "course_code": "DS225",
                    "course_name": "Data Mining",
                    "section": "M1",
                    "meetings": ["MON 09:00-10:40", "legacy Tuesday slot"],
                },
            ],
            "alternatives": [],
        }

        page = self._open_card(presentation)

        self.assertEqual(page.locator("details.sa-tt-current[open]").count(), 1)
        drawn = page.locator(".wk-b").evaluate_all("nodes => nodes.map(n => n.dataset.code)")
        self.assertEqual(drawn, ["AI331", "DS225"])
        rows = [" ".join(row.split()) for row in page.locator(".wk-list li").all_inner_texts()]
        self.assertEqual(
            rows,
            [
                "AI331 M2 Machine Learning Sun 09:00–10:15",
                "CS999 M1 Training no class times",
                "STAT307 M4 Statistics Sunday at 11",
                "DS225 M1 Data Mining Mon 09:00–10:40 legacy Tuesday slot",
            ],
        )

    def test_an_option_picture_draws_what_stays_and_leaves_its_closed_list_out(self) -> None:
        def option(code: str) -> dict[str, Any]:
            return {
                "scheduled_courses": 1,
                "target_courses": 1,
                "courses": [{"course_code": code, "section": "M3"}],
                "meetings": [
                    {
                        "course_code": code,
                        "section": "M3",
                        "day": "MON",
                        "start": "10:30",
                        "end": "11:45",
                    }
                ],
            }

        presentation = {
            "kind": KIND_TIMETABLE,
            "mode": "around_current",
            "baseline_kind": "REGISTERED",
            "baseline_sections": [
                {
                    "course_code": "AI331",
                    "section": "M2",
                    "meetings": ["SUN 09:00-10:15", "THU 19:00-20:40"],
                    "online_meetings": ["THU 19:00-20:40"],
                }
            ],
            "alternatives": [option("CS285"), option("CS211")],
        }
        for content, stays in (
            ("Two timetables for you.", "as registered now"),
            ("هذان جدولان مقترحان لك.", "كما هو مسجّل"),
        ):
            with self.subTest(content):
                page = self._open_card(presentation, option_index=1, content=content)
                self.assertFalse(page.locator(".sa-tt-current").is_visible())
                self.assertEqual(
                    page.evaluate(WEEK_FAULTS, "#sa-card-root"), {"weeks": 1, "faults": []}
                )
                shown = page.locator(".sa-tt-option:not([hidden])")
                self.assertEqual(shown.count(), 1)
                self.assertEqual(
                    shown.locator(".wk-b").evaluate_all(
                        "nodes => nodes.map(n => [n.dataset.code, n.dataset.kind])"
                    ),
                    [["AI331", "own"], ["CS211", "new"], ["AI331", "own"]],
                )
                self.assertEqual(shown.locator(".wk-onc .wk-b").count(), 1)
                self.assertIn(stays, shown.locator(".wk-lg").inner_text())

    def test_the_picture_of_an_option_without_additions_shows_what_stays(self) -> None:
        presentation = {
            "kind": KIND_TIMETABLE,
            "mode": "around_current",
            "baseline_kind": "REGISTERED",
            "baseline_sections": [
                {"course_code": "AI331", "section": "M2", "meetings": ["SUN 09:00-10:15"]}
            ],
            "alternatives": [
                {
                    "scheduled_courses": 0,
                    "target_courses": 1,
                    "courses": [],
                    "meetings": [],
                    "unplaced_courses": [
                        {"course_code": "CS285", "reason": "Every section clashes."}
                    ],
                }
            ],
        }

        page = self._open_card(presentation, option_index=0)

        self.assertEqual(page.evaluate(WEEK_FAULTS, "#sa-card-root"), {"weeks": 1, "faults": []})
        self.assertTrue(page.locator(".sa-tt-current .wk-b[data-code='AI331']").is_visible())
        self.assertIn("Every section clashes.", page.locator(".sa-tt-option").inner_text())


@override_settings(TELEGRAM_ADVISOR_ENABLED=True)
class TelegramLinkPageBrowserTests(StaticLiveServerTestCase):
    """One real-browser check for the custom body used by all link templates."""

    _pw: ClassVar[Playwright]
    browser: ClassVar[Browser]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def test_result_page_skip_link_reaches_a_sensibly_wide_main_landmark(self) -> None:
        context = self.browser.new_context(viewport={"width": 1000, "height": 800})
        self.addCleanup(context.close)
        page = context.new_page()

        response = page.goto(f"{self.live_server_url}/telegram/link/not-a-real-token/")
        assert response is not None
        self.assertEqual(response.status, 404)

        main = page.locator("main#main-content.gate-wide")
        self.assertEqual(main.count(), 1)
        # Wide enough for the sentences about privacy (the sign-in card is 360px).
        width = main.locator(".gate-card").evaluate("node => node.getBoundingClientRect().width")
        self.assertGreater(width, 500)
        self.assertLessEqual(width, 560)

        skip = page.locator("a.skip-link")
        self.assertEqual(skip.get_attribute("href"), "#main-content")
        skip.focus()
        page.keyboard.press("Enter")
        page.wait_for_function("window.location.hash === '#main-content'")
        self.assertEqual(page.evaluate("document.activeElement.id"), "main-content")
