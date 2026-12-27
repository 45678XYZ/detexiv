"""Entry point for the web server."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "detexiv.settings")

application = get_wsgi_application()

# Load the model now. During the first searches, several threads could do it at the same
# time, and then a small computer would run out of memory.
from detexiv.web.views import get_model  # noqa: E402

get_model()
