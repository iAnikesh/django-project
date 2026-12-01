"""Publication governance records tracking approved hostel draft publications."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from allocation.models import AllocationDraft
from inventory.models import Hostel
from review.models import Approval


class HostelPublication(models.Model):
    """Tracks published hostel slices tied explicitly to a recorded Approval."""

    draft = models.ForeignKey(
        AllocationDraft,
        on_delete=models.CASCADE,
        related_name="hostel_publications",
    )
    hostel = models.ForeignKey(
        Hostel,
        on_delete=models.CASCADE,
        related_name="publications",
    )
    approval = models.ForeignKey(
        Approval,
        on_delete=models.PROTECT,
        related_name="publications",
    )
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="published_hostel_drafts",
    )
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-published_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["draft", "hostel"],
                name="publication_unique_draft_hostel",
            ),
        ]

    def clean(self):
        super().clean()
        if self.approval_id:
            if self.approval.draft_id != self.draft_id or self.approval.hostel_id != self.hostel_id:
                raise ValidationError("Publication must reference a matching Approval for the same draft and hostel.")

    def __str__(self) -> str:
        return f"Published Draft #{self.draft_id} / {self.hostel.code}"
