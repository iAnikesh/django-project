"""Synchronous services for consent-gated encrypted compatibility responses."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from applications.models import Application, ApplicationStatus
from audit.services import log_audit_event
from compatibility.encryption import decrypt_questionnaire, encrypt_questionnaire
from compatibility.models import CompatibilityResponse, QuestionnaireDeletionLog
from compatibility.scoring import DIMENSIONS, MAX_SCORE, MIN_SCORE


@transaction.atomic
def save_compatibility_response(
    *,
    actor: User,
    application: Application,
    consent_given: bool,
    answers: dict[str, int],
) -> CompatibilityResponse:
    """Validate explicit consent and store Fernet-encrypted questionnaire answers."""
    if not getattr(actor, "is_authenticated", False) or actor.pk != application.student_id:
        raise PermissionDenied("Only the owning student may submit their compatibility questionnaire.")
    if not consent_given:
        raise ValidationError("Explicit consent is required before storing compatibility questionnaire responses.")
    if not application.cycle.is_accepting_applications():
        raise ValidationError("Compatibility questionnaire cannot be modified after the cycle window closes.")
    if application.status in {ApplicationStatus.ALLOCATED, ApplicationStatus.WITHDRAWN}:
        raise ValidationError("Compatibility questionnaire cannot be modified for a finalized application.")

    normalized: dict[str, int] = {}
    for dim in DIMENSIONS:
        if dim not in answers:
            raise ValidationError(f"Missing response for questionnaire dimension '{dim}'.")
        val = int(answers[dim])
        if val < MIN_SCORE or val > MAX_SCORE:
            raise ValidationError(f"Dimension '{dim}' must be between {MIN_SCORE} and {MAX_SCORE}.")
        normalized[dim] = val

    token = encrypt_questionnaire(normalized)
    existing = getattr(application, "compatibility_response", None)
    if existing:
        existing.consent_given = True
        existing.consent_timestamp = existing.consent_timestamp or timezone.now()
        existing.encrypted_payload = token
        existing.full_clean()
        existing.save()
        record = existing
    else:
        record = CompatibilityResponse(
            application=application,
            consent_given=True,
            consent_timestamp=timezone.now(),
            encrypted_payload=token,
        )
        record.full_clean()
        record.save()

    log_audit_event(
        actor=actor,
        action="COMPATIBILITY_QUESTIONNAIRE_SAVED",
        entity_type="CompatibilityResponse",
        entity_id=record.pk,
        change_summary=(
            f"Student '{actor.username}' saved encrypted compatibility questionnaire with explicit consent "
            f"for App #{application.pk}."
        ),
    )
    return record


def get_own_compatibility_answers(actor: User, application: Application) -> dict[str, int] | None:
    """Decrypt and return raw answers STRICTLY to the owning student."""
    if not getattr(actor, "is_authenticated", False) or actor.pk != application.student_id:
        raise PermissionDenied("Raw compatibility questionnaire responses cannot be viewed by other users.")
    response = getattr(application, "compatibility_response", None)
    if response is None or not response.consent_given:
        return None
    return decrypt_questionnaire(response.encrypted_payload)


@transaction.atomic
def delete_compatibility_response(
    *,
    actor: User,
    application: Application,
    reason: str = "",
) -> bool:
    """Erase the student's encrypted questionnaire data upon request."""
    if not getattr(actor, "is_authenticated", False) or actor.pk != application.student_id:
        raise PermissionDenied("Only the owning student may delete their compatibility questionnaire data.")

    response = CompatibilityResponse.objects.filter(application=application).first()
    existed = response is not None
    if response is not None:
        response.delete()

    QuestionnaireDeletionLog.objects.create(
        application=application,
        requested_by=actor,
        reason=reason.strip(),
    )
    log_audit_event(
        actor=actor,
        action="COMPATIBILITY_DATA_DELETED",
        entity_type="Application",
        entity_id=application.pk,
        change_summary=f"Student '{actor.username}' deleted compatibility questionnaire data for App #{application.pk}.",
    )
    return existed
