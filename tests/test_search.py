import subprocess
import sys

from django.conf import settings

from detexiv.search.client import connect

IMPORT_SEARCH_PACKAGE = """
import importlib
import pkgutil
import sys

sys.modules["django"] = None  # makes every import of Django fail

import detexiv.search

for module in pkgutil.walk_packages(detexiv.search.__path__, "detexiv.search."):
    importlib.import_module(module.name)
"""


def test_search_package_works_without_django():
    # In a new process, because Django is already loaded in this one.
    result = subprocess.run(
        [sys.executable, "-c", IMPORT_SEARCH_PACKAGE],
        cwd=settings.BASE_DIR,
        stderr=subprocess.PIPE,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def test_client_reaches_opensearch():
    client = connect(settings.OPENSEARCH_URL)

    version = client.info()["version"]["number"]

    assert version.startswith("3.")
