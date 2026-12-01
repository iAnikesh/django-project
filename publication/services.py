"""Publication governance services enforcing mandatory approval before publication."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import QuerySet

from accounts.models import User, UserRole
from allocation.models import AllocationAssignment, AllocationDraft, DraftStatus
from applications.models import ApplicationStatus
from audit.services import log_audit_event
from cycles.models import CycleStatus
from inventory.models import BedStatus, Hostel
from inventory.permissions import assert_can_access_hostel
from publication.models import HostelPublication
from review.models import Approval


@transaction.atomic
def publish_draft_for_hostel(
    *,
    actor: User,
    draft: AllocationDraft,
    hostel: Hostel,
) -> HostelPublication:
    """Publish an approved hostel slice of an AllocationDraft; strictly enforces Approval."""
    if not getattr(actor, "is_authenticated", False) or actor.role not in {UserRole.WARDEN, UserRole.HOSTEL_ADMIN}:
        raise PermissionDenied("Only assigned Wardens or Hostel Admin may publish approved allocations.")

    if actor.role == UserRole.WARDEN:
        assert_can_access_hostel(actor, hostel)

    # CRITICAL GOVERNANCE RULE: Never publish without a valid recorded Approval.
    if draft.status == DraftStatus.DRAFT:
        raise ValidationError("Cannot publish an unapproved DRAFT. Warden review and approval are mandatory.")

    approval = Approval.objects.filter(draft=draft, hostel=hostel).first()
    if approval is None:
        raise ValidationError(
            f"Cannot publish '{hostel.name}' on Draft #{draft.pk}: no recorded Warden Approval exists."
        )

    if HostelPublication.objects.filter(draft=draft, hostel=hostel).exists():
        raise ValidationError(f"Hostel '{hostel.name}' on Draft #{draft.pk} is already published.")

    hostel_assignments = list(
        draft.assignments.filter(is_active=True, bed__room__floor__block__hostel=hostel)
        .select_related("application", "bed")
    )
    if not hostel_assignments:
        raise ValidationError(f"No active assignments found for '{hostel.name}' in Draft #{draft.pk}.")

    for item in hostel_assignments:
        if item.bed.status != BedStatus.AVAILABLE:
            raise ValidationError(
                f"Bed {item.bed.bed_number} in room {item.bed.room.room_number} is no longer AVAILABLE ({item.bed.status})."
            )

    publication = HostelPublication(
        draft=draft,
        hostel=hostel,
        approval=approval,
        published_by=actor,
    )
    publication.full_clean()
    publication.save()

    for item in hostel_assignments:
        item.bed.status = BedStatus.ALLOCATED
        item.bed.save(update_fields=["status", "updated_at"])
        item.application.status = ApplicationStatus.ALLOCATED
        item.application.save(update_fields=["status", "updated_at"])

    # If all hostels represented in this draft are now published, finalize draft & cycle
    draft_hostel_ids = set(
        draft.assignments.filter(is_active=True).values_list("bed__room__floor__block__hostel_id", flat=True)
    )
    published_hostel_ids = set(draft.hostel_publications.values_list("hostel_id", flat=True))
    if draft_hostel_ids and draft_hostel_ids.issubset(published_hostel_ids):
        draft.status = DraftStatus.PUBLISHED
        draft.save(update_fields=["status", "updated_at"])
        draft.cycle.status = CycleStatus.PUBLISHED
        draft.cycle.save(update_fields=["status", "updated_at"])

    log_audit_event(
        actor=actor,
        action="ALLOCATION_PUBLISHED",
        entity_type="HostelPublication",
        entity_id=publication.pk,
        hostel_id=hostel.pk,
        change_summary=(
            f"User '{actor.username}' published Draft #{draft.pk} for '{hostel.name}' "
            f"({len(hostel_assignments)} bed(s) allocated, approval #{approval.pk})."
        ),
        metadata={"draft_id": draft.pk, "approval_id": approval.pk},
    )
    from django.urls import reverse
    from notifications.models import NotificationCategory
    from notifications.services import notify_user
    from waitlist.models import WaitlistStatus

    student_results_url = reverse("publication:student_results")
    for item in hostel_assignments:
        bed = item.bed
        room = bed.room
        notify_user(
            recipient=item.application.student,
            title=f"Hostel Bed Published: {hostel.code} Room {room.room_number}",
            message=(
                f"Your official allocation for '{draft.cycle.name}' is published: "
                f"{hostel.name} ({hostel.code}), {room.floor.block.name}, "
                f"Room {room.room_number}, Bed {bed.bed_number}."
            ),
            category=NotificationCategory.PUBLICATION,
            related_url=student_results_url,
            created_by=actor,
        )

    if draft.status == DraftStatus.PUBLISHED:
        waitlist_url = reverse("waitlist:list")
        for entry in (
            draft.waitlist_entries.filter(status=WaitlistStatus.WAITING)
            .select_related("application__student")
            .order_by("position")
        ):
            notify_user(
                recipient=entry.application.student,
                title=f"Waiting List Position #{entry.position}",
                message=(
                    f"Publication completed for '{draft.cycle.name}'. Your application #{entry.application_id} "
                    f"currently holds Waiting List position #{entry.position}."
                ),
                category=NotificationCategory.WAITLIST,
                related_url=waitlist_url,
                created_by=actor,
            )
    return publication


def get_published_assignments_for_student(student: User) -> QuerySet[AllocationAssignment]:
    """Return ONLY published allocations belonging to the specified student."""
    if not getattr(student, "is_authenticated", False) or student.role != UserRole.STUDENT:
        return AllocationAssignment.objects.none()

    published_pairs = HostelPublication.objects.values_list("draft_id", "hostel_id")
    candidate_qs = AllocationAssignment.objects.filter(
        application__student=student,
        is_active=True,
    ).select_related(
        "draft__cycle",
        "application",
        "bed__room__floor__block__hostel",
    )
    published_ids = [
        a.pk
        for a in candidate_qs
        if (a.draft_id, a.bed.room.floor.block.hostel_id) in set(published_pairs)
    ]
    return candidate_qs.filter(pk__in=published_ids)
