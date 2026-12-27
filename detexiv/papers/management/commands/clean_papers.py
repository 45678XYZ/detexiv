from django.core.management.base import BaseCommand

from detexiv.papers.harvesting import clean_papers
from detexiv.papers.indexing import update_index
from detexiv.papers.locking import only_one_job


class Command(BaseCommand):
    help = (
        "Clean the text of all papers again. Run this after changing the rules in "
        "cleaning.py. It uses the original text in the database and not arXiv."
    )

    def handle(self, **options):
        with only_one_job():
            self.stdout.write(f"Papers with different text: {clean_papers()}")
            count = update_index()
        self.stdout.write(f"Papers updated in the search index: {count}")
