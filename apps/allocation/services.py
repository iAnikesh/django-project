"""Synchronous allocation execution, audit logging, and draft persistence services."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.accounts.permissions import assert_hostel_admin
from apps.allocation.engine import ALGORITHM_VERSION, AllocationState, check_hard_constraints, run_allocation_engine
from apps.allocation.models import (
    AllocationAssignment,
    AllocationDraft,
    AllocationRun,
    Approval,
    AuditLog,
    DraftStatus,
    ExecutionMode,
    Override,
    RunStatus,
    WaitlistEntry,
    WaitlistStatus,
)
from apps.applications.models import Application, ApplicationStatus, Preference
from apps.hostel.models import AllocationCycle, Bed, BedStatus, CycleStatus, Hostel
from apps.hostel.services import (
    assert_can_access_hostel,
    get_allowed_genders_for_hostels,
    get_assigned_hostel_ids,
    get_authorized_hostels,
)
from apps.notifications.models import NotificationCategory
from apps.notifications.services import notify_user


def log_audit(
    *,
    actor: User | None,
    action: str,
    target_type: str,
    target_id: str | int = "",
    summary: str,
    hostel: Hostel | None = None,
) -> AuditLog:
    """Persist a simple AuditLog event."""
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        actor_username=getattr(actor, "username", "") if actor else "",
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id != "" else "",
        hostel=hostel,
        summary=summary,
    )


def execute_allocation_run(
    *,
    actor: User | None,
    cycle: AllocationCycle,
    seed: int = 42,
    execution_mode: str = ExecutionMode.HTTP_SYNC,
    simulate_failure: bool = False,
) -> AllocationRun:
    """Run deterministic allocation synchronously and save DRAFT inside transaction.atomic().

    AllocationRun status and failures are preserved outside the atomic draft rollback.
    """
    if execution_mode == ExecutionMode.HTTP_SYNC:
        assert_hostel_admin(actor)

    if cycle.status in {CycleStatus.DRAFT, CycleStatus.PUBLISHED}:
        raise ValidationError(f"Cannot run allocation when cycle is '{cycle.get_status_display()}'.")
    if AllocationDraft.objects.filter(cycle=cycle, status=DraftStatus.PUBLISHED).exists():
        raise ValidationError("A published allocation already exists for this cycle.")

    eligible_apps = list(
        Application.objects.filter(cycle=cycle, status=ApplicationStatus.ELIGIBLE)
        .select_related("student__student_profile", "preference", "compatibility_response")
        .order_by("submitted_at", "id")
    )
    candidate_beds = list(
        Bed.objects.filter(
            status=BedStatus.AVAILABLE,
            room__is_active=True,
            room__floor__block__hostel__is_active=True,
        )
        .select_related("room__floor__block__hostel")
        .order_by("room__floor__block__hostel_id", "room__room_number", "bed_number", "id")
    )

    run = AllocationRun.objects.create(
        cycle=cycle,
        triggered_by=actor if getattr(actor, "is_authenticated", False) else None,
        execution_mode=execution_mode,
        status=RunStatus.RUNNING,
        random_seed=seed,
        algorithm_version=ALGORITHM_VERSION,
    )

    try:
        output = run_allocation_engine(
            cycle=cycle,
            eligible_applications=eligible_apps,
            candidate_beds=candidate_beds,
            seed=seed,
        )
        with transaction.atomic():
            draft = AllocationDraft.objects.create(
                allocation_run=run,
                cycle=cycle,
                status=DraftStatus.DRAFT,
            )
            for item in output.assignments:
                AllocationAssignment.objects.create(
                    draft=draft,
                    application=item.application,
                    bed=item.bed,
                    score=item.score,
                    explanation=item.explanation,
                )

            WaitlistEntry.objects.filter(cycle=cycle).delete()
            for wl in output.waitlist:
                WaitlistEntry.objects.create(
                    cycle=cycle,
                    draft=draft,
                    application=wl.application,
                    position=wl.position,
                    status=WaitlistStatus.WAITING,
                    notes=wl.notes,
                )

            if simulate_failure:
                raise RuntimeError("Simulated mid-transaction failure.")

            if cycle.status in {CycleStatus.OPEN, CycleStatus.CLOSED}:
                cycle.status = CycleStatus.ALLOCATED
                cycle.save(update_fields=["status"])
                for app in Application.objects.filter(cycle=cycle):
                    pref, _ = Preference.objects.get_or_create(application=app)
                    if not pref.is_locked:
                        pref.is_locked = True
                        pref.save(update_fields=["is_locked", "updated_at"])

        run.status = RunStatus.COMPLETED
        run.allocated_count = len(output.assignments)
        run.waitlisted_count = len(output.waitlist)
        run.completed_at = timezone.now()
        run.save()

        log_audit(
            actor=actor,
            action="ALLOCATION_RUN_COMPLETED",
            target_type="AllocationRun",
            target_id=run.pk,
            summary=f"Run #{run.pk} ({execution_mode}, seed={seed}) assigned {run.allocated_count}, waitlisted {run.waitlisted_count}.",
        )
        return run

    except Exception as exc:
        run.status = RunStatus.FAILED
        run.error_details = str(exc)
        run.completed_at = timezone.now()
        run.save(update_fields=["status", "error_details", "completed_at"])
        log_audit(
            actor=actor,
            action="ALLOCATION_RUN_FAILED",
            target_type="AllocationRun",
            target_id=run.pk,
            summary=f"Run #{run.pk} failed cleanly: {exc}",
        )
        raise


def _build_draft_state(draft: AllocationDraft) -> AllocationState:
    state = AllocationState(quota_limits={k: int(v) for k, v in (draft.cycle.quota_limits or {}).items()})
    for rid in Bed.objects.filter(status=BedStatus.ALLOCATED).values_list("room_id", flat=True):
        state.existing_allocated_per_room[rid] = state.existing_allocated_per_room.get(rid, 0) + 1
    for item in draft.assignments.select_related("application__student__student_profile", "bed"):
        state.assigned_app_ids.add(item.application_id)
        state.assigned_bed_ids.add(item.bed_id)
        state.room_occupants.setdefault(item.bed.room_id, []).append(item.application)
        q_cat = item.application.student.student_profile.quota_category
        state.quota_counts[q_cat] = state.quota_counts.get(q_cat, 0) + 1
    return state


def _is_hostel_published(draft: AllocationDraft, hostel: Hostel) -> bool:
    return draft.status == DraftStatus.PUBLISHED or Approval.objects.filter(
        draft=draft, hostel=hostel, published_at__isnull=False
    ).exists()


@transaction.atomic
def start_draft_review(actor: User, draft: AllocationDraft) -> AllocationDraft:
    """Move a DRAFT into UNDER_REVIEW."""
    if actor.role not in {UserRole.WARDEN, UserRole.HOSTEL_ADMIN}:
        raise PermissionDenied("Only Wardens or Hostel Admin may start review.")
    if draft.status == DraftStatus.PUBLISHED:
        raise ValidationError("Published allocations are immutable.")
    if actor.role == UserRole.WARDEN:
        assigned_ids = get_assigned_hostel_ids(actor)
        if not draft.assignments.filter(bed__room__floor__block__hostel_id__in=assigned_ids).exists():
            raise PermissionDenied("You are not assigned to any hostel in this draft.")
    if draft.status == DraftStatus.DRAFT:
        draft.status = DraftStatus.UNDER_REVIEW
        draft.save(update_fields=["status", "updated_at"])
        log_audit(
            actor=actor,
            action="DRAFT_REVIEW_STARTED",
            target_type="AllocationDraft",
            target_id=draft.pk,
            summary=f"Started review of Draft #{draft.pk}.",
        )
    return draft


@transaction.atomic
def reassign_assignment_bed(*, actor: User, assignment: AllocationAssignment, new_bed: Bed, reason: str) -> Override:
    """Warden-only reassignment of a student's draft bed with mandatory reason and hard-constraint checks."""
    if not getattr(actor, "is_authenticated", False) or actor.role != UserRole.WARDEN:
        raise PermissionDenied("Only assigned Wardens may override bed assignments.")

    old_bed = assignment.bed
    old_hostel = old_bed.room.floor.block.hostel
    new_hostel = new_bed.room.floor.block.hostel
    assert_can_access_hostel(actor, old_hostel)
    assert_can_access_hostel(actor, new_hostel)

    draft = assignment.draft
    if _is_hostel_published(draft, old_hostel) or _is_hostel_published(draft, new_hostel):
        raise ValidationError("Published allocations cannot be overridden.")

    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("A mandatory override reason is required.")
    if new_bed.pk == old_bed.pk:
        raise ValidationError("Choose a different target bed.")

    state = _build_draft_state(draft)
    ok, msg = check_hard_constraints(
        assignment.application,
        new_bed,
        state,
        ignore_app_id=assignment.application_id,
        ignore_bed_id=old_bed.pk,
    )
    if not ok:
        raise ValidationError(f"Hard constraint violation: {msg}")

    override = Override(
        assignment=assignment,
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
        f"{old_hostel.code} Rm {old_bed.room.room_number} -> {new_hostel.code} Rm {new_bed.room.room_number} ({clean_reason})"
    )
    assignment.save(update_fields=["bed", "is_override", "explanation"])

    Approval.objects.filter(draft=draft, hostel_id__in={old_hostel.pk, new_hostel.pk}).delete()
    if draft.status in {DraftStatus.DRAFT, DraftStatus.APPROVED}:
        draft.status = DraftStatus.UNDER_REVIEW
        draft.save(update_fields=["status", "updated_at"])

    log_audit(
        actor=actor,
        action="ALLOCATION_OVERRIDE",
        target_type="AllocationAssignment",
        target_id=assignment.pk,
        hostel=new_hostel,
        summary=f"Warden {actor.username} reassigned App #{assignment.application_id} to {new_bed}. Reason: {clean_reason}",
    )
    return override


