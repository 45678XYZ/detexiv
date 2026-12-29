"""The search page and the paper pages, with the 40 papers of the saved response."""

import html
import re
from datetime import datetime
from functools import cache
from itertools import islice
from urllib.parse import urlsplit

import pytest
from django.core.management import call_command
from django.db import OperationalError
from django.http import QueryDict
from django.urls import reverse
from django.utils.timezone import now

from detexiv.papers.indexing import update_index
from detexiv.papers.models import Paper, SourceRecord
from detexiv.search import query as search_query
from detexiv.search import translation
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


def test_results_show_which_words_are_missing(client, index):
    def get_words(**parameters):
        text = get_text(client.get("/search", parameters))
        return re.findall(r'<p class="words"> ?(.+?) ?</p>', text)

    query = "google distance zzzzzz"
    assert "Contains: google, distance · Missing: zzzzzz" in get_words(q=query)
    assert "Contains every word" in get_words(q="google distance")
    assert get_words(q="google distance", sort="newest") == []
    assert get_words(q="google") == []


def test_results_show_their_places_in_both_rankings(client, index):
    def get_evidence(title, query, **parameters):
        """Return the last line of a result, or None if there is no such line."""
        text = get_text(client.get("/search", {"q": query, **parameters}))
        [result] = re.findall(f"{title}</a>(.+?)</li>", text)
        evidence = re.search('<p class="words">(.+?)</p>', result)
        return evidence and evidence[1]

    paper, query = "The Google Similarity Distance", "similarity of words"
    assert get_evidence(paper, query) == "Contains every word"
    assert get_evidence(paper, "google") is None

    call_command("compute_vectors")

    assert get_evidence(paper, query) == (
        "Contains every word · 1st by meaning · 1st by words"
    )
    assert get_evidence(paper, "google") == "1st by meaning · 1st by words"
    assert get_evidence(paper, query, sort="newest") is None
    paper = "Fast evaluation of union-intersection expressions"
    assert get_evidence(paper, query) == "Contains: words · Missing: similarity"


def test_heading_says_if_there_could_be_more_papers(client, index, monkeypatch):
    def get_heading(**parameters):
        text = get_text(client.get("/search", parameters))
        return re.search("<h1.*?> (.+?) </h1>", text)[1]

    monkeypatch.setattr(views, "DEPTH", 37)
    monkeypatch.setattr(search_query, "DEPTH", 37)

    best = "The best 37 papers for <strong>we</strong>"
    assert get_heading(q="we") == best
    assert get_heading(q="we", sort="unknown") == best
    assert get_heading(q="google") == "1 paper for <strong>google</strong>"
    newest = "37 papers with every word of <strong>we</strong>"
    assert get_heading(q="we", sort="newest") == newest


def test_search_works_on_computers_that_cannot_use_the_model(
    client, index, monkeypatch, caplog
):
    def fail(folder):
        raise RuntimeError("unknown processor")

    call_command("compute_vectors")
    monkeypatch.setattr(views, "Model", fail)
    monkeypatch.setattr(views, "get_model", cache(views.get_model.__wrapped__))

    for _ in range(2):
        text = get_text(client.get("/search", {"q": "google distance"}))

    assert "The Google Similarity Distance" in text
    assert "by meaning" not in text
    assert caplog.text.count("Search by meaning does not work") == 1
    assert "unknown processor" in caplog.text


def get_labels(response):
    """Return the labels of all papers on a page, without HTML."""
    labels = re.findall(r'<p class="labels">(.+?)</p>', get_text(response))
    return [" ".join(re.sub("<.+?>", "", label).split()) for label in labels]


def test_results_show_where_papers_were_published_and_their_code(client, index):
    response = client.get("/search", {"q": '"old histories"'})

    assert get_labels(response) == [
        "Venue: “Accepted at WSDM 2027 (Short Paper)” "
        "Code or data: github.com/jdding/old-histories-new-catalogs"
    ]
    address = "https://github.com/jdding/old-histories-new-catalogs"
    assert f'<a href="{address}" rel="nofollow">' in response.text


