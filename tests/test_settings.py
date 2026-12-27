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
    # In a new process, because the settings are already loaded in this one.
    code = "from detexiv.settings import ARXIV_CATEGORIES; exit(str(ARXIV_CATEGORIES))"
    process = subprocess.run(
        [sys.executable, "-c", code],
        cwd=settings.BASE_DIR,
        env=os.environ | {"ARXIV_CATEGORIES": value},
        stderr=subprocess.PIPE,
        text=True,
    )

    assert result in process.stderr
