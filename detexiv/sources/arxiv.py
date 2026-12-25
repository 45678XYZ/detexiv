"""Read paper metadata from arXiv.

arXiv offers it through OAI-PMH, a protocol for copying whole catalogs:
https://info.arxiv.org/help/oa/index.html
"""

import logging
import re
import time
from datetime import date
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

import requests

URL = "https://oaipmh.arxiv.org/oai"
SETS = ["cs:cs:IR", "cs:cs:CL"]

# arXiv allows one request every three seconds, over a single connection:
# https://info.arxiv.org/help/api/tou.html
SECONDS_BETWEEN_REQUESTS = 3
PAUSES_AFTER_ERRORS = [5, 10, 20, 40, 80]

NAMESPACES = {
    "oai": "http://www.openarchives.org/OAI/2.0/",
    "raw": "http://arxiv.org/OAI/arXivRaw/",
}

# An ID on its own, in a link or DOI, or in a citation: "arXiv:2510.25401v2 [cs.IR]".
REFERENCE = re.compile(
    r"""
    (?: (?:https?://)? (?:\w+\.)? arxiv\.org/\w+/
      | (?: (?:https?://)? (?:dx\.)? doi\.org/ | doi:\s* )? 10\.48550/arxiv\.
      | arxiv [:\s] \s* )?
    (?: (?P<new> \d{4}\.\d{4,5} )
      | (?P<archive> [a-z-]+ ) (?:\.[a-z]{2})? / (?P<number> \d{7} ) )
    (?:v\d+)? (?:\.pdf)? /? (?:[?\#].*)? (?:\s*\[.*)?
    """,
    re.IGNORECASE | re.VERBOSE,
)

logger = logging.getLogger(__name__)


def find_id(text):
    """Return the ID, without a version, if the text refers to one arXiv paper."""
    match = REFERENCE.fullmatch(text.strip())
    if not match:
        return None
    return match["new"] or f"{match['archive'].lower()}/{match['number']}"


class ArxivError(Exception):
    """arXiv answered without the papers that we asked for."""


class Client:
    def __init__(self):
        self.session = requests.Session()
        self.next_request_at = 0

    def get_pages(self, set_name):
        """Yield all records of a set, in lists of up to 1,300."""
        parameters = {"metadataPrefix": "arXivRaw", "set": set_name}
        while parameters:
            root = self.fetch({"verb": "ListRecords", **parameters})
            records, token = read_page(root)
            yield records
            parameters = {"resumptionToken": token} if token else None

    def fetch(self, parameters):
        """Send a request, repeat it up to five times if it fails, and parse the XML."""
        for pause in [*PAUSES_AFTER_ERRORS, None]:
            time.sleep(max(0, self.next_request_at - time.monotonic()))
            try:
                response = self.session.get(URL, params=parameters, timeout=60)
                response.raise_for_status()
                root = ElementTree.fromstring(response.content)
            except (requests.RequestException, ElementTree.ParseError) as error:
                if pause is None:
                    raise
                pause = max(SECONDS_BETWEEN_REQUESTS, get_retry_after(error) or pause)
                logger.warning("Trying again in %s seconds: %s", pause, error)
                self.next_request_at = time.monotonic() + pause
            else:
                self.next_request_at = time.monotonic() + SECONDS_BETWEEN_REQUESTS
                return root


def get_retry_after(error):
    """Return the number of seconds that arXiv asks to wait, if it does."""
    response = getattr(error, "response", None)
    value = response.headers.get("Retry-After", "") if response is not None else ""
    return int(value) if value.isdigit() else None


def read_page(root):
    """Return the records in a response, and the token that leads to the next page."""
    page = root.find("oai:ListRecords", NAMESPACES)
    if page is None:
        raise ArxivError(ElementTree.tostring(root, encoding="unicode")[:1000])
    records = [
        read_record(record)
        for record in page.iterfind("oai:record", NAMESPACES)
        if record.find("oai:header", NAMESPACES).get("status") != "deleted"
    ]
    return records, page.findtext("oai:resumptionToken", None, NAMESPACES)


def read_record(record):
    """Return a record as a dictionary with fields of SourceRecord."""
    metadata = record.find("oai:metadata/raw:arXivRaw", NAMESPACES)

    def text(name):
        return metadata.findtext(f"raw:{name}", "", NAMESPACES).strip()

    dates = metadata.iterfind("raw:version/raw:date", NAMESPACES)
    modified_on = record.findtext("oai:header/oai:datestamp", None, NAMESPACES)
    return {
        "source_id": text("id"),
        "title": text("title"),
        "abstract": text("abstract"),
        "authors": text("authors"),
        "categories": text("categories").split(),
        "version_dates": [parsedate_to_datetime(date.text) for date in dates],
        "comments": text("comments"),
        "journal_ref": text("journal-ref"),
        "doi": text("doi"),
        "license": text("license"),
        "modified_on": date.fromisoformat(modified_on),
    }
