"""Synchronous business services for allocation cycles, quotas, and eligibility rules."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.models import User, UserRole
from audit.services import log_audit_event
from config.permissions import assert_hostel_admin
from cycles.models import AllocationCycle, CycleQuota, CycleStatus, EligibilityRule


def get_visible_cycles_for_user(user: User):
    """Return allocation cycles visible to the user's role."""
    if not getattr(user, "is_authenticated", False):
        raise PermissionDenied("Authentication required.")
    qs = AllocationCycle.objects.prefetch_related("quotas", "eligibility_rules").order_by("-opening_date", "-id")
    if user.role == UserRole.HOSTEL_ADMIN:
        return qs
    if user.role == UserRole.WARDEN:
        return qs.exclude(status=CycleStatus.DRAFT)
    return qs.filter(status__in=[CycleStatus.OPEN, CycleStatus.CLOSED, CycleStatus.ALLOCATED, CycleStatus.PUBLISHED])


@transaction.atomic
def create_cycle(actor: User, cleaned_data: dict) -> AllocationCycle:
    """Create an allocation cycle; restricted to Hostel Admin."""
    assert_hostel_admin(actor)
    cycle = AllocationCycle(created_by=actor, **cleaned_data)
    cycle.full_clean()
    cycle.save()
    log_audit_event(
        actor=actor,
        action="CYCLE_CREATED",
        entity_type="AllocationCycle",
        entity_id=cycle.pk,
        change_summary=f"Created allocation cycle '{cycle.name}' ({cycle.academic_year}, status={cycle.status}).",
    )
    return cycle


@transaction.atomic
def update_cycle(actor: User, cycle: AllocationCycle, cleaned_data: dict) -> AllocationCycle:
    """Update cycle dates, status, or required documents; restricted to Hostel Admin."""
    assert_hostel_admin(actor)
    old_status = cycle.status
    for field, value in cleaned_data.items():
        setattr(cycle, field, value)
    cycle.full_clean()
    cycle.save()
    log_audit_event(
        actor=actor,
        action="CYCLE_UPDATED",
        entity_type="AllocationCycle",
        entity_id=cycle.pk,
        change_summary=f"Updated cycle '{cycle.name}' (status: {old_status} -> {cycle.status}).",
    )
    if cycle.status in {CycleStatus.CLOSED, CycleStatus.ALLOCATED, CycleStatus.PUBLISHED, CycleStatus.ARCHIVED}:
        from preferences.services import lock_preferences_for_cycle

        lock_preferences_for_cycle(actor, cycle, system_triggered=True)
    return cycle


@transaction.atomic
def set_cycle_quota(actor: User, cycle: AllocationCycle, quota_category: str, seat_limit: int) -> CycleQuota:
    """Create or update reservation quota seat limit for a cycle; Hostel Admin only."""
    assert_hostel_admin(actor)
    if seat_limit < 0:
        raise ValidationError("Seat limit cannot be negative.")
    quota, _ = CycleQuota.objects.update_or_create(
        cycle=cycle,
        quota_category=quota_category,
        defaults={"seat_limit": seat_limit},
    )
    quota.full_clean()
    log_audit_event(
        actor=actor,
        action="CYCLE_QUOTA_UPDATED",
        entity_type="CycleQuota",
        entity_id=quota.pk,
        change_summary=f"Set quota {quota_category}={seat_limit} on cycle '{cycle.name}'.",
    )
    return quota


@transaction.atomic
def create_eligibility_rule(actor: User, cycle: AllocationCycle, cleaned_data: dict) -> EligibilityRule:
    """Add a configurable eligibility rule to a cycle; Hostel Admin only."""
    assert_hostel_admin(actor)
    rule = EligibilityRule(cycle=cycle, **cleaned_data)
    rule.full_clean()
    rule.save()
    log_audit_event(
        actor=actor,
        action="ELIGIBILITY_RULE_CREATED",
        entity_type="EligibilityRule",
        entity_id=rule.pk,
        change_summary=f"Added eligibility rule '{rule.name}' ({rule.rule_type} {rule.operator}) to '{cycle.name}'.",
    )
    return rule


@transaction.atomic
def toggle_eligibility_rule(actor: User, rule: EligibilityRule) -> EligibilityRule:
    """Enable or disable an eligibility rule; Hostel Admin only."""
    assert_hostel_admin(actor)
    rule.is_active = not rule.is_active
    rule.save(update_fields=["is_active"])
    log_audit_event(
        actor=actor,
        action="ELIGIBILITY_RULE_TOGGLED",
        entity_type="EligibilityRule",
        entity_id=rule.pk,
        change_summary=f"Set rule '{rule.name}' active={rule.is_active} on '{rule.cycle.name}'.",
    )
    return rule
