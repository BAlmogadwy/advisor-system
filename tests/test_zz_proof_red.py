"""Not for master: this test fails on purpose, and `test (pytest)` has to turn red."""


def test_one_failure_in_one_part_must_turn_the_required_check_red() -> None:
    raise AssertionError("on purpose")
