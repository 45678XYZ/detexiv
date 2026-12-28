import time

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone

from detexiv.papers.indexing import update_index
from detexiv.papers.locking import only_one_job
from detexiv.papers.schedule import get_next_update
from detexiv.papers.vectors import get_papers_without_vector


class Command(BaseCommand):
    help = (
        "Harvest every category twice a day, and at once if that is overdue. Between "
        "the harvests, compute the vectors of new papers. This command only ends after "
        "an error, and Docker then starts it again. After a failure, it waits for at "
        "least an hour before it asks arXiv again."
    )

    def handle(self, **options):
        # A new version of Detexiv may need another index. After an error, the index may
        # not have all papers.
        with only_one_job():
            update_index()
        while True:
            times = {name: get_next_update(name) for name in settings.ARXIV_CATEGORIES}
            due = [name for name in times if times[name] <= timezone.now()]
            if due:
                call_command("harvest", categories=due)
            elif get_papers_without_vector().exists():
                # Only a few at a time, so that the next harvest does not have to wait.
                call_command("compute_vectors", limit=500)
            else:
                self.wait_until(min(times.values()))

    def wait_until(self, end):
        self.stdout.write(f"The next update starts at {end:%Y-%m-%d %H:%M} UTC.")
        connection.close()  # PostgreSQL may restart in the meantime
        while timezone.now() < end:
            time.sleep(60)  # in short steps, because computers can be asleep too
