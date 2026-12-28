from unittest import TestCase

import requests
from django.core.management.base import BaseCommand, CommandError

from detexiv.evaluation import results
from detexiv.evaluation.collection import Collection
from detexiv.search.translation import translate


class Command(BaseCommand):
    help = (
        "Search for papers by the titles that their authors wrote in Chinese, and "
        "score the results. This fails if they are not the recorded ones, which the "
        "site shows. New ones must not be worse."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--translator",
            metavar="URL",
            help="also use the translation model that runs at this address",
        )
        parser.add_argument(
            "--record",
            action="store_true",
            help="record new results, which also needs --translator",
        )

    def handle(self, translator, record, **options):
        if translator:
            requests.get(f"{translator}/health", timeout=10).raise_for_status()
        elif record:
            raise CommandError("The site also shows the results with --translator.")

        recorded = results.load_chinese_titles()
        titles = find_papers(recorded, translator, Collection(self.stdout.write))
        have_changed = False
        self.stdout.write("Right papers among the first results for titles in Chinese:")
        for way in titles[0]["positions"]:
            new, old = (results.as_questions(each, way) for each in (titles, recorded))
            self.stdout.write(f"{results.calculate_score(new)}% ({way})")
            have_changed |= results.have_changed(new, old)

        if not have_changed:
            return
        new, old = (
            results.calculate_score(results.as_questions(each, "lists"))
            for each in (titles, recorded)
        )
        if new < old:
            raise CommandError(f"The recorded translations were better, with {old}%.")
        if not record:
            raise CommandError(
                "These are not the recorded results. Record them with --record."
            )
        results.save_chinese_titles(titles)


def find_papers(titles, translator, collection):
    """Search for papers by their titles in Chinese, and add their positions."""
    collection.remove_chinese()
    searches = [make_searches(title, translator) for title in titles]
    found = iter(collection.find([text for each in searches for text in each.values()]))
    return [
        {**title, "positions": {way: next(found).get(title["id"]) for way in ways}}
        for title, ways in zip(titles, searches, strict=True)
    ]


def make_searches(title, translator):
    """Return what to search for, with several ways to translate a title."""
    searches = {
        "untranslated": title["chinese"],
        "lists": translate_like_site(title["chinese"]),
        "english": title["english"],
    }
    if translator:
        # If the model fails, the site uses the lists instead, and only the log tells.
        with TestCase().assertNoLogs("detexiv.search.translation"):
            searches["model"] = translate_like_site(title["chinese"], translator)
    return searches


def translate_like_site(text, translator=""):
    translation = translate(text, translator)
    return translation.text if translation else text
