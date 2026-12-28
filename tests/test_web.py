import pytest
from django.db import OperationalError, connection


def test_home_page(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "Detexiv" in response.text
    assert 'href="/evaluation"' in response.text
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert not response.cookies  # visitors get no cookies


def test_home_page_tells_in_which_languages_people_can_ask(client, settings):
    def get_hint():
        return " ".join(client.get("/").text.split())

    assert "Enter keywords in English or Chinese, or describe in English" in get_hint()
    settings.TRANSLATOR_URL = "http://translator:8080"
    assert "describe what you are looking for, in English or Chinese." in get_hint()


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
