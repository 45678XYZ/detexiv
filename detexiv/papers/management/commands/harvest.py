from collections import Counter
from itertools import islice
from pathlib import Path
from xml.etree import ElementTree

from django.core.management.base import BaseCommand

from detexiv.papers.harvesting import save_records
from detexiv.papers.locking import only_one_job
from detexiv.papers.models import SourceRecord
from detexiv.sources import arxiv


class Command(BaseCommand):
    help = (
        "Copy the metadata of papers from arXiv into the database. Without options, "
        "this reads all of cs.IR and cs.CL, which takes 10 to 15 minutes. Never run it "
        "on two computers at once: arXiv's limits apply to all of them together."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--set",
            dest="sets",
            action="append",
            choices=arxiv.SETS,
            help="read only this set",
        )
        parser.add_argument(
            "--pages",
            type=int,
            help="read only this many pages of each set, with up to 1,300 papers each",
        )
        parser.add_argument(
            "--file", type=Path, help="read a saved page instead of contacting arXiv"
        )

    def handle(self, *, sets, pages, file, **options):
        total = Counter()
        with only_one_job():
            for name, records in self.get_pages(sets or arxiv.SETS, pages, file):
                counts = save_records(SourceRecord.Source.ARXIV, records)
                self.stdout.write(f"{name}: {describe(counts)}")
                total += counts
        self.stdout.write(self.style.SUCCESS(f"Total: {describe(total)}"))

    def get_pages(self, sets, pages, file):
        if file:
            yield file, arxiv.read_page(ElementTree.parse(file).getroot()).records
            return
        client = arxiv.Client()
        for name in sets:
            for page in islice(client.get_pages(name), pages):
                yield name, page.records


def describe(counts):
    names = ["new", "changed", "unchanged", "with TeX left"]
    return ", ".join(f"{counts[name]} {name}" for name in names if counts[name])
