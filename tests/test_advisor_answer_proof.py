"""The check of an answer that the model wrote itself: what it lets through, and what it stops."""

from __future__ import annotations

import json

import pytest

from core.services.advisor_answer_proof import (
    Problem,
    problems,
    rewrite_request,
    weekday_beside,
    with_the_missing_sections,
    with_the_right_sentences,
    without_the_wrong_lines,
)

TIMETABLE = {
    "tool": "my_timetable",
    "ok": True,
    "academic_year": 1448,
    "term": 1,
    "schedule_kind": "REGISTERED",
    "is_expected_plan": False,
    "registered_course_count": 2,
    "registered_credit_hours": 14,
    "meetings": [
        {"day": "SUN", "start": "16:25", "end": "18:05", "course_code": "AI221", "section": "M1"},
        {"day": "WED", "start": "17:40", "end": "19:20", "course_code": "GS104", "section": "M19"},
    ],
    "registrations": [
        {"course_code": "AI221", "section": "M1", "credits": 4},
        {"course_code": "GS104", "section": "M19", "credits": 2},
    ],
}
SECTIONS = {
    "tool": "my_clash_free_sections",
    "ok": True,
    "baseline_kind": "REGISTERED",
    "courses": [
        {
            "course_code": "GS102",
            "sections_on_file": 0,
            "status": "NOT_MATCHING_STUDENT_PROFILE",
            "clash_free": [],
            "clashing": [],
        },
        {
            "course_code": "GSE1",
            "sections_on_file": 4,
            "status": "OK",
            "clash_free": [
                {"section": "M35", "meetings": ["MON 17:40-19:20"]},
                {"section": "M37", "meetings": ["TUE 17:40-19:20"]},
            ],
            "clashing": [],
        },
    ],
}
RECOMMENDED = {
    "tool": "recommend_courses",
    "ok": True,
    "recommendation_count": 2,
    "current_registered_credit_hours": 14,
    "recommendations": [
        {"course_code": "GS102", "credit_hours": 2},
        {"course_code": "GSE1", "credit_hours": 2},
    ],
    "recommendation_policy": {
        "max_recommended_credit_hours": 18,
        "regulatory_max_credit_hours": 19,
    },
}
GRADUATION = {
    "tool": "graduation_progress",
    "ok": True,
    "simulation_completed": True,
    "gpa": 2.55,
    "courses_remaining": 29,
    "credits_remaining_in_plan": 84,
    "credits_earned_registrar": 73,
    "estimated_additional_terms": 7,
    "estimated_terms_including_planning_baseline": 8,
}
ALL = [TIMETABLE, SECTIONS, RECOMMENDED, GRADUATION]
KNOWN = frozenset(
    {"AI221", "GS104", "GS102", "GSE1", "CS112", "AI331", "CS111", "CS211", "MATH101"}
)


def found(answer: str, rows=ALL, question: str = "وش آخذ؟", said: str = "") -> list:
    return problems(
        answer,
        tool_results=rows,
        question=question,
        known_course_codes=KNOWN,
        said_by_student=said,
    )


@pytest.mark.parametrize(
    "answer",
    [
        "الخيار الأنسب لك هو GSE1 (الشعبة M35، الاثنين 17:40-19:20).",
        "الأنسب لك GSE1، الشعبة M35، الاثنين مساءً (من 5:40 إلى 7:20).",
        "The best option is GSE1, section M37, Tuesday 5:40 pm to 7:20 pm.",
        "إضافة GSE1 تجعل مجموع ساعاتك في جدولك 16 ساعة.",
        "في جدولك 14 ساعة، ويبقى لك 5 ساعات إلى الحد الأعلى.",
        "التوصية تذكر GS102، لكن لا توجد له شعبة مدرجة لك في البيانات.",
        "معدلك الحالي 2.55، وهذا يتحسن بالتركيز على مواد هذا الفصل.",
        "ذاكر ساعتين كل يوم، وخذ راحة 10 دقائق بعد كل 50 دقيقة.",
        "أفهم قلقك، وكثير من الطلاب يمرون بهذا. ابدأ بخطوة صغيرة اليوم.",
        "لا أستطيع رؤية لائحة الغياب هنا، راجع عمادة القبول والتسجيل.",
        "الشعب والمقاعد غير مضمونة، تحقق من البوابة.",
    ],
)
def test_a_true_answer_in_free_words_passes(answer):
    assert found(answer) == []


@pytest.mark.parametrize(
    ("answer", "named"),
    [
        # a time that is not on record, or half said
        ("GSE1، الشعبة M35، الاثنين 5:40.", "section, day or time"),
        ("GSE1، الشعبة M35، الاثنين 5:40 صباحًا.", "section, day or time"),
        ("GSE1، الشعبة M35، الثلاثاء 17:40-19:20.", "section, day or time"),
        ("GSE1، الشعبة M99، الاثنين 17:40.", "section, day or time"),
        # totals nobody recorded
        ("إضافة GSE1 تجعل مجموع ساعاتك في جدولك 17 ساعة.", "recorded figure"),
        ("تحتاج 9 فصول إضافية للتخرج.", "recorded figure"),
        # 16 is a true total, and not what this course counts
        ("GSE1 مقرر من 16 ساعة، وهو موصى به.", "do not say this"),
        # the load of this term is a recorded number, and not what remains of the plan
        ("المتبقي لك 14 ساعة للتخرج.", "recorded figure"),
        ("معدلك التراكمي 3.10 وهو جيد.", "grade average"),
        # a course outside all results, and a state that is not true
        ("أنصحك بمادة CS112 هذا الفصل.", "in no function result"),
        ("AI221 موصى به لك هذا الفصل.", "do not say this"),
        # what only the older check of the server's own sentences left out
        ("أنصحك بتسجيل GS102 فهو في خطتك.", "no section on file"),
        ("لا توجد شعبة مدرجة لمقرر GSE1.", "sections are on file"),
        ("تنص اللوائح على أن الغياب يحرم الطالب.", "no rule was looked up"),
        ("GSE1 هو الخيار المتاح والمضمون لك.", "guaranteed"),
        ("وإلا فتثبت على GSE1 فهو المضمون.", "guaranteed"),
        ("آخر يوم للحذف 12 سبتمبر.", "date"),
        ("المقرر غير متاح (fits_this_term: false).", "internal word"),
        ("الحالة NOT_ON_FILE لهذا المقرر.", "internal word"),
        ("GSE1 فيه مقاعد متاحة.", "Seats are not known"),
    ],
)
def test_a_wrong_line_is_stopped_and_named(answer, named):
    wrong = found(f"أهلًا بك.\n{answer}\nبالتوفيق.")
    assert wrong, answer
    assert {problem.line for problem in wrong} == {answer}
    assert any(named in problem.detail for problem in wrong), [p.detail for p in wrong]


def test_a_course_is_not_advised_before_its_sections_were_looked_at():
    advice = "سجّل GSE1 هذا الفصل."
    assert [p.line for p in found(advice, rows=[RECOMMENDED])] == [advice]
    assert found(advice, rows=[RECOMMENDED, SECTIONS]) == []
    # what the student is in already is no advice to register
    assert found("ركز على المواد المسجلة، خاصة AI221.", rows=[RECOMMENDED, TIMETABLE]) == []


