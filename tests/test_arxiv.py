from xml.etree import ElementTree

import pytest
import requests

from detexiv.sources import arxiv


class FakeArxiv:
    """Gives prepared answers, on a clock that only moves while the client sleeps."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []
        self.now = 100

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def request(self, method, url, params, **kwargs):
        self.requests.append((self.now, params))
        response = requests.Response()
        response.status_code, response.headers, response._content = self.answers.pop(0)
        return response


@pytest.fixture
def fake_arxiv(monkeypatch):
    def start(*answers):
        fake = FakeArxiv(*answers)
        monkeypatch.setattr(requests.Session, "request", fake.request)
        monkeypatch.setattr(arxiv, "time", fake)
        return fake

    return start


def test_client_follows_the_pages_of_a_set(fake_arxiv, arxiv_page):
    first_page = arxiv_page.read_bytes()
    last_page = first_page.replace(b"resumptionToken", b"somethingElse")
    fake = fake_arxiv((200, {}, first_page), (200, {}, last_page))

    pages = list(arxiv.Client().get_pages("cs:cs:IR"))

    assert [len(records) for records in pages] == [40, 40]
    (first_time, first), (second_time, second) = fake.requests
    assert first == {
        "verb": "ListRecords",
        "metadataPrefix": "arXivRaw",
        "set": "cs:cs:IR",
    }
    assert second.keys() == {"verb", "resumptionToken"}
    assert second_time - first_time >= 3  # arXiv's limit


def test_client_waits_as_long_as_arxiv_asks(fake_arxiv):
    fake = fake_arxiv((503, {"Retry-After": "30"}, b""), (200, {}, b"<answer/>"))

    assert arxiv.Client().fetch({}).tag == "answer"
    assert [time for time, _ in fake.requests] == [100, 130]


def test_client_repeats_requests_after_damaged_answers(fake_arxiv):
    fake = fake_arxiv((200, {}, b"<answer"), (200, {}, b"<answer/>"))

    assert arxiv.Client().fetch({}).tag == "answer"
    assert not fake.answers


def test_client_gives_up_after_five_more_tries(fake_arxiv):
    fake = fake_arxiv(*[(500, {}, b"")] * 6)

    with pytest.raises(requests.HTTPError):
        arxiv.Client().fetch({})
    assert not fake.answers


def test_answers_without_papers_are_errors():
    root = ElementTree.fromstring("<html><body>Down for maintenance</body></html>")

    with pytest.raises(arxiv.ArxivError, match="Down for maintenance"):
        arxiv.read_page(root)
