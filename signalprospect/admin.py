from django.contrib import admin
from django.urls import path

from .models import ResearchRun


@admin.register(ResearchRun)
class ResearchRunAdmin(admin.ModelAdmin):
    list_display = ("id", "product", "target", "created_at")
    search_fields = ("product", "target")
    readonly_fields = ("product", "target", "limit", "baseline", "refinement", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.site_header = "SignalProspect"
urlpatterns = [path("admin/", admin.site.urls)]