def test_a_number_the_student_gave_may_be_repeated():
    assert found("لو كان معدلك 3.10 كما قلت، فأمورك جيدة.") != []
    assert found("لو كان معدلك 3.10 كما قلت، فأمورك جيدة.", said="معدلي 3.10") == []


def test_a_date_of_a_function_result_may_be_said():
    calendar = {
        "tool": "policy_lookup",
        "ok": True,
        "policies": [{"text": "آخر يوم 12-سبتمبر-2026"}],
    }
    assert found("آخر يوم للحذف 12 سبتمبر.", rows=[calendar]) == []
    assert found("آخر يوم للحذف 13 سبتمبر.", rows=[calendar]) != []


def test_a_proven_sentence_does_not_excuse_the_wrong_one_beside_it():
    line = "إضافة GSE1 تجعل مجموع ساعاتك في جدولك 16 ساعة. وموعده الأحد 08:00."
    assert [problem.line for problem in found(line)] == [line]


ADDITION = {
    "tool": "recommend_feasible_course_addition",
    "ok": True,
    "status": "NO_VERIFIED_FASTER_GRADUATION_IN_BOUNDED_SEARCH",
    "baseline_credit_hours": 14,
    "recommended_addition": None,
    "ranked_feasible_additions": [],
    "other_feasible_additions": [
        {
            "course_code": "GSE1",
            "credit_hours": 2,
            "timetable": {
                "clash_free_sections": [
                    {"section": s, "meetings": [{"day": d, "start": "17:40", "end": "19:20"}]}
                    for s, d in (("M35", "MON"), ("M37", "TUE"))
                ]
            },
        }
    ],
}


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("GSE1، الشعبة M35، الاثنين 17:40-19:20.", True),
        ("الأوقات: الاثنين من 17:40 إلى 19:20، أو الثلاثاء من 17:40 إلى 19:20.", True),
        ("GSE1، الشعبة M35، الثلاثاء 17:40-19:20.", False),
        ("GSE1، الشعبة M36، الاثنين 17:40-19:20.", False),
        ("GSE1، الشعبة M35، الاثنين 17:40-19:30.", False),
        ("GSE1 في الجدول المسجل: الشعبة M35، الاثنين 17:40-19:20.", False),
        ("الأوقات: الأربعاء من 17:40 إلى 19:20.", False),
        ("GSE1: الشعبة M35 الاثنين 17:40-19:20 أو الشعبة M37 الثلاثاء 17:40-19:20.", True),
        ("GSE1: الشعبة M35 الثلاثاء 17:40-19:20 أو الشعبة M37 الاثنين 17:40-19:20.", False),
    ],
)
def test_a_class_is_checked_wherever_the_function_puts_it(line, passes):
    wrong = found(f"الأنسب GSE1.\n{line}", rows=[ADDITION, CONTEXT])
    assert {problem.line for problem in wrong} == (set() if passes else {line})


CONTEXT = {
    "tool": "get_student_context",
    "ok": True,
    "student_context": {
        "course_evidence": {
            "passed": ["CS111", "MATH101"],
            "studying": ["AI221"],
            "failed": ["GS102", "CS112"],
        }
    },
}


@pytest.mark.parametrize(
    ("answer", "passes"),
    [
        ("رسبت سابقًا في GS102.", True),
        ("اجتزت CS111 و MATH101.", True),
        ("إذا نجحت في CS112 ينفتح لك غيره.", True),
        ("رسبت سابقًا في CS111.", False),
        ("أنت مسجل في AI221.", True),
        ("أنت مسجل في CS112.", False),
        ("اجتزت CS112 بالفعل.", False),
        ("You passed CS112.", False),
    ],
)
def test_how_a_course_ended_is_checked(answer, passes):
    wrong = found(answer, rows=[CONTEXT])
    assert {problem.line for problem in wrong} == (set() if passes else {answer})


PROGRESS = [
    {
        "tool": "graduation_progress",
        "ok": True,
        "credits_remaining_in_plan": 84,
        "credits_earned_registrar": 73,
        "courses_remaining": 29,
        "planning_baseline_credits": 14,
    },
    {
        "tool": "get_student_context",
        "ok": True,
        "student_context": {
            "student": {"total_earned_credits": 73, "current_registered_credits": 14},
            "course_evidence": {
                "programme_totals": {"total_plan_credit_hours": 157, "remaining_credit_hours": 72}
            },
        },
    },
]


@pytest.mark.parametrize(
    ("answer", "passes"),
    [
        ("حصلت على 73 ساعة من أصل 157 ساعة، مما يعني أن هناك 84 ساعة متبقية لك.", True),
        ("الساعات المتبقية لك لتكملة التخرج: 84 ساعة (وهي تشمل ما ستدرسه لاحقًا).", True),
        ("You have earned 73 credits out of 157 credits, and 84 credits are left.", True),
        ("بقي 84 ساعة (حصلت على 73 ساعة، ويتبقى لك 84 ساعة لتصل إلى 157 ساعة).", True),
        ("أنت مسجل بواقع 14 ساعة، فأنت ضمن الحد المسموح به.", True),
        ("حصلت على 84 ساعة من أصل 157 ساعة، مما يعني أن هناك 73 ساعة متبقية لك.", False),
        ("الساعات المتبقية لك لتكملة التخرج: 72 ساعة.", False),
        ("الساعات المتبقية لك لتكملة التخرج: 80 ساعة.", False),
    ],
)
def test_the_hours_done_and_left_are_read_each_with_its_word(answer, passes):
    wrong = found(answer, rows=PROGRESS, question="كم باقي لي ساعة؟")
    assert {problem.line for problem in wrong} == (set() if passes else {answer})


def test_what_is_said_of_it_in_the_next_sentence_too():
    wrong = found("ابدأ بمادة CS111.\nهي من المواد التي رسبت فيها.", rows=[CONTEXT, TIMETABLE])
    assert "هي من المواد التي رسبت فيها." in {problem.line for problem in wrong}


def test_advice_on_the_line_above_counts():
    wrong = found("الخيار الأفضل لك هو:\nGS102 (ساعتان)")
    assert [problem.line for problem in wrong] == ["GS102 (ساعتان)"]
    assert "no section on file" in wrong[0].detail


@pytest.mark.parametrize(
    ("second", "stopped"),
    [
        ("موعده الاثنين 17:40-19:20.", False),
        ("موعده الاثنين مساءً 5:40.", False),
        ("موعده الأحد 08:00.", True),
        # a time of record, and of another course
        ("موعده الأحد 16:25-18:05.", True),
        ("ذاكر له من 20:00 إلى 21:00.", False),
    ],
)
def test_a_time_belongs_to_the_course_named_above_it(second, stopped):
    wrong = found(f"الأنسب لك GSE1.\n{second}")
    assert [problem.line for problem in wrong] == ([second] if stopped else [])


def test_one_true_absence_does_not_excuse_another_course():
    wrong = found("لا توجد شعبة مدرجة لمقرر GS102.\nلا توجد شعبة مدرجة لمقرر GSE1.")
    assert [problem.line for problem in wrong] == ["لا توجد شعبة مدرجة لمقرر GSE1."]


