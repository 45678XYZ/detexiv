import time

from django.core.management.base import BaseCommand

from detexiv.papers.indexing import update_index
from detexiv.papers.locking import only_one_job
from detexiv.papers.vectors import (
    compute_vectors,
    get_papers_without_vector,
    save_vectors,
)

STEP = 500  # Papers are saved and made searchable after this many.


class Command(BaseCommand):
    help = (
        "Make all papers searchable by meaning. This computes a vector for every paper "
        "that is new or has changed. The first time, this can take hours. If it is "
        "interrupted, it continues where it stopped. The update service does this by "
        "itself."
    )

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, help="stop after this many papers")

    def handle(self, *, limit, **options):
        start = time.monotonic()
        total = get_papers_without_vector().count()
        if limit:
            total = min(total, limit)
        done = 0
        while done < total and (vectors := compute_vectors(min(STEP, total - done))):
            # Other jobs can run while the vectors are computed, but not now.
            with only_one_job():
                save_vectors(vectors)
                update_index()
            done += len(vectors)
            left = get_papers_without_vector().count()
            message = f"Papers with new vectors: {len(vectors)}"
            if left:
                minutes = (time.monotonic() - start) / done * left / 60
                message += f", {left} to go in about {minutes:.0f} min"
            self.stdout.write(message)
