"""Django Admin registrations for applications models."""
from django.contrib import admin

from applications.models import Application, SupportingDocument


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("id", "student", "cycle", "status", "document_verification_status", "submitted_at")
    list_filter = ("status", "document_verification_status", "cycle")


@admin.register(SupportingDocument)
class SupportingDocumentAdmin(admin.ModelAdmin):
    list_display = ("document_type", "application", "verification_status", "uploaded_at")
    list_filter = ("verification_status",)
