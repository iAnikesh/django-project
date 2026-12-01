"""Business services for student applications, document verification, and eligibility checks."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from django.urls import reverse

from apps.accounts.models import Gender, User, UserRole
from apps.accounts.permissions import assert_hostel_admin
from apps.notifications.models import NotificationCategory
from apps.notifications.services import notify_user
from apps.applications.models import (
    Application,
    ApplicationDocument,
    ApplicationStatus,
    CompatibilityResponse,
    EligibilityResult,
    Preference,
    VerificationStatus,
    validate_uploaded_document,
)
from apps.hostel.models import AllocationCycle, Bed, BedStatus, Hostel, HostelType
from apps.hostel.services import get_allowed_genders_for_hostels, get_authorized_hostels

# Normalized weighted similarity weights across the 5 lifestyle dimensions (sum = 1.0)
COMPATIBILITY_WEIGHTS = {
    "sleep_schedule": 0.25,
    "cleanliness": 0.25,
    "study_habits": 0.20,
    "noise_preference": 0.15,
    "daily_routine": 0.15,
}
NEUTRAL_COMPATIBILITY = 0.5


def compute_pairwise_compatibility(app_a: Application, app_b: Application) -> float:
    """Compute normalized weighted lifestyle compatibility in [0.0, 1.0] for two students.

    Each of the 5 dimensions uses a 1..5 Likert scale (max difference = 4.0).
    Dimension similarity = 1 - |a - b| / 4. Returns 0.5 when either response is absent.
    """
    resp_a = getattr(app_a, "compatibility_response", None)
    resp_b = getattr(app_b, "compatibility_response", None)
    if not resp_a or not resp_b or not resp_a.consent_given or not resp_b.consent_given:
        return NEUTRAL_COMPATIBILITY

    score = 0.0
    for dim, weight in COMPATIBILITY_WEIGHTS.items():
        diff = abs(getattr(resp_a, dim) - getattr(resp_b, dim))
        score += weight * (1.0 - (diff / 4.0))
    return round(max(0.0, min(1.0, score)), 4)


def compute_room_compatibility(candidate_app: Application, occupant_apps: list[Application]) -> float:
    """Average pairwise compatibility between candidate and current room occupants."""
    if not occupant_apps:
        return NEUTRAL_COMPATIBILITY
    scores = [compute_pairwise_compatibility(candidate_app, occ) for occ in occupant_apps]
    return round(sum(scores) / len(scores), 4)


def get_applications_for_user(user: User) -> QuerySet[Application]:
    """Return applications scoped strictly by Student, assigned Warden, or Hostel Admin."""
    qs = Application.objects.select_related("student__student_profile", "cycle", "verified_by").order_by(
        "-submitted_at", "-id"
    )
    if user.role == UserRole.HOSTEL_ADMIN:
        return qs
    if user.role == UserRole.STUDENT:
        return qs.filter(student=user)
    if user.role == UserRole.WARDEN:
        assigned = list(get_authorized_hostels(user))
        if not assigned:
            return qs.none()
        assigned_ids = [h.pk for h in assigned]
        allowed_genders = get_allowed_genders_for_hostels(assigned)
        targets_hostel = (
            Q(preference__preferred_hostel_1_id__in=assigned_ids)
            | Q(preference__preferred_hostel_2_id__in=assigned_ids)
            | Q(preference__preferred_hostel_3_id__in=assigned_ids)
        )
        no_hostel_pref = (
            Q(preference__isnull=True)
            | (
                Q(preference__preferred_hostel_1__isnull=True)
                & Q(preference__preferred_hostel_2__isnull=True)
                & Q(preference__preferred_hostel_3__isnull=True)
            )
        )
        return qs.filter(targets_hostel | (no_hostel_pref & Q(student__student_profile__gender__in=allowed_genders))).distinct()
    raise PermissionDenied("Unauthorized role.")


def assert_can_view_application(user: User, application: Application) -> None:
    """Enforce object-level application access."""
    if user.role == UserRole.HOSTEL_ADMIN:
        return
    if user.role == UserRole.STUDENT and application.student_id == user.pk:
        return
    if user.role == UserRole.WARDEN and get_applications_for_user(user).filter(pk=application.pk).exists():
        return
    raise PermissionDenied("You are not authorized to access this application.")


@transaction.atomic
def evaluate_application_eligibility(
    *,
    actor: User,
    application: Application,
    system_triggered: bool = False,
) -> EligibilityResult:
    """Evaluate cycle programme, year, verification, and accessibility criteria."""
    if not system_triggered:
        assert_hostel_admin(actor)

    profile = getattr(application.student, "student_profile", None)
    cycle = application.cycle
    checks: list[dict] = []

    if profile is None:
        checks.append({"criterion": "Student Profile", "passed": False, "detail": "Student profile missing."})
    else:
        checks.append({"criterion": "Student Profile", "passed": True, "detail": f"ID {profile.student_id}"})

        # Programme check
        raw_progs = [p.strip().lower() for p in (cycle.eligible_programmes or "").split(",") if p.strip()]
        if raw_progs:
            prog_ok = profile.programme.strip().lower() in raw_progs
            checks.append(
                {
                    "criterion": "Programme",
                    "passed": prog_ok,
                    "detail": (
                        f"{profile.programme} is allowed."
                        if prog_ok
                        else f"{profile.programme} is not in [{cycle.eligible_programmes}]."
                    ),
                }
            )
        else:
            checks.append({"criterion": "Programme", "passed": True, "detail": "All programmes allowed."})

        # Year of study check
        year_ok = cycle.min_year_of_study <= profile.year_of_study <= cycle.max_year_of_study
        checks.append(
            {
                "criterion": "Year of Study",
                "passed": year_ok,
                "detail": (
                    f"Year {profile.year_of_study} within [{cycle.min_year_of_study}-{cycle.max_year_of_study}]."
                ),
            }
        )

        # Accessibility inventory check
        if profile.requires_accessibility:
            has_acc = (
                Bed.objects.filter(
                    status=BedStatus.AVAILABLE,
                    room__is_active=True,
                    room__floor__block__hostel__is_active=True,
                )
                .filter(Q(is_accessible=True) | Q(room__is_accessible=True))
                .exists()
            )
            checks.append(
                {
                    "criterion": "Accessibility Inventory",
                    "passed": has_acc,
                    "detail": "Accessible bed available." if has_acc else "No accessible beds currently available.",
                }
            )

    # Required document verification check
    if application.document_verification_status == VerificationStatus.REJECTED:
        checks.append({"criterion": "Documents", "passed": False, "detail": "Documents were rejected."})
    elif cycle.require_document_verification:
        doc_ok = application.document_verification_status == VerificationStatus.VERIFIED
        req_docs = [d.strip().lower() for d in (cycle.required_documents or []) if d.strip()]
        uploaded = {doc.document_type.strip().lower() for doc in application.documents.all()}
        missing = [d for d in req_docs if d not in uploaded]
        passed_docs = doc_ok and not missing
        if not doc_ok:
            detail = "Documents awaiting Hostel Admin verification."
        elif missing:
            detail = f"Missing required uploaded document(s): {', '.join(missing)}."
        else:
            detail = "Documents verified."
        checks.append({"criterion": "Documents", "passed": passed_docs, "detail": detail})

    overall_passed = all(c["passed"] for c in checks)
    failed_names = [c["criterion"] for c in checks if not c["passed"]]
    summary = (
        "All eligibility checks passed."
        if overall_passed
        else f"Failed: {', '.join(failed_names)}."
    )

    result = EligibilityResult.objects.create(
        application=application,
        passed=overall_passed,
        summary=summary,
        details=checks,
    )
    if application.status != ApplicationStatus.ALLOCATED:
        application.status = ApplicationStatus.ELIGIBLE if overall_passed else ApplicationStatus.INELIGIBLE
        application.save(update_fields=["status", "updated_at"])
    return result


@transaction.atomic
def submit_application(student: User, cycle: AllocationCycle, statement_of_need: str = "") -> Application:
    """Create a student application for an open cycle and run initial eligibility check."""
    if not getattr(student, "is_authenticated", False) or student.role != UserRole.STUDENT:
        raise PermissionDenied("Only STUDENT accounts may submit hostel applications.")
    if not hasattr(student, "student_profile"):
        raise ValidationError("Please complete your student profile first.")
    if not cycle.is_accepting_applications():
        raise ValidationError("This allocation cycle is not currently open for applications.")
    if Application.objects.filter(student=student, cycle=cycle).exists():
        raise ValidationError("You have already submitted an application for this cycle.")

    application = Application(
        student=student,
        cycle=cycle,
        status=ApplicationStatus.SUBMITTED,
        document_verification_status=VerificationStatus.PENDING,
        statement_of_need=statement_of_need.strip(),
    )
    application.full_clean()
    application.save()
    evaluate_application_eligibility(actor=student, application=application, system_triggered=True)
    notify_user(
        recipient=student,
        title=f"Application #{application.pk} Submitted",
        message=f"Your hostel application for '{cycle.name}' has been submitted.",
        category=NotificationCategory.APPLICATION,
        related_url=reverse("applications:detail", args=[application.pk]),
    )
    return application


@transaction.atomic
def upload_application_document(actor: User, application: Application, document_type: str, uploaded_file) -> ApplicationDocument:
    """Upload a validated document belonging to the owning student."""
    if actor.pk != application.student_id:
        raise PermissionDenied("Students may only upload documents to their own applications.")
    if not application.cycle.is_accepting_applications():
        raise ValidationError("Documents can only be uploaded while the cycle is open.")
    if application.status == ApplicationStatus.ALLOCATED:
        raise ValidationError("Cannot upload documents to an allocated application.")

    validate_uploaded_document(uploaded_file)
    doc = ApplicationDocument(
        application=application,
        document_type=document_type.strip(),
        file=uploaded_file,
        original_filename=getattr(uploaded_file, "name", ""),
    )
    doc.full_clean()
    doc.save()

    application.document_verification_status = VerificationStatus.PENDING
    application.status = ApplicationStatus.UNDER_VERIFICATION
    application.save(update_fields=["document_verification_status", "status", "updated_at"])
    return doc


@transaction.atomic
def verify_application_documents(actor: User, application: Application, decision: str, notes: str = "") -> Application:
    """Verify or reject an application's documents (Hostel Admin only) and re-evaluate eligibility."""
    assert_hostel_admin(actor)
    if decision not in {VerificationStatus.VERIFIED, VerificationStatus.REJECTED}:
        raise ValidationError("Decision must be VERIFIED or REJECTED.")

    if decision == VerificationStatus.VERIFIED:
        required_docs = [d.strip().lower() for d in (application.cycle.required_documents or []) if d.strip()]
        if required_docs:
            uploaded = {doc.document_type.strip().lower() for doc in application.documents.all()}
            missing = [d for d in required_docs if d not in uploaded]
            if missing:
                raise ValidationError(f"Missing required uploaded document(s): {', '.join(missing)}.")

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
    evaluate_application_eligibility(actor=actor, application=application)
    notify_user(
        recipient=application.student,
        title=f"Documents {decision} for App #{application.pk}",
        message=f"Your documents for '{application.cycle.name}' were marked as {decision}. Current status: {application.status}.",
        category=NotificationCategory.APPLICATION,
        related_url=reverse("applications:detail", args=[application.pk]),
    )
    return application