@transaction.atomic
def approve_draft_for_hostel(*, actor: User, draft: AllocationDraft, hostel: Hostel, comments: str = "") -> Approval:
    """Mandatory Warden approval for a hostel slice inside an AllocationDraft."""
    if not getattr(actor, "is_authenticated", False) or actor.role != UserRole.WARDEN:
        raise PermissionDenied("Only assigned Wardens may approve allocation drafts (Hostel Admin cannot self-approve).")
    assert_can_access_hostel(actor, hostel)

    if _is_hostel_published(draft, hostel):
        raise ValidationError("Hostel allocation is already published.")
    if not draft.assignments.filter(bed__room__floor__block__hostel=hostel).exists():
        raise ValidationError(f"Draft #{draft.pk} has no assignments for {hostel.name}.")
    if Approval.objects.filter(draft=draft, hostel=hostel).exists():
        raise ValidationError(f"Draft #{draft.pk} is already approved for {hostel.name}.")

    approval = Approval(draft=draft, hostel=hostel, warden=actor, comments=comments.strip())
    approval.full_clean()
    approval.save()

    draft_hostels = set(draft.assignments.values_list("bed__room__floor__block__hostel_id", flat=True))
    approved_hostels = set(draft.approvals.values_list("hostel_id", flat=True))
    draft.status = DraftStatus.APPROVED if draft_hostels.issubset(approved_hostels) else DraftStatus.UNDER_REVIEW
    draft.save(update_fields=["status", "updated_at"])

    log_audit(
        actor=actor,
        action="DRAFT_APPROVED",
        target_type="Approval",
        target_id=approval.pk,
        hostel=hostel,
        summary=f"Warden {actor.username} approved Draft #{draft.pk} for {hostel.name}.",
    )
    draft_url = reverse("allocation:draft_detail", args=[draft.pk])
    for admin_user in User.objects.filter(role=UserRole.HOSTEL_ADMIN, is_active=True):
        notify_user(
            recipient=admin_user,
            title=f"Draft #{draft.pk} Approved for {hostel.code}",
            message=f"Warden '{actor.username}' approved {hostel.name} in Draft #{draft.pk}.",
            category=NotificationCategory.ALLOCATION,
            related_url=draft_url,
        )
    return approval


