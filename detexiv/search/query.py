import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from opensearchpy import OpenSearch

# The name of the ranking, which depends on this module and on the index definition. The
# command "evaluate" notices when the ranking changes, and then asks for a new name.
RANKING = "bm25-1"

FIELDS = ["title^2", "abstract", "authors"]
PHRASE = re.compile(r'["“”„]([^"“”„]+)["“”„]')
NO_ABSTRACT = {"abstract": [""]}


@dataclass
class Hit:
    id: str
    passage: str  # part of the abstract as HTML, with <mark> around matching words
    found: list[str]  # words of the query that the paper contains
    missing: list[str]  # and those that it does not contain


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
    published: bool = False,
    code: bool = False,
    sort: str = "",
    offset: int = 0,
    limit: int = 20,
) -> Results:
    """Return the papers that match a query, the most relevant ones first.

    One matching word is enough. Words in double quotes must appear in this order.

    If there are categories, papers must be in at least one of them. The years "since"
    and "until" are the first and the last one in which papers were submitted. With
    "published", papers must have been accepted or published somewhere, and with "code",
    they must come with code or data. If "sort" is "newest", the latest papers come
    first, and they contain every word. Otherwise, new papers that share one common word
    would come first.
    """
    newest_first = {"submitted_at": "desc"}
    words = get_words(client, alias, query)
    if not words:
        return Results(total=0, hits=[])
    if sort == "newest":
        matching = {"match": {"all": {"query": query, "operator": "and"}}}
        order = [newest_first]
    else:
        # Every hit lists the names of the queries that it matches.
        queries = [
            match(" ".join(forms), "most_fields", _name=stem)
            for stem, forms in words.items()
        ]
        matching = {"bool": {"should": queries}}
        # Without a rule for equal scores, papers could change places between two pages.
        order = ["_score", newest_first]
    phrases = PHRASE.findall(query)
    highlights = [
        {"match": {"abstract": PHRASE.sub(" ", query)}},
        # If single words of a phrase counted too, fewer passages would show the phrase.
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
    if published:
        filters.append({"term": {"published": True}})
    if code:
        filters.append({"term": {"code": True}})

    response = client.search(
        index=alias,
        body={
            "query": {"bool": {"must": matching, "filter": filters}},
            "sort": order,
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
        hits=[make_hit(hit, words) for hit in response["hits"]["hits"]],
    )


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


def match(text, type, **options):
    return {"multi_match": {"query": text, "type": type, "fields": FIELDS, **options}}


def make_hit(hit, words):
    # Only the query that needs every word has no names.
    matched = hit.get("matched_queries", words)
    return Hit(
        id=hit["_id"],
        passage=mark_cuts(hit.get("highlight", NO_ABSTRACT)["abstract"][0]),
        found=[forms[0] for stem, forms in words.items() if stem in matched],
        missing=[forms[0] for stem, forms in words.items() if stem not in matched],
    )


def mark_cuts(passage):
    """Add "…" where a passage starts or ends in the middle of a sentence.

    OpenSearch returns whole sentences, but it splits those that are too long.
    """
    if re.match(r"(<mark>)?[a-z]", passage):
        passage = f"… {passage}"
    if re.search(r"[\w,](</mark>)?$", passage):
        passage = f"{passage} …"
    return passage