def test_results_can_be_limited_to_published_papers_and_those_with_code(client, index):
    def check(*names, **filters):
        response = client.get("/search", {"q": "we", **filters})
        labels = get_labels(response)
        assert len(labels) == response.text.count("<h2>") > 0
        assert all(name in label for label in labels for name in names)
        assert response.text.count(" checked") == len(filters)

    check("Venue: ", published="on")
    check("Code or data: ", code="on")
    check("Venue: ", "Code or data: ", published="on", code="on")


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
    parameters = {"q": "google & co", "category": "cs.IR", "page": 9}
    response = client.get("/search", parameters)

    assert response.headers["Location"] == "/search?q=google+%26+co&category=cs.IR"


def test_search_results_can_be_filtered(client, index):
    parameters = {"q": "we", "category": "cs.CL", "since": 2004, "until": 2012}
    response = client.get("/search", parameters)

    found = re.findall(r'<p class="details">(.+?)</p>', get_text(response))
    assert 0 < len(found) < 20
    for details in found:
        assert "cs.CL" in details
        assert 2004 <= int(re.search(r"\d{4}", details)[0]) <= 2012
    for value in ["cs.CL", "2004", "2012"]:
        assert f'<option value="{value}" selected>' in response.text


def test_newest_results_come_first(client, index):
    response = client.get("/search", {"q": "we propose", "sort": "newest"})

    text = get_text(response)
    assert "papers with every word of <strong>we propose</strong>" in text
    dates = re.findall(r'<p class="details"> (\d+ \w+ \d{4})', text)
    dates = [datetime.strptime(date, "%d %B %Y") for date in dates]
    assert len(dates) > 2
    assert dates == sorted(dates, reverse=True)


def test_links_to_other_pages_keep_the_filters(client, index, monkeypatch):
    monkeypatch.setattr(views, "PAGE_SIZE", 1)

    response = client.get("/search", {"q": "we", "category": "cs.CL", "page": 2})

    assert "?q=we&amp;category=cs.CL&amp;page=3" in response.text
    assert "papers for <strong>we</strong> · page 2" in get_text(response)


def test_unknown_filters_are_ignored(client, index):
    def get_papers(**parameters):
        response = client.get("/search", {"q": "we", **parameters})
        assert response.status_code == 200
        return re.findall(r'<h2><a href="(.+?)"', response.text)

    everything = get_papers()
    assert everything == get_papers(category="", since="", until="", sort="")
    assert everything == get_papers(category="x", since="1", until="9" * 5000, sort="x")


def test_filter_has_the_categories_of_the_site(client, index, settings):
    def get_options():
        return re.findall(r'<option value="(.*?)"', client.get("/search?q=we").text)

    settings.ARXIV_CATEGORIES = ["cs.IR", "hep-th"]
    assert {"cs.IR", "hep-th"} < set(get_options())
    assert "cs.CL" not in get_options()

    settings.ARXIV_CATEGORIES = ["cs.IR"]
    assert "cs.IR" not in get_options()  # there is nothing to choose


def test_site_names_its_categories(client, index, settings):
    def check(names):
        for path in ["/", "/unknown", "/search?q=unknown"]:
            assert f"apers from arXiv in {names}." in get_text(client.get(path))

    settings.ARXIV_CATEGORIES = ["cs.CV", "hep-th"]
    check(
        "Computer Vision and Pattern Recognition (cs.CV) and High Energy Physics - "
        "Theory (hep-th)"
    )
    settings.ARXIV_CATEGORIES = ["cs.AI", "cs.CL", "cs.CV", "cs.IR", "cs.LG", "cs.RO"]
    check("6 categories")


def test_papers_of_removed_categories_are_hidden(client, index, settings):
    record = SourceRecord.objects.filter(categories=["cs.IR"]).first()
    address = f"/arxiv/{record.source_id}"

    def is_found(**parameters):
        query = {"q": f'"{record.paper.title}"', **parameters}
        return address in client.get("/search", query).text

    assert is_found()
    assert client.get(address).status_code == 200

    settings.ARXIV_CATEGORIES = ["cs.CL"]
    assert not is_found()
    assert not is_found(category="cs.IR")
    assert client.get("/search", {"q": record.source_id}).status_code == 200
    assert client.get(address).status_code == 404


