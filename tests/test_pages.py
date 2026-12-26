"""The search page and the paper pages, with the 40 papers of the saved response."""

import re

import pytest
from django.db import OperationalError
from django.urls import reverse
from django.utils.timezone import now

from detexiv.papers.models import Paper, SourceRecord
from detexiv.web import views

pytestmark = pytest.mark.django_db


def get_text(response):
    """Return the response with every run of whitespace turned into one space."""
    return " ".join(response.text.split())


def test_search_page(client, index, django_assert_max_num_queries):
    with django_assert_max_num_queries(2):
        response = client.get("/search", {"q": "google distance"})

    assert response.status_code == 200
    assert not response.cookies
    text = get_text(response)
    assert "papers for <strong>google distance</strong>" in text
    assert '<a href="/arxiv/cs/0412098">The Google Similarity Distance</a>' in text
    assert "Rudi Cilibrasi, Paul M. B. Vitanyi" in text
    assert "21 December 2004 · cs.CL, cs.AI, cs.DB, cs.IR, cs.LG" in text
    assert "<mark>Google</mark>" in text


def test_long_author_lists_are_shortened(client, index):
    response = client.get("/search", {"q": '"DeepXiv-SDK"'})

    authors = Paper.objects.get(records__source_id="2603.00084").authors
    assert len(authors) == 14
    assert f"{authors[9]} and 4 more" in get_text(response)
    assert authors[10] not in response.text


def test_search_page_escapes_the_query(client, index):
    response = client.get("/search", {"q": "<script>alert(1)</script>"})

    assert "<script>" not in response.text
    assert "&lt;script&gt;" in response.text


def test_search_results_are_divided_into_pages(client, index):
    def get_page(number):
        response = client.get("/search", {"q": "we", "page": number})
        return re.findall(r'<h2><a href="(.+?)"', response.text), get_text(response)

    first, first_text = get_page(1)
    second, second_text = get_page(2)

    assert len(first) == 20
    assert 0 < len(second) < 20
    assert not set(first) & set(second)
    assert "Page 1 of 2" in first_text
    assert "?q=we&amp;page=2" in first_text
    assert "Previous" not in first_text
    assert "Page 2 of 2" in second_text
    assert "?q=we&amp;page=1" in second_text
    assert "Next" not in second_text
    for number in ["0", "-1", "11", "two", "9" * 5000]:
        assert get_page(number)[0] == first


def test_search_page_has_at_most_10_pages(client, index, monkeypatch):
    monkeypatch.setattr(views, "PAGE_SIZE", 1)

    response = client.get("/search", {"q": "we", "page": 10})

    assert "Page 10 of 10" in response.text
    assert "Next" not in response.text


def test_result_pages_that_are_gone_lead_to_the_first_one(client, index):
    response = client.get("/search", {"q": "google & co", "page": 9})

    assert response.headers["Location"] == "/search?q=google+%26+co"


@pytest.mark.parametrize("query", ["zzzzzz", "9999.99999"])
def test_search_page_without_results(client, index, query):
    response = client.get("/search", {"q": query})

    assert response.status_code == 200
    assert f"No papers match <strong>{query}</strong>" in response.text


def test_search_page_without_a_query_leads_home(client):
    assert client.get("/search").headers["Location"] == "/"
    assert client.get("/search", {"q": " "}).headers["Location"] == "/"


@pytest.mark.parametrize(
    "query", ["cs/0412098", "https://arxiv.org/abs/cs/0412098v3", "arXiv:cs/0412098"]
)
def test_arxiv_ids_lead_to_the_paper(client, papers, query):
    response = client.get("/search", {"q": query})

    assert response.headers["Location"] == "/arxiv/cs/0412098"


def test_deleted_papers_leave_the_results_before_the_index_changes(client, index):
    address = "/search?q=google+similarity"
    assert "The Google Similarity Distance" in client.get(address).text

    SourceRecord.objects.filter(source_id="cs/0412098").update(deleted_at=now())
    assert "The Google Similarity Distance" not in client.get(address).text


def test_search_page_without_opensearch(client, settings, caplog):
    settings.OPENSEARCH_URL = "http://127.0.0.1:9"

    response = client.get("/search", {"q": "something private"})

    assert response.status_code == 503
    assert "Search is not available right now" in response.text
    assert "Search failed: ConnectionError" in caplog.text
    assert "private" not in caplog.text


def test_paper_page(client, papers):
    response = client.get("/arxiv/cs/0412098")

    assert response.status_code == 200
    assert not response.cookies
    text = get_text(response)
    assert "<title>The Google Similarity Distance · Detexiv</title>" in text
    assert "Rudi Cilibrasi, Paul M. B. Vitanyi" in text
    assert "Words and phrases acquire meaning from the way they are used" in text
    assert "<dd>21 December 2004</dd>" in text
    assert "<dd>30 May 2007 (version 3)</dd>" in text
    assert "<dd>cs.CL, cs.AI, cs.DB, cs.IR, cs.LG</dd>" in text
    assert "<dd>15 pages, 10 figures; changed some text/figures/" in text
    assert "<dd>R.L. Cilibrasi, P.M.B. Vitanyi, The Google Similarity Distance" in text
    assert 'href="https://arxiv.org/abs/cs/0412098"' in text
    assert 'href="https://arxiv.org/pdf/cs/0412098"' in text


def test_paper_page_links_to_code_and_to_the_published_version(client, papers):
    code = "https://github.com/DeepXiv/deepxiv_sdk"
    doi = "https://doi.org/10.1103/PhysRevE.83.046101"

    assert f'<a href="{code}"' in client.get("/arxiv/2603.00084").text
    assert f'<a href="{doi}"' in client.get("/arxiv/1009.2913").text


def test_paper_page_cleans_dois(client, papers):
    doi = r"10.1007/11766278\_34"
    SourceRecord.objects.filter(source_id="cs/0412098").update(doi=f"{doi} {doi}")

    response = client.get("/arxiv/cs/0412098")

    assert response.text.count('href="https://doi.org/10.1007/11766278_34"') == 1


def test_paper_page_only_shows_details_that_exist(client, papers):
    response = client.get("/arxiv/2612.35723")

    assert "Submitted" in response.text
    for name in ["Last revised", "Comments", "Published in", "DOI"]:
        assert name not in response.text


@pytest.mark.parametrize("arxiv_id", ["cs/0412098v2", "cs.CL/0412098"])
def test_every_paper_has_one_address(client, papers, arxiv_id):
    response = client.get(reverse("arxiv-paper", args=[arxiv_id]))

    assert response.headers["Location"] == "/arxiv/cs/0412098"


def test_pages_of_deleted_papers_are_gone(client, papers):
    SourceRecord.objects.filter(source_id="cs/0412098").update(deleted_at=now())

    assert client.get("/arxiv/cs/0412098").status_code == 404
    assert client.get("/arxiv/1009.2913").status_code == 200


@pytest.mark.parametrize("path", ["/arxiv/9999.99999", "/arxiv/nonsense", "/nonsense"])
def test_unknown_addresses(client, path):
    response = client.get(path)

    assert response.status_code == 404
    assert "<h1>Page not found</h1>" in response.text


def test_unexpected_errors(client, monkeypatch):
    def fail():
        raise OperationalError

    monkeypatch.setattr(views, "get_arxiv_records", fail)
    client.raise_request_exception = False

    response = client.get("/arxiv/cs/0412098")

    assert response.status_code == 500
    assert "<h1>Something went wrong</h1>" in response.text
