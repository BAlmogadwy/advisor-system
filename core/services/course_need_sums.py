"""Who needs a course and finds no seat in it, for the pages that add the requests up
(`timetable_request_demand`).

WHO. Each student who needs a course in the term (`course_needs.standing`), as far as their record
says the programme and the side of the college. None of them asks for that course in an open
request: whoever does is counted there.

WHETHER THERE IS A SEAT is asked anew each time (`open_sections.walls`), by the numbers that count
for the students themselves. What is free goes to the open requests first and then to whoever has
needed the course longest, so that one free seat does not hide forty students who need the course.

IT ONLY READS. No seat is held for anybody.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from core.models import Student
from core.services import course_needs
from core.services.course_identity import codes_of_two_courses, planner_course_key
from core.services.course_needs import Need
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.services.open_sections import NOT_PUBLISHED, Seeker, Wall, fresh_sides, walls
from core.services.real_sections import Term
from core.services.student_sections import cohort_of_student_section
from core.services.timetable_feedback_staff import bare_text


@dataclass(frozen=True)
class Needing:
    """One student who needs one course."""

    student_id: int
    #: Its code, or CODE::NAME where the code is that of two courses.
    course: str
    code: str
    name: str
    name_ar: str
    programme: str
    #: 'M' or 'F'.
    side: str
    final: bool
    #: What they meet who look for a seat in it (`open_sections`).
    wall: str
    #: One of the free seats is left for this student.
    seat: bool


def read(term: Term, entering: Mapping[tuple[str, str], int]) -> tuple[Needing, ...]:
    """Everybody who needs a course in ``term``, in a fixed number of questions. Where no section
    of the term is here yet nobody looks for one. ``entering``: how many students would enter a
    section by the open requests, by course code and label."""
    needed = course_needs.standing(term)
    if not needed:
        return ()
    people = {
        number: (bare_text(programme).upper(), cohort_of_student_section(side), status)
        for number, programme, side, status in Student.objects.filter(
            student_id__in=list(needed)
        ).values_list("student_id", "program", "section", "status")
    }
    looking: dict[str, list[tuple[Need, int, Seeker]]] = defaultdict(list)
    for student, courses in needed.items():
        programme, side, _status = people.get(student, ("", "", ""))
        if programme and side:
            for code, need in courses.items():
                looking[code].append((need, student, Seeker(programme, side, code)))
    met = walls(term, (who for own in looking.values() for *_, who in own), fresh_sides(term))
    two = codes_of_two_courses(set(looking))
    found = []
    for code, own in looking.items():
        own.sort(key=lambda one: (one[0].since, one[1]))
        served = _first_served([met[who] for *_, who in own], code, entering)
        for place, (need, student, who) in enumerate(own):
            if met[who].kind == NOT_PUBLISHED:
                continue
            found.append(
                Needing(
                    student_id=student,
                    course=planner_course_key(code, need.name) if code in two else code,
                    code=code,
                    name=need.name,
                    name_ar=need.name_ar,
                    programme=who.program,
                    side=who.side,
                    final=people[student][2] == EXPECTED_GRADUATE_STATUS,
                    wall=met[who].kind,
                    seat=place in served,
                )
            )
    return tuple(found)


def _first_served(
    looking: Sequence[Wall], code: str, entering: Mapping[tuple[str, str], int]
) -> Collection[int]:
    """For whom of those who look for a seat in one course a free one is left, by their places in
    ``looking``: for as many as there can be, and for those who stand first."""
    # Of a free seat somebody else asks for already nothing is left. One that somebody would leave
    # is not free yet, not even for whoever would enter in their place.
    left = {
        label: free - entering.get((code, label), 0)
        for wall in looking
        for label, free in wall.free
    }
    sitting: dict[str, list[int]] = defaultdict(list)

    def seat(who: int, tried: set[str]) -> bool:
        """A seat for ``who``, also where somebody has to move to another section for it."""
        for label, _free in looking[who].free:
            if label in tried:
                continue
            tried.add(label)
            if len(sitting[label]) < left[label]:
                sitting[label].append(who)
                return True
            for place, other in enumerate(sitting[label]):
                if seat(other, tried):
                    sitting[label][place] = who
                    return True
        return False

    return {who for who in range(len(looking)) if seat(who, set())}


__all__ = ["Needing", "read"]
