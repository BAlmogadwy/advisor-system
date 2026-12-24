"""Requests that arrive together, on a database that locks rows.

SQLite lets one writer in at a time, so it cannot show either property. CI runs this
in the PostgreSQL job with ``REQUIRE_POSTGRES_TESTS=1``, where a skip is a failure.
"""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from django.db import close_old_connections, connection, transaction

from core.models import RateLimitBucket
from core.services.strict_limit import StrictLimit, take

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _postgres():
    if connection.vendor == "postgresql":
        return
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
        pytest.fail("this test needs PostgreSQL")
    pytest.skip("needs PostgreSQL row locks")


def _new(door: str) -> str:
    return f"{door}:{uuid4().hex}"


def _in_thread(work):
    close_old_connections()
    try:
        return work()
    finally:
        connection.close()


def test_requests_that_arrive_together_cannot_pass_the_limit_together():
    people = 20
    start = threading.Barrier(people)

    def request():
        start.wait(timeout=30)
        return take(_new("door:a"), [StrictLimit("five", "door:a:", 5, 300)], lock="door:a")

    with ThreadPoolExecutor(people) as pool:
        answers = [
            job.result(timeout=60)
            for job in [pool.submit(_in_thread, request) for _ in range(people)]
        ]

    assert answers.count(None) == 5
    assert {answer.name for answer in answers if answer} == {"five"}
    assert RateLimitBucket.objects.filter(key__startswith="door:a:").count() == 5


def test_requests_with_different_locks_do_not_wait_for_each_other():
    limit = [StrictLimit("five", "door:", 5, 300)]
    assert take(_new("door:a"), limit, lock="door:a") is None
    assert take(_new("door:b"), limit, lock="door:b") is None

    with ThreadPoolExecutor(2) as pool:
        with transaction.atomic():
            RateLimitBucket.objects.select_for_update().get(key="lock:door:a")
            other = pool.submit(_in_thread, lambda: take(_new("door:b"), limit, lock="door:b"))
            assert other.result(timeout=10) is None
            same = pool.submit(_in_thread, lambda: take(_new("door:a"), limit, lock="door:a"))
            with pytest.raises(TimeoutError):
                same.result(timeout=1)
        assert same.result(timeout=10) is None