@transaction.atomic
def publish_draft_for_hostel(*, actor: User, draft: AllocationDraft, hostel: Hostel) -> Approval:
    """Publish an approved hostel slice; strictly blocks publication without a Warden Approval."""
    if not getattr(actor, "is_authenticated", False) or actor.role not in {UserRole.WARDEN, UserRole.HOSTEL_ADMIN}:
        raise PermissionDenied("Only assigned Wardens or Hostel Admin may publish approved allocations.")
    if actor.role == UserRole.WARDEN:
        assert_can_access_hostel(actor, hostel)

    # Mandatory governance rule: Warden approval must exist before publication
    approval = Approval.objects.filter(draft=draft, hostel=hostel).first()
    if approval is None or draft.status == DraftStatus.DRAFT:
        raise ValidationError(
            f"Cannot publish {hostel.name} on Draft #{draft.pk}: mandatory Warden Approval is missing."
        )
    if approval.published_at is not None:
        raise ValidationError(f"{hostel.name} on Draft #{draft.pk} is already published.")

    hostel_assignments = list(
        draft.assignments.filter(bed__room__floor__block__hostel=hostel).select_related("application", "bed__room__floor__block__hostel")
    )
    if not hostel_assignments:
        raise ValidationError(f"No assignments found for {hostel.name} in Draft #{draft.pk}.")

    for item in hostel_assignments:
        if item.bed.status != BedStatus.AVAILABLE:
            raise ValidationError(f"Bed {item.bed} is no longer AVAILABLE ({item.bed.status}).")

    now = timezone.now()
    approval.published_by = actor
    approval.published_at = now
    approval.save(update_fields=["published_by", "published_at"])

    for item in hostel_assignments:
        item.bed.status = BedStatus.ALLOCATED
        item.bed.save(update_fields=["status"])
        item.application.status = ApplicationStatus.ALLOCATED
        item.application.save(update_fields=["status", "updated_at"])

    draft_hostels = set(draft.assignments.values_list("bed__room__floor__block__hostel_id", flat=True))
    published_hostels = set(
        draft.approvals.filter(published_at__isnull=False).values_list("hostel_id", flat=True)
    )
    if draft_hostels and draft_hostels.issubset(published_hostels):
        draft.status = DraftStatus.PUBLISHED
        draft.published_by = actor
        draft.published_at = now
        draft.save(update_fields=["status", "published_by", "published_at", "updated_at"])
        draft.cycle.status = CycleStatus.PUBLISHED
        draft.cycle.save(update_fields=["status"])

    log_audit(
        actor=actor,
        action="ALLOCATION_PUBLISHED",
        target_type="AllocationDraft",
        target_id=draft.pk,
        hostel=hostel,
        summary=f"{actor.username} published Draft #{draft.pk} for {hostel.name} ({len(hostel_assignments)} beds).",
    )
    results_url = reverse("allocation:student_results")
    for item in hostel_assignments:
        notify_user(
            recipient=item.application.student,
            title=f"Allocation Published: {hostel.code} Room {item.bed.room.room_number}",
            message=(
                f"Your allocation for '{draft.cycle.name}' is published: "
                f"{hostel.name}, Room {item.bed.room.room_number}, Bed {item.bed.bed_number}."
            ),
            category=NotificationCategory.PUBLICATION,
            related_url=results_url,
        )
    if draft.status == DraftStatus.PUBLISHED:
        wl_url = reverse("allocation:waitlist_list")
        for wl in draft.waitlist_entries.filter(status=WaitlistStatus.WAITING).select_related("application__student"):
            notify_user(
                recipient=wl.application.student,
                title=f"Waiting List Position #{wl.position}",
                message=f"Your application for '{draft.cycle.name}' holds Waiting List position #{wl.position}.",
                category=NotificationCategory.WAITLIST,
                related_url=wl_url,
            )
    return approval


