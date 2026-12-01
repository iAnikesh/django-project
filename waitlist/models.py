"""Ordered waiting list and movement history models."""
from django.conf import settings
from django.db import models
from django.db.models import Q

from applications.models import Application
from cycles.models import AllocationCycle


class WaitlistStatus(models.TextChoices):
    """Status lifecycle of a student's waiting-list entry."""

    WAITING = "WAITING", "Waiting"
    PROMOTED = "PROMOTED", "Promoted"
    REMOVED = "REMOVED", "Removed"
    EXPIRED = "EXPIRED", "Expired"


class WaitlistEntry(models.Model):
    """Ordered waiting-list entry for eligible unallocated applications."""

    cycle = models.ForeignKey(
        AllocationCycle,
        on_delete=models.CASCADE,
        related_name="waitlist_entries",
    )
    draft = models.ForeignKey(
        "allocation.AllocationDraft",
        on_delete=models.CASCADE,
        related_name="waitlist_entries",
        null=True,
        blank=True,
    )
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="waitlist_entries",
    )
    position = models.PositiveIntegerField()
    status = models.CharField(
        max_length=20,
        choices=WaitlistStatus.choices,
        default=WaitlistStatus.WAITING,
        db_index=True,
    )
    priority_score = models.FloatField(default=0.0)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["cycle_id", "position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["cycle", "application"],
                condition=Q(status=WaitlistStatus.WAITING),
                name="waitlist_unique_waiting_app_per_cycle",
            ),
            models.UniqueConstraint(
                fields=["draft", "application"],
                name="waitlist_unique_app_per_draft",
            ),
            models.CheckConstraint(
                condition=Q(position__gte=1),
                name="waitlist_positive_position",
            ),
            models.CheckConstraint(
                condition=Q(status__in=WaitlistStatus.values),
                name="waitlist_valid_status",
            ),
        ]

    def __str__(self) -> str:
        return f"#{self.position} {self.application.student.username} ({self.get_status_display()})"


class WaitlistMovement(models.Model):
    """Audit history of waiting-list queue insertions, promotions, and removals."""

    waitlist_entry = models.ForeignKey(
        WaitlistEntry,
        on_delete=models.CASCADE,
        related_name="movements",
    )
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    from_position = models.PositiveIntegerField(null=True, blank=True)
    to_position = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="waitlist_movements",
    )
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp", "-id"]

    def __str__(self) -> str:
        return f"Entry #{self.waitlist_entry_id}: {self.from_status or 'NEW'} -> {self.to_status}"
