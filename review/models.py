"""Warden review, bed reassignment override, and draft approval models."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from accounts.models import UserRole
from allocation.models import AllocationAssignment, AllocationDraft
from inventory.models import Bed, Hostel


class Override(models.Model):
    """Mandatory-reason record when a Warden reassigns a student's bed in a draft."""

    original_assignment = models.ForeignKey(
        AllocationAssignment,
        on_delete=models.CASCADE,
        related_name="overrides",
    )
    warden = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="allocation_overrides",
        limit_choices_to={"role": UserRole.WARDEN},
    )
    old_bed = models.ForeignKey(
        Bed,
        on_delete=models.PROTECT,
        related_name="override_old_beds",
    )
    new_bed = models.ForeignKey(
        Bed,
        on_delete=models.PROTECT,
        related_name="override_new_beds",
    )
    reason = models.TextField()
    overridden_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-overridden_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason=""),
                name="review_override_nonempty_reason",
            ),
        ]

    def clean(self):
        super().clean()
        if not (self.reason or "").strip():
            raise ValidationError({"reason": "A mandatory override reason is required."})
        if self.warden_id and self.warden.role != UserRole.WARDEN:
            raise ValidationError({"warden": "Only WARDEN users may record bed reassignment overrides."})

    def __str__(self) -> str:
        return f"Override #{self.pk} on Assignment #{self.original_assignment_id} by {self.warden.username}"


class Approval(models.Model):
    """Recorded Warden approval required before any allocation draft may be published."""

    draft = models.ForeignKey(
        AllocationDraft,
        on_delete=models.CASCADE,
        related_name="approvals",
    )
    hostel = models.ForeignKey(
        Hostel,
        on_delete=models.CASCADE,
        related_name="draft_approvals",
    )
    approving_warden = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="draft_approvals",
        limit_choices_to={"role": UserRole.WARDEN},
    )
    comments = models.TextField(blank=True)
    approved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-approved_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["draft", "hostel"],
                name="review_unique_approval_per_draft_hostel",
            ),
        ]

    def clean(self):
        super().clean()
        if self.approving_warden_id and self.approving_warden.role != UserRole.WARDEN:
            raise ValidationError({"approving_warden": "Only assigned WARDEN users can approve drafts."})

    def __str__(self) -> str:
        return f"Approval Draft #{self.draft_id} / {self.hostel.code} by {self.approving_warden.username}"
