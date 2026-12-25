from collections.abc import Iterable
from datetime import UTC, datetime

from opensearchpy import OpenSearch
from opensearchpy.helpers import bulk

DEFINITION = {
    "settings": {
        # There is only one server, and rankings need word statistics over all papers.
        "number_of_shards": 1,
        "number_of_replicas": 0,
        "analysis": {
            "filter": {
                "english_possessives": {
                    "type": "stemmer",
                    "language": "possessive_english",
                },
                "english_stop_words": {"type": "stop", "stopwords": "_english_"},
                "english_stems": {"type": "stemmer", "language": "english"},
            },
            "analyzer": {
                # The same as the "english" analyzer of OpenSearch, but without accents.
                "english_text": {
                    "tokenizer": "standard",
                    "filter": [
                        "english_possessives",
                        "lowercase",
                        "asciifolding",
                        "english_stop_words",
                        "english_stems",
                    ],
                },
                # Without stop words, "an analysis" does not find papers by An Yang.
                "names": {
                    "tokenizer": "standard",
                    "filter": [
                        "english_possessives",
                        "lowercase",
                        "asciifolding",
                        "english_stop_words",
                    ],
                },
            },
        },
    },
    "mappings": {
        "dynamic": "strict",
        "properties": {
            "title": {"type": "text", "analyzer": "english_text"},
            "abstract": {"type": "text", "analyzer": "english_text"},
            "authors": {"type": "text", "analyzer": "names"},
            "categories": {"type": "keyword"},
            "submitted_at": {"type": "date"},
        },
    },
}


def rebuild_index(
    client: OpenSearch, alias: str, papers: Iterable[tuple[int | str, dict]]
) -> int:
    """Build a new index from the papers, and return their number.

    Each paper is a pair of an ID and a dictionary with the properties above. Searches
    use the alias, which points to the previous index until the new one is complete.
    """
    name = f"{alias}.{datetime.now(UTC):%Y%m%d-%H%M%S-%f}"
    client.indices.create(index=name, body=DEFINITION)
    count, _ = bulk(
        client,
        ({"_index": name, "_id": id, "_source": fields} for id, fields in papers),
    )
    client.indices.refresh(index=name)

    # This also removes incomplete indexes that earlier attempts may have left behind.
    others = client.indices.get(index=f"{alias}.*").keys() - {name}
    client.indices.update_aliases(
        body={
            "actions": [
                {"add": {"index": name, "alias": alias}},
                *({"remove_index": {"index": other}} for other in others),
            ]
        }
    )
    return count
