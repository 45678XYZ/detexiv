from datetime import date
from xml.etree import ElementTree

import pytest
import requests

from detexiv.sources import arxiv
from detexiv.sources.arxiv_categories import CATEGORIES


@pytest.mark.parametrize(
    ("text", "arxiv_id"),
    [
        ("2510.25401", "2510.25401"),
        (" 0704.0001v2 ", "0704.0001"),
        ("arXiv:2510.25401v2 [cs.IR] 11 Dec 2025", "2510.25401"),
        ("https://arxiv.org/abs/2510.25401", "2510.25401"),
        ("http://www.arxiv.org/pdf/2510.25401v6.pdf", "2510.25401"),
        ("arxiv.org/html/2510.25401v1#S3?x=1", "2510.25401"),
        ("https://doi.org/10.48550/arXiv.2510.25401", "2510.25401"),
        ("doi:10.48550/arXiv.2510.25401", "2510.25401"),
        ("10.48550/arXiv.cs/0412098", "cs/0412098"),
        ("cs/0412098", "cs/0412098"),
        ("CS.CL/0412098v3", "cs/0412098"),
        ("https://arxiv.org/abs/cmp-lg/9404001/", "cmp-lg/9404001"),
        ("2510.25401 and 2510.25402", None),
        ("attention/dropout", None),
        ("GPT 3.5", None),
        ("", None),
    ],
)
def test_ids_are_found_in_links_and_citations(text, arxiv_id):
    assert arxiv.find_id(text) == arxiv_id


@pytest.mark.parametrize(
    ("category", "set_name"),
    [
        ("cs.IR", "cs:cs:IR"),
        ("q-bio.NC", "q-bio:q-bio:NC"),
        ("hep-th", "physics:hep-th"),
        ("math-ph", "physics:math-ph"),
        ("cond-mat.dis-nn", "physics:cond-mat:dis-nn"),
    ],
)
def test_every_category_is_a_set(category, set_name):
    assert category in CATEGORIES
    assert arxiv.get_set(category) == set_name


def test_client_follows_the_pages_of_a_category(fake_arxiv, first_answer, last_answer):
    fake = fake_arxiv(first_answer, last_answer)

    pages = list(arxiv.Client().get_pages("cs.IR"))

    assert [len(page.records) for page in pages] == [40, 40]
    assert pages[0].sent_on == date(2026, 12, 24)
    (first_time, first), (second_time, second) = fake.requests
    assert first == {
        "verb": "ListRecords",
        "metadataPrefix": "arXivRaw",
        "set": "cs:cs:IR",
    }
    assert second.keys() == {"verb", "resumptionToken"}
    # arXiv's limit, which also counts a command that has just ended
    assert first_time - fake.start >= 3
    assert second_time - first_time >= 3


def test_client_asks_for_changes_since_a_date(fake_arxiv, first_answer, last_answer):
    fake = fake_arxiv(first_answer, last_answer)

    list(arxiv.Client().get_pages("cs.IR", since=date(2026, 12, 24)))

    (_, first), (_, second) = fake.requests
    assert first["from"] == "2026-12-24"
    assert "from" not in second  # the token stands for it


def test_client_waits_as_long_as_arxiv_asks(fake_arxiv):
    fake = fake_arxiv((503, {"Retry-After": "30"}, b""), (200, {}, b"<answer/>"))

    assert arxiv.Client().fetch({}).tag == "answer"
    (first_time, _), (second_time, _) = fake.requests
    assert second_time - first_time == 30


def test_client_does_not_wait_for_hours(fake_arxiv):
    fake = fake_arxiv((503, {"Retry-After": "86400"}, b""), (200, {}, b"<answer/>"))
    client = arxiv.Client()

    with pytest.raises(requests.HTTPError):
        client.fetch({})
    with pytest.raises(arxiv.ArxivError, match="86400 seconds"):
        client.fetch({})  # for another category
    assert len(fake.requests) == 1


def test_client_repeats_requests_after_damaged_answers(fake_arxiv):
    fake = fake_arxiv((200, {}, b"<answer"), (200, {}, b"<answer/>"))

    assert arxiv.Client().fetch({}).tag == "answer"
    assert not fake.answers


def test_client_gives_up_after_five_more_tries(fake_arxiv):
    fake = fake_arxiv(*[(500, {}, b"")] * 6, (200, {}, b"<answer/>"))
    client = arxiv.Client()

    with pytest.raises(requests.HTTPError):
        client.fetch({})
    assert len(fake.requests) == 6

    client.fetch({})  # for another category
    (last_try, _), (next_request, _) = fake.requests[-2:]
    assert next_request - last_try >= 3


def test_only_answers_about_changes_can_be_empty(fake_arxiv, first_answer):
    empty = b"""
        <OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
          <responseDate>2026-12-26T05:30:00Z</responseDate>
          <error code="noRecordsMatch">Nothing has changed.</error>
        </OAI-PMH>
    """
    fake_arxiv(*[(200, {}, empty)] * 2, first_answer, (200, {}, empty))
    client = arxiv.Client()

    pages = client.get_pages("cs.IR", since=date(2026, 12, 24))
    assert list(pages) == [arxiv.Page(sent_on=date(2026, 12, 26))]

    with pytest.raises(arxiv.ArxivError, match="noRecordsMatch"):
        list(client.get_pages("cs.IR"))
    with pytest.raises(arxiv.ArxivError, match="noRecordsMatch"):  # on the second page
        list(client.get_pages("cs.IR", since=date(2026, 12, 24)))


def test_deleted_and_unreadable_records_do_not_block_others(arxiv_page):
    root = ElementTree.parse(arxiv_page).getroot()
    [first, second, third, *_] = root.iter(
        "{http://www.openarchives.org/OAI/2.0/}record"
    )
    first[0].set("status", "deleted")
    first.remove(first[1])
    second.remove(second[1])
    third[1][0].remove(third[1][0].find("{http://arxiv.org/OAI/arXivRaw/}title"))

    page = arxiv.read_page(root)

    assert page.deleted == ["2510.25401"]
    assert page.unreadable == ["2610.26339", "2605.00327"]
    assert len(page.records) == 37


def test_pages_without_any_readable_record_are_errors(arxiv_page):
    text = arxiv_page.read_text().replace("OAI/arXivRaw/", "OAI/arXivNew/")

    with pytest.raises(arxiv.ArxivError, match="2510.25401"):
        arxiv.read_page(ElementTree.fromstring(text))


def test_answers_without_papers_are_errors():
    root = ElementTree.fromstring("<html><body>Down for maintenance</body></html>")

    with pytest.raises(arxiv.ArxivError, match="Down for maintenance"):
        arxiv.read_page(root)
