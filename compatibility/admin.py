"""Django Admin registrations for compatibility (never exposes raw decrypted answers)."""
from django.contrib import admin

from compatibility.models import CompatibilityResponse, QuestionnaireDeletionLog


@admin.register(CompatibilityResponse)
class CompatibilityResponseAdmin(admin.ModelAdmin):
    list_display = ("application", "consent_given", "consent_timestamp", "updated_at")
    readonly_fields = ("application", "consent_given", "consent_timestamp", "encrypted_payload", "updated_at")


@admin.register(QuestionnaireDeletionLog)
class QuestionnaireDeletionLogAdmin(admin.ModelAdmin):
    list_display = ("application", "requested_by", "deleted_at", "reason")
