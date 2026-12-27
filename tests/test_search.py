import re
import subprocess
import sys

import pytest
from django.conf import settings
from opensearchpy import NotFoundError
from opensearchpy.helpers import BulkIndexError

from detexiv.search import index as search_index
from detexiv.search.client import connect
from detexiv.search.index import is_up_to_date, rebuild_index, update_index
from detexiv.search.query import mark_cuts, search

IMPORT_SEARCH_PACKAGE = """
import importlib
import pkgutil
import sys

sys.modules["django"] = None  # makes every import of Django fail

import detexiv.search

for module in pkgutil.walk_packages(detexiv.search.__path__, "detexiv.search."):
    importlib.import_module(module.name)
"""


def test_search_package_works_without_django():
    # In a new process, because Django is already loaded in this one.
    result = subprocess.run(
        [sys.executable, "-c", IMPORT_SEARCH_PACKAGE],
        cwd=settings.BASE_DIR,
        stderr=subprocess.PIPE,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def test_client_reaches_opensearch():
    client = connect(settings.OPENSEARCH_URL)

    version = client.info()["version"]["number"]

    assert version.startswith("3.")


def test_opensearch_does_not_keep_what_people_search_for():
    client = connect(settings.OPENSEARCH_URL)

    kinds = client.cluster.get_settings(include_defaults=True, flat_settings=True)

    for metric in ["latency", "cpu", "memory"]:
        name = f"search.insights.top_queries.{metric}.enabled"
        assert [kind[name] for kind in kinds.values() if name in kind] == ["false"]


INDEX = "test-papers"

PAPERS = {
    "stems": {"title": "Retrieving passages", "abstract": "Short text for questions."},
    "accents": {"title": "Naïve Bayes", "abstract": "", "authors": ["Wolfram Höpken"]},
    "in title": {"title": "Query expansion", "abstract": "We add words."},
    "in abstract": {"title": "More words", "abstract": "We study query expansion."},
    "other order": {"title": "Other words", "abstract": "Expansion of a query."},
    "stop word": {"title": "Language models", "abstract": "", "authors": ["An Yang"]},
    "markup": {"title": "Web pages", "abstract": "The <script> tag & its uses."},
}


@pytest.fixture
def find(opensearch):
    """Search the papers above, and return the IDs of the results."""
    rebuild_index(opensearch, INDEX, PAPERS.items())
    return lambda query: [hit.id for hit in search(opensearch, INDEX, query).hits]


def test_search_ignores_word_endings_and_accents(find):
    assert find("retrieval of a passage") == ["stems"]
    assert find("naive") == ["accents"]
    assert find("Hopken") == ["accents"]
    assert find("HÖPKEN'S") == ["accents"]


def test_search_ranks_titles_higher_and_needs_only_one_word(find):
    assert find("query expansion")[0] == "in title"
    assert set(find("query expansion unknown")) == {
        "in title",
        "in abstract",
        "other order",
    }


def test_search_finds_quoted_words_only_in_this_order(find):
    assert find('"query expansion"') == ["in title", "in abstract"]
    assert find("“query expansion” words") == ["in title", "in abstract"]
    assert find('"query expansion') == find("query expansion")
    assert find('"to be or not to be" retrieval') == ["stems"]


def test_search_ignores_stop_words(find):
    assert find("an analysis") == []
    assert find("the") == []
    assert find("") == []


@pytest.mark.parametrize("sort", ["", "newest"])
def test_search_highlights_matches_in_escaped_text(opensearch, sort):
    rebuild_index(opensearch, INDEX, PAPERS.items())

    results = search(opensearch, INDEX, "script web", sort=sort)

    assert results.total == 1
    assert results.hits[0].passage == (
        "The &lt;<mark>script</mark>&gt; tag &amp; its uses."
    )


def test_passages_show_quoted_words_together(opensearch):
    apart = "Dense vectors make a dense index for retrieval."
    together = "Later, a dense retriever reads it."
    others = "Something else follows. " * 20
    abstract = f"{apart} {others} {together} {others}"
    rebuild_index(opensearch, INDEX, [("1", {"title": "", "abstract": abstract})])

    def get_passage(query):
        [hit] = search(opensearch, INDEX, query).hits
        return re.sub("</?mark>", "", hit.passage)

    assert apart in get_passage("dense retrieval")
    assert together in get_passage('"dense retrieval"')
    assert together in get_passage('vectors "dense retrieval"')


def test_abstracts_without_the_quoted_words_have_no_marks(opensearch):
    papers = {"1": {"title": "Dense retrieval", "abstract": "Dense vectors help."}}
    rebuild_index(opensearch, INDEX, papers.items())

    [hit] = search(opensearch, INDEX, '"dense retrieval"').hits

    assert hit.passage == "Dense vectors help."


def test_hits_name_the_words_that_they_contain(opensearch):
    papers = {
        "title and author": {"title": "Dense retrieval", "authors": ["Jo Höpken"]},
        "abstract": {"title": "", "abstract": "We retrieve 🔥 passages."},
    }
    rebuild_index(opensearch, INDEX, papers.items())

    query = "🔥 Retrieval of dense & retrieved passages by Höpken's group of groups"
    hits = {hit.id: hit for hit in search(opensearch, INDEX, query).hits}

    assert hits["title and author"].found == ["Retrieval", "dense", "Höpken's"]
    assert hits["title and author"].missing == ["🔥", "passages", "group"]
    assert hits["abstract"].found == ["🔥", "Retrieval", "passages"]
    assert hits["abstract"].missing == ["dense", "Höpken's", "group"]
    [newest] = search(opensearch, INDEX, "dense Höpken", sort="newest").hits
    assert newest.found == ["dense", "Höpken"]
    assert newest.missing == []


def test_search_returns_parts_of_the_results(opensearch):
    rebuild_index(opensearch, INDEX, PAPERS.items())

    everything = search(opensearch, INDEX, "words query")
    second = search(opensearch, INDEX, "words query", offset=1, limit=1)

    assert everything.total == second.total == 3
    assert second.hits == everything.hits[1:2]


def test_newer_papers_come_first_if_scores_are_equal(opensearch):
    papers = {
        year: {"title": "Query expansion", "submitted_at": f"{year}-05-01"}
        for year in [2021, 2024, 2019, 2023]
    }
    rebuild_index(opensearch, INDEX, papers.items())

    hits = search(opensearch, INDEX, "query expansion").hits

    assert [hit.id for hit in hits] == ["2024", "2023", "2021", "2019"]


def test_search_filters_by_category_and_year(opensearch):
    papers = {
        "2019": {"categories": ["cs.IR"], "submitted_at": "2019-12-31T23:59:59Z"},
        "2020": {"categories": ["cs.CL"], "submitted_at": "2020-01-01T00:00:00Z"},
        "2021": {
            "categories": ["cs.LG", "cs.IR"],
            "submitted_at": "2021-12-31T23:59:59Z",
        },
        "2022": {"categories": ["cs.CL"], "submitted_at": "2022-01-01T00:00:00Z"},
    }
    for fields in papers.values():
        fields["title"] = "Paper"
    rebuild_index(opensearch, INDEX, papers.items())

    def find(**filters):
        results = search(opensearch, INDEX, "paper", **filters)
        assert results.total == len(results.hits)
        return sorted(hit.id for hit in results.hits)

    assert find() == ["2019", "2020", "2021", "2022"]
    assert find(categories=["cs.IR"]) == ["2019", "2021"]
    assert find(categories=["cs.LG", "cs.CL"]) == ["2020", "2021", "2022"]
    assert find(since=2020) == ["2020", "2021", "2022"]
    assert find(until=2021) == ["2019", "2020", "2021"]
    assert find(since=2020, until=2021, categories=["cs.CL"]) == ["2020"]
    assert find(since=2022, until=2020) == []


def test_search_filters_by_publication_and_code(opensearch):
    papers = {
        "neither": {"published": False, "code": False},
        "published": {"published": True, "code": False},
        "code": {"published": False, "code": True},
        "both": {"published": True, "code": True},
    }
    for fields in papers.values():
        fields["title"] = "Paper"
    rebuild_index(opensearch, INDEX, papers.items())

    def find(**filters):
        return {hit.id for hit in search(opensearch, INDEX, "paper", **filters).hits}

    assert find() == {"neither", "published", "code", "both"}
    assert find(published=True) == {"published", "both"}
    assert find(code=True) == {"code", "both"}
    assert find(published=True, code=True) == {"both"}


def test_newest_papers_contain_every_word(opensearch):
    def find(query):
        hits = search(opensearch, INDEX, query, sort="newest").hits
        return [hit.id for hit in hits]

    papers = {
        "old": {"title": "Dense retrieval", "abstract": "A survey of passages."},
        "one word": {"title": "Dense matrices", "abstract": ""},
        "new": {"title": "Dense", "abstract": "Retrieving.", "authors": ["Jo Höpken"]},
        "newest": {"title": "Retrieval", "abstract": "Not a dense one."},
    }
    for number, fields in enumerate(papers.values()):
        fields["submitted_at"] = f"2026-12-0{number + 1}"
    rebuild_index(opensearch, INDEX, papers.items())

    assert find("dense retrieval") == ["newest", "new", "old"]
    assert find("the dense retrieval of & a passage") == ["old"]
    assert find("Höpken's dense retrieval") == ["new"]
    assert find("“dense retrieval”") == ["old"]
    assert find("dense unknown") == []
    assert find("the") == []


def test_rebuilding_replaces_the_index(opensearch):
    rebuild_index(opensearch, INDEX, PAPERS.items())
    [first] = opensearch.indices.get(index=INDEX)

    rebuild_index(opensearch, INDEX, [("new", {"title": "New", "abstract": ""})])

    [second] = opensearch.indices.get(index=f"{INDEX}.*")
    assert first != second
    assert search(opensearch, INDEX, "new").total == 1


def test_failed_rebuilding_keeps_the_old_index(opensearch):
    rebuild_index(opensearch, INDEX, PAPERS.items())

    with pytest.raises(BulkIndexError):
        rebuild_index(opensearch, INDEX, [("bad", {"unknown field": 1})])

    assert search(opensearch, INDEX, "retrieval").total == 1


@pytest.mark.parametrize(
    ("passage", "marked"),
    [
        ("A <mark>whole</mark> sentence.", "A <mark>whole</mark> sentence."),
        ("The end is <mark>missing</mark>", "The end is <mark>missing</mark> …"),
        ("<mark>beginning</mark> is missing.", "… <mark>beginning</mark> is missing."),
        ("both are missing,", "… both are missing, …"),
        ("", ""),
    ],
)
def test_passages_show_where_sentences_are_cut(passage, marked):
    assert mark_cuts(passage) == marked


def test_updates_add_replace_and_remove_papers(opensearch, find):
    changes = {
        "new": {"title": "A new paper", "abstract": ""},
        "in title": {"title": "Another title", "abstract": ""},
        "in abstract": None,
        "never indexed": None,
    }

    update_index(opensearch, INDEX, changes.items())

    assert find("query expansion") == ["other order"]
    assert find("another") == ["in title"]
    assert find("new") == ["new"]


def test_updates_never_create_an_index(opensearch):
    with pytest.raises(BulkIndexError):
        update_index(opensearch, INDEX, PAPERS.items())

    with pytest.raises(NotFoundError):
        opensearch.indices.get(index=INDEX)


def test_index_of_another_version_or_definition_is_out_of_date(opensearch, monkeypatch):
    assert not is_up_to_date(opensearch, INDEX, "v1")

    rebuild_index(opensearch, INDEX, PAPERS.items(), "v1")
    assert is_up_to_date(opensearch, INDEX, "v1")
    assert not is_up_to_date(opensearch, INDEX, "v2")

    monkeypatch.setattr(search_index, "FINGERPRINT", "another one")
    assert not is_up_to_date(opensearch, INDEX, "v1")
