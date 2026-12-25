from django.core.management.base import BaseCommand

from detexiv.papers.indexing import rebuild_index


class Command(BaseCommand):
    help = (
        "Build the search index again from the papers in the database. The site keeps "
        "using the old index until the new one is complete."
    )

    def handle(self, **options):
        count = rebuild_index()
        self.stdout.write(f"Papers updated in the search index: {count}")
