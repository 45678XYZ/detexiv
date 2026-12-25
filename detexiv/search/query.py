import re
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
    client: OpenSearch, alias: str, query: str, offset: int = 0, limit: int = 20
) -> Results:
    """Return the papers that match a query, the most relevant ones first.

    One matching word is enough. Words in double quotes must appear in this order.
    """
    response = client.search(
        index=alias,
        body={
            "query": {
                "bool": {
                    "must": match(query, "most_fields"),
                    "filter": [
                        # Ignore phrases that only consist of stop words.
                        match(phrase, "phrase", zero_terms_query="all")
                        for phrase in PHRASE.findall(query)
                    ],
                }
            },
            "highlight": {
                "encoder": "html",  # escapes the text, which comes from strangers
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
