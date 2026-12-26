from django.contrib import admin

from .harvesting import describe
from .models import HarvestRun, Paper, SourceRecord


class ReadOnly:
    """Only harvests change this data, and the next one would undo any edits."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class SourceRecordInline(ReadOnly, admin.StackedInline):
    model = SourceRecord


@admin.register(Paper)
class PaperAdmin(ReadOnly, admin.ModelAdmin):
    list_display = ["title", "first_version_at", "latest_version_at"]
    ordering = ["-first_version_at"]
    search_fields = ["title", "records__source_id"]
    inlines = [SourceRecordInline]


@admin.register(HarvestRun)
class HarvestRunAdmin(ReadOnly, admin.ModelAdmin):
    list_display = ["started_at", "set_name", "since", "status", "records"]
    list_filter = ["status", "set_name"]
    ordering = ["-started_at"]
    readonly_fields = ["started_at"]

    def records(self, run):
        return describe(vars(run))
