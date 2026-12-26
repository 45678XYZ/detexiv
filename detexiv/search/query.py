import re
from collections.abc import Iterable
from dataclasses import dataclass

from opensearchpy import OpenSearch

FIELDS = ["title^2", "abstract", "authors"]
PHRASE = re.compile(r'["“”„]([^"“”„]+)["“”„]')
NO_ABSTRACT = {"abstract": [""]}


@dataclass
class Hit:
    id: str
    passage: str  # part of the abstract as HTML, with <mark> around matching words


@dataclass
class Results:
    total: int
    hits: list[Hit]


def search(
    client: OpenSearch,
    alias: str,
    query: str,
    *,
    categories: Iterable[str] = (),
    since: int | None = None,
    until: int | None = None,
    sort: str = "",
    offset: int = 0,
    limit: int = 20,
) -> Results:
    """Return the papers that match a query, the most relevant ones first.

    One matching word is enough. Words in double quotes must appear in this order.

    If there are categories, papers must be in at least one of them. The years "since"
    and "until" are the first and the last one in which papers were submitted. If "sort"
    is "newest", the latest papers come first, and they contain every word. Otherwise,
    new papers that share one common word would come first.
    """
    if sort == "newest":
        words = {"match": {"all": {"query": query, "operator": "and"}}}
        order = {"submitted_at": "desc"}
    else:
        words = match(query, "most_fields")
        order = "_score"
    phrases = PHRASE.findall(query)
    highlights = [
        {"match": {"abstract": PHRASE.sub(" ", query)}},
        *({"match_phrase": {"abstract": phrase}} for phrase in phrases),
    ]
    filters = [
        # Ignore phrases that only consist of stop words.
        match(phrase, "phrase", zero_terms_query="all")
        for phrase in phrases
    ]
    if categories:
        filters.append({"terms": {"categories": [*categories]}})
    if since:
        filters.append({"range": {"submitted_at": {"gte": f"{since}-01-01"}}})
    if until:
        filters.append({"range": {"submitted_at": {"lt": f"{until + 1}-01-01"}}})

    response = client.search(
        index=alias,
        body={
            "query": {"bool": {"must": words, "filter": filters}},
            "sort": [order],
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
            "from": offset,
            "size": limit,
            "_source": False,
            "track_total_hits": True,
        },
    )
    return Results(
        total=response["hits"]["total"]["value"],
        hits=[
            Hit(
                id=hit["_id"],
                passage=mark_cuts(hit.get("highlight", NO_ABSTRACT)["abstract"][0]),
            )
            for hit in response["hits"]["hits"]
        ],
    )


def match(text, type, **options):
    return {"multi_match": {"query": text, "type": type, "fields": FIELDS, **options}}


def mark_cuts(passage):
    """Add "…" where a passage starts or ends in the middle of a sentence.

    OpenSearch returns whole sentences, but it splits those that are too long.
    """
    if re.match(r"(<mark>)?[a-z]", passage):
        passage = f"… {passage}"
    if re.search(r"[\w,](</mark>)?$", passage):
        passage = f"{passage} …"
    return passage
