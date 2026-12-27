import pytest
from django.core.management import call_command

from detexiv.accounts.models import User


@pytest.mark.django_db
def test_admin_login(client):
    User.objects.create_superuser("admin", password="a-long-password")

    assert client.login(username="admin", password="a-long-password")
    assert client.get("/admin/").status_code == 200


@pytest.mark.django_db
def test_models_match_the_migrations():
    call_command("makemigrations", check=True)
