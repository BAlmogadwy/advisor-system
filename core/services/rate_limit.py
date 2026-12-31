"""A rate limit that survives more than one worker.

The existing `core.authz.throttle` keeps its counters in a module-level dict. That
is correct for one process and wrong for the deployment: Render runs gunicorn with
two workers and no `--preload`, so each holds its own copy, every configured limit
is silently doubled, and which worker a request lands on is decided by the accept
queue. A restart erases every bucket.

Django's cache is not the fix by itself. The configured backend is `LocMemCache`,
which is also per-process — porting to `cache.get`/`cache.set` reads as a fix,
passes every single-process test, and changes nothing. And the database cache
backend has no atomic `incr`: a get followed by a set is the same read-then-write
race already removed from retry ownership, one request wide.

So the counter is a row, and it is claimed under `select_for_update()`. The lock is
held for one small UPDATE with no network call inside it, and on PostgreSQL that
serialises the workers properly. SQLite serialises writers anyway.

Buckets are keyed on the STUDENT, not the endpoint. `throttle`'s key is the view's
qualified name, so "send" and "retry" share a budget only because retry happens to
reuse the same view — split that view tomorrow and the budget silently doubles with
no test failing. Naming the bucket `advisor_generation` says the budget belongs to
generating answers, whichever door the request came through.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.models import RateLimitBucket
from core.services.caretaker_marks import PREFIX as CARETAKER

#: Logical budgets. Every endpoint that spends the same resource shares one.
GENERATION = "advisor_generation"
GENERATION_DAILY = "advisor_generation_day"
GENERATION_DAILY_ALL = "advisor_generation_day_all"
PLANNING = "planner_generation"
PLANNER_EDIT = "planner_edit"
CONVERSATION = "advisor_conversation"
ESCALATION = "advisor_escalation"
FEEDBACK = "advisor_feedback"
HISTORY = "advisor_history"
TELEGRAM_COMMAND = "telegram_command"
TELEGRAM_INGRESS = "telegram_ingress"
TELEGRAM_LINK = "telegram_link"
TELEGRAM_REFUSAL_NOTICE = "telegram_refusal_notice"
SENDGRID_SUBMISSION = "sendgrid_submission"
TIMETABLE_FEEDBACK_ATTEMPT = "timetable_feedback_attempt"
TIMETABLE_FEEDBACK = "timetable_feedback"
TIMETABLE_FEEDBACK_DAILY = "timetable_feedback_daily"
TIMETABLE_FEEDBACK_REPLY = "timetable_feedback_reply"
TIMETABLE_REQUEST = "timetable_request"
TIMETABLE_REQUEST_DAILY = "timetable_request_daily"
TIMETABLE_REQUEST_REPLY = "timetable_request_reply"
SERVICE_REQUEST = "service_request"
LETTER_PREVIEW = "letter_preview"
LETTER_CHECK = "letter_check"
WHATSAPP_LINK = "whatsapp_link"

#: (max_calls, window_seconds), justified where they are used.
LIMITS: dict[str, tuple[int, int]] = {
    # A turn occupies a worker for up to ninety seconds. Six across ten minutes is
    # at most one worker saturated, and the window has to be several times the call
    # duration or a patient serial sender is never limited at all — the timestamp
    # is taken before the ninety seconds are spent, not after.
    GENERATION: (6, 600),
    # One student, one day. Each question is several paid model calls; forty is far
    # more than an advising day needs. `ADVISOR_DAILY_QUESTIONS` changes it.
    # The bucket counts by window, not by the time of each question, so this is
    # not exact: around a window's change almost twice as many can pass within 24
    # hours. The same holds for the limit below.
    GENERATION_DAILY: (40, 86_400),
    # Everybody together, one day: the ceiling on what a day of model calls can
    # cost, however many students ask. `ADVISOR_DAILY_QUESTIONS_ALL` changes it.
    GENERATION_DAILY_ALL: (3000, 86_400),
    # Creating a conversation generates nothing, so it must NOT draw on the budget
    # above: the client creates one on its way to asking, so charging both made the
    # real ceiling three questions per ten minutes against a limit that reads as
    # six. Loose enough never to be the binding constraint, tight enough to stop a
    # script filling the sidebar with empty rows.
    # The planner's solver, which is NOT the adviser's. It shares the word
    # "generate" and almost nothing else: measured at 0.09 s per call against a
    # language-model turn's ninety, with no external call at all. Charging it to
    # GENERATION meant six timetable regenerations locked a student out of ASKING
    # THEIR ADVISER A QUESTION for the rest of the window — a cheap door closing an
    # expensive one, which is the protection running backwards.
    #
    # Twenty is roughly two seconds of solver per ten minutes at today's catalogue
    # of 50 sections. The real ceiling is `planner_builder`'s own 8 s CP-SAT limit
    # times three methods, so a full-size catalogue could make each call two orders
    # of magnitude slower; this number is sized on measurement and should be
    # re-measured, not assumed, when the catalogue is restored.
    PLANNING: (20, 600),
    # Saving what the student ticks in the planner. No solver and no model: one row
    # written, and the page's facts read back in about a tenth of a second. The page
    # saves by itself a moment after the last change, so a student who spends ten
    # minutes choosing sends a few dozen. It used to draw on CONVERSATION, where that
    # stopped them from asking the adviser anything for the rest of the window.
    PLANNER_EDIT: (120, 600),
    CONVERSATION: (30, 600),
    # The cost here is an adviser's attention, not CPU. Kept above the number of
    # bad turns a single frustrated session produces, because this is the only
    # route to a human and locking it is worse than reading a duplicate.
    ESCALATION: (5, 3600),
    # One upsert. The client posts twice per negative rating — the verdict, then the
    # reasons — so this is roughly thirty ratings, not sixty.
    FEEDBACK: (60, 600),
    # Deliberately loose: reading your own conversation back is not an attack, and
    # the client re-reads after every send. This is a runaway-script backstop.
    HISTORY: (240, 600),
    # Cheap commands still create Telegram sends and database rows. This budget is
    # keyed by Telegram user id because an unlinked chat has no university
    # identity yet; it is intentionally separate from every student budget.
    TELEGRAM_COMMAND: (30, 600),
    # Durable messages have a separate ingress cap in addition to the generation
    # budget. Once generation is exhausted, rate-limit replies are cheap; without
    # this cap a sender could still create unlimited terminal jobs and Bot API
    # sends while no additional model calls occur.
    TELEGRAM_INGRESS: (30, 600),
    # Link/confirm mint or probe bearer credentials, so their allowance is much
    # tighter than help/privacy. Confirmation also has a per-token wrong-code cap.
    TELEGRAM_LINK: (5, 3600),
    # Once an admission budget is exhausted, replying to every refused update
    # would turn the limiter into an unlimited Bot API sender. One notice is
    # enough to explain the refusal; subsequent overload is acknowledged silently.
    TELEGRAM_REFUSAL_NOTICE: (1, 600),
    # Essentials 50K launch cap: three requests per 1,527 current students plus
    # a small operational reserve. The adapter supplies deployment-configured
    # values at runtime; this default also makes retention aware of the longest
    # normal counter window.
    SENDGRID_SUBMISSION: (4700, 86_400),
    # Timetable feedback. Every submission rebuilds the student's forecast before
    # anything is checked, so attempts are counted first and generously: a
    # student correcting a refused form a few times is normal, a script is not.
    TIMETABLE_FEEDBACK_ATTEMPT: (30, 3600),
    # Spent by every submission that passed all the checks before the write,
    # duplicates included: what reaches the case costs an advisor's attention.
    # A refused new case (the per-term cap, the cool-down) is refused before
    # this is spent. Five an hour covers a careful student going through their
    # timetable section by section; ten a day caps what one student can put in
    # one advisor's queue.
    TIMETABLE_FEEDBACK: (5, 3600),
    TIMETABLE_FEEDBACK_DAILY: (10, 86_400),
    # Everything a student does to a case that already exists: a reply, a
    # follow-up, withdrawing, confirming or reopening an answer. Generous,
    # because answering an advisor's question is the point of the exercise.
    TIMETABLE_FEEDBACK_REPLY: (10, 3600),
    # A timetable sent to an advisor. Only one can be open at a time, so what these
    # bound is sending, withdrawing and sending again: each one is an advisor's work.
    TIMETABLE_REQUEST: (5, 3600),
    TIMETABLE_REQUEST_DAILY: (10, 86_400),
    # A reply, a message, a withdrawal, a confirmation or "still a problem".
    TIMETABLE_REQUEST_REPLY: (10, 3600),
    # A request to a department through an extension: sent, or corrected and sent again. A form
    # that is refused for a wrong field counts too, so it is roomier than the letters allowed.
    SERVICE_REQUEST: (20, 3600),
    # The picture of the letter while a student types: about 20 ms each, a moment after the last
    # key. Somebody who writes slowly for ten minutes sends a hundred.
    LETTER_PREVIEW: (240, 600),
    # The public check page, for one address. A code has 80 random bits, so this is no guard
    # against guessing; it keeps a script from filling the log. A whole office shares an address.
    LETTER_CHECK: (120, 600),
    # A request for a WhatsApp link code, which sends an email. Spent once for the
    # sender and once for the university ID asked for.
    WHATSAPP_LINK: (5, 3600),
}


#: The limits a deployment may resize without a release.
_SETTABLE = {
    GENERATION_DAILY: "ADVISOR_DAILY_QUESTIONS",
    GENERATION_DAILY_ALL: "ADVISOR_DAILY_QUESTIONS_ALL",
}


def limit_of(budget: str) -> tuple[int, int]:
    """(max_calls, window_seconds) in force now.

    A value that is not a positive whole number keeps the default: a typing
    mistake must neither switch a limit off nor refuse everybody.
    """
    max_calls, window_seconds = LIMITS[budget]
    setting = _SETTABLE.get(budget)
    if setting:
        try:
            configured = int(getattr(settings, setting, ""))
        except (TypeError, ValueError):
            configured = 0
        if configured > 0:
            max_calls = configured
    return max_calls, window_seconds


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after: int = 0


def consume(budget: str, student_id: int | str, *, now=None) -> Decision:
    """Spend one unit of `budget` for this student.

    Counted BEFORE the work, so an expensive call cannot be started and then found
    to have been over budget. The window is a fixed rolling block rather than a
    true sliding window: one row, one lock, and the error is bounded by the window
    itself.
    """
    max_calls, window_seconds = limit_of(budget)
    return consume_configured(
        budget,
        student_id,
        max_calls=max_calls,
        window_seconds=window_seconds,
        now=now,
        # A day limit tells the student how many hours to wait, so it has to be
        # the real figure and not the rest of the window.
        exact_retry=budget in _SETTABLE,
    )


def consume_configured(
    budget: str,
    identity: int | str,
    *,
    max_calls: int,
    window_seconds: int,
    now=None,
    exact_retry: bool = False,
) -> Decision:
    """Spend from an explicitly sized durable, cross-process budget."""

    max_calls = int(max_calls)
    window_seconds = int(window_seconds)
    if max_calls < 1 or window_seconds < 1:
        raise ValueError("rate-limit size and window must be positive")
    now = now or timezone.now()
    key = f"{budget}:{identity}"

    with transaction.atomic():
        bucket, created = RateLimitBucket.objects.select_for_update().get_or_create(
            key=key, defaults={"window_start": now, "count": 1}
        )
        if created:
            return Decision(allowed=True)

        age = (now - bucket.window_start).total_seconds()
        if age >= window_seconds:
            # A new window opens. The one just ended is carried forward, weighted,
            # rather than discarded: a plain reset lets a student spend the whole
            # allowance at the end of one window and the whole of it again a second
            # later, so a limit of six per ten minutes becomes eleven in two
            # seconds — and the 429 hands them the boundary to the second.
            windows_passed = age // window_seconds
            bucket.previous_count = bucket.count if windows_passed < 2 else 0
            bucket.window_start = now
            bucket.count = 1
            bucket.save(update_fields=["window_start", "count", "previous_count"])
            return Decision(allowed=True)

        # Sliding estimate: how much of the previous window still overlaps the last
        # `window_seconds`, plus everything spent in this one.
        overlap = (window_seconds - age) / window_seconds
        estimate = bucket.previous_count * overlap + bucket.count
        if estimate >= max_calls:
            wait = _retry_after(bucket, window_seconds, age)
            if exact_retry and bucket.previous_count and bucket.count < max_calls:
                # Room opens as the previous window slides out, before this one ends.
                free_at = window_seconds * (1 - (max_calls - bucket.count) / bucket.previous_count)
                wait = min(wait, max(1, int(free_at - age) + 1))
            return Decision(allowed=False, retry_after=wait)

        bucket.count += 1
        bucket.save(update_fields=["count"])
        return Decision(allowed=True)


def _retry_after(bucket: RateLimitBucket, window_seconds: int, age: float) -> int:
    """Long enough that retrying then can actually succeed.

    Understating it invites a client to hammer a limiter that will keep refusing;
    the browser holds its Send button for exactly this long.
    """
    return max(1, int(window_seconds - age) + 1)


def release(budget: str, student_id: int) -> None:
    """Hand back one unit, for work that turned out not to happen.

    Admission control has to charge before the work, or an expensive call is
    started and only then found to be over budget. The cost of that ordering is
    that a request which does nothing — a replay served from storage, a question
    that cannot be answered because the student's record is gone — has already
    paid. Refunding those keeps the budget a measure of work done rather than of
    requests made.

    A failed GENERATION is deliberately NOT refunded: the model was called and a
    worker was occupied, which is the resource being rationed.
    """
    release_configured(budget, student_id)


def release_configured(budget: str, identity: int | str) -> None:
    """`release` for a bucket that is not one student's, as `consume_configured` is."""
    if budget not in LIMITS:
        return
    with transaction.atomic():
        RateLimitBucket.objects.select_for_update().filter(
            key=f"{budget}:{identity}", count__gt=0
        ).update(count=F("count") - 1)


def _retention() -> timedelta:
    """Twice the longest configured window.

    Hard-coding a day was safe only for as long as no window exceeded one — which
    is exactly the assumption the previous sweep made and lost.
    """
    # Brevo keeps individual submission reservations for one full day.
    windows = [86_400, *(window for _calls, window in LIMITS.values())]
    try:
        windows.append(int(getattr(settings, "SENDGRID_SUBMISSION_WINDOW_SECONDS", 86_400)))
    except (TypeError, ValueError):
        pass
    return timedelta(seconds=max(window for window in windows if window > 0) * 2)


def purge_expired(older_than: timedelta | None = None) -> int:
    """Drop buckets nobody is counting against any more.

    A housekeeping call, not a hot path — the previous implementation swept every
    key against whichever window the CALLING endpoint happened to use, so any
    window longer than the shortest one configured anywhere was fictional.

    The caretaker's marks stay: the older they are, the more they have to say.
    """
    cutoff = timezone.now() - (older_than or _retention())
    old = RateLimitBucket.objects.filter(window_start__lt=cutoff)
    deleted, _ = old.exclude(key__startswith=CARETAKER).delete()
    return deleted
