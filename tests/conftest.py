from pathlib import Path
from xml.etree import ElementTree

import pytest
import requests

from detexiv.papers.harvesting import save_page
from detexiv.papers.indexing import rebuild_index
from detexiv.search.client import connect
from detexiv.sources import arxiv


@pytest.fixture(autouse=True)
def no_requests_to_arxiv(monkeypatch):
    """The limits of arXiv apply to tests too, so these use saved responses."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to contact arXiv")

    monkeypatch.setattr(requests.Session, "send", refuse)


class FakeArxiv:
    """Gives prepared answers, on a clock that only moves while the client sleeps."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []
        self.start = self.now = 100

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def request(self, method, url, params, **kwargs):
        self.requests.append((self.now, params))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        response = requests.Response()
        response.status_code, response.headers, response._content = answer
        return response


@pytest.fixture
def fake_arxiv(monkeypatch):
    """Call this with the answers.

    Each one is an exception, or a tuple of a status, headers, and content.
    """

    def start(*answers):
        fake = FakeArxiv(*answers)
        monkeypatch.setattr(requests.Session, "request", fake.request)
        monkeypatch.setattr(arxiv, "time", fake)
        return fake

    return start


@pytest.fixture
def arxiv_page():
    """A saved response from arXiv with 40 papers."""
    return Path(__file__).parent / "data" / "arxiv_page.xml"


@pytest.fixture
def first_answer(arxiv_page):
    """An answer with 40 papers that leads to another page."""
    return 200, {}, arxiv_page.read_bytes()


@pytest.fixture
def last_answer(first_answer):
    """The same answer, but without the link to another page."""
    status, headers, content = first_answer
    return status, headers, content.replace(b"resumptionToken", b"somethingElse")


@pytest.fixture
def nothing_new():
    """An answer that says that there are no changes."""
    content = b"""
        <OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
          <responseDate>2026-12-26T05:30:00Z</responseDate>
          <error code="noRecordsMatch">Nothing has changed.</error>
        </OAI-PMH>
    """
    return 200, {}, content


@pytest.fixture(autouse=True)
def default_categories(settings):
    """The developer may have chosen others for the development site."""
    settings.ARXIV_CATEGORIES = ["cs.IR", "cs.CL"]


@pytest.fixture(autouse=True)
def no_translator(settings):
    """The development site may have one."""
    settings.TRANSLATOR_URL = ""


@pytest.fixture(autouse=True)
def separate_index(settings):
    """Tests must not touch the index that the development site uses."""
    settings.SEARCH_INDEX = "test-papers"


@pytest.fixture
def opensearch(settings, separate_index):
    client = connect(settings.OPENSEARCH_URL, timeout=60)
    yield client
    client.indices.delete(index=f"{settings.SEARCH_INDEX}*")


@pytest.fixture
def papers(db, arxiv_page):
    """Puts the saved papers into the database."""
    save_page(arxiv.read_page(ElementTree.parse(arxiv_page).getroot()))


@pytest.fixture
def index(papers, opensearch):
    """Makes the saved papers searchable."""
    rebuild_index()
