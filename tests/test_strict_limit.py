"""The strict limit counts exactly, says exactly how long to wait, and takes all or nothing."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from core.models import RateLimitBucket
from core.services import strict_limit
from core.services.strict_limit import Refusal, StrictLimit, take, wait_text

START = datetime(2027, 1, 10, 8, 0, 0, 250_000, tzinfo=UTC)


class _Clock:
    """Stands in for django.utils.timezone inside the module under test."""

    def __init__(self) -> None:
        self.at = START

    def now(self) -> datetime:
        return self.at

    def move(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(strict_limit, "timezone", clock)
    return clock


def _events() -> int:
    return RateLimitBucket.objects.exclude(key__startswith="lock:").count()


def _new(prefix: str) -> str:
    return f"{prefix}:{uuid4().hex}"


def _five_in_five_minutes(door: str = "door:a") -> Refusal | None:
    return take(_new(door), [StrictLimit("five", f"{door}:", 5, 300)], lock=door)


@pytest.mark.django_db
def test_the_wait_is_exact_and_no_window_of_that_length_ever_holds_more(clock):
    # One request at 08:00:00, four just before the five minutes are over.
    assert _five_in_five_minutes() is None
    clock.move(299)
    assert [_five_in_five_minutes() for _ in range(4)] == [None] * 4

    # Only the first one is about to leave, so there is room for exactly one more.
    assert _five_in_five_minutes() == Refusal("five", 1)
    clock.move(1)
    assert _five_in_five_minutes() is None
    assert _five_in_five_minutes() == Refusal("five", 299)

    clock.move(298)
    assert _five_in_five_minutes() == Refusal("five", 1)
    clock.move(1)
    assert _five_in_five_minutes() is None


@pytest.mark.django_db
def test_a_refused_request_writes_nothing_and_does_not_make_anybody_wait_longer(clock):
    for _ in range(5):
        assert _five_in_five_minutes() is None
    clock.move(100.4)

    before = _events()
    # 199.6 seconds are left. The time given is never too short, not even by a part of a second.
    assert [_five_in_five_minutes() for _ in range(20)] == [Refusal("five", 200)] * 20
    assert _events() == before == 5
    clock.move(199)
    assert _five_in_five_minutes() == Refusal("five", 1)
    clock.move(1)
    assert _five_in_five_minutes() is None


@pytest.mark.django_db
def test_a_full_limit_does_not_use_up_the_others(clock):
    def request(person: str) -> Refusal | None:
        limits = [
            StrictLimit("person", f"hall:{person}:", 3, 900),
            StrictLimit("hall", "hall:", 4, 86_400),
        ]
        return take(_new(f"hall:{person}"), limits, lock="hall")

    assert [request("one"), request("one"), request("two"), request("two")] == [None] * 4
    # The hall is full: "two" may knock as often as they like without losing their third.
    assert [request("two") for _ in range(9)] == [Refusal("hall", 86_400)] * 9
    RateLimitBucket.objects.filter(key__startswith="hall:one:").delete()
    assert request("two") is None
    assert request("two") == Refusal("person", 900)


@pytest.mark.django_db
def test_the_limit_that_lasts_longest_is_the_one_that_is_named(clock):
    limits = [StrictLimit("pause", "door:a:", 1, 50), StrictLimit("day", "door:a:", 1, 86_400)]

    assert take(_new("door:a"), limits, lock="a") is None
    clock.move(10)
    # After 40 seconds the pause is over and the request would still be refused.
    assert take(_new("door:a"), limits, lock="a") == Refusal("day", 86_390)
    assert take(_new("door:a"), limits[:1], lock="a") == Refusal("pause", 40)


@pytest.mark.django_db
def test_only_accepted_requests_with_that_prefix_are_counted(clock):
    whole_site = StrictLimit("site", "code:", 3, 86_400)

    assert take(_new("code:n1"), [whole_site], lock="code:n1") is None
    assert take(_new("code:n2"), [whole_site], lock="code:n2") is None
    # "codes" is another word, and the two locks are rows of their own but no requests.
    assert take(_new("codes:n1"), [StrictLimit("other", "codes:", 1, 60)], lock="codes:n1") is None
    assert take(_new("code:n3"), [whole_site], lock="code:n3") is None
    refused = take(_new("code:n4"), [whole_site], lock="code:n4")
    assert refused is not None and refused.name == "site"


@pytest.mark.django_db
def test_a_new_lock_clears_rows_nobody_counts_any_more(monkeypatch):
    assert _five_in_five_minutes("door:old") is None
    assert _five_in_five_minutes("door:kept") is None
    RateLimitBucket.objects.filter(key__contains="door:old").update(
        window_start=strict_limit.timezone.now() - timedelta(days=3)
    )

    assert _five_in_five_minutes("door:kept") is None  # an old acquaintance clears nothing
    assert RateLimitBucket.objects.filter(key__contains="door:old").count() == 2
    assert _five_in_five_minutes("door:new") is None
    assert not RateLimitBucket.objects.filter(key__contains="door:old").exists()
    assert RateLimitBucket.objects.filter(key__startswith="door:kept:").count() == 2


@pytest.mark.django_db
@pytest.mark.parametrize("size", [(0, 300), (5, 0)])
def test_a_limit_without_a_size_is_a_mistake_in_the_code(size):
    with pytest.raises(ValueError):
        take(_new("door:a"), [StrictLimit("broken", "door:a:", *size)], lock="a")
    assert not RateLimitBucket.objects.exists()


@pytest.mark.parametrize(
    ("seconds", "english", "arabic"),
    [
        (1, "1 minute", "دقيقة واحدة"),
        (60, "1 minute", "دقيقة واحدة"),
        (61, "2 minutes", "دقيقتين"),
        (300, "5 minutes", "٥ دقائق"),
        (600, "10 minutes", "١٠ دقائق"),
        (601, "11 minutes", "١١ دقيقة"),
        (90 * 60, "90 minutes", "٩٠ دقيقة"),
        (90 * 60 + 1, "2 hours", "ساعتين"),
        (7201, "3 hours", "٣ ساعات"),
        (86_400, "24 hours", "٢٤ ساعة"),
    ],
)
def test_the_wait_in_words_is_never_shorter_than_the_real_one(seconds, english, arabic):
    assert wait_text(seconds, arabic=False) == english
    assert wait_text(seconds, arabic=True) == arabic
