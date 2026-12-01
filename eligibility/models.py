"""Eligibility rule evaluation results stored per application."""
import uuid

from django.db import models

from applications.models import Application
from cycles.models import EligibilityRule


class EligibilityResult(models.Model):
    """Audit record storing rule, result, explanation, and timestamp for an evaluation."""

    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="eligibility_results",
    )
    rule = models.ForeignKey(
        EligibilityRule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="evaluation_results",
    )
    evaluation_batch = models.UUIDField(default=uuid.uuid4, db_index=True)
    rule_name = models.CharField(max_length=120)
    rule_type = models.CharField(max_length=30)
    is_mandatory = models.BooleanField(default=True)
    passed = models.BooleanField(db_index=True)
    explanation = models.TextField()
    evaluated_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-evaluated_at", "id"]

    def __str__(self) -> str:
        outcome = "PASS" if self.passed else "FAIL"
        return f"App #{self.application_id} | {self.rule_name} -> {outcome}"
