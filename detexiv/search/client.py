from opensearchpy import OpenSearch


def connect(url: str) -> OpenSearch:
    """Return a client for the OpenSearch server at the given address."""
    return OpenSearch(url)
