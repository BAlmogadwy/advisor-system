from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ROOT / "core" / "templates" / "core"
JS_DIR = ROOT / "static" / "js"
PLANNER_PAGE_JS = JS_DIR / "page-student-planner.js"

STUDENT_COPY_FILES = [
    *sorted(TEMPLATE_DIR.glob("student*.html")),
    TEMPLATE_DIR / "profile.html",
    TEMPLATE_DIR / "partials" / "sidebar.html",
    *sorted(JS_DIR.glob("page-student-*.js")),
    JS_DIR / "plan-week.js",
    JS_DIR / "prereq-graph.js",
]


def _student_copy() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in STUDENT_COPY_FILES)


def test_student_portal_uses_one_timetable_glossary() -> None:
    copy = _student_copy()

    for required in (
        "الجدول المسجّل فعليًا",
        "الجدول المتوقع",
        "الجدول المقترح",
    ):
        assert required in copy

    for misleading in (
        "تسجيلك الحقيقي",
        "جدولك الحالي",
        "شُعبي الحالية",
        "خيارات الجدول",
        "مخطط الجدول",
        "طريقة بناء الجدول",
        "أي شعبة مناسبة",
    ):
        assert misleading not in copy


def test_default_student_copy_is_formal_not_colloquial_or_literal() -> None:
    copy = _student_copy()

    for superseded in (
        "كيف أقدر أساعدك اليوم؟",
        "وش المواد",
        "أبغى جدول",
        "ما راح",
        "ابنِ الخيارات",
        "دفع المرشحات",
        "محطة بناء الجدول",
        "توأم الجدول الرسومي",
        "الحد الأدنى الإضافي",
    ):
        assert superseded not in copy


def test_planner_does_not_disable_legitimate_snapshot_coexistence():
    planner = PLANNER_PAGE_JS.read_text(encoding="utf-8")

    assert "mixedBaseline" not in planner
    assert "MIXED_REVIEW_REQUIRED" not in planner
    assert "Building is paused" not in planner


def test_planner_arabic_copy_calls_registration_evidence_what_it_is():
    planner = PLANNER_PAGE_JS.read_text(encoding="utf-8")

    for phrase in (
        # The registrar's rows, the forecast and a proposal are three things, and named so.
        "المسجّل الآن",
        "المسجّل للفصل القادم",
        "{n} مسجّلة",
        "هذا جدولك المسجّل",
        "الجدول المتوقع",
        "{n} متوقعة وغير مسجّلة",
        "هذا الجدول متوقع وليس مسجّلًا",
        "الجدول المقترح",
        # Nothing here registers anything.
        "نُسخت القائمة. نسخها لا يسجّل أي مقرر.",
        "هذه قائمة للمراجعة فقط، ولا تسجّل أي مقرر.",
        "لا تتوفر في بياناتنا مواعيد لهذه المقررات: {list}.",
    ):
        assert phrase in planner

    for literal_translation in (
        "المصدر",
        "المقررات المجدولة",
        "جدولك الحالي",
        "شُعبي الحالية",
        "تسجيلك الحقيقي",
        "نسخ قائمة التسجيل",
        "خيارات الجدول",
        "ابنِ الخيارات",
        "أي شعبة مناسبة",
        "احتفظ بشُعبي المسجّلة",
    ):
        assert literal_translation not in planner
