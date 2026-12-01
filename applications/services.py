"""Synchronous business services for student applications and document verification."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from accounts.models import User, UserRole
from applications.models import Application, ApplicationStatus, SupportingDocument, VerificationStatus
from applications.validators import validate_uploaded_document
from audit.services import log_audit_event
from config.permissions import assert_hostel_admin
from cycles.models import AllocationCycle
from eligibility.services import evaluate_application_eligibility
from inventory.models import Hostel, HostelType
from inventory.permissions import get_authorized_hostels
from django.urls import reverse
from notifications.models import NotificationCategory
from notifications.services import notify_user


def get_applications_for_user(user: User) -> QuerySet[Application]:
    """Return applications scoped strictly by user role and authorization."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        raise PermissionDenied("Authentication required.")

    qs = Application.objects.select_related("student__student_profile", "cycle", "verified_by").order_by(
        "-submitted_at", "-id"
    )
    if user.role == UserRole.HOSTEL_ADMIN:
        return qs
    if user.role == UserRole.STUDENT:
        return qs.filter(student=user)
    if user.role == UserRole.WARDEN:
        assigned_hostels = list(get_authorized_hostels(user))
        if not assigned_hostels:
            return qs.none()
        assigned_ids = [h.pk for h in assigned_hostels]
        allowed_genders: set[str] = set()
        for hostel in assigned_hostels:
            if hostel.hostel_type == HostelType.COED:
                allowed_genders.update({"MALE", "FEMALE", "OTHER"})
            elif hostel.hostel_type == HostelType.BOYS:
                allowed_genders.add("MALE")
            elif hostel.hostel_type == HostelType.GIRLS:
                allowed_genders.add("FEMALE")
        has_hostel_prefs = Q(preference__hostel_preferences__isnull=False)
        targets_assigned_hostel = Q(preference__hostel_preferences__hostel_id__in=assigned_ids)
        fallback_unranked = ~has_hostel_prefs & Q(student__student_profile__gender__in=allowed_genders)
        return qs.filter(targets_assigned_hostel | fallback_unranked).distinct()
    raise PermissionDenied("Unauthorized role.")


def assert_can_view_application(user: User, application: Application) -> None:
    """Enforce object-level application access."""
    if user.role == UserRole.HOSTEL_ADMIN:
        return
    if user.role == UserRole.STUDENT:
        if application.student_id == user.pk:
            return
        raise PermissionDenied("Students may only access their own applications.")
    if user.role == UserRole.WARDEN:
        if get_applications_for_user(user).filter(pk=application.pk).exists():
            return
        raise PermissionDenied("You are not authorized to view this application.")
    raise PermissionDenied("Access denied.")


@transaction.atomic
def submit_application(student: User, cycle: AllocationCycle, statement_of_need: str = "") -> Application:
    """Submit a student application within an active cycle window and evaluate baseline eligibility."""
    if not getattr(student, "is_authenticated", False) or student.role != UserRole.STUDENT:
        raise PermissionDenied("Only students may submit hostel applications.")
    if not hasattr(student, "student_profile"):
        raise ValidationError("A completed student profile is required before applying.")
    if not cycle.is_accepting_applications():
        raise ValidationError("This allocation cycle is not currently accepting applications.")
    if Application.objects.filter(student=student, cycle=cycle).exists():
        raise ValidationError("You have already submitted an application for this allocation cycle.")

    application = Application(
        student=student,
        cycle=cycle,
        status=ApplicationStatus.SUBMITTED,
        document_verification_status=VerificationStatus.PENDING,
        statement_of_need=statement_of_need.strip(),
    )
    application.full_clean()
    application.save()

    log_audit_event(
        actor=student,
        action="APPLICATION_SUBMITTED",
        entity_type="Application",
        entity_id=application.pk,
        change_summary=f"Student '{student.username}' submitted application #{application.pk} for '{cycle.name}'.",
    )
    evaluate_application_eligibility(actor=student, application=application, system_triggered=True)
    notify_user(
        recipient=student,
        title=f"Application #{application.pk} Submitted",
        message=f"Your hostel application for '{cycle.name}' has been submitted and is pending review.",
        category=NotificationCategory.APPLICATION,
        related_url=reverse("applications:detail", args=[application.pk]),
        created_by=student,
    )
    return application