def test_only_the_search_page_has_filters_and_scripts(client, papers):
    for path in ["/", "/arxiv/cs/0412098"]:
        text = client.get(path).text
        assert 'type="search"' in text
        assert "<select" not in text
        assert "<script" not in text


@pytest.mark.parametrize("query", ["zzzzzz", "9999.99999"])
def test_search_page_without_results(client, index, query):
    response = client.get("/search", {"q": query})

    assert response.status_code == 200
    assert f"No papers for <strong>{query}</strong>" in get_text(response)


def test_search_page_explains_why_there_are_no_newest_results(client, index):
    response = client.get("/search", {"q": "google zzzzzz", "sort": "newest"})

    text = get_text(response)
    assert "No papers with every word of <strong>google zzzzzz</strong>" in text
    assert "Sort by relevance to find papers with some of the words." in text


@pytest.mark.parametrize("sort", ["", "newest"])
def test_longest_queries_are_not_too_long_for_opensearch(client, index, sort):
    # Every Chinese character counts as a word. These are too rare for a translation.
    query = "".join(chr(ord("㐀") + i) for i in range(views.MAX_QUERY_LENGTH))

    response = client.get("/search", {"q": query, "sort": sort})

    assert response.status_code == 200


def test_chinese_questions_are_translated(client, index):
    response = client.get("/search", {"q": "語意相似度", "since": "2004"})

    address = "/search?q=semantic+similarity&since=2004&original="
    assert response.headers["Location"].startswith(address)
    response = client.get(response.headers["Location"])
    text = get_text(response)
    assert "for <strong>semantic similarity</strong>" in text
    assert "Translated from <strong>語意相似度</strong>" in text
    assert "There is no translation" not in text
    assert 'name="q" value="semantic similarity"' in text
    assert "The Google Similarity Distance" in text


def test_search_page_tells_which_parts_have_no_translation(
    client, index, settings, monkeypatch
):
    def search(question):
        return get_text(client.get("/search", {"q": question}, follow=True))

    question = "龍貓和獨角獸的語意相似度"
    assert "There is no translation for 龍貓, 獨角獸." in search(question)

    answer = "semantic similarity of totoros and unicorns"
    settings.TRANSLATOR_URL = "http://translator:8080"
    monkeypatch.setattr(translation, "ask", lambda server, text: answer)

    text = search(question)
    assert f"for <strong>{answer}</strong>" in text
    assert f"Translated from <strong>{question}</strong>" in text
    assert "There is no translation" not in text


def test_long_translations_end_after_a_complete_word(client, index):
    names = translation.read(translation.TERMS)
    terms = {english: term for term, english in names.items()}
    question = "、".join(["龍貓", *islice(terms.values(), 30)])

    address = client.get("/search", {"q": question}).headers["Location"]

    query = QueryDict(urlsplit(address).query)["q"]
    assert 250 < len(query) <= 300
    assert translation.look_up(question).text.startswith(f"{query} ")
    text = get_text(client.get(address))
    assert f"for <strong>{query}</strong>" in text
    assert "There is no translation for 龍貓." in text


def test_search_page_tells_if_it_cannot_translate_a_question(client, index):
    response = client.get("/search", {"q": "龍貓"})

    assert "No papers for <strong>龍貓</strong>" in get_text(response)
    assert "this site could not translate your question" in get_text(response)
    response = client.get("/search", {"q": "zzzzzz"})
    assert "could not translate" not in response.text


def test_pages_keep_the_original_question(client, index):
    response = client.get("/search", {"q": "we", "original": "<我們>"})

    assert "Translated from <strong>&lt;我們&gt;</strong>" in get_text(response)
    # Filters send this, too.
    assert 'id="original" name="original" value="&lt;我們&gt;"' in response.text
    assert 'hx-include="#original"' in response.text
    [next_page] = re.findall('<a href="([^"]+)" rel="next">', response.text)
    response = client.get("/search" + html.unescape(next_page))
    assert "Page 2 of 2" in get_text(response)
    assert "Translated from <strong>&lt;我們&gt;</strong>" in get_text(response)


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
    assert 'id="results"' not in response.text  # search.js depends on this
    assert "Search failed: ConnectionError" in caplog.text
    assert "private" not in caplog.text


