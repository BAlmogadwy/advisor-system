"""The labs as in the boards that were recorded before they went by the clock.

A lab used to take the lab time at the same place in the list as its lecture's time: the third
lecture time and the third lab time, whatever the hour. Since ``_nearest_places`` it takes the
lab time nearest to the lecture (``tests/test_lab_at_its_lectures_hour.py``). The golden boards
of the timetable tests are older. Their workloads run with the old pairing, so each golden still
proves what it was recorded for: with its rule off, nothing else in the engine has changed.
"""

from __future__ import annotations

from unittest import mock

from core.services import timetable_autoplace


def _same_place(grid: list[tuple], others: list[tuple]) -> list[int | None]:
    return [place if place < len(others) else None for place in range(len(grid))]


def labs_by_place():
    """For a recorded workload (``@labs_by_place()``): a lab goes with the lecture time at
    the same place in the list."""
    return mock.patch.object(timetable_autoplace, "_nearest_places", _same_place)
