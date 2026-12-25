from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.urls import reverse

from .cleaning import clean_text, split_authors


class Paper(models.Model):
    """A paper as the site shows it, without TeX."""

    title = models.TextField()
    abstract = models.TextField()
    authors = ArrayField(models.TextField())
    first_version_at = models.DateTimeField()
    latest_version_at = models.DateTimeField()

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
        return title_is_clean and abstract_is_clean

    def to_document(self):
        """Return what the search index stores about this paper."""
        categories = {
            name for record in self.records.all() for name in record.categories
        }
        return {
            "title": self.title,
            "abstract": self.abstract,
            "authors": self.authors,
            "categories": sorted(categories),
            "submitted_at": self.first_version_at,
        }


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

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "source_id"], name="unique_source_id"
            )
        ]

    def __str__(self):
        return f"{self.get_source_display()} {self.source_id}"
