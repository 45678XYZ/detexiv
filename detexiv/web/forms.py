from django import forms
from django.conf import settings
from django.utils import timezone

from detexiv.sources.arxiv_categories import CATEGORIES

FIRST_YEAR = 1991  # when arXiv started


def get_years():
    years = range(timezone.now().year, FIRST_YEAR - 1, -1)
    return [("", "Any year"), *((year, year) for year in years)]


def get_categories():
    names = [(id, f"{id} {CATEGORIES[id]}") for id in settings.ARXIV_CATEGORIES]
    return [("", "Any"), *names]


class SearchOptions(forms.Form):
    """The order of search results, and filters for them.

    The names in cleaned_data are parameters of search(). Values that do not exist are
    missing from it, as if nobody had chosen anything.
    """

    sort = forms.ChoiceField(
        label="Sort by",
        choices=[("", "Relevance"), ("newest", "Newest")],
        required=False,
    )
    category = forms.ChoiceField(choices=get_categories, required=False)
    since = forms.TypedChoiceField(
        label="From", choices=get_years, coerce=int, empty_value=None, required=False
    )
    until = forms.TypedChoiceField(
        label="To", choices=get_years, coerce=int, empty_value=None, required=False
    )
    published = forms.BooleanField(label="Accepted or published", required=False)
    code = forms.BooleanField(label="With code or data", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if len(settings.ARXIV_CATEGORIES) == 1:
            del self.fields["category"]

    def clean(self):
        chosen = self.cleaned_data.pop("category", "")
        # Without a choice, leave out papers of categories that the site no longer has.
        categories = [chosen] if chosen else settings.ARXIV_CATEGORIES
        self.cleaned_data["categories"] = categories
