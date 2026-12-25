from django.conf import settings
from django.db import Error, connection
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from detexiv.search.client import connect


def home(request):
    return render(request, "web/home.html")


@never_cache
def health(request):
    """Tell monitoring whether the site can reach everything it needs."""
    services = {"database": database_responds(), "search": search_responds()}
    return JsonResponse(
        {"version": settings.VERSION, **services},
        status=200 if all(services.values()) else 503,
    )


def database_responds():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Error:
        return False
    return True


def search_responds():
    return connect(settings.OPENSEARCH_URL).ping()