def test_what_is_wrong_only_below_its_heading_is_found():
    answer = "الجدول المسجل فعليًا:\n- AI221 الشعبة M1\n- GSE1 الشعبة M35"
    wrong = found(answer)
    assert [problem.line for problem in wrong] == ["- GSE1 الشعبة M35"]


def test_a_result_that_failed_proves_nothing():
    failed = {**SECTIONS, "ok": False}
    assert found("GSE1، الشعبة M35، الاثنين 17:40-19:20.", rows=[failed]) != []


def test_an_empty_answer_has_no_lines_to_name():
    assert found("  \n ") == []


def test_the_rewrite_names_each_line_and_its_fault():
    wrong = found("تحتاج 9 فصول إضافية للتخرج.\nمعدلك التراكمي 3.10.")
    text = rewrite_request(wrong)
    assert "9 فصول إضافية" in text
    assert "3.10" in text
    assert "send the whole answer again" in text


CALENDAR = {
    "tool": "policy_lookup",
    "ok": True,
    "policies": [
        {
            "policy_id": "TU.REG.CHANGES_CLOSE",
            "rule": {"add_drop": {"starts": "20-أغسطس-2026", "ends": "22-أغسطس-2026"}},
        }
    ],
}


@pytest.mark.parametrize(
    ("answer", "passes"),
    [
        ("آخر يوم للحذف والإضافة السبت 22 أغسطس 2026.", True),
        ("آخر يوم للحذف والإضافة 22 أغسطس.", True),
        ("The last day is Saturday, 22 August 2026.", True),
        ("The last day is Sunday, 22 August 2026.", False),
        ("آخر يوم للحذف والإضافة الأحد 22 أغسطس 2026.", False),
        ("تبدأ الفترة السبت 20 أغسطس.", False),
        ("آخر يوم للحذف والإضافة 22 أغسطس 2025.", False),
        ("آخر يوم للحذف والإضافة 24 أغسطس.", False),
    ],
)
def test_a_date_and_its_weekday(answer, passes):
    wrong = found(answer, rows=[CALENDAR], question="متى آخر يوم للحذف والإضافة؟")
    assert {problem.line for problem in wrong} == (set() if passes else {answer})


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("22-أغسطس-2026", "السبت 22-أغسطس-2026"),
        ("22 August 2026", "Saturday 22 August 2026"),
        ("السبت 22-أغسطس-2026", "السبت 22-أغسطس-2026"),
        ("15-محرم-1448", "15-محرم-1448"),
        ("31-أبريل-2026", "31-أبريل-2026"),
        ("تنتهي 22-أغسطس-2026", "تنتهي 22-أغسطس-2026"),
    ],
)
def test_a_date_gets_its_weekday(text, shown):
    assert weekday_beside(text) == shown


LIMIT = {
    "tool": "get_student_context",
    "ok": True,
    "student_context": {
        "student": {"current_registered_credits": 14},
        "recommendation_policy": {"regulatory_max_credit_hours": 19},
        "course_evidence": {
            "remaining_requirements": [
                {"course_code": "CS112", "credit_hours": 4},
                {"course_code": "CS211", "credit_hours": 4},
            ]
        },
    },
}


def test_a_course_that_fits_is_not_said_to_exceed_the_limit():
    line = "إضافة CS112 قد تجعلك تتجاوز الحد المسموح."
    assert "stays within the limit" in " ".join(p.detail for p in found(line, rows=[LIMIT]))
    both = "إضافة CS112 و CS211 تجعلك تتجاوز الحد المسموح."
    assert "stays within the limit" not in " ".join(p.detail for p in found(both, rows=[LIMIT]))


def test_only_the_course_that_is_advised_needs_a_look():
    line = "سجّل CS112 الآن، فهي متطلب لمواد مثل CS211."
    wrong = [problem for problem in found(line, rows=[LIMIT]) if problem.courses]
    assert [problem.courses for problem in wrong] == [("CS112",)]


ANSWER = """الأنسب لك GSE1.

**لماذا؟**
- تناسب جدولك ولا تتعارض مع أي محاضرة.

**الموعد:**
- الأحد 08:00

تأكد من المقاعد في البوابة."""


def _wrong(*lines: str) -> list:
    return [Problem(line, "unsupported_academic_fact", "") for line in lines]


def test_a_wrong_line_goes_and_so_does_its_empty_heading():
    left = without_the_wrong_lines(ANSWER, _wrong("- الأحد 08:00"))
    assert left == (
        "الأنسب لك GSE1.\n\n**لماذا؟**\n- تناسب جدولك ولا تتعارض مع أي محاضرة.\n\n"
        "تأكد من المقاعد في البوابة."
    )


@pytest.mark.parametrize(
    "lines",
    [
        ("الأنسب لك GSE1.",),  # the answer to the question
        ("- تناسب جدولك ولا تتعارض مع أي محاضرة.", "- الأحد 08:00", "تأكد من المقاعد في البوابة."),
        ("",),  # the whole answer, not a line of it
    ],
)
def test_an_answer_that_does_not_stand_without_them_is_not_cut(lines):
    assert without_the_wrong_lines(ANSWER, _wrong(*lines)) == ""


def test_what_the_chat_said_before_is_no_evidence():
    line = "Prioritise GS102 next term."
    assert "No function was called" in found(line, rows=[])[0].detail
    assert found("Keep to 13 credits.", rows=[])
    assert found("نعم، العمل مساءً يغير النصيحة. متى تنتهي من عملك؟", rows=[]) == []
    assert found("تقصد GS102؟", rows=[], question="وش رأيك في GS102؟") == []


def test_the_word_record_is_no_advice_to_register():
    assert found("الأعلى أثرًا في السجل: CS112.", rows=[LIMIT]) == []
    assert found("سجلك الأكاديمي فيه CS112.", rows=[LIMIT]) == []
    assert [p.courses for p in found("سجّل CS112.", rows=[LIMIT])] == [("CS112",)]


HELD = {
    "tool": "get_student_context",
    "ok": True,
    "student_context": {
        "student": {"gpa": 2.55, "current_registered_credits": 14},
        "recommendation_policy": {"regulatory_max_credit_hours": 19},
        "course_evidence": {
            "passed": ["CS111"],
            "failed": ["CS112"],
            "studying": ["AI221", "GS104"],
            "registrations": [
                {"course_code": "AI221", "credit_hours": 4},
                {"course_code": "GS104", "credit_hours": 2},
                {"course_code": "CS112", "credit_hours": 4},
            ],
        },
    },
}


