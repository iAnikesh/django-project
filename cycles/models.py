"""Allocation cycle, reservation quota, and configurable eligibility rule models."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from accounts.models import QuotaCategory


class CycleStatus(models.TextChoices):
    """Lifecycle states for an allocation cycle."""

    DRAFT = "DRAFT", "Draft"
    OPEN = "OPEN", "Open"
    CLOSED = "CLOSED", "Closed"
    ALLOCATED = "ALLOCATED", "Allocated"
    PUBLISHED = "PUBLISHED", "Published"
    ARCHIVED = "ARCHIVED", "Archived"


class RuleType(models.TextChoices):
    """Configurable eligibility rule dimensions."""

    PROGRAMME = "PROGRAMME", "Programme"
    YEAR_OF_STUDY = "YEAR_OF_STUDY", "Year of Study"
    FEE_CATEGORY = "FEE_CATEGORY", "Fee Category"
    QUOTA_CATEGORY = "QUOTA_CATEGORY", "Quota Category"
    ACCESSIBILITY = "ACCESSIBILITY", "Accessibility Requirement"
    DOCUMENT_VERIFICATION = "DOCUMENT_VERIFICATION", "Document Verification"


class RuleOperator(models.TextChoices):
    """Comparison operators supported by the eligibility engine."""

    IN = "IN", "In allowed list"
    NOT_IN = "NOT_IN", "Excluded list"
    MIN = "MIN", "Minimum (>=)"
    MAX = "MAX", "Maximum (<=)"
    EQUALS = "EQUALS", "Equals"
    REQUIRED = "REQUIRED", "Required / Verified"


class AllocationCycle(models.Model):
    """Academic allocation cycle defining application window and policy context."""

    name = models.CharField(max_length=120, unique=True)
    academic_year = models.CharField(max_length=32)
    opening_date = models.DateField()
    closing_date = models.DateField()
    status = models.CharField(
        max_length=20,
        choices=CycleStatus.choices,
        default=CycleStatus.DRAFT,
        db_index=True,
    )
    required_documents = models.JSONField(default=list, blank=True)
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_cycles",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-opening_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(closing_date__gte=F("opening_date")),
                name="cycles_closing_on_or_after_opening",
            ),
            models.CheckConstraint(
                condition=Q(status__in=CycleStatus.values),
                name="cycles_valid_status",
            ),
        ]

    def clean(self):
        super().clean()
        if self.opening_date and self.closing_date and self.closing_date < self.opening_date:
            raise ValidationError({"closing_date": "Closing date cannot be earlier than opening date."})
        if self.required_documents is None:
            self.required_documents = []
        if not isinstance(self.required_documents, list):
            raise ValidationError({"required_documents": "Required documents must be a list of document labels."})

    def is_accepting_applications(self, check_date=None) -> bool:
        """Return True only when cycle status is OPEN and current date falls inside window."""
        target_date = check_date or timezone.localdate()
        return self.status == CycleStatus.OPEN and self.opening_date <= target_date <= self.closing_date

    def __str__(self) -> str:
        return f"{self.name} ({self.academic_year}) [{self.get_status_display()}]"


class CycleQuota(models.Model):
    """Category-wise reservation seat limits for an allocation cycle."""

    cycle = models.ForeignKey(AllocationCycle, on_delete=models.CASCADE, related_name="quotas")
    quota_category = models.CharField(max_length=30, choices=QuotaCategory.choices)
    seat_limit = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["cycle__name", "quota_category"]
        constraints = [
            models.UniqueConstraint(
                fields=["cycle", "quota_category"],
                name="cycles_unique_quota_per_cycle",
            ),
            models.CheckConstraint(
                condition=Q(quota_category__in=QuotaCategory.values),
                name="cycles_valid_quota_category",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.cycle.name} - {self.get_quota_category_display()}: {self.seat_limit}"


class EligibilityRule(models.Model):
    """Configurable eligibility rule attached to an allocation cycle."""

    cycle = models.ForeignKey(AllocationCycle, on_delete=models.CASCADE, related_name="eligibility_rules")
    name = models.CharField(max_length=120)
    rule_type = models.CharField(max_length=30, choices=RuleType.choices)
    operator = models.CharField(max_length=20, choices=RuleOperator.choices, default=RuleOperator.IN)
    rule_value = models.JSONField(default=dict, blank=True)
    is_mandatory = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["cycle__name", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(rule_type__in=RuleType.values),
                name="cycles_valid_rule_type",
            ),
            models.CheckConstraint(
                condition=Q(operator__in=RuleOperator.values),
                name="cycles_valid_rule_operator",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.cycle.name}: {self.name} ({self.get_rule_type_display()})"
