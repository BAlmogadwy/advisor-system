"""Why something was refused, in plain words and in the reader's language."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render

from core.services.access.catalogue import CHANGING
from core.services.access.resolver import ANY_PROGRAMME, SIDES, Access, Pair, access_of
from core.services.access.targets import Place

_THINGS = {
    "timetable": ("This timetable", "هذا الجدول"),
    "section": ("This section", "هذه الشعبة"),
    "new_timetable": ("The new timetable", "الجدول الجديد"),
    "section_plan": ("This section plan", "خطة الشعب هذه"),
    "exam_timetable": ("This exam timetable", "جدول الاختبارات هذا"),
    "programme": ("This programme's list", "قائمة هذا البرنامج"),
    "teacher": ("This teacher", "عضو هيئة التدريس هذا"),
    "teachers": ("This list of teachers", "كشف المدرسين هذا"),
    "student": ("This student", "هذا الطالب"),
    "report": ("This report", "هذا التقرير"),
    "thing": ("This item", "هذا العنصر"),
}
_SIDE_WORDS = {"M": ("men", "الطلاب"), "F": ("women", "الطالبات")}

NO_ABILITY = ("Your roles do not include this.", "أدوارك لا تشمل هذا الإجراء.")
STUDENTS_ONLY = ("This page is for students.", "هذه الصفحة للطلاب.")
STAFF_ONLY = ("This page is for staff.", "هذه الصفحة لمنسوبي الكلية.")
SIGN_IN = ("Sign in again.", "سجّل الدخول مرة أخرى.")
NO_ROLE = (
    "Your account has no role yet. Please contact the administrator.",
    "لم يُحدَّد لحسابك دور بعد. يُرجى التواصل مع مدير النظام.",
)
CHANGED = (
    "Your roles changed while this was running, so nothing was saved.",
    "تغيّرت أدوارك أثناء التنفيذ، لذلك لم يُحفظ شيء.",
)


def is_arabic(request: HttpRequest) -> bool:
    return str(getattr(request, "LANGUAGE_CODE", "") or "").lower().startswith("ar")


def in_language(request: HttpRequest, text: tuple[str, str]) -> str:
    return text[1] if is_arabic(request) else text[0]


def describe(pairs: Iterable[Pair], *, arabic: bool = False) -> str:
    """``CS and CS2 (men), IS (women)``; both sides are not spelt out."""
    by_side: dict[frozenset[str], list[str]] = {}
    sides_of: dict[str, set[str]] = {}
    for code, side in pairs:
        sides_of.setdefault(code, set()).add(side)
    for code, both_or_one in sorted(sides_of.items()):
        by_side.setdefault(frozenset(both_or_one), []).append(code)
    parts = []
    for sides, codes in by_side.items():
        if ANY_PROGRAMME in codes:
            names = "كل البرامج" if arabic else "every programme"
        elif arabic:
            names = " و".join(codes)
        else:
            names = codes[0] if len(codes) == 1 else f"{', '.join(codes[:-1])} and {codes[-1]}"
        if sides != SIDES:
            names += f" ({_SIDE_WORDS[next(iter(sides))][int(arabic)]})"
        parts.append(names)
    return ("، " if arabic else ", ").join(parts)


def why_not(access: Access, ability: str, place: Place, *, arabic: bool = False) -> str:
    """Say what the thing covers and what this person covers."""
    thing = _THINGS.get(place.thing, _THINGS["thing"])[int(arabic)]
    if not place.pairs and place.thing == "exam_timetable":
        return (
            f"{thing} لا يوضّح البرامج التي يشملها، لذلك لا يفتحه إلا مدير النظام."
            if arabic
            else f"{thing} does not say which programmes it covers, so only the superuser "
            "can open it."
        )
    if place.parts:
        return _of_several(access, ability, place, arabic)
    if not place.pairs and place.thing == "section":
        return (
            "ليس لهذه الشعبة قسم محدد في هذا الجدول، لذلك لا يعدّلها إلا مدير النظام."
            if arabic
            else "This section has no department of its own in this timetable, so only the "
            "superuser can change it."
        )
    if not place.pairs:
        if place.thing == "new_timetable":
            return (
                "اختر الطلاب أو الطالبات، وبرامج قسم واحد فقط."
                if arabic
                else "Choose men or women, and programmes of one department only."
            )
        return (
            f"{thing} لا يوضّح قسمًا واحدًا يتبع له، لذلك لا يفتحه إلا مدير النظام."
            if arabic
            else f"{thing} does not name one department it belongs to, so only the "
            "superuser can open it."
        )
    held = access.part_of(ability, place.pairs)
    covers = describe(place.pairs, arabic=arabic)
    changes = ability in CHANGING
    if not held:
        return (
            f"{thing} يخص {covers}، وهو خارج نطاقك."
            if arabic
            else f"{thing} covers {covers}. That is outside your area."
        )
    mine = describe(held, arabic=arabic)
    if arabic:
        return f"{thing} يخص {covers}. {'يمكنك تعديل' if changes else 'يمكنك فتح'} {mine} فقط."
    return f"{thing} covers {covers}. You can {'change' if changes else 'open'} {mine} only."


def _of_several(access: Access, ability: str, place: Place, arabic: bool) -> str:
    """Of a timetable of several departments, what is not one department's alone."""
    if not access.covers_one(ability, place.parts.values()):
        return (
            "هذا الجدول لعدة أقسام، وليس بينها قسم ضمن نطاقك."
            if arabic
            else "This timetable is for several departments. None of them is in your area."
        )
    if ability in CHANGING:
        return (
            "هذا الجدول لعدة أقسام. يمكنك تعديل شعب قسمك فقط، وما عدا ذلك لمدير النظام."
            if arabic
            else "This timetable is for several departments. You can change the sections of "
            "your own department only. The rest is for the superuser."
        )
    return (
        "هذا الجدول لعدة أقسام، وهذا الجزء منه لا يفتحه إلا مدير النظام."
        if arabic
        else "This timetable is for several departments. Only the superuser can open this "
        "part of it."
    )


def wants_page(request: HttpRequest) -> bool:
    return request.method in {"GET", "HEAD"} and "text/html" in request.headers.get("Accept", "")


def answer(
    request: HttpRequest,
    message: str,
    *,
    code: str = "ACCESS_REFUSED",
    status: int = 403,
    details: dict[str, Any] | None = None,
) -> HttpResponse:
    """The refusal, in the shape the calling page reads: a page, or its kind of JSON."""
    if wants_page(request):
        page = "core/no_role.html" if code == "NO_ROLE" else "core/no_access.html"
        held = ""
        if getattr(request, "user", None) is not None and request.user.is_authenticated:
            from core.services.access.display import roles_in_words

            held = roles_in_words(access_of(request.user), arabic=is_arabic(request))
        return render(request, page, {"message": message, "held": held}, status=status)
    name = request.resolver_match.view_name if request.resolver_match else ""
    body: dict[str, Any]
    if name.startswith("planner_job_"):
        body = {"detail": message, "code": code}
    elif name.startswith(("tw_", "timetable_workspace", "instructor", "course_assignment")):
        error: dict[str, Any] = {"code": code, "message": message}
        if details:
            error["details"] = details
        body = {"ok": False, "error": error}
    else:
        body = {"ok": False, "error": message, "code": code, **(details or {})}
    return JsonResponse(body, status=status)