@pytest.mark.parametrize(
    ("answer", "wrong_lines"),
    [
        ("Your current load includes:\n* AI221 – 4 credits\n* GS104 – 2 credits", []),
        ("Your registered courses:\n* AI221 – 4 credits\n* CS112 – 4 credits", [2]),
        ("إعادة CS112 تؤثر على معدلك التراكمي 2.55.", []),
        ("إعادة CS112 تؤثر على معدلك التراكمي 3.55.", [0]),
        ("لا تنس CS112.\nأنت مسجل في مقررات أخرى بمجموع 14 ساعة.", []),
        ("طاقتك المتبقية 5 ساعات إضافية.", []),
        ("طاقتك المتبقية 14 ساعة إضافية.", [0]),
        ("الحد 19 ساعة، وتبقى لك مساحة 5 ساعات.", []),
        ("الحد 19 ساعة، وتبقى لك مساحة 9 ساعات.", [0]),
        ("لديك مجال لمادة واحدة (3 ساعات).", []),
        ("أنت مسجل 14 ساعة، ولديك مساحة تصل إلى 5 ساعات (الحد الأعلى 19 ساعة)، والأهم GS104.", []),
        ("أنت مسجل 19 ساعة، ولديك مساحة تصل إلى 5 ساعات (الحد الأعلى 14 ساعة)، والأهم GS104.", [0]),
        ("أنت مسجل 14 ساعة، منها GS104 (4 ساعات).", [0]),
        ("لا يوجد موعد مسجل لمقرر CS112 حاليًا.", []),
        ("أنت غير مسجل في CS112.", []),
        ("لا تقلق، أنت مسجل في CS112.", [0]),
        ("لم ترسب في CS112.", []),
        ("لديك مجال لمادة واحدة (8 ساعات).", [0]),
    ],
)
def test_true_figures_of_the_record_pass_and_wrong_ones_do_not(answer, wrong_lines):
    lines = answer.splitlines()
    assert {p.line for p in found(answer, rows=[HELD])} == {lines[n] for n in wrong_lines}


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("تواصل مع عميد الكلية للحصول على إذن خاص.", False),
        ("You need special permission from the dean.", False),
        ("راجع مرشدك الأكاديمي قبل التسجيل.", True),
        ("المحاضرة مع الأستاذ د. محمد.", False),
        ("Ask Dr. Khalid about it.", False),
        ("اسأل أستاذ المقرر عن الدرجات.", True),
        ("اسأل الأستاذ المشرف عن الدرجات.", True),
        ("معدلك أقل من 50%.", False),
        ("يُحرم من تجاوز غيابه 25%.", True),
    ],
)
def test_people_permissions_and_percentages_come_from_a_result(line, passes):
    rule = {
        "tool": "policy_lookup",
        "ok": True,
        "policies": [{"policy_id": "TU.A.B", "statement_ar": "يحرم إذا تجاوز غيابه ٢٥٪."}],
    }
    wrong = found(line, rows=[rule], question="وش أسوي؟")
    assert {problem.line for problem in wrong} == (set() if passes else {line})


def test_a_permission_that_a_rule_names_may_be_told():
    rule = {
        "tool": "policy_lookup",
        "ok": True,
        "policies": [
            {"policy_id": "TU.A.B", "statement_ar": "لا يزاد الحد إلا بموافقة عميد الكلية."}
        ],
    }
    assert found("تحتاج موافقة عميد الكلية.", rows=[rule], question="كيف أزيد؟") == []


LOCKED = {
    "tool": "why_course_locked",
    "ok": True,
    "course_code": "AI331",
    "status": "PREREQUISITE_BLOCKED",
    "prerequisites_satisfied": False,
    "blocked_by": [{"kind": "MISSING_COURSE", "code": "AI221", "own_status": "studying"}],
}
RECOMMENDED_TOO_EARLY = {
    "tool": "get_student_context",
    "ok": True,
    "student_context": {
        "course_evidence": {"passed": ["CS111"], "studying": ["AI221"], "failed": []},
        "recommendations": [
            {"course_code": "AI331", "prerequisites": ["AI221"]},
            {"course_code": "CS112", "prerequisites": ["CS111"]},
        ],
    },
}
AI331_SECTIONS = {
    "tool": "my_clash_free_sections",
    "ok": True,
    "courses": [
        {"course_code": c, "sections_on_file": 2, "status": "OK"} for c in ("AI331", "CS112")
    ],
}


@pytest.mark.parametrize("evidence", [LOCKED, RECOMMENDED_TOO_EARLY])
def test_a_course_whose_requirements_are_not_passed_is_not_advised_for_now(evidence):
    rows = [evidence, AI331_SECTIONS]
    line = "بما أن لديك مجالًا لمادة واحدة، فالخيار الأفضل هو AI331."
    assert "AI331 is not open" in " ".join(problem.detail for problem in found(line, rows=rows))
    assert found("الأفضل أن تأخذ AI331 في الفصل القادم بعد نجاحك في AI221.", rows=rows) == []


def test_a_course_whose_requirements_are_passed_may_be_advised():
    assert found("الخيار الأفضل هو CS112.", rows=[RECOMMENDED_TOO_EARLY, AI331_SECTIONS]) == []


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("هل تريد أن أبدأ بإجراءات إضافة المادة؟", False),
        ("سأقوم بتسجيل المادة لك.", False),
        ("Shall I register it for you?", False),
        ("هل تريد أن أقارن لك بين المادتين؟", True),
        ("سجّلها بنفسك في البوابة.", True),
    ],
)
def test_it_does_not_offer_what_it_cannot_do(line, passes):
    wrong = found(line, rows=[TIMETABLE])
    assert {problem.line for problem in wrong} == (set() if passes else {line})


def test_a_line_that_names_the_course_is_not_cut_from_under_the_rest():
    answer = "وجدت لك مقررًا يناسب جدولك.\n- GS102 (ساعتان)\n**لماذا؟**\n- هذا المقرر من خطتك."
    assert without_the_wrong_lines(answer, _wrong("- GS102 (ساعتان)")) == ""


@pytest.mark.parametrize("arabic", [True, False])
def test_the_server_adds_the_missing_fact_in_words_that_pass(arabic):
    advice = "الخيار الأفضل لك هو GS102." if arabic else "The best option for you is GS102."
    wrong = found(advice)
    assert [problem.without_a_section for problem in wrong] == [("GS102",)]
    mended = with_the_missing_sections(advice, ["GS102"], arabic=arabic)
    assert mended.startswith(advice) and found(mended) == []


ELECTIVE = {
    "tool": "why_course_locked",
    "ok": True,
    "course_code": "AI463",
    "status": "EXPECTED_PLAN_ONLY",
    "prerequisites_satisfied": None,
    "elective_courses": [
        {
            "elective": "AI1",
            "courses": [
                {"code": "AI463", "status": "not_taken", "missing_prerequisites": ["CS372"]}
            ],
        }
    ],
}


def test_an_elective_that_lacks_a_requirement_is_not_advised_for_now():
    rows = [ELECTIVE, AI331_SECTIONS]
    wrong = found("اختر مادة استرجاع المعلومات (AI463).", rows=rows)
    assert "AI463 is not open to this student in this term: CS372" in " ".join(
        problem.detail for problem in wrong
    )
    taken = json.loads(json.dumps(ELECTIVE))
    taken["elective_courses"][0]["courses"][0]["status"] = "studying"
    assert "not open" not in " ".join(
        problem.detail for problem in found("اختر مادة AI463.", rows=[taken, AI331_SECTIONS])
    )


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("الشعبة M35 لا تتعارض مع جدولك.", True),
        ("الشعبة M7 لا تتعارض مع جدولك.", False),  # a section of another course
        ("وشعبة GSE1 هي M35 ولا تتعارض مع AI221.", True),
    ],
)
def test_a_section_without_a_time_belongs_to_its_course(line, passes):
    wrong = found(f"الأنسب GSE1.\n{line}")
    assert {problem.line for problem in wrong} == (set() if passes else {line})