def test_new_sites_say_that_they_have_no_papers_yet(client, opensearch):
    assert update_index() == 0

    response = client.get("/search", {"q": "google"})

    assert response.status_code == 503
    assert "There are no papers here yet" in response.text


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


def test_paper_page_does_not_start_with_hundreds_of_authors(client, papers):
    def get_authors(number):
        authors = [f"Author {n}" for n in range(1, number + 1)]
        Paper.objects.filter(records__source_id="cs/0412098").update(authors=authors)
        text = get_text(client.get("/arxiv/cs/0412098"))
        return re.search(r'<p class="authors">(.*?)</p>(.*?)<p ', text).groups()

    start, rest = get_authors(50)
    assert start.endswith("Author 49, Author 50")
    assert "<details" not in rest

    start, rest = get_authors(1052)
    assert start.endswith("Author 49, Author 50")
    assert "<summary>1,002 more</summary> Author 51, Author 52, " in rest
    assert rest.strip().endswith("Author 1051, Author 1052 </details>")


def test_paper_page_lists_similar_papers(client, index):
    paper, similar = "/arxiv/2605.22511", "/arxiv/2604.15148"
    heading = "<h2>Similar papers</h2>"
    assert heading not in client.get(paper).text

    call_command("compute_vectors")

    text = get_text(client.get(paper)).partition(heading)[2]
    assert re.findall('<li> <a href="(.+?)">', text) == [similar]
    title = "IG-Search: Step-Level Information Gain Rewards for Search-Augmented"
    assert f"{title} Reasoning</a>" in text
    assert "Zihan Liang, Yufei Ma, Ben Chen and 6 more · 2026" in text
    assert paper in client.get(similar).text
    assert heading not in client.get("/arxiv/cs/0412098").text

    SourceRecord.objects.filter(source_id="2604.15148").update(deleted_at=now())
    assert heading not in client.get(paper).text


def test_paper_page_works_without_opensearch(client, papers, settings, caplog):
    settings.OPENSEARCH_URL = "http://127.0.0.1:9"

    response = client.get("/arxiv/cs/0412098")

    assert response.status_code == 200
    assert "Similar papers are missing: ConnectionError" in caplog.text


def test_paper_page_links_to_code_and_to_the_published_version(client, papers):
    response = client.get("/arxiv/2612.28814")  # the abstract contains the link

    assert get_labels(response) == [
        "Venue: “Accepted by KDD 2027 Dataset and Benchmark Track” "
        "Code or data: github.com/ShawnChenn/FaithProfileBench"
    ]
    doi = "https://doi.org/10.1103/PhysRevE.83.046101"
    assert f'<a href="{doi}"' in client.get("/arxiv/1009.2913").text


def test_paper_page_shows_a_doi_if_nothing_else_names_the_venue(client, papers):
    SourceRecord.objects.filter(source_id="2612.35723").update(doi="10.1002/asi.21062")

    response = client.get("/arxiv/2612.35723")

    assert get_labels(response) == ["Venue: “DOI 10.1002/asi.21062”"]


def test_labels_cannot_contain_html(client, papers):
    comments = "Accepted at <b>ACL</b> 2026. Code: https://github.com/a'onclick='b"
    SourceRecord.objects.filter(source_id="2612.35723").update(comments=comments)

    text = client.get("/arxiv/2612.35723").text

    assert "“Accepted at &lt;b&gt;ACL&lt;/b&gt; 2026”" in text
    assert 'href="https://github.com/a&#x27;onclick=&#x27;b"' in text


def test_paper_page_cleans_dois(client, papers):
    doi = r"10.1007/11766278\_34"
    SourceRecord.objects.filter(source_id="cs/0412098").update(doi=f"{doi} {doi}")

    response = client.get("/arxiv/cs/0412098")

    assert response.text.count('href="https://doi.org/10.1007/11766278_34"') == 1


def test_paper_page_only_shows_details_that_exist(client, papers):
    response = client.get("/arxiv/2612.35723")

    assert "Submitted" in response.text
    for name in ["Last revised", "Comments", "Published in", "DOI", "labels"]:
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
