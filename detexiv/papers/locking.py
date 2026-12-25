from contextlib import contextmanager

from django.core.management.base import CommandError
from django.db import connection

LOCK_ID = 2510_25401  # any number that nothing else in this database uses


@contextmanager
def only_one_job():
    """Make sure that no two jobs change the papers or the index at the same time.

    This also keeps us within arXiv's limit of one connection. PostgreSQL holds the lock
    and releases it by itself if the job crashes.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [LOCK_ID])
        [is_free] = cursor.fetchone()
        if not is_free:
            raise CommandError("Another job is changing the papers. Try again later.")
        try:
            yield
        finally:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [LOCK_ID])