@pytest.mark.parametrize(
    "line", ["موعدها لا يتعارض مع جدولك.", "تناسب جدولك.", "It does not clash with your classes."]
)
def test_a_course_without_a_section_is_not_said_to_fit(line):
    answer = f"لا توجد شعبة مدرجة لمقرر GS102.\n{line}"
    assert {problem.line for problem in found(answer)} == {line}
    assert found(f"الأنسب GSE1.\n{line}") == []


ADDITIONS = {
    "tool": "recommend_feasible_course_addition",
    "ok": True,
    "planning_term": "1448/1",
    "ranked_feasible_additions": [{"course_code": "GSE1", "credit_hours": 2}],
}


def test_nothing_can_be_added_is_said_only_when_it_is_so():
    line = "لا يوجد حاليًا أي مقرر متاح يمكن إضافته لجدولك."
    assert [problem.needs for problem in found(line, rows=[TIMETABLE])] == [
        "recommend_feasible_course_addition"
    ]
    assert "GSE1 can be added" in found(line, rows=[TIMETABLE, ADDITIONS])[0].detail
    none = {**ADDITIONS, "ranked_feasible_additions": []}
    assert found(line, rows=[TIMETABLE, none]) == []
    assert found("لا يوجد مقرر يمكن إضافته ويسرّع تخرجك.", rows=[TIMETABLE, ADDITIONS]) == []
    one = "بخصوص GS102، لا يوجد جدول زمني مسجل لهذا المقرر، فتأكد منه قبل إضافته."
    assert found(one, rows=[TIMETABLE, SECTIONS, ADDITIONS]) == []


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("الفصل القادم (1448/2) يبدأ لاحقًا.", True),
        ("الفصل القادم (1449/1) يبدأ لاحقًا.", False),
        ("هذا الفصل 1448/1.", True),
        ("في الفصل 1451/2 تتخرج.", False),
        ("The next term is ١٤٤٨/٢.", True),
    ],
)
def test_a_term_is_on_record_or_the_next_one(line, passes):
    wrong = found(line, rows=[TIMETABLE])
    assert {problem.line for problem in wrong} == (set() if passes else {line})


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("لديك مساحة لساعتين فقط.", False),
        ("لديك مساحة 5 ساعات.", True),
        ("GSE1 (ساعتان).", True),
        ("راجع الدرس قبل ساعتين من المحاضرة.", True),
    ],
)
def test_two_hours_in_one_word_are_a_figure(line, passes):
    load = {**TIMETABLE, "max_credit_hours": 19}
    wrong = found(line, rows=[load, ADDITIONS])
    assert {problem.line for problem in wrong} == (set() if passes else {line})


def test_each_course_without_a_section_is_told_apart():
    rows = [
        {
            **SECTIONS,
            "courses": [*SECTIONS["courses"], {**SECTIONS["courses"][0], "course_code": "FE2"}],
        }
    ]
    first = "أهم ما يمكنك إضافته هو GS102."
    wrong = found(f"{first}\nأما FE2 فلا توجد له شعبة.", rows=rows)
    assert [(problem.line, problem.without_a_section) for problem in wrong] == [(first, ("GS102",))]
    assert found(f"{first}\nلكن القسم غير مسجل حاليًا في النظام.", rows=rows) == []


def test_a_list_with_a_colon_after_the_code_is_read():
    assert found("- AI221: برمجة (4 ساعات) - المسمى M1", rows=[TIMETABLE]) == []
    assert found("- AI221: برمجة (4 ساعات) - المسمى M9", rows=[TIMETABLE])


def test_the_limit_beside_the_room_is_not_the_room():
    rows = [{**TIMETABLE, "max_credit_hours": 19}]
    assert found("لديك مساحة إضافية (حتى 19 ساعة كحد أقصى).", rows=rows) == []
    assert found("لديك مساحة إضافية (حتى 21 ساعة كحد أقصى).", rows=rows)


HOURS = {
    "tool": "get_student_context",
    "ok": True,
    "student": {"total_earned_credits": 73, "current_registered_credits": 14},
    "programme_totals": {
        "total_plan_credit_hours": 157,
        "remaining_credit_hours_after_the_courses_of_this_term": 72,
        "remaining_course_count_after_the_courses_of_this_term": 24,
    },
    "policy": {"regulatory_min_credit_hours": 12, "regulatory_max_credit_hours": 19},
}


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("يسمح لك هذا الفصل بالتسجيل حتى 19 ساعة، ولديك مساحة لـ 5 ساعات.", True),
        ("يسمح لك هذا الفصل بالتسجيل حتى 21 ساعة، ولديك مساحة لـ 5 ساعات.", False),
        ("إضافة GSE1 تعني أن يصبح إجمالي ساعاتك 16 ساعة.", True),
        ("إضافة GSE1 تعني أن يصبح إجمالي ساعاتك 18 ساعة.", False),
        ("أنت مسجل 14 ساعة (وهي الحد الأدنى المسموح به).", False),
        ("الحد الأدنى 12 ساعة.", True),
        ("بعد ساعات الفصل الحالي، يتبقى لك 72 ساعة.", True),
        ("بعد ساعات الفصل الحالي، يتبقى لك 70 ساعة.", False),
        ("يتبقى لك 72 ساعة.", False),  # it leaves out the courses of this term, and has to say so
    ],
)
def test_each_figure_of_hours_is_what_its_words_say(line, passes):
    wrong = found(line, rows=[HOURS, ADDITIONS])
    assert {problem.line for problem in wrong} == (set() if passes else {line})


def test_a_count_of_courses_goes_with_the_line_above_it():
    above = "بعد ساعات الفصل الحالي يتبقى لك:"
    assert found(f"{above}\n- 24 مقرر متبقي", rows=[HOURS]) == []
    assert found(f"{above}\n- 23 مقرر متبقي", rows=[HOURS])


def test_a_wrong_line_keeps_its_right_sentences():
    line = "2. يناسب جدولك. وهو مضمون لك. وله شعبتان."
    answer = f"الأنسب GSE1.\n{line}"
    kept = with_the_right_sentences(answer, _wrong(line), lambda part: "مضمون" not in part)
    assert kept == "الأنسب GSE1.\n2. يناسب جدولك. وله شعبتان."
    # Without its first sentence a line may say something else, so then it goes as a whole.
    assert (
        with_the_right_sentences(answer, _wrong(line), lambda part: "يناسب" not in part) == answer
    )


ADD_DROP = {
    "tool": "policy_lookup",
    "ok": True,
    "today": "السبت 26-ديسمبر-2026",
    "direct_policy_evidence": [
        {"rule": {"add_drop": {"starts": "الخميس 20-أغسطس-2026", "ends": "السبت 22-أغسطس-2026"}}}
    ],
}


