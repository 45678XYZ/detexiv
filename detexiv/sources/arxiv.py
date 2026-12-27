"""Read paper metadata from arXiv.

arXiv offers it through OAI-PMH, a protocol for copying whole catalogs:
https://info.arxiv.org/help/oa/index.html
"""

import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

import requests

URL = "https://oaipmh.arxiv.org/oai"

# Groups of categories in this interface. All others belong to physics.
GROUPS = ["cs", "econ", "eess", "math", "q-bio", "q-fin", "stat"]

# arXiv allows one request every three seconds, over a single connection:
# https://info.arxiv.org/help/api/tou.html
SECONDS_BETWEEN_REQUESTS = 3
PAUSES_AFTER_ERRORS = [5, 10, 20, 40, 80]
LONGEST_PAUSE = 600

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


@dataclass
class Page:
    """One answer from arXiv, with up to 1,300 records."""

    sent_on: date  # in UTC, like all dates from arXiv
    records: list[dict] = field(default_factory=list)  # with fields of SourceRecord
    deleted: list[str] = field(default_factory=list)  # IDs of papers that are gone
    unreadable: list[str] = field(default_factory=list)  # IDs of unexpected records
    token: str | None = None  # leads to the next page


class Client:
    def __init__(self):
        self.session = requests.Session()
        # Another command may have sent a request just before this one started.
        self.next_request_at = time.monotonic() + SECONDS_BETWEEN_REQUESTS

    def get_pages(self, category, since=None):
        """Yield a category page by page, or only what has changed in it since a date.

        This includes papers whose primary category is another one.
        """
        parameters = {"metadataPrefix": "arXivRaw", "set": get_set(category)}
        if since:
            parameters["from"] = since.isoformat()
        while parameters:
            root = self.fetch({"verb": "ListRecords", **parameters})
            page = read_page(root, can_be_empty="from" in parameters)
            yield page
            parameters = {"resumptionToken": page.token} if page.token else None

    def get_wait(self):
        """Return the number of seconds before the next request is allowed."""
        return max(0, self.next_request_at - time.monotonic())

    def fetch(self, parameters):
        """Send a request, repeat it up to five times if it fails, and parse the XML."""
        for pause in [*PAUSES_AFTER_ERRORS, None]:
            wait = self.get_wait()
            if wait > LONGEST_PAUSE:
                raise ArxivError(f"arXiv wants no requests for {wait:.0f} seconds.")
            time.sleep(wait)
            try:
                response = self.session.get(URL, params=parameters, timeout=60)
                response.raise_for_status()
                root = ElementTree.fromstring(response.content)
            except (requests.RequestException, ElementTree.ParseError) as error:
                wait = get_retry_after(error) or pause or 0
                wait = max(SECONDS_BETWEEN_REQUESTS, wait)
                self.next_request_at = time.monotonic() + wait
                if pause is None or wait > LONGEST_PAUSE:
                    raise
                logger.warning("Trying again in %s seconds: %s", wait, error)
            else:
                self.next_request_at = time.monotonic() + SECONDS_BETWEEN_REQUESTS
                return root


def get_set(category):
    """Return what the interface calls a category: "cs:cs:IR" or "physics:hep-th"."""
    archive = category.split(".")[0]
    group = archive if archive in GROUPS else "physics"
    return f"{group}:{category.replace('.', ':')}"


def get_retry_after(error):
    """Return the number of seconds that arXiv asks to wait, if it does."""
    response = getattr(error, "response", None)
    value = response.headers.get("Retry-After", "") if response is not None else ""
    return int(value) if value.isdigit() else None


def read_page(root, can_be_empty=False):
    """Turn a response into a Page.

    Only an answer about changes can be empty. Anywhere else, papers would be missing.
    """
    content = root.find("oai:ListRecords", NAMESPACES)
    nothing_new = root.find("oai:error[@code='noRecordsMatch']", NAMESPACES)
    if content is None and (nothing_new is None or not can_be_empty):
        raise ArxivError(ElementTree.tostring(root, encoding="unicode")[:1000])

    sent_at = root.findtext("oai:responseDate", None, NAMESPACES)
    page = Page(sent_on=datetime.fromisoformat(sent_at).date())
    if content is None:
        return page
    page.token = content.findtext("oai:resumptionToken", None, NAMESPACES)
    for record in content.iterfind("oai:record", NAMESPACES):
        header = record.find("oai:header", NAMESPACES)
        name = header.findtext("oai:identifier", "", NAMESPACES)
        arxiv_id = name.removeprefix("oai:arXiv.org:")
        if header.get("status") == "deleted":
            page.deleted.append(arxiv_id)
            continue
        try:
            page.records.append(read_record(record))
        except Exception:  # one odd record must not block all others
            logger.exception("Cannot read the record of %s", arxiv_id)
            page.unreadable.append(arxiv_id)
    if page.unreadable and not page.records:  # arXiv has probably changed the format
        raise ArxivError(f"Cannot read any record, such as {page.unreadable[0]}.")
    return page


def read_record(record):
    """Return a record as a dictionary with fields of SourceRecord."""
    metadata = record.find("oai:metadata/raw:arXivRaw", NAMESPACES)

    def text(name):
        return metadata.findtext(f"raw:{name}", "", NAMESPACES).strip()

    dates = metadata.iterfind("raw:version/raw:date", NAMESPACES)
    modified_on = record.findtext("oai:header/oai:datestamp", None, NAMESPACES)
    fields = {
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
    if not (fields["source_id"] and fields["title"] and fields["version_dates"]):
        raise ArxivError("The ID, the title, or the versions are missing.")
    return fields
