"""Django Admin registration for eligibility results."""
from django.contrib import admin

from eligibility.models import EligibilityResult


@admin.register(EligibilityResult)
class EligibilityResultAdmin(admin.ModelAdmin):
    list_display = ("application", "rule_name", "rule_type", "passed", "evaluated_at")
    list_filter = ("passed", "rule_type", "is_mandatory")