def get_published_assignments_for_student(student: User) -> QuerySet[AllocationAssignment]:
    """Return ONLY published allocations belonging strictly to the signed-in student."""
    if not getattr(student, "is_authenticated", False) or student.role != UserRole.STUDENT:
        return AllocationAssignment.objects.none()

    published_pairs = set(
        Approval.objects.filter(published_at__isnull=False).values_list("draft_id", "hostel_id")
    )
    qs = AllocationAssignment.objects.filter(application__student=student).select_related(
        "draft__cycle", "bed__room__floor__block__hostel", "application"
    )
    valid_ids = [
        a.pk for a in qs if (a.draft_id, a.bed.room.floor.block.hostel_id) in published_pairs
    ]
    return qs.filter(pk__in=valid_ids)


def get_waitlist_entries_for_user(user: User) -> QuerySet[WaitlistEntry]:
    """Return waiting-list entries scoped strictly by Student, Warden hostels, or Hostel Admin."""
    qs = WaitlistEntry.objects.select_related("cycle", "draft", "application__student__student_profile")
    if user.role == UserRole.HOSTEL_ADMIN:
        return qs
    if user.role == UserRole.STUDENT:
        return qs.filter(application__student=user)
    if user.role == UserRole.WARDEN:
        assigned = list(get_authorized_hostels(user))
        if not assigned:
            return qs.none()
        assigned_ids = [h.pk for h in assigned]
        allowed_genders = get_allowed_genders_for_hostels(assigned)
        targets = (
            Q(application__preference__preferred_hostel_1_id__in=assigned_ids)
            | Q(application__preference__preferred_hostel_2_id__in=assigned_ids)
            | Q(application__preference__preferred_hostel_3_id__in=assigned_ids)
        )
        no_pref = (
            Q(application__preference__isnull=True)
            | (
                Q(application__preference__preferred_hostel_1__isnull=True)
                & Q(application__preference__preferred_hostel_2__isnull=True)
                & Q(application__preference__preferred_hostel_3__isnull=True)
            )
        )
        return qs.filter(targets | (no_pref & Q(application__student__student_profile__gender__in=allowed_genders))).distinct()
    raise PermissionDenied("Unauthorized role.")