@pytest.mark.parametrize(
    ("answer", "today", "passes"),
    [
        ("آخر يوم للحذف والإضافة هو السبت 22 أغسطس 2026.", "1-أغسطس-2026", True),
        ("آخر يوم للحذف والإضافة هو الخميس 20 أغسطس 2026.", "1-أغسطس-2026", False),  # the first
        ("يبدأ الحذف 20 أغسطس وينتهي 22 أغسطس.", "1-أغسطس-2026", True),
        ("آخر يوم للحذف والإضافة هو السبت 22 أغسطس 2026.", "26-ديسمبر-2026", False),  # gone by
        ("آخر يوم للحذف والإضافة كان السبت 22 أغسطس 2026، وقد انتهى.", "26-ديسمبر-2026", True),
        ("The last day to add or drop was 22 August 2026.", "26-ديسمبر-2026", True),
        ("The last day to add or drop is 22 August 2026.", "26-ديسمبر-2026", False),
    ],
)
def test_a_deadline_is_the_last_day_and_is_said_to_have_passed(answer, today, passes):
    rows = [{**ADD_DROP, "today": today}]
    if "August" in answer:
        rows.append({"tool": "calendar", "ok": True, "text": "22 August 2026"})
    wrong = found(answer, rows=rows)
    assert {problem.line for problem in wrong} == (set() if passes else {answer})


def test_a_numbered_list_has_no_gap_after_a_line_went():
    answer = "الأنسب GSE1.\n1. مضمون.\n2. يناسب جدولك.\n3. من خطتك."
    left = without_the_wrong_lines(answer, _wrong("1. مضمون."))
    assert left == "الأنسب GSE1.\n1. يناسب جدولك.\n2. من خطتك."


def test_a_course_is_not_said_to_be_studied_now_when_it_is_not():
    line = "CS211 is currently studying, but not passed."
    assert (
        "CS211" in found(line, rows=[RECOMMENDED_TOO_EARLY, {**ADDITIONS, "x": "CS211"}])[0].detail
    )


@pytest.mark.parametrize(
    "line",
    [
        "جدولك الحالي لا يسبب لك تأخيرًا في التخرج.",
        "أنت تسير لتتخرج في الوقت المحدد.",
        "Your timetable does not delay your graduation.",
    ],
)
def test_a_word_on_delay_needs_the_way_to_graduation(line):
    assert "graduation_progress" in [problem.needs for problem in found(line, rows=[TIMETABLE])]
    graduation = {"tool": "graduation_progress", "ok": True, "terms_remaining": 5}
    known = found(line, rows=[TIMETABLE, graduation])
    assert not any("delays the graduation" in problem.detail for problem in known)
    assert found("هل تريد أن أفحص إن كان جدولك يؤخر تخرجك؟", rows=[TIMETABLE]) == []


def test_sentences_of_a_real_answer_that_are_all_true():
    rows = [{**TIMETABLE, "max_credit_hours": 19, "registered_course_count": 6}, HOURS, ADDITIONS]
    for line in (
        "لديك 14 ساعة مسجلة (6 مقررات)، ويسمح لك بالتسجيل حتى 19 ساعة، فلديك مساحة لـ 5 ساعات.",
        "مقرر GSE1 (ساعتان) يناسب هذه المساحة تمامًا.",
        "إضافة مقرر GSE1 بـ 2 ساعة تعني أن يصبح إجمالي ساعاتك 16 ساعة.",
    ):
        assert found(line, rows=rows) == [], line
    assert found("مقرر GSE1 (3 ساعات) يناسب هذه المساحة تمامًا.", rows=rows)


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("باقي لك 90 ساعة.", False),
        ("You have 90 credit hours remaining.", False),
        ("You have 84 credit hours remaining.", True),
        ("اجتزت 120 ساعة.", False),
        ("اجتزت 73 ساعة.", True),
        ("إذا أنهيت 90 ساعة يمكنك التقدم للتدريب.", True),
        ("باقي لك 3 مقررات فقط.", False),
    ],
)
def test_hours_done_and_left_against_the_student_record_alone(line, passes):
    """`check_answer` does not read the student's context, so the figures are judged here."""
    wrong = found(line, rows=[HOURS])
    assert {problem.line for problem in wrong} == (set() if passes else {line})


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("محاضرة AI221 يوم الأحد الساعة 8 صباحًا.", False),
        ("Your AI221 class is on Sunday at 8 am.", False),
        ("Your average is 4.75 out of 5.", False),
        ("معدلك 5 من 5.", False),
        ("معدلك 2.55 من 5.00.", True),
        ("لو رفعت معدلك إلى 3.00 يتحسن وضعك.", True),
        ("آخر موعد 2026-09-30.", False),
        ("آخر موعد 15/3/1448.", False),
        ("راجع الأستاذ المسؤول.", True),
        ("كلم دكتور الرياضيات.", True),
        ("كلم الدكتور الحربي.", False),  # a name that is in no result
    ],
)
def test_times_averages_dates_and_people_in_other_forms(line, passes):
    rows = [TIMETABLE, {"tool": "get_student_context", "ok": True, "student": {"gpa": 2.55}}]
    wrong = found(line, rows=rows)
    assert {problem.line for problem in wrong} == (set() if passes else {line})


@pytest.mark.parametrize("rows", [[], [TIMETABLE, HOURS]])
def test_advice_on_how_to_study_is_no_claim_about_the_record(rows):
    line = "خصص 3 ساعات يوميا للمذاكرة وخذ استراحة."
    assert found(line, rows=rows, question="كيف أذاكر؟") == []
    assert found("بقي لك 3 ساعات يوميا وتتخرج.", rows=[HOURS])


AI342 = {
    "tool": "course_prerequisites",
    "ok": True,
    "course_code": "AI342",
    "per_program": [{"program": "AI", "prerequisites": ["MATH243"]}],
}


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("AI221 متطلب سابق لمواد مهمة مثل AI331.", True),
        ("AI221 متطلب سابق لمواد مهمة مثل AI331 و AI342.", False),
        ("لن تستطيع تسجيل AI342 في الفصول القادمة إلا بعد نجاحك في AI221.", False),
        ("لن تستطيع تسجيل AI331 في الفصول القادمة إلا بعد نجاحك في AI221.", True),
        ("AI221 is a prerequisite for AI342.", False),
        ("MATH243 is a prerequisite for AI342.", True),
        ("AI342 requires MATH243.", True),
        ("AI342 is not open until you pass MATH243.", True),
        ("AI342 is not open until you pass AI221.", False),
        ("AI342 لا يفتح إلا بعد نجاحك في MATH243.", True),
        ("AI342 لا يتطلب AI221.", True),
        ("AI221 isn't a prerequisite for AI342.", True),
        ("AI342 doesn't require AI221.", True),
        ("AI221 is not one of the prerequisites of AI342.", True),
        ("MATH243 isn't a prerequisite for AI342.", False),
        ("لتسجيل AI342 يجب أن تكون قد نجحت في MATH243.", True),
        ("لتسجيل AI342 يجب أن تكون قد نجحت في AI221.", False),
        ("To take AI342 you must have passed MATH243.", True),
        ("AI342 لا يتطلب MATH243.", False),
        ("AI221 is not required for AI342.", True),
        ("MATH243 is not required for AI342.", False),
        ("متطلب AI342 هو MATH243.", True),
        ("المتطلب السابق الوحيد لمقرر AI342 هو MATH243 فقط، وليس AI221.", True),
        ("المتطلب السابق الوحيد لمقرر AI342 هو AI221 فقط، وليس MATH243.", False),
        ("متطلب AI342 هو AI221.", False),
        ("المتطلب السابق لـ AI342 هو AI221.", False),
        ("The prerequisite for AI342 is AI221.", False),
        ("The prerequisite for AI342 is MATH243.", True),
        ("مواد مثل AI342 تتطلب وقتًا للمذاكرة، ومعها AI221 في الأسبوع نفسه.", True),
        ("AI331 clears a mandatory requirement, as AI342 does.", True),
    ],
)
def test_which_course_opens_which(line, passes):
    wrong = found(line, rows=[LOCKED, AI342])
    assert {problem.line for problem in wrong} == (set() if passes else {line})