@transaction.atomic
def upload_supporting_document(
    actor: User,
    application: Application,
    document_type: str,
    uploaded_file,
) -> SupportingDocument:
    """Upload a validated supporting document for the student's own application."""
    if not getattr(actor, "is_authenticated", False) or actor.pk != application.student_id:
        raise PermissionDenied("Only the owning student may upload documents to this application.")
    if application.status in {ApplicationStatus.ALLOCATED, ApplicationStatus.WITHDRAWN}:
        raise ValidationError("Documents cannot be uploaded for an allocated or withdrawn application.")
    if not application.cycle.is_accepting_applications():
        raise ValidationError("Supporting documents can only be uploaded while the cycle window is open.")

    validate_uploaded_document(uploaded_file)

    doc = SupportingDocument(
        application=application,
        document_type=document_type.strip(),
        file=uploaded_file,
        original_filename=getattr(uploaded_file, "name", ""),
        file_size_bytes=getattr(uploaded_file, "size", 0) or 0,
        verification_status=VerificationStatus.PENDING,
    )
    doc.full_clean()
    doc.save()

    application.document_verification_status = VerificationStatus.PENDING
    application.status = ApplicationStatus.UNDER_VERIFICATION
    application.save(update_fields=["document_verification_status", "status", "updated_at"])

    log_audit_event(
        actor=actor,
        action="DOCUMENT_UPLOADED",
        entity_type="SupportingDocument",
        entity_id=doc.pk,
        change_summary=f"Student '{actor.username}' uploaded '{doc.document_type}' for App #{application.pk}.",
    )
    return doc


@transaction.atomic
def verify_application_documents(
    actor: User,
    application: Application,
    decision: str,
    notes: str = "",
) -> Application:
    """Verify or reject an application's supporting documents; Hostel Admin only."""
    assert_hostel_admin(actor)
    if decision not in {VerificationStatus.VERIFIED, VerificationStatus.REJECTED}:
        raise ValidationError("Verification decision must be VERIFIED or REJECTED.")

    if decision == VerificationStatus.VERIFIED:
        required_docs = [str(d).strip().lower() for d in (application.cycle.required_documents or []) if str(d).strip()]
        if required_docs:
            uploaded_types = {doc.document_type.strip().lower() for doc in application.documents.all()}
            missing = [doc for doc in required_docs if doc not in uploaded_types]
            if missing:
                raise ValidationError(
                    f"Cannot mark VERIFIED; missing uploaded documents: {', '.join(missing)}."
                )

    application.document_verification_status = decision
    application.verified_by = actor
    application.verified_at = timezone.now()
    application.verification_notes = notes.strip()
    application.save(
        update_fields=[
            "document_verification_status",
            "verified_by",
            "verified_at",
            "verification_notes",
            "updated_at",
        ]
    )

    application.documents.update(verification_status=decision, reviewer_notes=notes.strip())

    log_audit_event(
        actor=actor,
        action="APPLICATION_DOCUMENTS_VERIFIED",
        entity_type="Application",
        entity_id=application.pk,
        change_summary=f"Admin '{actor.username}' marked App #{application.pk} documents as {decision}.",
    )

    evaluate_application_eligibility(actor=actor, application=application)
    notify_user(
        recipient=application.student,
        title=f"Application #{application.pk} Documents {decision}",
        message=f"Your supporting documents for '{application.cycle.name}' were marked as {decision}.",
        category=NotificationCategory.APPLICATION,
        related_url=reverse("applications:detail", args=[application.pk]),
        created_by=actor,
    )
    return application
