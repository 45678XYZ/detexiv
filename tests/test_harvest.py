from datetime import UTC, date, datetime
from xml.etree import ElementTree

import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import override_settings
from opensearchpy import ConnectionError

from detexiv.papers.harvesting import describe, get_next_start, save_page
from detexiv.papers.indexing import update_index
from detexiv.papers.locking import LOCK_ID
from detexiv.papers.models import HarvestRun, Paper, SourceRecord
from detexiv.search.query import search
from detexiv.sources import arxiv


def read(file, old="", new=""):
    """Read a saved page, after replacing some text in it."""
    text = file.read_text().replace(old, new)
    return arxiv.read_page(ElementTree.fromstring(text))


@pytest.fixture
def find(opensearch, settings):
    """Search and return the titles of the results."""

    def find(text, **filters):
        hits = search(opensearch, settings.SEARCH_INDEX, text, **filters).hits
        return [Paper.objects.get(pk=hit.id).title for hit in hits]

    return find


def test_papers_are_saved(papers):
    assert Paper.objects.count() == 40
    record = SourceRecord.objects.get(source_id="1212.2477")
    assert record.source == SourceRecord.Source.ARXIV
    assert record.authors.startswith("Shyong (Tony) K. Lam, David M Pennock,")
    assert record.categories == ["cs.IR", "cs.CL"]
    assert record.comments.startswith("Appears in Proceedings")
    assert record.doi == ""
    assert record.modified_on == date(2012, 12, 12)
    assert record.paper.title.startswith("1 Billion Pages")
    assert record.paper.authors[:2] == ["Shyong K. Lam", "David M Pennock"]


def test_tex_is_removed_but_the_original_stays(papers):
    record = SourceRecord.objects.get(source_id="cs/0510020")
    assert record.title.startswith(r"Sur le statut r\'{e}f\'{e}rentiel des entit\'{e}s")
    assert record.paper.title.startswith("Sur le statut référentiel des entités")


def test_dates_of_the_first_and_the_latest_version_are_saved(papers):
    paper = Paper.objects.get(records__source_id="2510.25401")
    assert paper.first_version_at == datetime(2025, 10, 29, 11, 20, 10, tzinfo=UTC)
    assert paper.latest_version_at == datetime(2026, 12, 19, 13, 55, 16, tzinfo=UTC)


def test_only_changes_are_saved(papers, arxiv_page):
    paper = Paper.objects.get(records__source_id="cs/0412098")
    changed_page = read(arxiv_page, "The Google Similarity Distance", "A New Title")

    assert describe(save_page(read(arxiv_page))) == "40 unchanged"
    assert describe(save_page(changed_page)) == "1 changed, 39 unchanged"

    assert Paper.objects.count() == 40
    paper.refresh_from_db()
    assert paper.title == "A New Title"


def test_new_rules_for_cleaning_are_applied_to_all_papers(
    index, find, monkeypatch, capsys
):
    def clean(text):
        return text.replace("Google", "Bing").replace("Accepted", "Submitted"), True

    assert len(find('"old histories"', published=True)) == 1

    monkeypatch.setattr("detexiv.papers.models.clean_text", clean)
    call_command("clean_papers")

    papers = Paper.objects.filter(title__contains="Bing")
    assert [paper.title for paper in papers] == ["The Bing Similarity Distance"]
    assert find("bing")[0] == "The Bing Similarity Distance"
    assert find("google") == []
    assert find('"old histories"', published=True) == []  # only its comments changed

    capsys.readouterr()
    call_command("clean_papers")
    assert capsys.readouterr().out == (
        "Papers with different text: 0\nPapers updated in the search index: 40\n"
    )


@pytest.mark.django_db
def test_repeated_records_are_saved_once(arxiv_page):
    page = read(arxiv_page)
    page.records *= 2

    assert describe(save_page(page)) == "40 new, 40 unchanged"


def test_deleted_papers_cannot_be_found_until_they_return(index, find, arxiv_page):
    deletion = arxiv.Page(date(2026, 12, 25), deleted=["cs/0412098", "9999.99999"])

    assert describe(save_page(deletion)) == "1 deleted"
    assert update_index() == 1
    assert find('"google similarity distance"') == []

    assert describe(save_page(deletion)) == "no changes"
    assert update_index() == 0

    assert describe(save_page(read(arxiv_page))) == "1 changed, 39 unchanged"
    assert update_index() == 1
    assert find('"google similarity distance"') == ["The Google Similarity Distance"]


