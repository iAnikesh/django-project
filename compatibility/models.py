"""Consent-gated encrypted lifestyle questionnaire and deletion log models."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from applications.models import Application


class CompatibilityResponse(models.Model):
    """Stores explicit consent and Fernet-encrypted questionnaire answers."""

    application = models.OneToOneField(
        Application,
        on_delete=models.CASCADE,
        related_name="compatibility_response",
    )
    consent_given = models.BooleanField(default=False)
    consent_timestamp = models.DateTimeField(null=True, blank=True)
    encrypted_payload = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(consent_given=True),
                name="compatibility_consent_required",
            ),
        ]

    def clean(self):
        super().clean()
        if not self.consent_given:
            raise ValidationError({"consent_given": "Explicit consent is required before storing questionnaire data."})
        if not self.encrypted_payload:
            raise ValidationError("Encrypted questionnaire payload cannot be empty.")

    def __str__(self) -> str:
        return f"Encrypted CompatibilityResponse (App #{self.application_id})"


class QuestionnaireDeletionLog(models.Model):
    """Non-sensitive confirmation log created when a student deletes questionnaire data."""

    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="compatibility_deletion_logs",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="questionnaire_deletions",
    )
    deleted_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-deleted_at", "-id"]

    def __str__(self) -> str:
        return f"Deletion confirmed for App #{self.application_id} at {self.deleted_at:%Y-%m-%d %H:%M}"