@transaction.atomic
def promote_waitlist_entry(*, actor: User, entry: WaitlistEntry, bed: Bed) -> AllocationAssignment:
    """Allow an assigned Warden to promote a waiting student into an available bed."""
    if not getattr(actor, "is_authenticated", False) or actor.role != UserRole.WARDEN:
        raise PermissionDenied("Only assigned Wardens may promote waiting-list students.")
    hostel = bed.room.floor.block.hostel
    assert_can_access_hostel(actor, hostel)

    if entry.status != WaitlistStatus.WAITING:
        raise ValidationError("Only WAITING entries can be promoted.")
    if not entry.draft_id:
        raise ValidationError("Waitlist entry is not linked to an allocation draft.")

    state = _build_draft_state(entry.draft)
    ok, reason = check_hard_constraints(entry.application, bed, state)
    if not ok:
        raise ValidationError(f"Hard constraint violation: {reason}")

    now = timezone.now()
    approval, created = Approval.objects.get_or_create(
        draft=entry.draft,
        hostel=hostel,
        defaults={
            "warden": actor,
            "comments": "Warden waitlist promotion",
            "published_by": actor,
            "published_at": now,
        },
    )
    if not created and approval.published_at is None:
        approval.published_by = actor
        approval.published_at = now
        approval.save(update_fields=["published_by", "published_at"])

    assignment = AllocationAssignment.objects.create(
        draft=entry.draft,
        application=entry.application,
        bed=bed,
        score=0.5,
        explanation=f"Waitlist position #{entry.position} promoted by Warden {actor.username}.",
    )
    bed.status = BedStatus.ALLOCATED
    bed.save(update_fields=["status"])
    entry.application.status = ApplicationStatus.ALLOCATED
    entry.application.save(update_fields=["status", "updated_at"])
    entry.status = WaitlistStatus.PROMOTED
    entry.notes = f"{entry.notes} | Promoted to {bed} by {actor.username}".strip(" |")
    entry.save(update_fields=["status", "notes", "updated_at"])

    log_audit(
        actor=actor,
        action="WAITLIST_PROMOTED",
        target_type="WaitlistEntry",
        target_id=entry.pk,
        hostel=hostel,
        summary=f"Warden {actor.username} promoted {entry.application.student.username} from waitlist #{entry.position} to {bed}.",
    )
    notify_user(
        recipient=entry.application.student,
        title=f"Promoted from Waiting List: {hostel.code} Room {bed.room.room_number}",
        message=f"You have been promoted from the waiting list to {hostel.name}, Room {bed.room.room_number}, Bed {bed.bed_number}.",
        category=NotificationCategory.WAITLIST,
        related_url=reverse("allocation:student_results"),
    )
    return assignment


@transaction.atomic
def remove_waitlist_entry(*, actor: User, entry: WaitlistEntry, reason: str = "") -> WaitlistEntry:
    """Allow an assigned Warden or Hostel Admin to remove an entry from the waiting list."""
    if actor.role == UserRole.WARDEN:
        if not get_waitlist_entries_for_user(actor).filter(pk=entry.pk).exists():
            raise PermissionDenied("Not authorized for this waitlist entry.")
    elif actor.role != UserRole.HOSTEL_ADMIN:
        raise PermissionDenied("Unauthorized role.")

    entry.status = WaitlistStatus.REMOVED
    if reason.strip():
        entry.notes = f"{entry.notes} | Removed: {reason.strip()}".strip(" |")
    entry.save(update_fields=["status", "notes", "updated_at"])
    log_audit(
        actor=actor,
        action="WAITLIST_REMOVED",
        target_type="WaitlistEntry",
        target_id=entry.pk,
        summary=f"{actor.username} removed waitlist entry #{entry.pk} ({entry.application.student.username}).",
    )
    return entry
