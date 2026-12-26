from django.conf import settings
from django.utils.text import get_text_list

from detexiv.sources.arxiv_categories import CATEGORIES

MAX_NAMES = 5


def categories(request):
    """Let templates say which papers this site has."""
    ids = settings.ARXIV_CATEGORIES
    if len(ids) > MAX_NAMES:
        return {"categories": f"{len(ids)} categories"}
    names = [f"{CATEGORIES[id]} ({id})" for id in ids]
    return {"categories": get_text_list(names, "and")}
