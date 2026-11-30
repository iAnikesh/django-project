"""Read-only Django admin registration for immutable audit logs."""
from django.contrib import admin

from audit.models import AuditEntry


@admin.register(AuditEntry)
class AuditEntryAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "actor_username", "actor_role", "action", "entity_type", "entity_id")
    list_filter = ("actor_role", "action", "entity_type")
    search_fields = ("actor_username", "action", "entity_type", "entity_id", "change_summary")
    readonly_fields = (
        "actor",
        "actor_username",
        "actor_role",
        "action",
        "entity_type",
        "entity_id",
        "hostel_id",
        "timestamp",
        "change_summary",
        "metadata",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
