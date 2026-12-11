from django.contrib import admin
from django.urls import path

from .models import ListUpdate, ProspectList, ResearchRun


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ResearchRun)
class ResearchRunAdmin(ReadOnlyAdmin):
    list_display = ("id", "product", "target", "created_at")
    search_fields = ("product", "target")
    readonly_fields = ("product", "target", "limit", "baseline", "refinement", "created_at")


@admin.register(ProspectList)
class ProspectListAdmin(ReadOnlyAdmin):
    list_display = ("name", "timezone", "next_due", "last_success", "simulation")
    search_fields = ("name", "product", "target")

    @admin.display(description="Saved list")
    def saved_list(self, obj):
        from .list_store import list_view
        from django.utils.html import format_html
        import json

        view = list_view(obj)
        return format_html("<pre>{}</pre>", json.dumps(
            {key: view[key] for key in ("contacts", "projects")}, ensure_ascii=False, indent=2))

    readonly_fields = ("saved_list",)


@admin.register(ListUpdate)
class ListUpdateAdmin(ReadOnlyAdmin):
    list_display = ("prospect_list", "scheduled_slot", "status", "attempt")
    list_filter = ("prospect_list", "status")
    ordering = ("-scheduled_slot",)


admin.site.site_header = "SignalProspect"
urlpatterns = [path("admin/", admin.site.urls)]
