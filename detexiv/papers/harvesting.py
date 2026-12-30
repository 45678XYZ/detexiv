"""Copy papers from their sources into the database, and keep the copies current."""

import logging
from collections import Counter
from datetime import timedelta
from itertools import islice

from django.db import transaction
from django.utils import timezone

from .models import HarvestRun, Paper, SourceRecord

ARXIV = SourceRecord.Source.ARXIV
PAUSE_AFTER_FAILURE = timedelta(hours=1)

logger = logging.getLogger(__name__)


def harvest(client, category, since=None, max_pages=None):
    """Save all changes in a category of arXiv, and return the HarvestRun.

    Without a date, this continues after the last complete run. If there is none, it
    reads the whole category. Errors do not get out of here, so that other categories
    still get their turn.
    """
    # Only one job runs at a time, so these must have crashed.
    HarvestRun.objects.filter(status=HarvestRun.Status.RUNNING).update(
        status=HarvestRun.Status.FAILED, error="The process stopped unexpectedly."
    )
    run = HarvestRun.objects.create(
        source=ARXIV, category=category, since=since or get_next_start(category)
    )
    days = set()
    try:
        for page in islice(client.get_pages(category, run.since), max_pages):
            counts = save_page(page)
            logger.info("%s: %s", category, describe(counts))
            run.source_date = run.source_date or page.sent_on
            days.update(record["modified_on"] for record in page.records)
            full_days = [day for day in days if day < run.source_date]  # without today
            run.last_full_day = max(full_days, default=None)
            for name, count in counts.items():
                setattr(run, name, getattr(run, name) + count)
            if page.unreadable:
                run.error += f"Unreadable: {', '.join(page.unreadable)}\n"
            run.save()  # shows the progress, and stays if the process crashes
        run.status = run.Status.INCOMPLETE if page.token else run.Status.COMPLETE
    except Exception as error:
        logger.exception("The harvest of %s failed", category)
        run.status = run.Status.FAILED
        run.error += f"{type(error).__name__}: {error}"
        wait = timedelta(seconds=client.get_wait())  # what arXiv asks for can be longer
        run.retry_at = timezone.now() + max(PAUSE_AFTER_FAILURE, wait)
    run.ended_at = timezone.now()
    run.save()
    return run


def get_next_start(category):
    """Return the date from which the next run has to look for changes.

    This is the last day, before the day of the last complete run, of which arXiv sent
    any records. Reading it again costs almost nothing, and finds changes that arXiv
    published late. The answer is then never empty, which matters because arXiv repeats
    an empty answer until midnight UTC, even if new papers arrive in the meantime.
    """
    runs = HarvestRun.objects.filter(source=ARXIV, category=category)
    last = runs.filter(status=HarvestRun.Status.COMPLETE).order_by("started_at").last()
    if last is None:
        return None
    # The other dates are for runs without such a day, and for those of older versions.
    return last.last_full_day or last.since or last.source_date - timedelta(days=1)


@transaction.atomic
def save_page(page):
    """Save a page from arXiv, and count the records of each kind."""
    counts = save_records(ARXIV, page.records)
    counts["deleted"] = mark_deleted(ARXIV, page.deleted)
    counts["unreadable"] = len(page.unreadable)
    return counts


def save_records(source, records):
    """Save records from a source, and count how many were new, changed, and so on.

    Each record is a dictionary with fields of SourceRecord. Saving the same record
    again changes nothing.
    """
    ids = [fields["source_id"] for fields in records]
    stored = SourceRecord.objects.filter(source=source, source_id__in=ids)
    stored = {record.source_id: record for record in stored.select_related("paper")}
    counts = Counter()

    for fields in records:
        fields = {**fields, "deleted_at": None}
        record = stored.get(fields["source_id"])
        if record is None:
            record = SourceRecord(source=source, paper=Paper())
            stored[fields["source_id"]] = record
            counts["new"] += 1
        elif all(getattr(record, name) == value for name, value in fields.items()):
            counts["unchanged"] += 1
            continue
        else:
            counts["changed"] += 1

        for name, value in fields.items():
            setattr(record, name, value)
        if not record.paper.copy_from(record):
            counts["with_tex_left"] += 1
        record.paper.save()
        record.save()

    return counts


def mark_deleted(source, ids):
    """Remember that a source no longer has these papers, and return their number."""
    now = timezone.now()
    records = SourceRecord.objects.filter(
        source=source, source_id__in=ids, deleted_at=None
    )
    Paper.objects.filter(records__in=records).update(changed_at=now)
    return records.update(deleted_at=now)


def clean_papers():
    """Apply the rules for cleaning text again, and return the number of changes."""
    changes = 0
    records = SourceRecord.objects.select_related("paper")
    for record in records.iterator(chunk_size=1000):
        paper = record.paper
        before = paper.title, paper.abstract, paper.authors
        paper.copy_from(record)
        if before != (paper.title, paper.abstract, paper.authors):
            paper.save()
            changes += 1
    return changes


def describe(counts):
    """Return counts as text, such as "3 new, 12 unchanged"."""
    parts = [
        f"{counts[name]} {HarvestRun._meta.get_field(name).verbose_name}"
        for name in HarvestRun.COUNTS
        if counts[name]
    ]
    return ", ".join(parts) or "no changes"
