from pathlib import Path

import pytest
import requests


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