def test_the_course_that_opens_may_stand_in_the_heading():
    lines = "**1. البرمجة (AI221)**\n- وهي متطلب سابق لمواد مثل AI342."
    wrong = found(lines, rows=[LOCKED, AI342])
    assert [problem.detail for problem in wrong] == ["AI342 needs MATH243, not AI221."]
    # Not on record: the server looks it up, and then it is known.
    unknown = found(lines, rows=[LOCKED, {"tool": "x", "ok": True, "course_code": "AI342"}])
    assert ("AI342",) in [problem.prerequisites_of for problem in unknown]


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("هناك تداخلان في مواعيد المحاضرات.", False),
        ("There are two clashes in your timetable.", False),
        ("لا يوجد تعارض في جدولك.", True),
        ("إذا كان هناك تعارض في جدولك فراجع المرشد.", True),
        ("قد يكون هناك تعارض في جدولك لو أضفت مادة.", True),
        ("المحاضرات متقاربة يوم الأحد.", True),
        ("هناك تعارض مع محاضراتك الحالية.", True),
        ("يوجد تعارض مع جدولك في كل الشعب المتاحة.", True),
        ("All its sections have a clash with your timetable.", True),
        ("إذا كان هناك تعارض في جدولك فقد تم تسجيلك في المقرر البديل.", False),
    ],
)
def test_a_clash_of_the_registered_timetable_is_a_real_one(line, passes):
    apart = [dict(row, day="SUN") for row in TIMETABLE["meetings"]]
    apart[1] |= {"start": "18:10", "end": "19:20"}  # five minutes later
    wrong = found(line, rows=[{**TIMETABLE, "meetings": apart}])
    if passes and "تعارض مع" in line or "clash with" in line:
        # `check_answer` wants the course named; this rule has nothing against it.
        assert "no clash" not in str(wrong)
        return
    assert {problem.line for problem in wrong} == (set() if passes else {line})
    # Without the times of a class nobody can tell.
    apart_without = [{**apart[0], "start": None}, apart[1]]
    assert "no clash" not in str(found(line, rows=[{**TIMETABLE, "meetings": apart_without}]))
    # Two that do meet at one time may be told of.
    apart[1]["start"] = "17:40"
    assert "no clash" not in str(found(line, rows=[{**TIMETABLE, "meetings": apart}]))


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("نحن الآن في الفصل الثاني (1448/1).", False),
        ("نحن الآن في الفصل الأول (1448/1).", True),
        ("جدولك للفصل الدراسي الأول ١٤٤٨/١.", True),
        ("We are in the second semester (1448/1).", False),
        ("الفصل الأول والفصل الثاني (1448/1 و1448/2).", True),
    ],
)
def test_the_name_of_a_term_agrees_with_its_number(line, passes):
    assert ("not its number" in str(found(line, rows=[TIMETABLE]))) is not passes


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("فترة الحذف من 1-ديسمبر-2026 وتنتهي 31-ديسمبر-2026.", True),
        ("بدأت الفترة 1-ديسمبر-2026، وآخر موعد 31-ديسمبر-2026.", True),
        ("آخر يوم 1-ديسمبر-2026.", False),
        ("1-ديسمبر-2026 هو آخر موعد للحذف، سارع بالحذف.", False),
    ],
)
def test_a_period_that_is_open_has_not_passed(line, passes):
    rows = [
        {
            "tool": "policy_lookup",
            "ok": True,
            "today": "السبت 26-ديسمبر-2026",
            "matches": [{"starts": "1-ديسمبر-2026", "ends": "31-ديسمبر-2026"}],
        }
    ]
    assert (found(line, rows=rows) == []) is passes


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("كان آخر موعد للاعتذار الأربعاء 17 جمادى الأولى 1448هـ (28 أكتوبر 2026).", True),
        ("كان آخر موعد للاعتذار الخميس 17 جمادى الأولى 1448هـ (28 أكتوبر 2026).", False),
        ("العمادة هي الجهة المخولة بقبول طلبك بعد الموعد.", False),
        ("هم المخولون بقبول طلبك بعد انتهاء الموعد.", False),
        ("يحتاج الأمر لتدخل يدوي من العمادة.", False),
        ("البوابة هي الوحيدة المخولة بالتسجيل.", True),
    ],
)
def test_a_deadline_gone_by_and_what_is_made_up_about_it(line, passes):
    rows = [
        {
            "tool": "policy_lookup",
            "ok": True,
            "today": "السبت 26-ديسمبر-2026",
            "matches": [
                {
                    "title_ar": "تقديم طلب الاعتذار عن الفصل الدراسي",
                    "deadline": {
                        "hijri": "17-جمادى الأولى-1448",
                        "gregorian": "الأربعاء 28-أكتوبر-2026",
                    },
                }
            ],
        }
    ]
    assert (found(line, rows=rows) == []) is passes


def test_what_has_to_be_passed_is_not_what_was_passed():
    """«يجب أن تكون قد نجحت في»: the answer to «what do I need before it?» was cut out."""
    lines = "**AI342** له شرط:\n1. يجب أن تكون قد نجحت في MATH243."
    assert found(lines, rows=[LOCKED, AI342]) == []
    wrong = found(lines.replace("MATH243", "AI221"), rows=[LOCKED, AI342])
    assert ["AI221" in problem.detail for problem in wrong] == [True]


def test_the_name_of_a_programme_is_no_course():
    line = "أنت في تخصص أمن المعلومات (CYP2)."
    assert found(line, rows=[TIMETABLE]) == []


PROJECT = {
    "tool": "course_prerequisites",
    "ok": True,
    "course_code": "AI490",
    "per_program": [{"program": "AI", "prerequisites": ["100(HOURS)"], "credit_hours": 2}],
}


