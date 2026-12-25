from collections import Counter

from django.db import transaction

from .models import Paper, SourceRecord


@transaction.atomic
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
            counts["with TeX left"] += 1
        record.paper.save()
        record.save()

    return counts
