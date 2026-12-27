"""The vectors of papers, which make them searchable by meaning."""

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from detexiv.papers.indexing import update_index
from detexiv.papers.locking import LOCK_ID
from detexiv.papers.models import Paper, SourceRecord
from detexiv.papers.vectors import (
    compute_vectors,
    get_papers_without_vector,
    save_vectors,
)
from detexiv.search import meaning
from detexiv.search.query import search


@pytest.fixture
def find(opensearch, settings):
    """Search by meaning, and return the titles of the most similar papers."""
    model = meaning.Model(settings.MODEL_FOLDER)

    def find(question):
        hits = search(opensearch, settings.SEARCH_INDEX, question, model).hits
        hits = [hit for hit in hits if hit.place_by_meaning]
        hits.sort(key=lambda hit: hit.place_by_meaning)
        return [Paper.objects.get(pk=hit.id).title for hit in hits]

    return find


QUESTION = "understanding language with the internet"
ANSWER = "The Google Similarity Distance"


def test_papers_with_vectors_can_be_found_by_meaning(index, find):
    assert find(QUESTION) == []

    call_command("compute_vectors")

    assert find(QUESTION)[0] == ANSWER
    assert compute_vectors(limit=100) == []
    assert update_index() == 0


def test_newest_papers_get_their_vectors_first(papers):
    save_vectors(compute_vectors(limit=3))

    dates = Paper.objects.order_by("-first_version_at").values_list("first_version_at")
    paper = Paper.objects.filter(vector=None).latest("first_version_at")
    assert (paper.first_version_at,) == dates[3]
    assert get_papers_without_vector().count() == 37


def test_changed_papers_need_a_new_vector(index, find):
    call_command("compute_vectors")
    paper = Paper.objects.get(title=ANSWER)
    old = paper.vector.numbers

    paper.title, paper.abstract = "Cooking", "Recipes with tomatoes and garlic."
    paper.changed_at = timezone.now()
    paper.save()
    update_index()

    assert [each.pk for each in get_papers_without_vector()] == [paper.pk]
    assert find(QUESTION)[0] == "Cooking"  # with the old vector
    call_command("compute_vectors")
    assert find("What can I cook?")[0] == "Cooking"
    assert "Cooking" not in find(QUESTION)
    paper.refresh_from_db()
    assert paper.vector.numbers != old
    assert not get_papers_without_vector().exists()


def test_papers_can_change_while_the_model_is_reading(papers, monkeypatch):
    read_paper = meaning.Model.read_paper

    def read_and_change(self, title, abstract):
        # From another connection, because a job that has the lock can take it again.
        other = connection.copy()
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [LOCK_ID])
            assert cursor.fetchone() == (True,)
        other.close()
        # Such a change can have started long before it becomes visible.
        start = timezone.now() - timedelta(minutes=1)
        Paper.objects.filter(title=title).update(title="Another", changed_at=start)
        return read_paper(self, title, abstract)

    with monkeypatch.context() as patch:
        patch.setattr(meaning.Model, "read_paper", read_and_change)
        call_command("compute_vectors", limit=1)

    assert get_papers_without_vector().filter(title="Another").exists()


def test_wrong_clocks_do_not_lead_to_the_same_vectors_again(papers):
    Paper.objects.update(changed_at=timezone.now() + timedelta(days=1))

    save_vectors(compute_vectors(limit=1))

    assert get_papers_without_vector().count() == 39


def test_vectors_with_another_name_are_replaced_but_not_used(index, find, monkeypatch):
    call_command("compute_vectors")

    monkeypatch.setattr(meaning, "NAME", "another model")
    assert get_papers_without_vector().count() == 40
    call_command("rebuild_index")
    assert find(QUESTION) == []

    call_command("compute_vectors")
    assert find(QUESTION)[0] == ANSWER
    assert not get_papers_without_vector().exists()


def test_only_papers_that_the_site_shows_get_a_vector(papers, settings):
    record = SourceRecord.objects.filter(categories=["cs.IR"]).first()
    hidden = SourceRecord.objects.exclude(categories__contains=["cs.CL"]).count()

    SourceRecord.objects.filter(pk=record.pk).update(deleted_at=timezone.now())
    assert get_papers_without_vector().count() == 39
    assert record.paper not in get_papers_without_vector()

    settings.ARXIV_CATEGORIES = ["cs.CL"]
    assert get_papers_without_vector().count() == 40 - hidden


def test_command_reports_its_progress(index, find, monkeypatch, capsys):
    monkeypatch.setattr("detexiv.papers.management.commands.compute_vectors.STEP", 15)

    call_command("compute_vectors", limit=20)
    call_command("compute_vectors")
    call_command("compute_vectors")

    assert capsys.readouterr().out.splitlines() == [
        "Papers with new vectors: 15, 25 to go in about 0 min",
        "Papers with new vectors: 5, 20 to go in about 0 min",
        "Papers with new vectors: 15, 5 to go in about 0 min",
        "Papers with new vectors: 5",
    ]
    assert find(QUESTION)[0] == ANSWER