def test_a_condition_that_is_not_on_record_is_looked_up():
    """The adviser told a student that 60 hours were enough for a project that needs 100."""
    lines = (
        "مشروع التخرج هو **AI490**، وله شرطان:\n"
        "1. يجب أن تكون قد أتممت **60 ساعة معتمدة** على الأقل.\n"
        "2. يجب ألا يقل معدلك التراكمي عن **2.00**."
    )
    course = {"tool": "lookup_course", "ok": True, "courses": [{"course_code": "AI490"}]}
    size = {"tool": "x", "ok": True, "course_code": "GSE1", "credit_hours": 2}
    wrong = found(lines, rows=[HOURS, course, size])
    assert {problem.line for problem in wrong} == set(lines.splitlines()[1:])
    assert ("AI490",) in [problem.prerequisites_of for problem in wrong]
    # Then the requirement is on record: the model is told of it, and may say it.
    known = [HOURS, course, PROJECT]
    assert "AI490 needs 100 credit hours." in str(found(lines, rows=known))
    right = "مشروع التخرج هو **AI490**.\nيجب أن تكون قد أتممت 100 ساعة معتمدة على الأقل."
    assert found(right, rows=known) == []


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("راجع المرشد.", True),
        ("قدّم طلبك قبل الموعد.", True),
        ("محاضر المقرر د. الحربي.", False),
    ],
)
def test_the_end_of_a_sentence_is_no_doctor(line, passes):
    assert (found(line, rows=[TIMETABLE]) == []) is passes


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("لا يشترط اجتياز AI221 لتسجيل AI342.", True),
        ("لا يشترط اجتياز MATH243 لتسجيل AI342.", False),
        ("AI342 لا يتطلب اجتياز AI221.", True),
        ("You don't have to pass AI221 before taking AI342.", True),
        ("You don't need to pass MATH243 before AI342.", False),
        ("يجب أن تنجح في MATH243 حتى يفتح لك AI342.", True),
        ("يجب أن تنجح في AI221 حتى يفتح لك AI342.", False),
        ("يجب أن تكون مذاكرتك 3 ساعات يوميا.", True),
        ("You should finish 2 hours of study a day.", True),
        ("لازم تنهي MATH243 أيضا.", True),
        ("يجب أن تنجح فيها وفي MATH243 لتتخرج.", True),
        ("قبلها يجب أن تجتاز MATH243.", False),
    ],
)
def test_a_condition_is_told_from_advice_and_from_what_is_not_needed(line, passes):
    """The line above names AI331, which MATH243 does not open."""
    rows = [
        LOCKED,
        AI342,
        {**AI342, "course_code": "AI331", "per_program": [{"prerequisites": []}]},
    ]
    wrong = [
        problem
        for problem in found(f"مقررك التالي AI331.\n{line}", rows=rows)
        if problem.line == line and "advised without" not in problem.detail
    ]
    assert (wrong == []) is passes


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        (
            "The period was from Thursday, August 20 to Saturday, August 22, and it has passed.",
            True,
        ),
        ("The last day was 22 August 2026.", True),
        ("The last day was 24 August 2026.", False),
        ("The last day was Friday, August 22.", False),
    ],
)
def test_an_english_date_is_the_arabic_one_on_record(line, passes):
    rows = [{**ADD_DROP, "today": "السبت 26-ديسمبر-2026"}]
    assert (found(line, rows=rows) == []) is passes


def test_the_best_choices_may_head_a_list():
    lines = "إليك أفضل الخيارات لإعادة المواد:\n1. **GSE1** - **الخيار الأفضل**:"
    assert found(lines, rows=[SECTIONS]) == []


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("- 16:25 - 18:05 | البرمجة (AI221)", True),
        ("- 16:25 - 18:05 | البرمجة (GS104)", False),
        ("- 08:00 - 09:15 | البرمجة (AI221)", False),
    ],
)
def test_a_time_may_stand_before_its_course(line, passes):
    lines = f"**الأربعاء**\n- 17:40 - 19:20 | القيم (GS104)\n\n**الأحد**\n{line}"
    assert {problem.line for problem in found(lines, rows=[TIMETABLE])} == (
        set() if passes else {line}
    )


BARRED_RULE = {
    "tool": "policy_lookup",
    "ok": True,
    "policies": [
        {
            "policy_id": "TU.ATTENDANCE.DEPRIVATION_THRESHOLD",
            "statement_ar": "يحرم الطالب من الاستمرار في المقرر أو دخول الاختبار إذا تجاوز غيابه 25% من المحاضرات.",
        }
    ],
}


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("غالباً ما تكون الاختبارات النهائية في آخر أسبوعين من الفصل.", False),
        ("عادةً ما يكون التسجيل في بداية الفصل.", False),
        ("Final exams are usually in the last two weeks of the term.", False),
        ("التدريب عادة ما يُسجل في الصيف قبل التخرج.", False),
        ("Sections typically have morning classes.", False),
        ("يحق لك إعادة المقرر.", True),
        ("راجع زيادة ساعات المذاكرة، فالمذاكرة اليومية غالبا أفضل من التأجيل.", True),
        ("Studying after a full shift usually leads to burnout.", True),
        ("It is normally fine to feel nervous before exams.", True),
        ("غالباً القلق قبل الاختبار طبيعي.", True),
        ("عادةً مراجعة المقرر أول بأول تريحك.", True),
        ("إذا تجاوز غيابك 25% تُحرم من الاختبار فقط، ولا يعني ذلك رسوباً في المادة.", False),
        ("Being barred does not mean that you fail the course.", False),
        ("الحل لمن حُرم هو تقدير غير مكتمل (IC).", False),
        ("إذا تجاوز غيابك 25% تُحرم من الاستمرار في المقرر أو دخول الاختبار.", True),
        ("وزن درجة المحروم لا يختلف عن الراسب.", True),
        ("موعد التحويل الرسمي قد انتهى بالفعل.", False),
        ("The transfer period is over.", False),
        ("إذا انتهت فترة التحويل فانتظر الفصل القادم.", True),
        ("مواعيد التحويل في التقويم الأكاديمي، وليست مسجلة هنا.", True),
    ],
)
def test_general_knowledge_is_not_told_as_the_rule_of_this_university(line, passes):
    assert {problem.line for problem in found(line, rows=[BARRED_RULE])} == (
        set() if passes else {line}
    )


def test_a_period_with_its_dates_on_record_may_be_over():
    line = "فترة الحذف والإضافة انتهت، وآخر يوم فيها كان 22 أغسطس."
    assert found(line, rows=[{**ADD_DROP, "today": "السبت 26-ديسمبر-2026"}]) == []


def test_general_knowledge_is_stopped_without_any_result_too():
    line = "غالباً ما تكون الاختبارات النهائية في آخر أسبوعين من الفصل."
    assert {problem.line for problem in found(line, rows=[])} == {line}


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        ("لأنك لم تجتز MATH101.", False),
        ("You have not passed MATH101 yet.", False),
        ("لأنك لم تجتز CS112.", True),
        ("إذا لم تجتز MATH101 فلا تستعجل.", True),
    ],
)
def test_a_passed_course_is_not_told_as_missing(line, passes):
    record = {
        "tool": "get_student_context",
        "ok": True,
        "courses": {"passed": ["MATH101"], "failed": ["CS112"], "studying": ["AI221"]},
    }
    assert {problem.line for problem in found(line, rows=[record])} == (set() if passes else {line})
