import os
import subprocess
import sys

import pytest
from django.conf import settings


@pytest.mark.parametrize(
    ("value", "result"),
    [
        (" cs.ir ,HEP-TH,cs.IR", "['cs.IR', 'hep-th']"),
        ("cs.IR,cs.XX", '"cs.XX" is not a category of arXiv.'),
        ("", "Choose at least one category."),
    ],
)
def test_detexiv_only_starts_with_categories_of_arxiv(value, result):
    assert result in load("ARXIV_CATEGORIES", ARXIV_CATEGORIES=value)


def test_translation_model_only_runs_with_its_profile():
    assert load("TRANSLATOR_URL", COMPOSE_PROFILES="") == "\n"
    assert load("TRANSLATOR_URL", COMPOSE_PROFILES="other") == "\n"
    address = load("TRANSLATOR_URL", COMPOSE_PROFILES="other,translator")
    assert address == "http://translator:8080\n"


def load(name, **environment):
    """Load the settings again, and return one of them, or an error message."""
    # In a new process, because the settings are already loaded in this one.
    process = subprocess.run(
        [sys.executable, "-c", f"from detexiv import settings; print(settings.{name})"],
        cwd=settings.BASE_DIR,
        env=os.environ | environment,
        capture_output=True,
        text=True,
    )
    return process.stdout + process.stderr
