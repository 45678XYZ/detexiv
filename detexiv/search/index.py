import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from itertools import batched

from opensearchpy import NotFoundError, OpenSearch
from opensearchpy.helpers import bulk

from .meaning import SIZE

DEFINITION = {
    "settings": {
        "index.knn": True,  # allows searches for similar vectors
        # There is only one server, and rankings need word statistics over all papers.
        "number_of_shards": 1,
        "number_of_replicas": 0,
        "analysis": {
            "char_filter": {
                "no_apostrophes": {
                    "type": "pattern_replace",
                    "pattern": "[^\\p{L}\\p{N}\\s.-]+",
                    "replacement": "",
                },
                "spaces_only": {
                    "type": "pattern_replace",
                    "pattern": "[\\s.-]+",
                    "replacement": " ",
                },
                # If the first name is an initial too, the others make a difference.
                "no_middle_initials": {
                    "type": "pattern_replace",
                    "pattern": "(?<=\\S\\S )(?:\\p{L} )+(?=\\S)",
                    "replacement": "",
                },
            },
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
            "normalizer": {
                # The same for "Jian-Yun Nie" and "Jian Yun Nie", for "Linyuan Lü" and
                # "Linyuan Lu", for "Sean O'Brien" and "Sean OBrien", and for
                # "Christopher D. Manning" with and without "D."
                "whole_name": {
                    "char_filter": [
                        "no_apostrophes",
                        "spaces_only",
                        "no_middle_initials",
                    ],
                    "filter": ["lowercase", "asciifolding", "trim"],
                },
            },
        },
    },
    "mappings": {
        "dynamic": "strict",
        "properties": {
            "title": {"type": "text", "analyzer": "english_text", "copy_to": "all"},
            "abstract": {"type": "text", "analyzer": "english_text", "copy_to": "all"},
            "authors": {
                "type": "text",
                "analyzer": "names",
                "copy_to": "all",
                # For queries that are the name of an author. The words of a name alone
                # also match papers by two authors who share it, or titles.
                "fields": {
                    "whole": {
                        "type": "keyword",
                        "normalizer": "whole_name",
                        # OpenSearch would refuse papers with extremely long names.
                        "ignore_above": 256,
                    },
                },
            },
            # For searches that need every word but do not rank, so it only stores which
            # papers contain a word.
            "all": {
                "type": "text",
                "analyzer": "english_text",
                "norms": False,
                "index_options": "docs",
            },
            "categories": {"type": "keyword"},
            "submitted_at": {"type": "date"},
            "published": {"type": "boolean"},
            "code": {"type": "boolean"},
            # The meaning of a paper, see meaning.py. The method "flat" compares a query
            # with every paper. This takes about 10 ms for 150,000 papers, and unlike
            # other methods, it always finds the most similar ones.
            "vector": {
                "type": "knn_vector",
                "dimension": SIZE,
                "data_type": "half_float",
                "compression_level": "1x",
                "space_type": "innerproduct",
                "method": {"name": "flat"},
            },
        },
    },
}

FINGERPRINT = hashlib.sha256(json.dumps(DEFINITION).encode()).hexdigest()

# Pairs of an ID and the properties above, or None if the paper should not be found
Papers = Iterable[tuple[int | str, dict | None]]


def is_up_to_date(client: OpenSearch, alias: str, version: str = "") -> bool:
    """Return whether there is an index that was built with this version.

    It must also have the definition above.
    """
    try:
        [index] = client.indices.get_mapping(index=alias).values()
    except NotFoundError:
        return False
    return index["mappings"].get("_meta") == make_meta(version)


def update_index(client: OpenSearch, alias: str, papers: Papers) -> None:
    """Add, replace, or remove single papers in an index that exists."""
    for batch in batched(papers, 500, strict=False):
        bulk(
            client,
            make_actions(alias, batch),
            # OpenSearch would otherwise create a missing index and guess its structure.
            require_alias=True,
        )
        removed = [id for id, fields in batch if not fields]
        query = {"ids": {"values": removed}}
        client.delete_by_query(index=alias, body={"query": query})
    client.indices.refresh(index=alias)


def rebuild_index(
    client: OpenSearch, alias: str, papers: Papers, version: str = ""
) -> None:
    """Build a new index from the papers.

    Searches use the alias, which points to the previous index until the new one is
    complete.
    """
    name = f"{alias}.{datetime.now(UTC):%Y%m%d-%H%M%S-%f}"
    mappings = {**DEFINITION["mappings"], "_meta": make_meta(version)}
    client.indices.create(index=name, body={**DEFINITION, "mappings": mappings})
    bulk(client, make_actions(name, papers))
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


def make_meta(version):
    """Return what an index remembers about how it was built.

    The definition is not enough, because the code that makes the documents can change
    too, such as the rules that find out where a paper was published.
    """
    return {"definition": FINGERPRINT, "version": version}


def make_actions(index: str, papers: Papers) -> Iterable[dict]:
    return (
        {"_index": index, "_id": id, "_source": fields}
        for id, fields in papers
        if fields
    )
