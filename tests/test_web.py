from datetime import timedelta

import pytest
from django.db import OperationalError, connection
from django.utils.timezone import now

from detexiv.papers.models import HarvestRun, SourceRecord


@pytest.mark.django_db
def test_home_page(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "Detexiv" in response.text
    assert 'href="/evaluation"' in response.text
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert not response.cookies  # visitors get no cookies


@pytest.mark.django_db
def test_home_page_tells_in_which_languages_people_can_ask(client, settings):
    def get_hint():
        return " ".join(client.get("/").text.split())

    assert "Enter keywords in English or Chinese, or describe in English" in get_hint()
    settings.TRANSLATOR_URL = "http://translator:8080"
    assert "describe what you are looking for, in English or Chinese." in get_hint()


@pytest.mark.django_db
def test_home_page_tells_when_all_papers_were_last_updated(client):
    def get_hint():
        return " ".join(client.get("/").text.split())

    def add_run(category, status, hours_ago):
        HarvestRun.objects.create(
            source=SourceRecord.Source.ARXIV,
            category=category,
            status=status,
            ended_at=now() - timedelta(hours=hours_ago),
        )

    add_run("cs.IR", "complete", 1)
    add_run("cs.CL", "incomplete", 1)
    add_run("cs.CV", "complete", 9)  # not a category of this site
    assert "The site is still collecting them." in get_hint()

    add_run("cs.CL", "complete", 30)
    add_run("cs.CL", "complete", 5)
    add_run("cs.CL", "failed", 0)
    assert "(cs.CL), updated 5 hours ago." in get_hint()
    assert "still collecting" not in get_hint()


@pytest.mark.django_db
def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"version": "dev", "database": True, "search": True}
    assert "no-store" in response.headers["Cache-Control"]


@pytest.mark.django_db
def test_health_without_opensearch(client, settings):
    settings.OPENSEARCH_URL = "http://127.0.0.1:9"

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"version": "dev", "database": True, "search": False}


def test_health_without_postgresql(client, monkeypatch):
    def fail():
        raise OperationalError

    monkeypatch.setattr(connection, "cursor", fail)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"version": "dev", "database": False, "search": True}
