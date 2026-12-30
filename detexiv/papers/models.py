import numpy as np
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.urls import reverse
from django.utils import timezone

from detexiv.search import meaning

from .cleaning import clean_text, split_authors
from .labels import find_links, find_venue


class Paper(models.Model):
    """A paper as the site shows it, without TeX."""

    title = models.TextField()
    abstract = models.TextField()
    authors = ArrayField(models.TextField())
    first_version_at = models.DateTimeField()
    latest_version_at = models.DateTimeField()
    changed_at = models.DateTimeField(help_text="When this copy was last changed.")
    indexed_at = models.DateTimeField(
        null=True, blank=True, help_text="When the search index last got this paper."
    )

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("arxiv-paper", args=[self.arxiv_record.source_id])

    @property
    def arxiv_record(self):
        """The record from arXiv. Every paper has one while arXiv is the only source."""
        return next(
            record
            for record in self.records.all()
            if record.source == SourceRecord.Source.ARXIV
        )

    def copy_from(self, record):
        """Take over a source record, and return whether all TeX could be removed."""
        self.title, title_is_clean = clean_text(record.title)
        self.abstract, abstract_is_clean = clean_text(record.abstract)
        self.authors = split_authors(record.authors)
        self.first_version_at = record.version_dates[0]
        self.latest_version_at = record.version_dates[-1]
        self.changed_at = timezone.now()
        return title_is_clean and abstract_is_clean

    def to_document(self):
        """Return what the search index stores, or None if every source is gone."""
        records = [record for record in self.records.all() if not record.deleted_at]
        if not records:
            return None
        categories = {name for record in records for name in record.categories}
        document = {
            "title": self.title,
            "abstract": self.abstract,
            "authors": self.authors,
            "categories": sorted(categories),
            "submitted_at": self.first_version_at,
            "published": any(record.venue for record in records),
            "code": any(record.links for record in records),
        }
        # Until there is a vector, only words find the paper. After a change, the old
        # vector stays until there is a new one, because most changes are small.
        if hasattr(self, "vector") and self.vector.name == meaning.NAME:
            document["vector"] = self.vector.numbers
        return document


class Vector(models.Model):
    """The meaning of a paper as numbers, see detexiv/search/meaning.py.

    They are stored because it can take hours to compute them for all papers.
    """

    paper = models.OneToOneField(Paper, models.CASCADE, primary_key=True)
    name = models.CharField(
        max_length=50, help_text="Only vectors with the same name can be compared."
    )
    content = models.BinaryField(help_text="The numbers, with 16 bits each.")
    paper_changed_at = models.DateTimeField(
        help_text="What changed_at was when the model read the paper."
    )

    def __str__(self):
        return f"{self.name}, {self.paper}"

    @property
    def numbers(self):
        return np.frombuffer(self.content, "<f2").tolist()

    @numbers.setter
    def numbers(self, numbers):
        self.content = numbers.astype("<f2").tobytes()


class SourceRecord(models.Model):
    """What a source such as arXiv says about a paper, unchanged.

    A paper can have records from several sources. All of them refer to papers by their
    own IDs, such as 2510.25401 or cs/0002010 on arXiv.
    """

    class Source(models.TextChoices):
        ARXIV = "arxiv", "arXiv"

    paper = models.ForeignKey(Paper, models.CASCADE, related_name="records")
    source = models.CharField(max_length=20, choices=Source)
    source_id = models.CharField(max_length=50)
    title = models.TextField()
    abstract = models.TextField()
    authors = models.TextField()
    categories = ArrayField(
        models.TextField(), help_text="The primary one comes first."
    )
    version_dates = ArrayField(models.DateTimeField())
    comments = models.TextField(blank=True)
    journal_ref = models.TextField(blank=True)
    doi = models.TextField(blank=True)
    license = models.TextField(blank=True)
    modified_on = models.DateField(help_text="When the source changed this record.")
    deleted_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When we learned that the source no longer has this paper.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "source_id"], name="unique_source_id"
            )
        ]

    def __str__(self):
        return f"{self.get_source_display()} {self.source_id}"

    @property
    def venue(self):
        """Where the paper was accepted or published, in the words of its authors."""
        texts = self.comments, self.journal_ref, self.doi
        return find_venue(*(clean_text(text)[0] for text in texts))

    @property
    def links(self):
        """The web addresses of code and data, each after a short name for it."""
        return find_links(f"{clean_text(self.comments)[0]} ; {self.paper.abstract}")


class HarvestRun(models.Model):
    """One attempt to copy the changes in a category of papers from a source."""

    class Status(models.TextChoices):
        RUNNING = "running"
        COMPLETE = "complete"
        INCOMPLETE = "incomplete"
        FAILED = "failed"

    source = models.CharField(max_length=20, choices=SourceRecord.Source)
    category = models.CharField(max_length=50)
    since = models.DateField(
        null=True,
        blank=True,
        help_text="Older changes were left out. Without a date, this read everything.",
    )
    status = models.CharField(max_length=20, choices=Status, default=Status.RUNNING)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    retry_at = models.DateTimeField(
        null=True, blank=True, help_text="When to try again after a failure."
    )
    source_date = models.DateField(
        null=True,
        blank=True,
        help_text="The date at the source when this run started.",
    )
    last_full_day = models.DateField(
        null=True,
        blank=True,
        help_text="The last day with records before the source date. "
        "The next run starts there.",
    )
    error = models.TextField(blank=True)

    # How many records there were of each kind
    COUNTS = ["new", "changed", "unchanged", "deleted", "unreadable", "with_tex_left"]
    new = models.PositiveIntegerField(default=0)
    changed = models.PositiveIntegerField(default=0)
    unchanged = models.PositiveIntegerField(default=0)
    deleted = models.PositiveIntegerField(default=0)
    unreadable = models.PositiveIntegerField(default=0)
    with_tex_left = models.PositiveIntegerField("with TeX left", default=0)

    def __str__(self):
        return f"{self.category}, {self.started_at:%Y-%m-%d %H:%M}"
