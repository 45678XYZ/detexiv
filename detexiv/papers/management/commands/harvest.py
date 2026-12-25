from datetime import date
from pathlib import Path
from xml.etree import ElementTree

from django.core.management.base import BaseCommand, CommandError

from detexiv.papers.harvesting import describe, harvest, save_page
from detexiv.papers.indexing import update_index
from detexiv.papers.locking import only_one_job
from detexiv.papers.models import HarvestRun
from detexiv.sources import arxiv


class Command(BaseCommand):
    help = (
        "Copy new and changed papers from arXiv and make them searchable. The first "
        "run reads all of cs.IR and cs.CL, which takes 10 to 15 minutes. Later runs "
        "continue where the last complete one ended. Never run this on two computers "
        "at once: arXiv's limits apply to all of them together."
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
            "--since",
            type=date.fromisoformat,
            metavar="YYYY-MM-DD",
            help="read what has changed since this date. Later runs continue from "
            "there, so they will not find older papers that are missing.",
        )
        parser.add_argument(
            "--pages",
            type=int,
            help="stop after this many pages of each set, with up to 1,300 papers each",
        )
        parser.add_argument(
            "--file", type=Path, help="read a saved page instead of contacting arXiv"
        )

    def handle(self, *, sets, since, pages, file, **options):
        with only_one_job():
            if file:
                page = arxiv.read_page(ElementTree.parse(file).getroot())
                self.stdout.write(f"{file}: {describe(save_page(page))}")
                failed = []
            else:
                failed = self.harvest_sets(sets or arxiv.SETS, since, pages)
            # Even after a failure, because some papers may have been saved.
            count = update_index()
        self.stdout.write(f"Papers updated in the search index: {count}")
        if failed:
            raise CommandError(f"The harvest failed: {', '.join(failed)}")

    def harvest_sets(self, sets, since, pages):
        """Harvest each set, and return the names of those that failed."""
        client = arxiv.Client()
        failed = []
        for name in sets:
            run = harvest(client, name, since, pages)
            self.stdout.write(f"{name} ({run.status}): {describe(vars(run))}")
            if run.status == HarvestRun.Status.FAILED:
                failed.append(name)
        return failed
