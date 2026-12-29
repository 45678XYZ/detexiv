import re
import subprocess
import sys
from copy import deepcopy

import numpy as np
import pytest
from django.conf import settings
from opensearchpy import NotFoundError
from opensearchpy.helpers import BulkIndexError

from detexiv.search import index as search_index
from detexiv.search import query as search_query
from detexiv.search.client import connect
from detexiv.search.index import is_up_to_date, rebuild_index, update_index
from detexiv.search.meaning import SIZE
from detexiv.search.query import mark_cuts, merge, search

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


def make_vector(similarity):
    """Return a vector that has this similarity to those that FakeModel returns."""
    vector = np.zeros(SIZE)
    vector[:2] = similarity, (1 - similarity**2) ** 0.5
    return vector


class FakeModel:
    """Gives the same vector to all questions except those with Chinese characters."""

    def read_question(self, question):
        return make_vector(1) if question.isascii() else None


@pytest.fixture
def find_hits(opensearch):
    """Index some papers with vectors, and return a function that searches them."""

    def start(papers):
        documents = {
            id: {"title": title, "vector": make_vector(similarity).tolist(), **others}
            for id, (title, similarity, others) in papers.items()
        }
        rebuild_index(opensearch, INDEX, documents.items())
        return lambda query, **options: search(
            opensearch, INDEX, query, FakeModel(), **options
        )

    return start


def test_search_merges_the_rankings_by_words_and_by_meaning(find_hits):
    find = find_hits(
        {
            "both": ("Dense retrieval and much more", 0.7, {}),
            "meaning": ("Finding passages", 0.9, {"abstract": "With vectors."}),
            "words": ("Dense retrieval", 0.1, {}),
            "neither": ("Poetry", 0.2, {}),
        }
    )

    results = find("dense retrieval")

    assert results.total == 3
    places = [
        (hit.id, hit.place_by_words, hit.place_by_meaning) for hit in results.hits
    ]
    # The last two have the same points, and then words are more important.
    assert places == [("both", 2, 2), ("words", 1, None), ("meaning", None, 1)]
    meaning = results.hits[-1]
    assert (meaning.found, meaning.missing) == ([], ["dense", "retrieval"])
    assert meaning.passage == "With vectors."


def test_papers_must_be_similar_enough(find_hits):
    find = find_hits({"yes": ("One", 0.41, {}), "no": ("Two", 0.39, {})})

    assert [hit.id for hit in find("dense retrieval").hits] == ["yes"]


def test_most_similar_papers_come_first(find_hits):
    order = [0.8, 0.5, 0.9, 0.45, 0.7]
    find = find_hits({str(each): ("Paper", each, {}) for each in order})

    hits = find("dense retrieval").hits

    assert [float(hit.id) for hit in hits] == sorted(order, reverse=True)


def test_filters_and_quotes_also_apply_to_the_ranking_by_meaning(find_hits):
    find = find_hits(
        {
            "1": ("A survey of dense retrieval", 0.6, {"categories": ["cs.IR"]}),
            "2": ("Dense vectors for retrieval", 0.8, {"categories": ["cs.IR"]}),
            "3": ("Dense retrieval", 0.7, {"categories": ["cs.CL"]}),
        }
    )

    def get_places(query, **filters):
        hits = find(query, **filters).hits
        return {hit.id: hit.place_by_meaning for hit in hits}

    assert get_places("passages") == {"2": 1, "3": 2, "1": 3}
    assert get_places("passages", categories=["cs.IR"]) == {"2": 1, "1": 2}
    assert get_places('"dense retrieval"') == {"3": 1, "1": 2}
    assert get_places('"dense retrieval"', categories=["cs.IR"]) == {"1": 1}


def test_filters_apply_before_the_ranking_by_meaning_ends(find_hits, monkeypatch):
    monkeypatch.setattr(search_query, "DEPTH", 2)
    papers = {f"{n}": ("Paper", 0.9, {"categories": ["cs.CL"]}) for n in range(5)}
    papers["last"] = ("Paper", 0.5, {"categories": ["cs.IR"]})
    find = find_hits(papers)

    hits = find("dense retrieval", categories=["cs.IR"]).hits

    assert [hit.id for hit in hits] == ["last"]


def test_similar_papers(find_hits, opensearch):
    def find(id, **options):
        return search_query.find_similar(
            opensearch, INDEX, id, categories=["cs.IR", "cs.CL"], **options
        )

    find_hits(
        {
            "this": ("Dense retrieval", 1, {"categories": ["cs.IR"]}),
            "close": ("Passages", 0.61, {"categories": ["cs.CV", "cs.CL"]}),
            "closer": ("Vectors", 0.9, {"categories": ["cs.IR"]}),
            "not close": ("Dense retrieval", 0.59, {"categories": ["cs.IR"]}),
            "of another site": ("Dense retrieval", 0.95, {"categories": ["cs.CV"]}),
        }
    )
    update_index(
        opensearch, INDEX, [("new", {"title": "Vectors", "categories": ["cs.IR"]})]
    )

    assert find("this") == ["closer", "close"]
    assert find("this", limit=1) == ["closer"]
    assert find("new") == []


