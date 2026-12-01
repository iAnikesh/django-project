"""Synchronous eligibility evaluation service persisting immutable evaluation records."""
import uuid

from django.db import transaction

from accounts.models import User
from applications.models import Application, ApplicationStatus, VerificationStatus
from audit.services import log_audit_event
from config.permissions import assert_hostel_admin
from cycles.models import EligibilityRule
from eligibility.engine import evaluate_rule
from eligibility.models import EligibilityResult


@transaction.atomic
def evaluate_application_eligibility(
    *,
    actor: User,
    application: Application,
    system_triggered: bool = False,
) -> tuple[bool, list[EligibilityResult]]:
    """Evaluate all active cycle rules for an application and record each rule outcome."""
    if not system_triggered:
        assert_hostel_admin(actor)

    rules = list(EligibilityRule.objects.filter(cycle=application.cycle, is_active=True).order_by("id"))
    batch_id = uuid.uuid4()
    results: list[EligibilityResult] = []

    if not rules:
        # Always persist at least one explicit baseline record with rule, result, explanation, timestamp.
        passed = application.document_verification_status != VerificationStatus.REJECTED
        explanation = (
            "No restrictive cycle rules configured; baseline student profile and application membership passed."
            if passed
            else "Application documents were rejected during verification."
        )
        results.append(
            EligibilityResult.objects.create(
                application=application,
                rule=None,
                evaluation_batch=batch_id,
                rule_name="Baseline Cycle Eligibility",
                rule_type="BASELINE",
                is_mandatory=True,
                passed=passed,
                explanation=explanation,
            )
        )
    else:
        for rule in rules:
            outcome = evaluate_rule(rule, application)
            results.append(
                EligibilityResult.objects.create(
                    application=application,
                    rule=rule,
                    evaluation_batch=batch_id,
                    rule_name=rule.name,
                    rule_type=rule.rule_type,
                    is_mandatory=rule.is_mandatory,
                    passed=outcome.passed,
                    explanation=outcome.explanation,
                )
            )

    overall_eligible = (
        application.document_verification_status != VerificationStatus.REJECTED
        and all(r.passed for r in results if r.is_mandatory)
    )
    if application.status not in {ApplicationStatus.ALLOCATED, ApplicationStatus.WITHDRAWN}:
        application.status = ApplicationStatus.ELIGIBLE if overall_eligible else ApplicationStatus.INELIGIBLE
        application.save(update_fields=["status", "updated_at"])

    log_audit_event(
        actor=actor,
        action="ELIGIBILITY_EVALUATED",
        entity_type="Application",
        entity_id=application.pk,
        change_summary=(
            f"Evaluated eligibility for App #{application.pk} ({application.student.username}): "
            f"overall_eligible={overall_eligible} across {len(results)} rule(s)."
        ),
        metadata={"batch_id": str(batch_id), "overall_eligible": overall_eligible},
    )
    if not system_triggered:
        from django.urls import reverse
        from notifications.models import NotificationCategory
        from notifications.services import notify_user

        outcome_label = "Eligible" if overall_eligible else "Ineligible"
        notify_user(
            recipient=application.student,
            title=f"Eligibility Status: {outcome_label}",
            message=(
                f"Application #{application.pk} for '{application.cycle.name}' "
                f"was evaluated as {outcome_label}."
            ),
            category=NotificationCategory.ELIGIBILITY,
            related_url=reverse("applications:detail", args=[application.pk]),
            created_by=actor,
        )
    return overall_eligible, results


@transaction.atomic
def evaluate_cycle_applications(actor: User, cycle) -> dict[str, int]:
    """Synchronously evaluate eligibility across all active applications in a cycle."""
    assert_hostel_admin(actor)
    apps = (
        Application.objects.filter(cycle=cycle)
        .exclude(status=ApplicationStatus.WITHDRAWN)
        .select_related("student__student_profile", "cycle")
        .prefetch_related("documents")
    )
    eligible_count = 0
    ineligible_count = 0
    for app in apps:
        passed, _ = evaluate_application_eligibility(actor=actor, application=app)
        if passed:
            eligible_count += 1
        else:
            ineligible_count += 1
    return {"total": eligible_count + ineligible_count, "eligible": eligible_count, "ineligible": ineligible_count}
