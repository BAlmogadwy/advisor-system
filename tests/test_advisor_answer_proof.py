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
        ("The last day is Saturday, 22 August 2026.", False),  # no result names the month so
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
