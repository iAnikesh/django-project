"""Student applications, document uploads, and eligibility evaluation models."""
import os
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q

from apps.accounts.models import UserRole
from apps.hostel.models import AllocationCycle, Hostel, RoomType

ALLOWED_DOCUMENT_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
MAX_DOCUMENT_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


def document_upload_path(instance, filename: str) -> str:
    """Store uploaded files under media/documents/ with randomized names."""
    ext = os.path.splitext(os.path.basename(filename or ""))[1].lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        ext = ".bin"
    cycle_id = instance.application.cycle_id if instance.application_id else "unassigned"
    student_id = instance.application.student_id if instance.application_id else "unknown"
    return f"documents/cycle_{cycle_id}/student_{student_id}/{uuid4().hex}{ext}"


def validate_uploaded_document(uploaded_file) -> None:
    """Validate size, extension, and header bytes for PDF/JPG/PNG uploads."""
    if not uploaded_file:
        raise ValidationError("No file provided.")
    if uploaded_file.size > MAX_DOCUMENT_SIZE_BYTES:
        raise ValidationError("Document exceeds the maximum allowed size of 5 MB.")
    ext = os.path.splitext(uploaded_file.name or "")[1].lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise ValidationError("Unsupported file type. Allowed formats: PDF, JPG, JPEG, PNG.")

    pos = uploaded_file.tell()
    header = uploaded_file.read(8)
    uploaded_file.seek(pos)
    if ext == ".pdf" and not header.startswith(b"%PDF"):
        raise ValidationError("Uploaded file is not a valid PDF document.")
    if ext in {".jpg", ".jpeg"} and not header.startswith(b"\xff\xd8\xff"):
        raise ValidationError("Uploaded file is not a valid JPEG image.")
    if ext == ".png" and not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValidationError("Uploaded file is not a valid PNG image.")


class ApplicationStatus(models.TextChoices):
    SUBMITTED = "SUBMITTED", "Submitted"
    UNDER_VERIFICATION = "UNDER_VERIFICATION", "Under Verification"
    ELIGIBLE = "ELIGIBLE", "Eligible"
    INELIGIBLE = "INELIGIBLE", "Ineligible"
    WAITLISTED = "WAITLISTED", "Waitlisted"
    ALLOCATED = "ALLOCATED", "Allocated"


class VerificationStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    VERIFIED = "VERIFIED", "Verified"
    REJECTED = "REJECTED", "Rejected"


class Application(models.Model):
    """Student hostel application for one AllocationCycle."""

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="applications",
        limit_choices_to={"role": UserRole.STUDENT},
    )
    cycle = models.ForeignKey(AllocationCycle, on_delete=models.CASCADE, related_name="applications")
    status = models.CharField(
        max_length=24, choices=ApplicationStatus.choices, default=ApplicationStatus.SUBMITTED, db_index=True
    )
    document_verification_status = models.CharField(
        max_length=20, choices=VerificationStatus.choices, default=VerificationStatus.PENDING, db_index=True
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
            models.UniqueConstraint(fields=["student", "cycle"], name="app_unique_student_cycle"),
            models.CheckConstraint(condition=Q(status__in=ApplicationStatus.values), name="app_valid_status"),
            models.CheckConstraint(
                condition=Q(document_verification_status__in=VerificationStatus.values),
                name="app_valid_doc_status",
            ),
        ]

    def clean(self):
        super().clean()
        if self.student_id:
            if self.student.role != UserRole.STUDENT:
                raise ValidationError({"student": "Only STUDENT users may submit applications."})
            if not hasattr(self.student, "student_profile"):
                raise ValidationError({"student": "Student profile is required before applying."})

    def __str__(self) -> str:
        return f"App #{self.pk} - {self.student.username} ({self.cycle.name})"


class ApplicationDocument(models.Model):
    """Supporting document uploaded by the student."""

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="documents")
    document_type = models.CharField(max_length=100)
    file = models.FileField(
        upload_to=document_upload_path,
        validators=[FileExtensionValidator(["pdf", "jpg", "jpeg", "png"])],
    )
    original_filename = models.CharField(max_length=255, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at", "-id"]

    def save(self, *args, **kwargs):
        if self.file and not self.original_filename:
            self.original_filename = os.path.basename(self.file.name)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.document_type} ({self.original_filename or self.file.name})"


