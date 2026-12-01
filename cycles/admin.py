"""Django Admin registrations for cycles models."""
from django.contrib import admin

from cycles.models import AllocationCycle, CycleQuota, EligibilityRule


@admin.register(AllocationCycle)
class AllocationCycleAdmin(admin.ModelAdmin):
    list_display = ("name", "academic_year", "opening_date", "closing_date", "status")
    list_filter = ("status", "academic_year")


@admin.register(CycleQuota)
class CycleQuotaAdmin(admin.ModelAdmin):
    list_display = ("cycle", "quota_category", "seat_limit")
    list_filter = ("quota_category",)


@admin.register(EligibilityRule)
class EligibilityRuleAdmin(admin.ModelAdmin):
    list_display = ("name", "cycle", "rule_type", "operator", "is_mandatory", "is_active")
    list_filter = ("rule_type", "is_mandatory", "is_active")
