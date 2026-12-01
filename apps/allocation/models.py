"""Models for allocation execution, drafts, assignments, waitlist, and audit logging."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.accounts.models import UserRole
from apps.applications.models import Application
from apps.hostel.models import AllocationCycle, Bed, Hostel


class ExecutionMode(models.TextChoices):
    HTTP_SYNC = "HTTP_SYNC", "Synchronous HTTP"
    MANAGEMENT_COMMAND = "MANAGEMENT_COMMAND", "Management Command"


class RunStatus(models.TextChoices):
    RUNNING = "RUNNING", "Running"
    COMPLETED = "COMPLETED", "Completed"
    FAILED = "FAILED", "Failed"


class DraftStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
    APPROVED = "APPROVED", "Approved"
    PUBLISHED = "PUBLISHED", "Published"


class WaitlistStatus(models.TextChoices):
    WAITING = "WAITING", "Waiting"
    PROMOTED = "PROMOTED", "Promoted"
    REMOVED = "REMOVED", "Removed"


class AllocationRun(models.Model):
    """Execution metadata, seed, and status for a synchronous allocation run."""

    cycle = models.ForeignKey(AllocationCycle, on_delete=models.CASCADE, related_name="allocation_runs")
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="allocation_runs",
    )
    execution_mode = models.CharField(
        max_length=24, choices=ExecutionMode.choices, default=ExecutionMode.HTTP_SYNC
    )
    status = models.CharField(max_length=16, choices=RunStatus.choices, default=RunStatus.RUNNING, db_index=True)
    random_seed = models.PositiveIntegerField(default=42)
    algorithm_version = models.CharField(max_length=24, default="1.0.0")
    allocated_count = models.PositiveIntegerField(default=0)
    waitlisted_count = models.PositiveIntegerField(default=0)
    error_details = models.TextField(blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=RunStatus.values), name="alloc_run_valid_status"),
            models.CheckConstraint(condition=Q(execution_mode__in=ExecutionMode.values), name="alloc_run_valid_mode"),
        ]

    def __str__(self) -> str:
        return f"Run #{self.pk} - {self.cycle.name} [{self.get_status_display()}]"


class AllocationDraft(models.Model):
    """Allocation draft moving through DRAFT -> UNDER_REVIEW -> APPROVED -> PUBLISHED."""

    allocation_run = models.OneToOneField(AllocationRun, on_delete=models.CASCADE, related_name="draft")
    cycle = models.ForeignKey(AllocationCycle, on_delete=models.CASCADE, related_name="drafts")
    status = models.CharField(max_length=20, choices=DraftStatus.choices, default=DraftStatus.DRAFT, db_index=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="published_drafts",
    )
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=DraftStatus.values), name="alloc_draft_valid_status"),
        ]

    def __str__(self) -> str:
        return f"Draft #{self.pk} ({self.cycle.name}) [{self.get_status_display()}]"


class AllocationAssignment(models.Model):
    """Proposed or published student-to-bed assignment inside an AllocationDraft."""

    draft = models.ForeignKey(AllocationDraft, on_delete=models.CASCADE, related_name="assignments")
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="assignments")
    bed = models.ForeignKey(Bed, on_delete=models.CASCADE, related_name="assignments")
    score = models.FloatField(default=0.0)
    explanation = models.TextField()
    is_override = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["draft_id", "-score", "id"]
        constraints = [
            models.UniqueConstraint(fields=["draft", "application"], name="alloc_unique_app_per_draft"),
            models.UniqueConstraint(fields=["draft", "bed"], name="alloc_unique_bed_per_draft"),
        ]

    def __str__(self) -> str:
        return f"Draft #{self.draft_id}: {self.application.student.username} -> {self.bed}"


class Approval(models.Model):
    """Mandatory Warden approval per hostel slice, recording publication state when published."""

    draft = models.ForeignKey(AllocationDraft, on_delete=models.CASCADE, related_name="approvals")
    hostel = models.ForeignKey(Hostel, on_delete=models.CASCADE, related_name="draft_approvals")
    warden = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="draft_approvals",
        limit_choices_to={"role": UserRole.WARDEN},
    )
    comments = models.TextField(blank=True)
    approved_at = models.DateTimeField(auto_now_add=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="published_hostel_approvals",
    )
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-approved_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["draft", "hostel"], name="alloc_unique_approval_draft_hostel"),
        ]

    def clean(self):
        super().clean()
        if self.warden_id and self.warden.role != UserRole.WARDEN:
            raise ValidationError({"warden": "Only WARDEN accounts can approve allocation drafts."})

    def __str__(self) -> str:
        return f"Approval Draft #{self.draft_id} / {self.hostel.code}"


class Override(models.Model):
    """Mandatory-reason record whenever a Warden reassigns a bed inside a draft."""

    assignment = models.ForeignKey(AllocationAssignment, on_delete=models.CASCADE, related_name="overrides")
    warden = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="bed_overrides",
        limit_choices_to={"role": UserRole.WARDEN},
    )
    old_bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="override_old_beds")
    new_bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="override_new_beds")
    reason = models.TextField()
    overridden_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-overridden_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="alloc_override_nonempty_reason"),
        ]

    def clean(self):
        super().clean()
        if not (self.reason or "").strip():
            raise ValidationError({"reason": "A mandatory override reason is required."})
        if self.warden_id and self.warden.role != UserRole.WARDEN:
            raise ValidationError({"warden": "Only WARDEN accounts can override draft assignments."})

    def __str__(self) -> str:
        return f"Override #{self.pk} on Assignment #{self.assignment_id}"


class AllocationLetter(models.Model):
    """Official PDF allocation letter generated via WeasyPrint for published allocations."""

    assignment = models.OneToOneField(
        AllocationAssignment, on_delete=models.CASCADE, related_name="letter"
    )
    letter_number = models.CharField(max_length=64, unique=True)
    pdf_file = models.FileField(upload_to="letters/")
    generated_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Letter {self.letter_number}"


class WaitlistEntry(models.Model):
    """Ordered waiting list entry for unallocated eligible applications."""

    cycle = models.ForeignKey(AllocationCycle, on_delete=models.CASCADE, related_name="waitlist_entries")
    draft = models.ForeignKey(
        AllocationDraft, on_delete=models.CASCADE, related_name="waitlist_entries", null=True, blank=True
    )
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="waitlist_entries")
    position = models.PositiveIntegerField()
    status = models.CharField(
        max_length=16, choices=WaitlistStatus.choices, default=WaitlistStatus.WAITING, db_index=True
    )
    notes = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["cycle_id", "position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["cycle", "application"], name="alloc_unique_waitlist_cycle_app"),
            models.CheckConstraint(condition=Q(position__gte=1), name="alloc_waitlist_pos_gte_1"),
            models.CheckConstraint(condition=Q(status__in=WaitlistStatus.values), name="alloc_waitlist_valid_status"),
        ]

    def __str__(self) -> str:
        return f"Waitlist #{self.position} - {self.application.student.username} ({self.get_status_display()})"


class AuditLog(models.Model):
    """Simple append-only audit log for runs, overrides, approvals, waitlist, and publication."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_logs"
    )
    actor_username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=64)
    target_id = models.CharField(max_length=64, blank=True)
    hostel = models.ForeignKey(Hostel, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_logs")
    summary = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {self.actor_username or 'system'}: {self.action}"