@transaction.atomic
def save_application_preferences(actor: User, application: Application, cleaned_data: dict) -> Preference:
    """Validate gender compatibility, lock state, and store student preferences."""
    if actor.pk != application.student_id:
        raise PermissionDenied("Students may only manage their own preferences.")
    existing = getattr(application, "preference", None)
    if existing and existing.is_locked:
        raise ValidationError("Preferences are locked and can no longer be edited.")
    if not application.cycle.is_accepting_applications():
        raise ValidationError("Preferences cannot be modified after the allocation cycle closes.")
    if application.status == ApplicationStatus.ALLOCATED:
        raise ValidationError("Preferences cannot be edited after bed allocation.")

    gender = application.student.student_profile.gender
    for key in ("preferred_hostel_1", "preferred_hostel_2", "preferred_hostel_3"):
        hostel = cleaned_data.get(key)
        if hostel:
            if not hostel.is_active:
                raise ValidationError(f"Hostel '{hostel.name}' is currently inactive.")
            if hostel.hostel_type == HostelType.BOYS and gender != Gender.MALE:
                raise ValidationError(f"Hostel '{hostel.name}' is restricted to Male students.")
            if hostel.hostel_type == HostelType.GIRLS and gender != Gender.FEMALE:
                raise ValidationError(f"Hostel '{hostel.name}' is restricted to Female students.")

    pref, _ = Preference.objects.get_or_create(application=application)
    pref.preferred_hostel_1 = cleaned_data.get("preferred_hostel_1")
    pref.preferred_hostel_2 = cleaned_data.get("preferred_hostel_2")
    pref.preferred_hostel_3 = cleaned_data.get("preferred_hostel_3")
    pref.preferred_room_type = cleaned_data.get("preferred_room_type", "")
    pref.secondary_room_type = cleaned_data.get("secondary_room_type", "")
    pref.preferred_roommate = cleaned_data.get("preferred_roommate")
    pref.full_clean()
    pref.save()
    return pref


@transaction.atomic
def save_compatibility_response(actor: User, application: Application, cleaned_data: dict) -> CompatibilityResponse:
    """Save explicit-consent lifestyle questionnaire purely for compatibility scoring."""
    if actor.pk != application.student_id:
        raise PermissionDenied("Only the owning student may complete this questionnaire.")
    if not cleaned_data.get("consent_given"):
        raise ValidationError("Explicit consent is required.")
    if not application.cycle.is_accepting_applications():
        raise ValidationError("Questionnaire cannot be modified after the cycle closes.")

    resp, _ = CompatibilityResponse.objects.update_or_create(
        application=application,
        defaults={
            "consent_given": True,
            "sleep_schedule": cleaned_data["sleep_schedule"],
            "study_habits": cleaned_data["study_habits"],
            "noise_preference": cleaned_data["noise_preference"],
            "cleanliness": cleaned_data["cleanliness"],
            "daily_routine": cleaned_data["daily_routine"],
        },
    )
    resp.full_clean()
    return resp
