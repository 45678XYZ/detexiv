from datetime import UTC, date, datetime
from xml.etree import ElementTree

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from detexiv.papers.harvesting import save_records
from detexiv.papers.locking import LOCK_ID
from detexiv.papers.models import HarvestRun, Paper, SourceRecord
from detexiv.search.query import search
from detexiv.sources import arxiv


@pytest.mark.django_db
def test_harvest_saves_papers(arxiv_page, capsys):
    call_command("harvest", file=arxiv_page)

    assert "40 new" in capsys.readouterr().out
    record = SourceRecord.objects.get(source_id="1212.2477")
    assert record.source == SourceRecord.Source.ARXIV
    assert record.authors.startswith("Shyong (Tony) K. Lam, David M Pennock,")
    assert record.categories == ["cs.IR", "cs.CL"]
    assert record.comments.startswith("Appears in Proceedings")
    assert record.doi == ""
    assert record.modified_on == date(2012, 12, 12)
    assert record.paper.title.startswith("1 Billion Pages")
    assert record.paper.authors[:2] == ["Shyong K. Lam", "David M Pennock"]


@pytest.mark.django_db
def test_harvest_removes_tex_but_keeps_the_original(arxiv_page):
    call_command("harvest", file=arxiv_page)

    record = SourceRecord.objects.get(source_id="cs/0510020")
    assert record.title.startswith(r"Sur le statut r\'{e}f\'{e}rentiel des entit\'{e}s")
    assert record.paper.title.startswith("Sur le statut référentiel des entités")


@pytest.mark.django_db
def test_harvest_saves_the_dates_of_the_first_and_the_latest_version(arxiv_page):
    call_command("harvest", file=arxiv_page)

    paper = Paper.objects.get(records__source_id="2510.25401")
    assert paper.first_version_at == datetime(2025, 10, 29, 11, 20, 10, tzinfo=UTC)
    assert paper.latest_version_at == datetime(2026, 12, 19, 13, 55, 16, tzinfo=UTC)


@pytest.mark.django_db
def test_second_harvest_only_saves_changes(arxiv_page, tmp_path, capsys):
    call_command("harvest", file=arxiv_page)
    paper = Paper.objects.get(records__source_id="cs/0412098")
    changed_page = tmp_path / "page.xml"
    changed_page.write_text(
        arxiv_page.read_text().replace("The Google Similarity Distance", "A New Title")
    )

    call_command("harvest", file=arxiv_page)
    assert "40 unchanged" in capsys.readouterr().out

    call_command("harvest", file=changed_page)
    assert "Total: 1 changed, 39 unchanged" in capsys.readouterr().out
    assert Paper.objects.count() == 40
    paper.refresh_from_db()
    assert paper.title == "A New Title"


@pytest.mark.django_db
def test_repeated_records_are_saved_once(arxiv_page):
    records = arxiv.read_page(ElementTree.parse(arxiv_page).getroot()).records

    counts = save_records(SourceRecord.Source.ARXIV, records + records)

    assert counts == {"new": 40, "unchanged": 40}


@pytest.mark.django_db
def test_harvested_papers_are_searchable(arxiv_page, opensearch, settings, capsys):
    call_command("harvest", file=arxiv_page)
    call_command("rebuild_index")

    assert "Papers updated in the search index: 40" in capsys.readouterr().out
    results = search(opensearch, settings.SEARCH_INDEX, "google distance cilibrasi")
    paper = Paper.objects.get(pk=results.hits[0].id)
    assert paper.title == "The Google Similarity Distance"


@pytest.mark.django_db
def test_only_one_job_runs_at_a_time(arxiv_page):
    other = connection.copy()
    try:
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", [LOCK_ID])
        for command in ["harvest", "rebuild_index"]:
            with pytest.raises(CommandError, match="Another job"):
                call_command(command)
    finally:
        other.close()

    assert not HarvestRun.objects.exists()


@pytest.mark.django_db
def test_admin_site_shows_papers(admin_client, arxiv_page):
    call_command("harvest", file=arxiv_page)
    paper = Paper.objects.get(records__source_id="1212.2477")

    papers = admin_client.get("/admin/papers/paper/", {"q": "1212.2477"})
    assert "1 Billion Pages" in papers.text
    details = admin_client.get(f"/admin/papers/paper/{paper.pk}/change/")
    assert "Shyong (Tony) K. Lam" in details.text
