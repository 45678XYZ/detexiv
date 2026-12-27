from django.contrib import admin
from django.urls import path

from detexiv.web import views

urlpatterns = [
    path("", views.home, name="home"),
    path("search", views.search_papers, name="search"),
    path("arxiv/<path:arxiv_id>", views.arxiv_paper, name="arxiv-paper"),
    path("evaluation", views.evaluation, name="evaluation"),
    path("health", views.health, name="health"),
    path("admin/", admin.site.urls),
]
