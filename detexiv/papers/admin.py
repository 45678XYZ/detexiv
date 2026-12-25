from django.contrib import admin

from .models import Paper, SourceRecord


class ReadOnly:
    """Papers come from their sources, and the next harvest would undo any edits."""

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
