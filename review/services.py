"""Synchronous Warden review, bed reassignment override, and approval services."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.models import User, UserRole
from allocation.constraints import AllocationState, check_hard_constraints
from allocation.models import AllocationAssignment, AllocationDraft, DraftStatus
from audit.services import log_audit_event
from inventory.models import Bed, BedStatus, Hostel
from inventory.permissions import assert_can_access_hostel, get_assigned_hostel_ids
from review.models import Approval, Override


def _assert_assigned_warden(actor: User, hostel: Hostel) -> None:
    if not getattr(actor, "is_authenticated", False) or actor.role != UserRole.WARDEN:
        raise PermissionDenied("Only assigned Wardens may perform draft overrides or approvals.")
    assert_can_access_hostel(actor, hostel)


def _is_hostel_published(draft: AllocationDraft, hostel: Hostel) -> bool:
    from publication.models import HostelPublication

    return draft.status == DraftStatus.PUBLISHED or HostelPublication.objects.filter(
        draft=draft, hostel=hostel
    ).exists()


def _build_draft_state(draft: AllocationDraft) -> AllocationState:
    state = AllocationState(
        quota_limits={q.quota_category: q.seat_limit for q in draft.cycle.quotas.all()},
    )
    for b_room_id in Bed.objects.filter(status=BedStatus.ALLOCATED).values_list("room_id", flat=True):
        state.existing_allocated_per_room[b_room_id] = state.existing_allocated_per_room.get(b_room_id, 0) + 1

    active_assignments = draft.assignments.filter(is_active=True).select_related(
        "application__student__student_profile",
        "bed__room__floor",
    )
    for item in active_assignments:
        state.assigned_app_ids.add(item.application_id)
        state.assigned_bed_ids.add(item.bed_id)
        state.room_occupants.setdefault(item.bed.room_id, []).append(item.application)
        state.floor_occupants.setdefault(item.bed.room.floor_id, []).append(item.application)
        q_cat = item.application.student.student_profile.quota_category
        state.quota_counts[q_cat] = state.quota_counts.get(q_cat, 0) + 1
    return state


@transaction.atomic
def start_draft_review(actor: User, draft: AllocationDraft) -> AllocationDraft:
    """Move a DRAFT allocation into UNDER_REVIEW."""
    if not getattr(actor, "is_authenticated", False) or actor.role not in {UserRole.WARDEN, UserRole.HOSTEL_ADMIN}:
        raise PermissionDenied("Only Wardens or Hostel Admin may initiate draft review.")
    if draft.status == DraftStatus.PUBLISHED:
        raise ValidationError("Published allocations are immutable and cannot be reopened for review.")
    if actor.role == UserRole.WARDEN:
        assigned_ids = get_assigned_hostel_ids(actor)
        if not draft.assignments.filter(bed__room__floor__block__hostel_id__in=assigned_ids).exists():
            raise PermissionDenied("You are not assigned to any hostel in this draft.")

    if draft.status == DraftStatus.DRAFT:
        draft.status = DraftStatus.UNDER_REVIEW
        draft.save(update_fields=["status", "updated_at"])
        log_audit_event(
            actor=actor,
            action="DRAFT_REVIEW_STARTED",
            entity_type="AllocationDraft",
            entity_id=draft.pk,
            change_summary=f"User '{actor.username}' started review on Draft #{draft.pk}.",
        )
    return draft


@transaction.atomic
def reassign_assignment_bed(
    *,
    actor: User,
    assignment: AllocationAssignment,
    new_bed: Bed,
    reason: str,
) -> Override:
    """Reassign a draft student assignment to another valid bed with a mandatory override reason."""
    old_bed = assignment.bed
    old_hostel = old_bed.room.floor.block.hostel
    new_hostel = new_bed.room.floor.block.hostel

    _assert_assigned_warden(actor, old_hostel)
    _assert_assigned_warden(actor, new_hostel)

    draft = assignment.draft
    if _is_hostel_published(draft, old_hostel) or _is_hostel_published(draft, new_hostel):
        raise ValidationError("Published allocations are immutable and cannot be overridden.")
    if not assignment.is_active:
        raise ValidationError("Cannot reassign an inactive assignment.")
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("A mandatory override reason is required for bed reassignment.")
    if new_bed.pk == old_bed.pk:
        raise ValidationError("New bed must differ from the currently assigned bed.")

    state = _build_draft_state(draft)
    hc = check_hard_constraints(
        assignment.application,
        new_bed,
        state,
        ignore_app_id=assignment.application_id,
        ignore_bed_id=old_bed.pk,
    )
    if not hc.satisfied:
        raise ValidationError(f"Hard constraint violation: {hc.reason}")

    override = Override(
        original_assignment=assignment,
        warden=actor,
        old_bed=old_bed,
        new_bed=new_bed,
        reason=clean_reason,
    )
    override.full_clean()
    override.save()

    assignment.bed = new_bed
    assignment.is_override = True
    assignment.explanation = (
        f"{assignment.explanation} | Warden override by {actor.username}: "
        f"reassigned from {old_hostel.code} Room {old_bed.room.room_number} Bed {old_bed.bed_number} "
        f"to {new_hostel.code} Room {new_bed.room.room_number} Bed {new_bed.bed_number}. "
        f"Reason: {clean_reason}"
    )
    assignment.save(update_fields=["bed", "is_override", "explanation", "updated_at"])

    # Invalidate prior approval for modified hostel(s) so warden must explicitly re-approve
    Approval.objects.filter(draft=draft, hostel_id__in={old_hostel.pk, new_hostel.pk}).delete()
    if draft.status in {DraftStatus.DRAFT, DraftStatus.APPROVED}:
        draft.status = DraftStatus.UNDER_REVIEW
        draft.save(update_fields=["status", "updated_at"])

    log_audit_event(
        actor=actor,
        action="ALLOCATION_OVERRIDE",
        entity_type="AllocationAssignment",
        entity_id=assignment.pk,
        hostel_id=new_hostel.pk,
        change_summary=(
            f"Warden '{actor.username}' reassigned App #{assignment.application_id} "
            f"from Bed #{old_bed.pk} to Bed #{new_bed.pk}. Reason: {clean_reason}"
        ),
        metadata={"override_id": override.pk, "old_bed_id": old_bed.pk, "new_bed_id": new_bed.pk},
    )
    return override


@transaction.atomic
def approve_draft_for_hostel(
    *,
    actor: User,
    draft: AllocationDraft,
    hostel: Hostel,
    comments: str = "",
) -> Approval:
    """Record mandatory Warden approval for a hostel slice of an AllocationDraft."""
    _assert_assigned_warden(actor, hostel)

    if _is_hostel_published(draft, hostel):
        raise ValidationError("Published allocations are immutable and already finalized.")
    if not draft.assignments.filter(is_active=True, bed__room__floor__block__hostel=hostel).exists():
        raise ValidationError(f"Draft #{draft.pk} contains no assignments in hostel '{hostel.name}'.")
    if Approval.objects.filter(draft=draft, hostel=hostel).exists():
        raise ValidationError(f"Draft #{draft.pk} is already approved for hostel '{hostel.name}'.")

    approval = Approval(
        draft=draft,
        hostel=hostel,
        approving_warden=actor,
        comments=comments.strip(),
    )
    approval.full_clean()
    approval.save()

    draft_hostel_ids = set(
        draft.assignments.filter(is_active=True).values_list("bed__room__floor__block__hostel_id", flat=True)
    )
    approved_hostel_ids = set(draft.approvals.values_list("hostel_id", flat=True))
    if draft_hostel_ids and draft_hostel_ids.issubset(approved_hostel_ids):
        draft.status = DraftStatus.APPROVED
    else:
        draft.status = DraftStatus.UNDER_REVIEW
    draft.save(update_fields=["status", "updated_at"])

    log_audit_event(
        actor=actor,
        action="DRAFT_APPROVED",
        entity_type="Approval",
        entity_id=approval.pk,
        hostel_id=hostel.pk,
        change_summary=(
            f"Warden '{actor.username}' approved Draft #{draft.pk} for '{hostel.name}'. "
            f"(Draft status: {draft.status})"
        ),
    )
    from django.urls import reverse
    from notifications.models import NotificationCategory
    from notifications.services import notify_user

    draft_url = reverse("allocation:draft_detail", args=[draft.pk])
    for admin_user in User.objects.filter(role=UserRole.HOSTEL_ADMIN, is_active=True):
        notify_user(
            recipient=admin_user,
            title=f"Draft #{draft.pk} Approved for {hostel.name}",
            message=(
                f"Warden '{actor.username}' approved Draft #{draft.pk} for '{hostel.name}'. "
                "You may now review and publish allocations for this hostel."
            ),
            category=NotificationCategory.ALLOCATION,
            related_url=draft_url,
            created_by=actor,
        )
    return approval
