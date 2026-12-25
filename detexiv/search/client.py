from opensearchpy import OpenSearch


def connect(url: str) -> OpenSearch:
    """Return a client for the OpenSearch server at the given address.

    It gives up after two seconds and does not retry, so that a page never waits long.
    """
    return OpenSearch(url, timeout=2, max_retries=0)
