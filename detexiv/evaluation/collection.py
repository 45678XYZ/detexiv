"""The papers of the benchmark LitSearch, searched with the same code as on the site."""

import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from django.conf import settings
from django.core.management.base import CommandError

from detexiv.search import meaning
from detexiv.search.client import connect
from detexiv.search.index import rebuild_index
from detexiv.search.query import DEPTH, search

from . import litsearch

FOLDER = settings.BASE_DIR / ".cache" / "litsearch"

# The characters of Chinese and Japanese texts, and wide forms of others. Texts from
# broken PDF files consist of them too.
EAST_ASIAN = re.compile("[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]+")


class Collection:
    def __init__(self, report):
        """Load the papers and their vectors. "report" gets messages for the user."""
        self.model = meaning.Model(settings.MODEL_FOLDER, exact=True)
        self.papers = litsearch.load_papers(FOLDER)
        self.vectors = self.load_vectors(report)

    def remove_chinese(self):
        """Make the papers like those of arXiv, which have English titles and abstracts.

        Of the papers in the benchmark, 0.6% also contain Chinese text.
        """
        for number, (id, paper) in enumerate(self.papers.items()):
            english = {name: EAST_ASIAN.sub(" ", text) for name, text in paper.items()}
            if english != paper:
                self.papers[id] = english
                self.vectors[number] = self.model.read_paper(**english)

    def find(self, texts):
        """Search for texts, and return the positions of papers by ID for each one."""
        client = connect(settings.OPENSEARCH_URL, timeout=60)
        index = f"{settings.SEARCH_INDEX}-litsearch"
        papers = zip(self.papers.items(), self.vectors, strict=True)
        # If scores are equal, the search shows newer papers first. The benchmark has no
        # dates, so its IDs take their place.
        documents = (
            (id, {**paper, "submitted_at": id, "vector": vector.tolist()})
            for (id, paper), vector in papers
        )
        rebuild_index(client, index, documents)

        def find(text):
            hits = search(client, index, text, self.model, limit=DEPTH).hits
            return {int(hit.id): position for position, hit in enumerate(hits, 1)}

        with ThreadPoolExecutor(4) as pool:
            found = list(pool.map(find, texts))
        client.indices.delete(index=f"{index}.*")
        return found

    def load_vectors(self, report):
        """Return a vector for every paper, and keep a copy for the next time."""
        copy = FOLDER / f"{meaning.NAME}-{litsearch.REVISION}.npy"
        papers = [(paper["title"], paper["abstract"]) for paper in self.papers.values()]
        if copy.exists():
            vectors = np.load(copy)
            for number in range(0, len(papers), 500):
                similarity = vectors[number] @ self.model.read_paper(*papers[number])
                if similarity < 0.9999:
                    raise CommandError(
                        f"These are not the vectors of {meaning.NAME}. Give them a new "
                        "name in detexiv/search/meaning.py."
                    )
            return vectors

        vectors = np.empty((len(papers), meaning.SIZE), np.float16)
        for number, paper in enumerate(papers):
            if number % 5000 == 0:
                report(f"Papers with vectors: {number} of {len(papers)}")
            vectors[number] = self.model.read_paper(*paper)
        # If this is interrupted, there is no copy instead of an incomplete one.
        with copy.with_suffix(".part").open("wb") as file:
            np.save(file, vectors)
        copy.with_suffix(".part").rename(copy)
        return vectors
