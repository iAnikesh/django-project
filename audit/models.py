"""Immutable audit trail models."""
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import models


class AuditEntry(models.Model):
    """Append-only audit log entry recording security and domain changes."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_entries",
    )
    actor_username = models.CharField(max_length=150, blank=True)
    actor_role = models.CharField(max_length=20, blank=True)
    action = models.CharField(max_length=80, db_index=True)
    entity_type = models.CharField(max_length=80, db_index=True)
    entity_id = models.CharField(max_length=64, blank=True, db_index=True)
    hostel_id = models.PositiveBigIntegerField(null=True, blank=True, db_index=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    change_summary = models.TextField()
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-timestamp", "-id"]
        verbose_name = "Audit Entry"
        verbose_name_plural = "Audit Entries"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionDenied("Audit records are immutable and cannot be modified.")
        if self.actor and not self.actor_username:
            self.actor_username = self.actor.username
            self.actor_role = self.actor.role
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("Audit records are immutable and cannot be deleted.")

    def __str__(self) -> str:
        who = self.actor_username or "system"
        return f"[{self.timestamp:%Y-%m-%d %H:%M}] {who} -> {self.action} ({self.entity_type}:{self.entity_id})"
