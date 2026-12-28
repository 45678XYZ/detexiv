"""The service that keeps the papers of a server current."""

from datetime import UTC, datetime, timedelta

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from detexiv.papers import schedule
from detexiv.papers.indexing import update_index
from detexiv.papers.management.commands import run_updates
from detexiv.papers.models import HarvestRun, SourceRecord
from detexiv.papers.vectors import get_papers_without_vector


class TimeIsUp(Exception):
    """Ends the service, which would not end by itself."""


class Clock:
    """Only moves while the service waits."""

    now = datetime(2026, 12, 26, 6, 0, tzinfo=UTC)

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)
        if self.now > self.end:
            raise TimeIsUp

    def run_updates(self, **duration):
        self.end = self.now + timedelta(**duration)
        with pytest.raises(TimeIsUp):
            call_command("run_updates")


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(timezone, "now", lambda: clock.now)
    monkeypatch.setattr(run_updates, "time", clock)
    monkeypatch.setattr(schedule, "get_minute", lambda: 30)
    return clock


def add_run(category, status, day, time):
    run = HarvestRun.objects.create(
        source=SourceRecord.Source.ARXIV, category=category, status=status
    )
    run.started_at = datetime.fromisoformat(f"2026-12-{day}T{time}Z")
    run.save()


def get_runs():
    return [
        (run.category, run.status, f"{run.started_at:%d %H:%M}")
        for run in HarvestRun.objects.order_by("pk")
    ]


@pytest.mark.django_db(transaction=True)
def test_service_collects_everything_and_then_looks_for_changes(
    clock, fake_arxiv, last_answer, nothing_new, opensearch
):
    fake = fake_arxiv(last_answer, last_answer, *[nothing_new] * 4)

    clock.run_updates(days=1)

    assert get_runs() == [
        ("cs.IR", "complete", "26 06:00"),
        ("cs.CL", "complete", "26 06:00"),
        ("cs.IR", "complete", "26 17:30"),
        ("cs.CL", "complete", "26 17:30"),
        ("cs.IR", "complete", "27 05:30"),
        ("cs.CL", "complete", "27 05:30"),
    ]
    everything, changes = fake.requests[:2], fake.requests[2:]
    assert not any("from" in request for _, request in everything)
    assert all("from" in request for _, request in changes)


@pytest.mark.django_db(transaction=True)
def test_service_repeats_failed_updates_after_an_hour(
    clock, fake_arxiv, last_answer, opensearch
):
    error = 200, {}, b"<html>Down for maintenance</html>"
    fake_arxiv(error, last_answer, last_answer)

    with pytest.raises(CommandError, match="cs.IR"):
        call_command("run_updates")
    clock.run_updates(hours=5)  # Docker starts it again at once

    assert get_runs() == [
        ("cs.IR", "failed", "26 06:00"),
        ("cs.CL", "complete", "26 06:00"),
        ("cs.IR", "complete", "26 07:00"),
    ]


@pytest.mark.django_db(transaction=True)
def test_service_waits_longer_if_arxiv_asks_for_it(
    clock, fake_arxiv, last_answer, opensearch
):
    two_hours = 503, {"Retry-After": "7200"}, b""
    fake_arxiv(two_hours, last_answer, last_answer)

    with pytest.raises(CommandError):
        call_command("run_updates")
    clock.run_updates(hours=5)

    assert get_runs() == [
        ("cs.IR", "failed", "26 06:00"),
        ("cs.CL", "failed", "26 06:00"),
        ("cs.IR", "complete", "26 08:00"),
        ("cs.CL", "complete", "26 08:00"),
    ]


@pytest.mark.django_db(transaction=True)
def test_service_computes_vectors_between_the_updates(
    clock, fake_arxiv, last_answer, nothing_new, opensearch, monkeypatch
):
    commands = []

    def call(name, **options):
        commands.append(name)
        if name == "compute_vectors":
            options["limit"] = 15
            clock.now += timedelta(hours=9)  # a slow computer
        call_command(name, **options)

    monkeypatch.setattr(run_updates, "call_command", call)
    fake_arxiv(last_answer, last_answer, *[nothing_new] * 4)

    clock.run_updates(hours=30)

    # The updates come first, even if there are still papers without a vector.
    assert commands == [
        *["harvest", "compute_vectors", "compute_vectors"],
        *["harvest", "compute_vectors"],
        "harvest",
    ]
    assert not get_papers_without_vector().exists()


@pytest.mark.django_db(transaction=True)
def test_service_first_builds_the_index_of_a_new_version(clock, index, settings):
    for category in ["cs.IR", "cs.CL"]:
        add_run(category, "complete", 26, "05:30")
    settings.VERSION = "v9.9.9"

    clock.run_updates(hours=5)

    assert update_index() == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("runs", "next_update"),
    [
        ([], "26 06:00"),  # now
        ([("complete", 25, "17:30")], "26 05:30"),
        ([("complete", 26, "05:29")], "26 05:30"),
        ([("complete", 26, "05:30")], "26 17:30"),
        ([("complete", 26, "17:31")], "27 05:30"),
        ([("failed", 26, "05:50")], "26 06:50"),
        ([("complete", 25, "17:30"), ("failed", 26, "05:50")], "26 06:50"),
        ([("complete", 25, "17:30"), ("running", 26, "05:50")], "26 06:50"),
        ([("complete", 26, "05:30"), ("incomplete", 26, "05:50")], "26 17:30"),
        ([("failed", 26, "05:30"), ("complete", 26, "05:50")], "26 17:30"),
    ],
)
def test_next_update_depends_on_earlier_runs(clock, runs, next_update):
    for run in runs:
        add_run("cs.IR", *run)
    add_run("cs.CL", "failed", 26, "05:59")

    assert f"{schedule.get_next_update('cs.IR'):%d %H:%M}" == next_update


def test_every_installation_has_its_own_minute(settings):
    minutes = set()
    for key in "abcde":
        settings.SECRET_KEY = key
        minutes.add(schedule.get_minute())

    assert len(minutes) > 1
    assert minutes < set(range(60))
