"""Django Admin registrations for review models."""
from django.contrib import admin

from review.models import Approval, Override


@admin.register(Override)
class OverrideAdmin(admin.ModelAdmin):
    list_display = ("id", "original_assignment", "warden", "old_bed", "new_bed", "overridden_at")


@admin.register(Approval)
class ApprovalAdmin(admin.ModelAdmin):
    list_display = ("id", "draft", "hostel", "approving_warden", "approved_at")
