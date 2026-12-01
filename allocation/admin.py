"""Django Admin registrations for allocation models."""
from django.contrib import admin

from allocation.models import AllocationAssignment, AllocationDraft, AllocationRun


@admin.register(AllocationRun)
class AllocationRunAdmin(admin.ModelAdmin):
    list_display = ("id", "cycle", "execution_mode", "status", "random_seed", "allocated_count", "waitlisted_count", "started_at")
    list_filter = ("status", "execution_mode", "cycle")


@admin.register(AllocationDraft)
class AllocationDraftAdmin(admin.ModelAdmin):
    list_display = ("id", "cycle", "allocation_run", "status", "created_at")
    list_filter = ("status", "cycle")


@admin.register(AllocationAssignment)
class AllocationAssignmentAdmin(admin.ModelAdmin):
    list_display = ("id", "draft", "application", "bed", "total_score", "is_override", "is_active")
    list_filter = ("is_override", "is_active")
