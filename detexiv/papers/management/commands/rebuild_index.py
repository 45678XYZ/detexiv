from django.conf import settings
from django.core.management.base import BaseCommand

from detexiv.papers.models import Paper
from detexiv.search.client import connect
from detexiv.search.index import rebuild_index


class Command(BaseCommand):
    help = (
        "Build the search index again from the papers in the database. The site keeps "
        "using the old index until the new one is complete."
    )

    def handle(self, **options):
        papers = Paper.objects.prefetch_related("records").iterator(chunk_size=1000)
        count = rebuild_index(
            connect(settings.OPENSEARCH_URL, timeout=60),
            settings.SEARCH_INDEX,
            ((paper.pk, paper.to_document()) for paper in papers),
        )
        self.stdout.write(self.style.SUCCESS(f"{count} papers are searchable."))
