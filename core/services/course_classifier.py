import math
from typing import TypedDict

from core.services.student_helpers import normalize_code as global_normalize_code

PASSING_LETTER_GRADES = frozenset(
    {
        "A",
        "A+",
        "B",
        "B+",
        "C",
        "C+",
        "D",
        "D+",
        "NP",
        "\u0623",
        "\u0623+",
        "\u0628",
        "\u0628+",
        "\u062c",
        "\u062c+",
        "\u062f",
        "\u062f+",
        "\u0646\u062f",
    }
)
FAILING_LETTER_GRADES = frozenset(
    {
        "F",
        "FAIL",
        "FAILED",
        "DN",
        "NF",
        "\u062d",
        "\u0647\u062f",
        "\u0647",
    }
)
# The course is not finished: it goes on (IP), or a part of it is still missing (IC).
UNFINISHED_LETTER_GRADES = frozenset({"IP", "IC", "\u0645", "\u0644"})
NON_OUTCOME_LETTER_GRADES = UNFINISHED_LETTER_GRADES | {"W", "\u0639"}
# The registrar's "exempt" (E, and its Arabic form in the portal): the requirement is met
# without the course being sat. Owner, 2026-11-28: E means exempt. The registrar counts these
# hours as earned: of the 22 students with an E who have earned hours posted, 21 have exactly
# the E courses' plan hours on top of what they passed (the others are first-years with
# nothing posted yet). So it is settled like a transfer (TRS): the row is met.
EXEMPT_LETTER_GRADES = frozenset({"E", "\u0639\u0641"})
# Met without the course being sat: an exemption, or a transfer.
UNSAT_LETTER_GRADES = EXEMPT_LETTER_GRADES | {"TRS"}
RECOGNISED_LETTER_GRADES = (
    PASSING_LETTER_GRADES | FAILING_LETTER_GRADES | NON_OUTCOME_LETTER_GRADES | UNSAT_LETTER_GRADES
)
PASS_MARK = 60


class CourseResult(TypedDict):
    outcome: str | None
    grade: str
    mark: float | None
    has_snapshot: bool


def parse_course_result(course: dict) -> CourseResult:
    """Return the explicit academic result carried by one study-plan row.

    The letter and the mark may be of two different times. Of a course taken again the portal
    shows the new letter first, and beside it the mark of the time before until the new one is
    posted. So a passing letter is a pass, and a mark that cannot be its own is left out. (With
    the results of 1448/1, 50 courses of 47 students stood so, with marks from 0 to 53.) A course
    that is not finished has no result yet: its mark is the one so far, or an old one.

    A transfer or an exemption is met whatever its mark. Beside a failing letter, a withdrawal or no
    letter at all the mark is the stronger evidence, because the portal has historically returned
    combinations such as ``F`` with a passing numeric mark. A wholly blank result is not a new
    snapshot, so callers can preserve the last known pair. Unknown nonblank values fail closed
    instead of silently demoting a course or splicing fields from two different attempts.
    """
    raw_grade = str(course.get("letter") or "").strip().upper().replace("\u0640", "")
    raw = course.get("marks")
    raw_mark = "" if raw is None else str(raw).strip()  # 0 is a mark, on file as on the page

    blank_tokens = {"", "-", "--", "\u2014", "N/A"}
    grade = "" if raw_grade in blank_tokens else raw_grade
    if grade and grade not in RECOGNISED_LETTER_GRADES:
        raise ValueError(f"Unrecognised course grade: {raw_grade!r}")

    mark: float | None = None
    has_mark = raw_mark.upper() not in blank_tokens
    if has_mark:
        try:
            candidate = float(raw_mark)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid course mark: {raw_mark!r}") from exc
        if not math.isfinite(candidate) or not 0 <= candidate <= 100:
            raise ValueError(f"Course mark is outside 0..100: {raw_mark!r}")
        mark = candidate

    has_snapshot = bool(grade or has_mark)

    outcome: str | None = None
    # A transfer or an exemption is an administrative settlement, not a sitting: no mark
    # can overrule it.
    if grade in UNSAT_LETTER_GRADES:
        outcome = "passed"
    elif grade in PASSING_LETTER_GRADES:
        outcome = "passed"
        if mark is not None and mark < PASS_MARK:
            mark = None
    elif grade in UNFINISHED_LETTER_GRADES:
        outcome = None
    elif mark is not None:
        outcome = "passed" if mark >= PASS_MARK else "failed"
    elif grade in FAILING_LETTER_GRADES:
        outcome = "failed"

    return {
        "outcome": outcome,
        "grade": grade,
        "mark": mark,
        "has_snapshot": has_snapshot,
    }


def classify_courses(study_plan_courses: list[dict], timetable_courses: set[str]) -> dict:
    passed: list[str] = []
    studying: list[str] = []
    failed: list[str] = []
    not_taken: list[str] = []

    normalized_timetable = {global_normalize_code(code) for code in timetable_courses}

    for course in study_plan_courses:
        dept = course["dept"]
        number = course["no"]
        course_code = global_normalize_code(f"{dept} {number}")
        result = parse_course_result(course)

        if result["outcome"] == "passed":
            passed.append(course_code)
        elif course_code in normalized_timetable:
            studying.append(course_code)
        elif result["outcome"] == "failed":
            failed.append(course_code)
        else:
            not_taken.append(course_code)

    return {
        "passed": passed,
        "studying": studying,
        "failed": failed,
        "not_taken": not_taken,
    }
