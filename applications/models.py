"""Student hostel application and supporting document models."""
import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q

from accounts.models import UserRole
from applications.validators import application_document_upload_path
from cycles.models import AllocationCycle


class ApplicationStatus(models.TextChoices):
    """Lifecycle status of a student's hostel application."""

    SUBMITTED = "SUBMITTED", "Submitted"
    UNDER_VERIFICATION = "UNDER_VERIFICATION", "Under Verification"
    ELIGIBLE = "ELIGIBLE", "Eligible"
    INELIGIBLE = "INELIGIBLE", "Ineligible"
    WAITLISTED = "WAITLISTED", "Waitlisted"
    ALLOCATED = "ALLOCATED", "Allocated"
    WITHDRAWN = "WITHDRAWN", "Withdrawn"


class VerificationStatus(models.TextChoices):
    """Document verification status managed by Hostel Admin."""

    PENDING = "PENDING", "Pending"
    VERIFIED = "VERIFIED", "Verified"
    REJECTED = "REJECTED", "Rejected"


class Application(models.Model):
    """Single hostel application by a student for a specific allocation cycle."""

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="applications",
        limit_choices_to={"role": UserRole.STUDENT},
    )
    cycle = models.ForeignKey(
        AllocationCycle,
        on_delete=models.CASCADE,
        related_name="applications",
    )
    status = models.CharField(
        max_length=24,
        choices=ApplicationStatus.choices,
        default=ApplicationStatus.SUBMITTED,
        db_index=True,
    )
    document_verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
        db_index=True,
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_applications",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_notes = models.TextField(blank=True)
    statement_of_need = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-submitted_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "cycle"],
                name="applications_unique_student_cycle",
            ),
            models.CheckConstraint(
                condition=Q(status__in=ApplicationStatus.values),
                name="applications_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(document_verification_status__in=VerificationStatus.values),
                name="applications_valid_doc_status",
            ),
        ]

    def clean(self):
        super().clean()
        if self.student_id:
            if self.student.role != UserRole.STUDENT:
                raise ValidationError({"student": "Only STUDENT accounts may submit hostel applications."})
            if not hasattr(self.student, "student_profile"):
                raise ValidationError({"student": "Student profile must be completed before applying."})

    def __str__(self) -> str:
        return f"App #{self.pk} - {self.student.username} ({self.cycle.name})"


class SupportingDocument(models.Model):
    """Uploaded supporting document attached to a student application."""

    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="documents",
    )
    document_type = models.CharField(max_length=100)
    file = models.FileField(
        upload_to=application_document_upload_path,
        validators=[FileExtensionValidator(["pdf", "jpg", "jpeg", "png"])],
    )
    original_filename = models.CharField(max_length=255, blank=True)
    file_size_bytes = models.PositiveIntegerField(default=0)
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    reviewer_notes = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(verification_status__in=VerificationStatus.values),
                name="applications_doc_valid_verif_status",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.file and not self.original_filename:
            self.original_filename = os.path.basename(self.file.name)
        if self.file and not self.file_size_bytes:
            self.file_size_bytes = getattr(self.file, "size", 0) or 0
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.document_type} ({self.original_filename or self.file.name})"
