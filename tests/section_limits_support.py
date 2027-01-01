"""The section limits, as the tests put them on file."""

from __future__ import annotations

from typing import Any

from core.models import SectionLimit


def save_limit(programme: str, code: str, limit: int | None, *, sides: str = "MF") -> None:
    """What a programme says of a course: for men and women, unless one is named. None is
    nothing."""
    SectionLimit.objects.filter(programme=programme, course_code=code, side__in=sides).delete()
    if limit is not None:
        for side in sides:
            SectionLimit.objects.create(
                programme=programme, course_code=code, side=side, max_students=limit
            )


def limits_on_file() -> dict[tuple[str, str, str], int]:
    """Every limit, by programme, course and side."""
    return {
        (row.programme, row.course_code, row.side): row.max_students
        for row in SectionLimit.objects.all()
    }


def of_men(code: str, limit: Any, **more: Any) -> dict[str, Any]:
    """One change of a save request, for the men's side."""
    return {"course_code": code, "side": "M", "max_capacity": limit, **more}
