import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from opensearchpy import OpenSearch

from .meaning import Model

# The name of the ranking, which depends on this module, on meaning.py, and on the index
# definition. The command "evaluate" notices when the ranking changes, and then asks for
# a new name.
RANKING = "hybrid-1"

DEPTH = 200  # Rankings end after this many papers.

# Something is always the most similar paper, even for random letters or the name of an
# author. Its similarity is then usually below this limit. Of the papers that answer the
# questions of the benchmark LitSearch, only 4% are.
MIN_SIMILARITY = 0.4

# Two papers about the same topic are usually more similar than that. Of random pairs,
# only about 1 in 280 reaches this limit.
MIN_SIMILARITY_OF_PAPERS = 0.6

# For hours after an installation, only some papers have a vector. Merged with the
# ranking by meaning, these would push all others down, even those with the right title.
# So the meaning only counts if this part of the papers with the right words has one.
MIN_SHARE_OF_VECTORS = 0.95

FIELDS = ["title^2", "abstract", "authors"]
PHRASE = re.compile(r'["“”„]([^"“”„]+)["“”„]')
NO_ABSTRACT = {"abstract": [""]}
NEWEST_FIRST = [{"submitted_at": "desc"}]
# Without a rule for equal scores, papers could change places between two pages.
BEST_FIRST = ["_score", *NEWEST_FIRST]


@dataclass
class Hit:
    id: str
    passage: str  # part of the abstract as HTML, with <mark> around matching words
    found: list[str]  # words of the query that the paper contains
    missing: list[str]  # and those that it does not contain
    place_by_words: int | None  # in the first of the two rankings that were merged
    place_by_meaning: int | None  # and in the second one


@dataclass
class Results:
    total: int
    hits: list[Hit]


def search(
    client: OpenSearch,
    alias: str,
    query: str,
    model: Model | None = None,
    *,
    categories: Iterable[str] = (),
    since: int | None = None,
    until: int | None = None,
    published: bool = False,
    code: bool = False,
    sort: str = "",
    offset: int = 0,
    limit: int = 20,
) -> Results:
    """Return the papers that match a query, the most relevant ones first.

    This merges two rankings: papers that contain words of the query, of which one is
    enough, and papers with a similar meaning. Without a model, only words count. So it
    is for the whole name of an author, whose papers then come first. Words in double
    quotes must appear in this order.

    If there are categories, papers must be in at least one of them. The years "since"
    and "until" are the first and the last one in which papers were submitted. With
    "published", papers must have been accepted or published somewhere, and with "code",
    they must come with code or data. If "sort" is "newest", the latest papers come
    first, and they contain every word. Otherwise, new papers that share one common word
    would come first.
    """
    words = get_words(client, alias, query)
    if not words:
        return Results(total=0, hits=[])
    filters = make_filters(query, categories, since, until, published, code)
    # Every hit lists the names of the queries that it matches.
    single_words = [
        match(" ".join(forms), "most_fields", _name=stem)
        for stem, forms in words.items()
    ]
    by_words, by_meaning = [], []
    if sort == "newest":
        every_word = {"match": {"all": {"query": query, "operator": "and"}}}
        newest, total = rank(client, alias, every_word, filters, NEWEST_FIRST)
        ranking = [hit["_id"] for hit in newest]
    else:
        conditions = [*single_words]
        if is_name := is_author(client, alias, query):
            conditions.append(give_points(1000, make_name_query(query)))
        by_words, have_vectors = rank_by_words(client, alias, conditions, filters)
        can_compare = model and have_vectors and not is_name
        vector = model.read_question(query) if can_compare else None
        if vector is not None:
            by_meaning = rank_by_meaning(
                client, alias, vector.tolist(), filters, MIN_SIMILARITY
            )
        ranking = merge(by_words, by_meaning)[:DEPTH]
        total = len(ranking)

    hits = []
    page = ranking[offset : offset + limit]
    for hit in get_details(client, alias, page, query, single_words):
        matched = words if sort == "newest" else hit.get("matched_queries", [])
        hits.append(
            Hit(
                id=hit["_id"],
                passage=mark_cuts(hit.get("highlight", NO_ABSTRACT)["abstract"][0]),
                found=[words[stem][0] for stem in words if stem in matched],
                missing=[words[stem][0] for stem in words if stem not in matched],
                place_by_words=get_place(hit["_id"], by_words),
                place_by_meaning=get_place(hit["_id"], by_meaning),
            )
        )
    return Results(total, hits)


def find_similar(
    client: OpenSearch,
    alias: str,
    id: str,
    *,
    categories: Iterable[str],
    limit: int = 5,
) -> list[str]:
    """Return the IDs of the papers whose meaning is most similar to that of a paper.

    Papers must be in at least one of the categories. If the paper has no vector yet, or
    if no other one is similar enough, there are none.
    """
    paper = client.get(index=alias, id=id, _source="vector")["_source"]
    if "vector" not in paper:
        return []
    filters = [{"terms": {"categories": [*categories]}}]
    ranking = rank_by_meaning(
        client, alias, paper["vector"], filters, MIN_SIMILARITY_OF_PAPERS
    )
    return [other for other in ranking if other != id][:limit]


def get_words(client, alias, query):
    """Return the words of a query as it writes them, grouped by their stem.

    Stop words are left out.
    """
    body = {"field": "abstract", "text": query}
    tokens = client.indices.analyze(index=alias, body=body)["tokens"]
    # OpenSearch counts in units of UTF-16, which have two bytes.
    text = query.encode("utf-16-le")
    words = defaultdict(list)
    for token in tokens:
        form = text[2 * token["start_offset"] : 2 * token["end_offset"]]
        words[token["token"]].append(form.decode("utf-16-le"))
    return words


