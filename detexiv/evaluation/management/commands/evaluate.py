from django.core.management.base import BaseCommand, CommandError

from detexiv.evaluation import litsearch, results
from detexiv.evaluation.collection import FOLDER, Collection
from detexiv.search.query import RANKING


class Command(BaseCommand):
    help = (
        "Score the search on the questions of the benchmark LitSearch. This fails if "
        "the results of the ranking are not the recorded ones, which the site shows. "
        "Rankings with a new name must not be worse than the one before."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--record",
            metavar="DESCRIPTION",
            help="record a new ranking, and describe it for visitors of the site",
        )

    def handle(self, record, **options):
        questions = answer_questions(Collection(self.stdout.write))
        scores = {
            kind: results.calculate_score([q for q in questions if q["kind"] == kind])
            for kind in results.FIRST_RESULTS
        }
        scores["all"] = results.calculate_score(questions)
        self.stdout.write(f"Right papers among the first results of {RANKING}:")
        for kind, score in scores.items():
            self.stdout.write(f"{score}% for {kind} questions")

        rankings = results.load_rankings()
        if any(ranking["name"] == RANKING for ranking in rankings):
            if results.have_changed(questions, results.load_questions()):
                raise CommandError(
                    "These are not the recorded results, so the ranking has changed. "
                    "Give it a new name in detexiv/search/query.py."
                )
            return
        if rankings and scores["all"] < rankings[-1]["all"]:
            raise CommandError("{name} was better, with {all}%.".format(**rankings[-1]))
        if not record:
            raise CommandError("This ranking is new. Record its results with --record.")
        ranking = {"name": RANKING, "description": record, **scores}
        results.save([*rankings, ranking], questions, litsearch.NOTICE)


def answer_questions(collection):
    """Search for the papers of the benchmark, and return where the right ones are."""
    questions = litsearch.load_questions(FOLDER)
    found = collection.find([question["question"] for question in questions])
    return [
        {
            **question,
            "papers": [
                {
                    "id": id,
                    "title": collection.papers[id]["title"],
                    "position": positions.get(id),
                }
                for id in question["papers"]
            ],
        }
        for question, positions in zip(questions, found, strict=True)
    ]