def test_every_version_of_detexiv_builds_its_own_index(index, settings):
    assert update_index() == 0

    settings.VERSION = "v9.9.9"

    assert update_index() == 40
    assert update_index() == 0


def test_rebuilding_the_index_without_papers_makes_it_empty(index, find):
    Paper.objects.all().delete()

    call_command("rebuild_index")

    assert find("google") == []


@pytest.mark.django_db
def test_command_can_read_a_saved_page(arxiv_page, find, capsys):
    call_command("harvest", file=arxiv_page)

    output = capsys.readouterr().out
    assert "40 new" in output
    assert "Papers updated in the search index: 40" in output
    assert find('"google similarity distance"') == ["The Google Similarity Distance"]


@pytest.mark.django_db
def test_command_continues_after_the_last_complete_run(
    fake_arxiv, first_answer, last_answer, nothing_new, opensearch
):
    status, headers, content = last_answer
    next_day = content.replace(b"2026-12-24T16:28:29Z", b"2026-12-25T00:00:01Z")
    fake = fake_arxiv(first_answer, (status, headers, next_day), nothing_new)

    call_command("harvest", "--category=cs.IR")
    call_command("harvest", "--category=cs.IR")

    (_, first), _, (_, last) = fake.requests
    assert "from" not in first
    assert last["from"] == "2026-12-23"  # the last full day with papers
    first, last = HarvestRun.objects.order_by("started_at")
    assert (first.status, first.new, first.unchanged) == ("complete", 40, 40)
    assert first.source_date == date(2026, 12, 24)
    assert (last.status, last.new, last.unchanged) == ("complete", 0, 0)
    assert last.source_date == date(2026, 12, 26)


@pytest.mark.django_db
def test_other_runs_do_not_change_where_the_next_one_starts():
    for category, status, day in [
        ("cs.IR", "complete", 10),
        ("cs.IR", "complete", 15),
        ("cs.IR", "incomplete", 16),
        ("cs.IR", "failed", 17),
        ("cs.CL", "complete", 18),
    ]:
        HarvestRun.objects.create(
            source=SourceRecord.Source.ARXIV,
            category=category,
            status=status,
            last_full_day=date(2026, 12, day),
        )

    assert get_next_start("cs.IR") == date(2026, 12, 15)


@pytest.mark.django_db
def test_updates_never_skip_days_without_papers(
    fake_arxiv, last_answer, nothing_new, opensearch
):
    """Those days may be empty only because arXiv does not have the papers yet."""
    status, headers, content = last_answer
    four_days_later = content.replace(b"2026-12-24T16:28", b"2026-12-28T05:30")
    fake = fake_arxiv(
        last_answer,
        (status, headers, four_days_later),  # still without papers after 2026-12-24
        nothing_new,
        last_answer,
    )

    for _ in range(4):
        call_command("harvest", "--category=cs.IR")

    dates = [request.get("from") for _, request in fake.requests]
    assert dates == [None, "2026-12-23", "2026-12-24", "2026-12-24"]


@pytest.mark.django_db
def test_pages_can_come_in_any_order(
    fake_arxiv, first_answer, last_answer, nothing_new, opensearch
):
    status, headers, content = last_answer
    older = content.replace(b"<datestamp>2026-", b"<datestamp>2025-")
    fake = fake_arxiv(first_answer, (status, headers, older), nothing_new)

    call_command("harvest", "--category=cs.IR")
    call_command("harvest", "--category=cs.IR")

    _, last = fake.requests[-1]
    assert last["from"] == "2026-12-23"


@pytest.mark.django_db
def test_updates_continue_after_runs_of_older_versions():
    run = HarvestRun.objects.create(
        source=SourceRecord.Source.ARXIV,
        category="cs.IR",
        status="complete",
        source_date=date(2026, 12, 29),
    )
    assert get_next_start("cs.IR") == date(2026, 12, 28)

    run.since = date(2026, 12, 27)
    run.save()
    assert get_next_start("cs.IR") == date(2026, 12, 27)


