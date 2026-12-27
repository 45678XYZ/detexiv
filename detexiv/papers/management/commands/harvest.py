from datetime import date
from pathlib import Path
from xml.etree import ElementTree

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from detexiv.papers.harvesting import describe, harvest, save_page
from detexiv.papers.indexing import update_index
from detexiv.papers.locking import only_one_job
from detexiv.papers.models import HarvestRun
from detexiv.sources import arxiv


class Command(BaseCommand):
    help = (
        "Copy new and changed papers from arXiv and make them searchable. The first "
        "run reads every category in the settings completely, which takes 10 to 15 "
        "minutes for cs.IR and cs.CL. Later runs continue where the last complete one "
        "ended. Never run this on two computers at once: arXiv's limits apply to all "
        "of them together."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--category",
            dest="categories",
            action="append",
            choices=settings.ARXIV_CATEGORIES,
            help="read only this category",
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
            help="stop after this many pages of each category, with up to 1,300 papers "
            "each",
        )
        parser.add_argument(
            "--file", type=Path, help="read a saved page instead of contacting arXiv"
        )

    def handle(self, *, categories, since, pages, file, **options):
        with only_one_job():
            if file:
                page = arxiv.read_page(ElementTree.parse(file).getroot())
                self.stdout.write(f"{file}: {describe(save_page(page))}")
                self.update_index()
                failed = []
            else:
                categories = categories or settings.ARXIV_CATEGORIES
                failed = self.harvest_categories(categories, since, pages)
        if failed:
            raise CommandError(f"The harvest failed: {', '.join(failed)}")

    def harvest_categories(self, categories, since, pages):
        """Harvest each category, and return those that failed."""
        client = arxiv.Client()
        failed = []
        for category in categories:
            run = harvest(client, category, since, pages)
            self.stdout.write(f"{category} ({run.status}): {describe(vars(run))}")
            if run.status == HarvestRun.Status.FAILED:
                failed.append(category)
            # Not only at the end, so that people can already search while a new site
            # collects its papers. Failed runs may have saved some papers too.
            self.update_index()
        return failed

    def update_index(self):
        self.stdout.write(f"Papers updated in the search index: {update_index()}")
