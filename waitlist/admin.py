"""Django Admin registrations for waitlist models."""
from django.contrib import admin

from waitlist.models import WaitlistEntry, WaitlistMovement


@admin.register(WaitlistEntry)
class WaitlistEntryAdmin(admin.ModelAdmin):
    list_display = ("position", "application", "cycle", "status", "priority_score", "created_at")
    list_filter = ("status", "cycle")


@admin.register(WaitlistMovement)
class WaitlistMovementAdmin(admin.ModelAdmin):
    list_display = ("waitlist_entry", "from_status", "to_status", "from_position", "to_position", "timestamp")