def make_filters(query, categories, since, until, published, code):
    """Return conditions that papers must meet. They do not affect the ranking."""
    filters = [
        # Ignore phrases that only consist of stop words.
        match(phrase, "phrase", zero_terms_query="all")
        for phrase in PHRASE.findall(query)
    ]
    if categories:
        filters.append({"terms": {"categories": [*categories]}})
    if since:
        filters.append({"range": {"submitted_at": {"gte": f"{since}-01-01"}}})
    if until:
        filters.append({"range": {"submitted_at": {"lt": f"{until + 1}-01-01"}}})
    if published:
        filters.append({"term": {"published": True}})
    if code:
        filters.append({"term": {"code": True}})
    return filters


def match(text, type, **options):
    return {"multi_match": {"query": text, "type": type, "fields": FIELDS, **options}}


def rank(client, alias, query, filters, order, **options):
    """Return the first hits for a query, and how many papers match it."""
    body = {
        "query": {"bool": {"must": query, "filter": filters}},
        "sort": order,
        "size": DEPTH,
        "_source": False,
        "track_total_hits": True,
        **options,
    }
    hits = client.search(index=alias, body=body)["hits"]
    return hits["hits"], hits["total"]["value"]


def is_author(client, alias, query):
    """Return whether a query is the whole name of an author.

    Some papers have a topic in their list of authors, such as "Saudi Arabia". So it
    must be in the titles of fewer papers.
    """
    conditions = {
        "authors": make_name_query(query),
        "titles": {"match_phrase": {"title": query}},
    }
    body = {
        "query": {"bool": {"should": [*conditions.values()]}},
        "aggs": {name: {"filter": condition} for name, condition in conditions.items()},
        "size": 0,
    }
    counts = client.search(index=alias, body=body)["aggregations"]
    return counts["authors"]["doc_count"] > counts["titles"]["doc_count"]


def make_name_query(name):
    return {"term": {"authors.whole": name}}


def give_points(points, condition, **options):
    return {"constant_score": {"filter": condition, "boost": points, **options}}


def rank_by_words(client, alias, conditions, filters):
    """Return the IDs of the best papers that meet at least one condition.

    Also return whether enough of them have a vector, see MIN_SHARE_OF_VECTORS.
    """
    name = "has a vector"  # The names of words contain no spaces.
    query = {
        "bool": {
            "must": {"bool": {"should": conditions}},
            "should": give_points(0, {"exists": {"field": "vector"}}, _name=name),
        }
    }
    hits, _ = rank(client, alias, query, filters, BEST_FIRST)
    vectors = sum(name in hit.get("matched_queries", []) for hit in hits)
    return [hit["_id"] for hit in hits], vectors >= MIN_SHARE_OF_VECTORS * len(hits)


def rank_by_meaning(client, alias, vector, filters, min_similarity):
    """Return the IDs of the papers that are most similar to a vector."""
    nearest = {
        "vector": vector,
        "k": DEPTH,
        # Outside of this query, filters would only apply to the papers that it finds.
        "filter": {"bool": {"filter": filters}},
        "ignore_unmapped": True,  # Indexes of earlier versions have no vectors.
    }
    hits, _ = rank(
        client,
        alias,
        {"knn": {"vector": nearest}},
        [],
        BEST_FIRST,
        min_score=1 + min_similarity,  # In OpenSearch, scores are similarities plus 1.
    )
    return [hit["_id"] for hit in hits]


def merge(*rankings):
    """Merge rankings into one that starts with the papers that are far up in several.

    This is reciprocal rank fusion (https://doi.org/10.1145/1571941.1572114) with the
    constant from that paper. Only the places count, because scores of different kinds
    cannot be compared. If papers have the same points, those of the first ranking come
    first.
    """
    points = defaultdict(float)
    for ranking in rankings:
        for place, id in enumerate(ranking, 1):
            points[id] += 1 / (60 + place)
    return sorted(points, key=points.get, reverse=True)


def get_place(id, ranking):
    return ranking.index(id) + 1 if id in ranking else None


def get_details(client, alias, ids, query, single_words):
    """Return passages and matching words of some papers, in the same order."""
    highlights = [
        {"match": {"abstract": PHRASE.sub(" ", query)}},
        # If single words of a phrase counted too, fewer passages would show the phrase.
        *({"match_phrase": {"abstract": each}} for each in PHRASE.findall(query)),
    ]
    body = {
        "query": {"bool": {"filter": {"ids": {"values": ids}}, "should": single_words}},
        "highlight": {
            "encoder": "html",  # escapes the text, which comes from strangers
            "highlight_query": {"bool": {"should": highlights}},
            "pre_tags": ["<mark>"],
            "post_tags": ["</mark>"],
            "fields": {
                "abstract": {
                    "number_of_fragments": 1,
                    "fragment_size": 300,
                    "no_match_size": 300,
                }
            },
        },
        "size": len(ids),
        "_source": False,
    }
    hits = client.search(index=alias, body=body)["hits"]["hits"]
    hits = {hit["_id"]: hit for hit in hits}
    # An update could have removed a paper a moment ago.
    return [hits[id] for id in ids if id in hits]


def mark_cuts(passage):
    """Add "…" where a passage starts or ends in the middle of a sentence.

    OpenSearch returns whole sentences, but it splits those that are too long.
    """
    if re.match(r"(<mark>)?[a-z]", passage):
        passage = f"… {passage}"
    if re.search(r"[\w,](</mark>)?$", passage):
        passage = f"{passage} …"
    return passage
