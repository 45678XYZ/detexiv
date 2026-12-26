from django import forms
from django.utils import timezone

FIRST_YEAR = 1991  # when arXiv started


def get_years():
    years = range(timezone.now().year, FIRST_YEAR - 1, -1)
    return [("", "Any year"), *((year, year) for year in years)]


class SearchOptions(forms.Form):
    """The order of search results, and filters for them.

    The fields have the same names as the parameters of search(). Values that do not
    exist are missing from cleaned_data, as if nobody had chosen anything.
    """

    sort = forms.ChoiceField(
        label="Sort by",
        choices=[("", "Relevance"), ("newest", "Newest")],
        required=False,
    )
    category = forms.ChoiceField(
        choices=[("", "Any"), ("cs.IR", "cs.IR"), ("cs.CL", "cs.CL")], required=False
    )
    since = forms.TypedChoiceField(
        label="From", choices=get_years, coerce=int, empty_value=None, required=False
    )
    until = forms.TypedChoiceField(
        label="To", choices=get_years, coerce=int, empty_value=None, required=False
    )
