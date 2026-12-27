import logging

from django.conf import settings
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
from detexiv.search.client import connect
from detexiv.search.query import search
from detexiv.sources import arxiv

from .forms import SearchOptions

MAX_QUERY_LENGTH = 300
PAGE_SIZE = 20
MAX_PAGES = 10
PAGE_NUMBERS = {str(number): number for number in range(1, MAX_PAGES + 1)}

logger = logging.getLogger(__name__)


def home(request):
    return render(request, "web/home.html")


def search_papers(request):
    query = " ".join(request.GET.get("q", "").split())[:MAX_QUERY_LENGTH]
    if not query:
        return redirect("home")
    arxiv_id = arxiv.find_id(query)
    if arxiv_id and get_arxiv_records().filter(source_id=arxiv_id).exists():
        return redirect("arxiv-paper", arxiv_id)

    options = SearchOptions(request.GET)
    options.is_valid()  # fills cleaned_data
    page = PAGE_NUMBERS.get(request.GET.get("page"), 1)
    context = {"query": query, "options": options}
    try:
        found = search(
            connect(settings.OPENSEARCH_URL),
            settings.SEARCH_INDEX,
            query,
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

    # The index can still have papers that were deleted a moment ago.
    papers = Paper.objects.filter(records__deleted_at=None).prefetch_related("records")
    papers = papers.in_bulk([int(hit.id) for hit in found.hits])
    pages = min(-(-found.total // PAGE_SIZE), MAX_PAGES)
    context |= {
        "total": found.total,
        "results": [
            # OpenSearch has escaped the passage, except for its own <mark> tags.
            {
                "paper": papers[int(hit.id)],
                "passage": mark_safe(hit.passage),
                "found": hit.found,
                "missing": hit.missing,
            }
            for hit in found.hits
            if int(hit.id) in papers
        ],
        "page": page,
        "pages": pages,
        "previous_page": page - 1 if page > 1 else None,
        "next_page": page + 1 if page < pages else None,
    }
    return render(request, "web/search.html", context)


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
    }
    return render(request, "web/paper.html", context)


def evaluation(request):
    """Show how good the search is, and for which questions it misses papers."""
    questions = results.load_questions()
    kinds = []
    for name in results.FIRST_RESULTS:
        these = [question for question in questions if question["kind"] == name]
        missing = [(each["question"], results.find_missing(each)) for each in these]
        wrong = [(question, papers) for question, papers in missing if papers]
        kinds.append({"name": name, "total": len(these), "wrong": wrong})
    context = {
        "rankings": results.load_rankings(),
        "kinds": kinds,
        "depth": results.DEPTH,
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
