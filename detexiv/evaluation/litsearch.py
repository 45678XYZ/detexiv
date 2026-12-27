"""LitSearch, the benchmark that shows how good the search is.

It has 597 questions that ask for papers, the right papers for each question, and a
collection of 64,183 papers to search in: https://github.com/princeton-nlp/LitSearch
"""

from pathlib import Path

import polars as pl

REVISION = "9573fb284a1026c998df47024b888a163f0f0e25"
ADDRESS = f"https://huggingface.co/datasets/princeton-nlp/LitSearch/resolve/{REVISION}"

# The license asks for this wherever parts of the benchmark are published.
NOTICE = (
    "The questions, their kinds, and the right papers come from LitSearch "
    "(https://github.com/princeton-nlp/LitSearch), Copyright (c) 2024 Princeton "
    "Natural Language Processing. LitSearch is available under the Open Data Commons "
    "Attribution License v1.0 (https://opendatacommons.org/licenses/by/1-0/)."
)


def load_questions(folder: Path) -> list[dict]:
    """Return the questions, each with its kind and the IDs of the right papers."""
    files = ["query/full-00000-of-00001.parquet"]
    rows = load(folder, "questions", files, ["query", "specificity", "corpusids"])
    return [
        {
            "question": row["query"],
            "kind": "specific" if row["specificity"] else "broad",
            "papers": row["corpusids"],
        }
        for row in rows
    ]


def load_papers(folder: Path) -> dict[int, dict]:
    """Return the titles and abstracts of the papers by their ID.

    The files have 1.3 GB, because they also contain the full text of the papers. This
    only downloads the 40 MB that it needs.
    """
    files = [f"corpus_clean/full-{number:05}-of-00006.parquet" for number in range(6)]
    rows = load(folder, "papers", files, ["corpusid", "title", "abstract"])
    return {row.pop("corpusid"): row for row in rows}


def load(folder, name, files, columns):
    """Return the rows of some files. The folder keeps a copy for the next time."""
    copy = folder / f"{name}-{REVISION}.parquet"
    if not copy.exists():
        folder.mkdir(parents=True, exist_ok=True)
        addresses = [f"{ADDRESS}/{file}" for file in files]
        rows = pl.scan_parquet(addresses).select(columns).collect()
        # If this is interrupted, there is no copy instead of an incomplete one.
        rows.write_parquet(copy.with_suffix(".part"))
        copy.with_suffix(".part").rename(copy)
    return pl.read_parquet(copy).to_dicts()
