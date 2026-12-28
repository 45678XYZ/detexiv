"""Decide when to look for changes at arXiv again, and know when that last worked."""

from datetime import timedelta

from django.conf import settings
from django.db.models import Max
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .harvesting import ARXIV, PAUSE_AFTER_FAILURE
from .models import HarvestRun


def get_last_update():
    """Return when the site last got all changes, or None if papers are still missing.

    If one category was updated earlier than the others, this is about that one.
    """
    runs = HarvestRun.objects.filter(
        source=ARXIV,
        category__in=settings.ARXIV_CATEGORIES,
        status=HarvestRun.Status.COMPLETE,
    )
    times = [
        run["last"] for run in runs.values("category").annotate(last=Max("ended_at"))
    ]
    return min(times) if len(times) == len(settings.ARXIV_CATEGORIES) else None


def get_next_update(category):
    """Return when the next harvest of a category should start.

    This is in the past if an update was missed. A category that was never read
    completely gets its harvest at once.
    """
    runs = HarvestRun.objects.filter(source=ARXIV, category=category)
    runs = runs.order_by("started_at")
    last = runs.last()
    complete = runs.filter(status=HarvestRun.Status.COMPLETE).last()
    time = get_scheduled_time(complete.started_at) if complete else timezone.now()
    if last != complete:
        # The database knows this even if the process crashes and starts again.
        time = max(time, last.retry_at or last.started_at + PAUSE_AFTER_FAILURE)
    return time


def get_scheduled_time(after):
    """Return the first of the two daily times that is later than another time.

    arXiv publishes new papers at about 01:00 UTC, so the update between 05:00 and 06:00
    finds them. The one 12 hours later finds changes that came late.
    """
    time = after.replace(hour=5, minute=get_minute(), second=0, microsecond=0)
    while time <= after:
        time += timedelta(hours=12)
    return time


def get_minute():
    """Return the minute at which updates start.

    Every installation has its own, so that they do not ask arXiv all at once.
    """
    digest = salted_hmac("updates", "minute", algorithm="sha256").digest()
    return int.from_bytes(digest) % 60
