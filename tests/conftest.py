from pathlib import Path

import pytest
import requests

from detexiv.search.client import connect


@pytest.fixture(autouse=True)
def no_requests_to_arxiv(monkeypatch):
    """The limits of arXiv apply to tests too, so these use saved responses."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to contact arXiv")

    monkeypatch.setattr(requests.Session, "request", refuse)


@pytest.fixture
def arxiv_page():
    """A saved response from arXiv with 40 papers."""
    return Path(__file__).parent / "data" / "arxiv_page.xml"


@pytest.fixture(autouse=True)
def separate_index(settings):
    """Tests must not touch the index that the development site uses."""
    settings.SEARCH_INDEX = "test-papers"


@pytest.fixture
def opensearch(settings, separate_index):
    client = connect(settings.OPENSEARCH_URL, timeout=60)
    yield client
    client.indices.delete(index=f"{settings.SEARCH_INDEX}-*")
