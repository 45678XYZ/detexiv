"""Copy papers from the database into the search index."""

from django.conf import settings
from django.db.models import F, Q
from django.utils import timezone

from detexiv.search import index
from detexiv.search.client import connect

from .models import Paper


def update_index():
    """Make all changes to the papers searchable, and return the number of papers.

    If there is no index yet or if its structure is out of date, this builds a new one.
    """
    client = connect(settings.OPENSEARCH_URL, timeout=60)
    if not index.is_up_to_date(client, settings.SEARCH_INDEX):
        return rebuild_index()
    now = timezone.now()
    papers = Paper.objects.filter(
        Q(indexed_at=None) | Q(indexed_at__lt=F("changed_at"))
    )
    index.update_index(client, settings.SEARCH_INDEX, get_documents(papers))
    return papers.update(indexed_at=now)


def rebuild_index():
    """Build a new search index from all papers, and return their number.

    Without papers, there is no index either. The site then says that it is new.
    """
    if not Paper.objects.exists():
        return 0
    client = connect(settings.OPENSEARCH_URL, timeout=60)
    now = timezone.now()
    index.rebuild_index(
        client, settings.SEARCH_INDEX, get_documents(Paper.objects.all())
    )
    return Paper.objects.update(indexed_at=now)


def get_documents(papers):
    for paper in papers.prefetch_related("records").iterator(chunk_size=1000):
        yield paper.pk, paper.to_document()
