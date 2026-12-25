from opensearchpy import OpenSearch


def connect(url: str, timeout: int = 2) -> OpenSearch:
    """Return a client for the OpenSearch server at the given address.

    It gives up after two seconds and does not retry, so that a page never waits long.
    Work in the background needs a longer timeout.
    """
    return OpenSearch(url, timeout=timeout, max_retries=0)
