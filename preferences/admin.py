"""Django Admin registrations for preferences models."""
from django.contrib import admin

from preferences.models import HostelPreference, Preference, RoommatePreference


@admin.register(Preference)
class PreferenceAdmin(admin.ModelAdmin):
    list_display = ("application", "is_locked", "locked_at", "updated_at")
    list_filter = ("is_locked",)


@admin.register(HostelPreference)
class HostelPreferenceAdmin(admin.ModelAdmin):
    list_display = ("preference", "rank", "hostel")


@admin.register(RoommatePreference)
class RoommatePreferenceAdmin(admin.ModelAdmin):
    list_display = ("preference", "rank", "preferred_student")