class EligibilityResult(models.Model):
    """Recorded eligibility evaluation outcome and criterion-by-criterion summary."""

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="eligibility_results")
    passed = models.BooleanField(db_index=True)
    summary = models.CharField(max_length=255)
    details = models.JSONField(default=list, blank=True)
    evaluated_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-evaluated_at", "-id"]

    def __str__(self) -> str:
        return f"App #{self.application_id} -> {'ELIGIBLE' if self.passed else 'INELIGIBLE'}"


class Preference(models.Model):
    """Student ranked hostel, room-type, and optional roommate preferences."""

    application = models.OneToOneField(Application, on_delete=models.CASCADE, related_name="preference")
    preferred_hostel_1 = models.ForeignKey(
        Hostel, on_delete=models.SET_NULL, null=True, blank=True, related_name="first_choice_prefs"
    )
    preferred_hostel_2 = models.ForeignKey(
        Hostel, on_delete=models.SET_NULL, null=True, blank=True, related_name="second_choice_prefs"
    )
    preferred_hostel_3 = models.ForeignKey(
        Hostel, on_delete=models.SET_NULL, null=True, blank=True, related_name="third_choice_prefs"
    )
    preferred_room_type = models.CharField(max_length=16, choices=RoomType.choices, blank=True)
    secondary_room_type = models.CharField(max_length=16, choices=RoomType.choices, blank=True)
    preferred_roommate = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="roommate_requests_received",
        limit_choices_to={"role": UserRole.STUDENT},
    )
    is_locked = models.BooleanField(default=False, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        hostel_ids = [
            h.pk
            for h in (self.preferred_hostel_1, self.preferred_hostel_2, self.preferred_hostel_3)
            if h is not None
        ]
        if len(hostel_ids) != len(set(hostel_ids)):
            raise ValidationError("Each selected hostel preference rank must be distinct.")
        if self.preferred_roommate_id and self.application_id:
            if self.preferred_roommate_id == self.application.student_id:
                raise ValidationError({"preferred_roommate": "You cannot select yourself as a preferred roommate."})

    def ranked_hostel_ids(self) -> list[int]:
        return [
            hid
            for hid in (self.preferred_hostel_1_id, self.preferred_hostel_2_id, self.preferred_hostel_3_id)
            if hid is not None
        ]

    def __str__(self) -> str:
        return f"Preferences for App #{self.application_id} ({'Locked' if self.is_locked else 'Editable'})"


class CompatibilityResponse(models.Model):
    """Consent-gated lifestyle questionnaire answers (1-5 Likert scale per dimension)."""

    application = models.OneToOneField(
        Application, on_delete=models.CASCADE, related_name="compatibility_response"
    )
    consent_given = models.BooleanField(default=False)
    sleep_schedule = models.PositiveSmallIntegerField()
    study_habits = models.PositiveSmallIntegerField()
    noise_preference = models.PositiveSmallIntegerField()
    cleanliness = models.PositiveSmallIntegerField()
    daily_routine = models.PositiveSmallIntegerField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(consent_given=True), name="app_compat_consent_required"),
            models.CheckConstraint(condition=Q(sleep_schedule__gte=1, sleep_schedule__lte=5), name="app_compat_sleep_1_5"),
            models.CheckConstraint(condition=Q(study_habits__gte=1, study_habits__lte=5), name="app_compat_study_1_5"),
            models.CheckConstraint(condition=Q(noise_preference__gte=1, noise_preference__lte=5), name="app_compat_noise_1_5"),
            models.CheckConstraint(condition=Q(cleanliness__gte=1, cleanliness__lte=5), name="app_compat_clean_1_5"),
            models.CheckConstraint(condition=Q(daily_routine__gte=1, daily_routine__lte=5), name="app_compat_routine_1_5"),
        ]

    def clean(self):
        super().clean()
        if not self.consent_given:
            raise ValidationError({"consent_given": "Explicit consent is required to store compatibility responses."})

    def __str__(self) -> str:
        return f"CompatibilityResponse for App #{self.application_id}"
