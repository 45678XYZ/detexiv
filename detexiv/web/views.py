import logging
import textwrap
from functools import cache

from django.conf import settings
from django.contrib.humanize.templatetags.humanize import ordinal
from django.db import Error, connection
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from opensearchpy.exceptions import NotFoundError, OpenSearchException

from detexiv.evaluation import results
from detexiv.papers.cleaning import clean_text
from detexiv.papers.models import Paper, SourceRecord
from detexiv.papers.schedule import get_last_update
from detexiv.search.client import connect
from detexiv.search.meaning import Model, can_read
from detexiv.search.query import DEPTH, find_similar, search
from detexiv.search.translation import look_up, translate
from detexiv.sources import arxiv

from .forms import SearchOptions

MAX_QUERY_LENGTH = 300
PAGE_SIZE = 20
MAX_PAGES = DEPTH // PAGE_SIZE
PAGE_NUMBERS = {str(number): number for number in range(1, MAX_PAGES + 1)}

logger = logging.getLogger(__name__)


def home(request):
    context = {
        "has_translator": bool(settings.TRANSLATOR_URL),
        "updated_at": get_last_update(),
    }
    return render(request, "web/home.html", context)


def search_papers(request):
    query = get_text(request, "q")
    if not query:
        return redirect("home")
    arxiv_id = arxiv.find_id(query)
    if arxiv_id and get_arxiv_records().filter(source_id=arxiv_id).exists():
        return redirect("arxiv-paper", arxiv_id)
    if not can_read(query) and (
        translation := translate(query, settings.TRANSLATOR_URL)
    ):
        # The address contains the English text, so that people can correct it, and so
        # that other pages and filters do not need another translation.
        parameters = request.GET.copy()
        parameters["q"], parameters["original"] = shorten(translation.text), query
        return redirect(reverse("search", query=parameters))

    options = SearchOptions(request.GET)
    options.is_valid()  # fills cleaned_data
    page = PAGE_NUMBERS.get(request.GET.get("page"), 1)
    context = {
        "query": query,
        "is_english": can_read(query),
        "options": options,
        **describe_translation(request, query),
    }
    is_ranked = options.cleaned_data.get("sort") != "newest"
    try:
        found = search(
            connect(settings.OPENSEARCH_URL),
            settings.SEARCH_INDEX,
            query,
            get_model(),
            **options.cleaned_data,
            offset=(page - 1) * PAGE_SIZE,
            limit=PAGE_SIZE,
        )
    except OpenSearchException as error:
        # The message could contain the query, which must not appear in logs.
        logger.error("Search failed: %s", type(error).__name__)
        # A new site has no index until it has papers.
        context["is_new"] = isinstance(error, NotFoundError)
        return render(request, "web/search_down.html", context, status=503)
    if page > 1 and not found.hits:
        # There are fewer results than when somebody saved this address.
        parameters = request.GET.copy()
        del parameters["page"]
        return redirect(reverse("search", query=parameters))

    papers = get_papers(hit.id for hit in found.hits)
    pages = min(-(-found.total // PAGE_SIZE), MAX_PAGES)
    context |= {
        "total": found.total,
        "only_best": is_ranked and found.total == DEPTH,
        "results": [
            # OpenSearch has escaped the passage, except for its own <mark> tags.
            {
                "paper": papers[hit.id],
                "passage": mark_safe(hit.passage),
                "evidence": " · ".join(explain(hit)) if is_ranked else "",
            }
            for hit in found.hits
            if hit.id in papers
        ],
        "page": page,
        "pages": pages,
        "previous_page": page - 1 if page > 1 else None,
        "next_page": page + 1 if page < pages else None,
    }
    return render(request, "web/search.html", context)


def get_papers(ids):
    """Return papers by the IDs that they have in the search index.

    The index can still have papers that were deleted a moment ago. They are left out.
    """
    papers = Paper.objects.filter(records__deleted_at=None).prefetch_related("records")
    papers = papers.in_bulk([int(id) for id in ids])
    return {str(id): paper for id, paper in papers.items()}


def get_text(request, name):
    """Return a parameter without unnecessary spaces, and not longer than allowed."""
    return " ".join(request.GET.get(name, "").split())[:MAX_QUERY_LENGTH]


def shorten(text):
    """Return as many words of a text as a query can have."""
    return textwrap.shorten(text, MAX_QUERY_LENGTH, placeholder="")


def describe_translation(request, query):
    """Return what a query was translated from, and which parts got no translation."""
    original = get_text(request, "original")
    known = look_up(original)
    return {
        "original": original,
        # If the texts differ, the translation is by the model.
        "left_out": known.left_out if known and shorten(known.text) == query else [],
    }


def explain(hit):
    """Give the reasons why a paper is in its place, in short texts."""
    if hit.found and hit.missing:
        yield f"Contains: {', '.join(hit.found)}"
        yield f"Missing: {', '.join(hit.missing)}"
    elif len(hit.missing) > 1:
        yield "Contains none of the words"
    elif hit.missing:
        yield f"Missing: {hit.missing[0]}"
    elif len(hit.found) > 1:
        yield "Contains every word"
    if hit.place_by_meaning:
        yield f"{ordinal(hit.place_by_meaning)} by meaning"
        if hit.place_by_words:
            yield f"{ordinal(hit.place_by_words)} by words"


@cache
def get_model():
    """Return the model for search by meaning, which every process loads only once.

    If this computer cannot use it, return None, and then only words count.
    """
    try:
        return Model(settings.MODEL_FOLDER)
    except Exception:
        logger.exception("Search by meaning does not work")
        return None


def arxiv_paper(request, arxiv_id):
    known_id = arxiv.find_id(arxiv_id)
    record = get_object_or_404(get_arxiv_records(), source_id=known_id)
    if arxiv_id != known_id:
        return redirect("arxiv-paper", known_id)
    comments, journal_ref, dois = (
        clean_text(text)[0]
        for text in (record.comments, record.journal_ref, record.doi)
    )
    context = {
        "paper": record.paper,
        "record": record,
        "comments": comments,
        "journal_ref": journal_ref,
        "dois": dict.fromkeys(dois.split()),  # some records repeat their DOI
        "similar_papers": find_similar_papers(record.paper),
    }
    return render(request, "web/paper.html", context)


def find_similar_papers(paper):
    """Return the most similar papers. If the search does not work, there are none."""
    try:
        ids = find_similar(
            connect(settings.OPENSEARCH_URL),
            settings.SEARCH_INDEX,
            str(paper.pk),
            categories=settings.ARXIV_CATEGORIES,
        )
    except OpenSearchException as error:
        logger.error("Similar papers are missing: %s", type(error).__name__)
        return []
    papers = get_papers(ids)
    return [papers[id] for id in ids if id in papers]


def evaluation(request):
    """Show how good the search is, and for which questions it misses papers."""
    questions = results.load_questions()
    titles = results.load_chinese_titles()
    ways = {way: results.as_questions(titles, way) for way in titles[0]["positions"]}
    groups = {
        f"{kind} questions": [each for each in questions if each["kind"] == kind]
        for kind in results.FIRST_RESULTS
    }
    groups["titles in Chinese"] = ways["model" if settings.TRANSLATOR_URL else "lists"]
    context = {
        "rankings": results.load_rankings(),
        "titles": titles,
        "title_scores": {
            way: results.calculate_score(each) for way, each in ways.items()
        },
        "has_translator": bool(settings.TRANSLATOR_URL),
        "groups": [
            {
                "name": name,
                "total": len(group),
                "wrong": [
                    (each["question"], missing)
                    for each in group
                    if (missing := results.find_missing(each))
                ],
            }
            for name, group in groups.items()
        ],
        "depth": DEPTH,
    }
    return render(request, "web/evaluation.html", context)


def get_arxiv_records():
    """Return the records of all papers that this site shows."""
    return SourceRecord.objects.select_related("paper").filter(
        source=SourceRecord.Source.ARXIV,
        categories__overlap=settings.ARXIV_CATEGORIES,
        deleted_at=None,
    )


@never_cache
def health(request):
    """Tell monitoring whether the site can reach everything it needs."""
    services = {"database": database_responds(), "search": search_responds()}
    return JsonResponse(
        {"version": settings.VERSION, **services},
        status=200 if all(services.values()) else 503,
    )


def database_responds():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Error:
        return False
    return True


def search_responds():
    return connect(settings.OPENSEARCH_URL).ping()
