"""Compute what papers are about, so that searches can find them by meaning."""

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, OuterRef
from django.utils import timezone

from detexiv.search import meaning

from .models import Paper, SourceRecord, Vector


def get_papers_without_vector():
    """Return the papers of this site that need a vector, the newest ones first."""
    records = SourceRecord.objects.filter(
        paper=OuterRef("pk"),
        deleted_at=None,
        categories__overlap=settings.ARXIV_CATEGORIES,
    )
    return (
        Paper.objects.filter(Exists(records))
        .exclude(vector__name=meaning.NAME, vector__computed_at__gte=F("changed_at"))
        .order_by("-first_version_at", "pk")
    )


def compute_vectors(limit):
    """Compute the vectors of some papers, and return them without saving them.

    This takes a while. Other jobs may change the papers in the meantime.
    """
    now = timezone.now()
    papers = get_papers_without_vector()[:limit]
    model = meaning.Model(settings.MODEL_FOLDER)
    return [
        Vector(
            paper=paper,
            name=meaning.NAME,
            numbers=model.read_paper(paper.title, paper.abstract),
            computed_at=now,
        )
        for paper in papers
    ]


def save_vectors(vectors):
    """Save vectors. The next update of the search index makes them searchable."""
    with transaction.atomic():
        Vector.objects.bulk_create(
            vectors,
            update_conflicts=True,
            unique_fields=["paper"],
            update_fields=["name", "content", "computed_at"],
        )
        ids = [vector.paper_id for vector in vectors]
        Paper.objects.filter(pk__in=ids).update(indexed_at=None)
