from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from detexiv.evaluation import litsearch, results
from detexiv.search.client import connect
from detexiv.search.index import rebuild_index
from detexiv.search.query import RANKING, search

FOLDER = settings.BASE_DIR / ".cache" / "litsearch"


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
        questions = answer_questions()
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
            if questions != results.load_questions():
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


def answer_questions():
    """Search for the papers of the benchmark, and return where the right ones are."""
    client = connect(settings.OPENSEARCH_URL, timeout=60)
    index = f"{settings.SEARCH_INDEX}-litsearch"
    papers = litsearch.load_papers(FOLDER)
    # If scores are equal, the search shows newer papers first. The benchmark has no
    # dates, so its IDs take their place.
    documents = ((id, {**paper, "submitted_at": id}) for id, paper in papers.items())
    rebuild_index(client, index, documents)

    def answer(question):
        hits = search(client, index, question["question"], limit=results.DEPTH).hits
        positions = {hit.id: position for position, hit in enumerate(hits, 1)}
        right_papers = [
            {
                "id": id,
                "title": papers[id]["title"],
                "position": positions.get(str(id)),
            }
            for id in question["papers"]
        ]
        return {**question, "papers": right_papers}

    with ThreadPoolExecutor(4) as pool:
        questions = list(pool.map(answer, litsearch.load_questions(FOLDER)))
    client.indices.delete(index=f"{index}.*")
    return questions