def test_only_words_count_without_a_vector(find_hits, opensearch):
    find = find_hits({"1": ("Dense retrieval", 0.9, {}), "2": ("Passages", 0.8, {})})

    def get_places(results):
        assert results.total == len(results.hits)
        return {
            hit.id: (hit.place_by_words, hit.place_by_meaning) for hit in results.hits
        }

    assert get_places(find("dense")) == {"1": (1, 1), "2": (None, 2)}
    assert get_places(find("dense 检索")) == {"1": (1, None)}
    assert get_places(find("dense", sort="newest")) == {"1": (None, None)}
    assert get_places(search(opensearch, INDEX, "dense")) == {"1": (1, None)}


@pytest.mark.parametrize(("new_papers", "meaning_counts"), [(1, True), (2, False)])
def test_meaning_only_counts_if_almost_all_papers_have_a_vector(
    opensearch, new_papers, meaning_counts
):
    vector = make_vector(0.9).tolist()
    papers = {f"old {n}": {"title": "Dense text", "vector": vector} for n in range(19)}
    papers |= {f"new {n}": {"title": "Dense"} for n in range(new_papers)}
    papers["other words"] = {"title": "Passages", "vector": vector}
    rebuild_index(opensearch, INDEX, papers.items())

    results = search(opensearch, INDEX, "dense", FakeModel(), limit=30)
    hits = {hit.id: hit for hit in results.hits}

    assert hits["new 0"].place_by_words <= new_papers
    assert ("other words" in hits) == meaning_counts
    assert (hits["old 0"].place_by_meaning is not None) == meaning_counts


@pytest.mark.parametrize(
    ("query", "name"),
    [
        ("marc najork", "Marc Najork"),
        ("Marc A. Najork", "Marc Najork"),
        ("Christopher Manning", "Christopher D. Manning"),
        ("Jian Yun Nie", "Jian-Yun Nie"),
        ("Linyuan Lu", "Linyuan Lü"),
        ("Sean OBrien", "Sean O'Brien"),
        ("Ting-Hao Kenneth Huang", 'Ting-Hao "Kenneth" Huang'),
        ("ada kang jr", "Ada Kang Jr."),
        ("An Yang", "An Yang"),
    ],
)
def test_papers_by_an_author_come_first(find_hits, query, name):
    first, *_, last = query.split()
    others = ["Ann Lee", "Bo Chen", "Cy Young"]
    find = find_hits(
        {
            "in title": (f"{first} {last}", 0.9, {"authors": others[:1]}),
            "two people": ("One", 0.9, {"authors": [f"{first} Li", f"Bo {last}"]}),
            "longer name": ("Two", 0.9, {"authors": [f"{first} {last} Li"]}),
            "author": ("Three", 0.1, {"authors": [name]}),
            "last author": ("Four", 0.1, {"authors": [*others, name]}),
            "similar meaning": ("Five", 1, {}),
        }
    )

    ids = [hit.id for hit in find(query).hits]

    assert ids[:2] == ["author", "last author"]
    assert "similar meaning" not in ids


def test_initials_can_tell_authors_apart(find_hits):
    find = find_hits(
        {
            "other author": ("J. Lee", 0.1, {"authors": ["C. K. Lee"]}),
            "author": ("One", 0.1, {"authors": ["C.J. Lee"]}),
        }
    )

    assert [hit.id for hit in find("C. J. Lee").hits] == ["author", "other author"]


def test_topics_are_not_names_of_authors(find_hits):
    find = find_hits(
        {
            "wrong author": ("One", 0.1, {"authors": ["Speech Processing"]}),
            "title": ("The future of speech processing", 0.1, {}),
            "similar meaning": ("Two", 1, {}),
        }
    )

    ids = [hit.id for hit in find("speech processing").hits]

    assert ids == ["title", "similar meaning", "wrong author"]


def test_papers_can_have_extremely_long_author_names(opensearch):
    papers = {"1": {"title": "Dense retrieval", "authors": ["x" * 40_000]}}

    rebuild_index(opensearch, INDEX, papers.items())

    assert [hit.id for hit in search(opensearch, INDEX, "dense").hits] == ["1"]


def test_indexes_of_earlier_versions_have_no_vectors(opensearch, monkeypatch):
    earlier = deepcopy(search_index.DEFINITION)
    del earlier["settings"]["index.knn"]
    del earlier["mappings"]["properties"]["vector"]
    monkeypatch.setattr(search_index, "DEFINITION", earlier)
    rebuild_index(opensearch, INDEX, PAPERS.items())

    hits = search(opensearch, INDEX, '"query expansion"', FakeModel()).hits

    assert [hit.id for hit in hits] == ["in title", "in abstract"]


def test_rankings_end_at_some_point(find_hits, monkeypatch):
    monkeypatch.setattr(search_query, "DEPTH", 3)
    # The papers that contain the word are not those with a similar meaning.
    papers = {f"word {n}": ("Dense", 0.1, {}) for n in range(5)}
    papers |= {f"meaning {n}": ("Other", 0.9, {}) for n in range(5)}
    find = find_hits(papers)

    assert find("dense").total == len(find("dense").hits) == 3
    assert find("dense", sort="newest").total == 5
    assert len(find("dense", sort="newest").hits) == 3


def test_merging_prefers_papers_that_are_in_several_rankings():
    assert merge(["a", "b", "c"], ["d", "c", "e"]) == ["c", "a", "d", "b", "e"]
    assert merge(["a", "b"], []) == ["a", "b"]
    assert merge([], []) == []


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