@pytest.mark.django_db
def test_limited_runs_are_incomplete(fake_arxiv, first_answer, opensearch):
    fake = fake_arxiv(first_answer)

    call_command("harvest", "--category=cs.IR", "--since=2026-12-01", "--pages=1")

    [(_, request)] = fake.requests
    assert request["from"] == "2026-12-01"
    run = HarvestRun.objects.get()
    assert (run.status, run.new) == ("incomplete", 40)
    assert run.since == date(2026, 12, 1)


@pytest.mark.django_db
def test_failures_are_recorded_and_do_not_stop_other_categories(
    fake_arxiv, first_answer, last_answer, find
):
    error = 200, {}, b"<html>Down for maintenance</html>"
    fake_arxiv(first_answer, error, last_answer)

    with pytest.raises(CommandError, match="cs.IR"):
        call_command("harvest")

    failed, complete = HarvestRun.objects.order_by("started_at")
    assert (failed.category, failed.status) == ("cs.IR", "failed")
    assert "Down for maintenance" in failed.error
    assert failed.ended_at
    assert (complete.category, complete.status) == ("cs.CL", "complete")
    # Papers that came before the failure are not lost.
    assert (failed.new, complete.unchanged) == (40, 40)
    assert find('"google similarity distance"') == ["The Google Similarity Distance"]


@pytest.mark.django_db
def test_papers_are_searchable_while_other_categories_follow(
    fake_arxiv, last_answer, find
):
    fake_arxiv(last_answer, KeyboardInterrupt())

    with pytest.raises(KeyboardInterrupt):
        call_command("harvest")

    assert find('"google similarity distance"') == ["The Google Similarity Distance"]


@pytest.mark.django_db
def test_runs_remember_which_records_were_unreadable(
    fake_arxiv, last_answer, opensearch
):
    status, headers, content = last_answer
    content = content.replace(b"<title>The Google Similarity Distance</title>", b"")
    fake_arxiv((status, headers, content))

    call_command("harvest", "--category=cs.IR")

    run = HarvestRun.objects.get()
    assert (run.status, run.new, run.unreadable) == ("complete", 39, 1)
    assert run.error == "Unreadable: cs/0412098\n"


@pytest.mark.django_db
def test_crashes_are_recorded_by_the_next_run(
    fake_arxiv, first_answer, last_answer, opensearch
):
    fake_arxiv(first_answer, KeyboardInterrupt(), last_answer)

    with pytest.raises(KeyboardInterrupt):
        call_command("harvest", "--category=cs.IR")
    run = HarvestRun.objects.get()
    assert (run.status, run.new) == ("running", 40)

    call_command("harvest", "--category=cs.IR")
    run.refresh_from_db()
    assert run.status == "failed"


@pytest.mark.django_db
def test_papers_are_indexed_later_if_opensearch_is_down(arxiv_page, find):
    with override_settings(OPENSEARCH_URL="http://127.0.0.1:1"):
        with pytest.raises(ConnectionError):
            call_command("harvest", file=arxiv_page)

    call_command("harvest", file=arxiv_page)
    assert find('"google similarity distance"') == ["The Google Similarity Distance"]


@pytest.mark.django_db
def test_only_one_job_runs_at_a_time(arxiv_page):
    other = connection.copy()
    try:
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", [LOCK_ID])
        for command in ["harvest", "rebuild_index", "clean_papers"]:
            with pytest.raises(CommandError, match="Another job"):
                call_command(command)
    finally:
        other.close()

    assert not HarvestRun.objects.exists()


def test_admin_site_shows_papers(admin_client, papers):
    paper = Paper.objects.get(records__source_id="1212.2477")

    list_page = admin_client.get("/admin/papers/paper/", {"q": "1212.2477"})
    assert "1 Billion Pages" in list_page.text
    details = admin_client.get(f"/admin/papers/paper/{paper.pk}/change/")
    assert "Shyong (Tony) K. Lam" in details.text


def test_admin_site_shows_runs(admin_client):
    run = HarvestRun.objects.create(
        source=SourceRecord.Source.ARXIV,
        category="cs.IR",
        status=HarvestRun.Status.FAILED,
        error="Down for maintenance",
        new=3,
        with_tex_left=1,
    )

    list_page = admin_client.get("/admin/papers/harvestrun/")
    assert "cs.IR" in list_page.text
    assert "3 new, 1 with TeX left" in list_page.text
    details = admin_client.get(f"/admin/papers/harvestrun/{run.pk}/change/")
    assert "Down for maintenance" in details.text
