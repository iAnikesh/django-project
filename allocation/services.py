"""Synchronous transactional service layer for executing allocation runs."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from accounts.services import get_system_settings
from allocation.engine import ALGORITHM_VERSION, run_allocation_engine
from allocation.models import (
    AllocationAssignment,
    AllocationDraft,
    AllocationRun,
    DraftStatus,
    ExecutionMode,
    RunStatus,
)
from applications.models import Application, ApplicationStatus
from audit.services import log_audit_event
from config.permissions import assert_hostel_admin
from cycles.models import AllocationCycle, CycleStatus
from inventory.models import Bed, BedStatus
from preferences.services import lock_preferences_for_cycle
from waitlist.models import WaitlistEntry, WaitlistMovement, WaitlistStatus


def execute_allocation_run(
    *,
    actor: User | None,
    cycle: AllocationCycle,
    seed: int | None = None,
    execution_mode: str = ExecutionMode.HTTP_SYNC,
    simulate_failure_before_commit: bool = False,
) -> AllocationRun:
    """Synchronously execute the allocation engine and persist a DRAFT inside transaction.atomic()."""
    if execution_mode == ExecutionMode.HTTP_SYNC:
        assert_hostel_admin(actor)

    if cycle.status in {CycleStatus.DRAFT, CycleStatus.PUBLISHED, CycleStatus.ARCHIVED}:
        raise ValidationError(
            f"Cannot execute allocation when cycle status is '{cycle.get_status_display()}'."
        )

    if AllocationDraft.objects.filter(cycle=cycle, status=DraftStatus.PUBLISHED).exists():
        raise ValidationError("A published allocation already exists for this cycle.")

    system_settings = get_system_settings()
    used_seed = seed if seed is not None else system_settings.default_allocation_seed

    eligible_apps = list(
        Application.objects.filter(cycle=cycle, status=ApplicationStatus.ELIGIBLE)
        .select_related("student__student_profile", "preference", "compatibility_response")
        .prefetch_related("preference__hostel_preferences", "preference__roommate_preferences")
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
        progress_percent=10,
        total_candidates=len(eligible_apps),
        processed_count=0,
        random_seed=used_seed,
        algorithm_version=ALGORITHM_VERSION,
    )

    try:
        output = run_allocation_engine(
            cycle=cycle,
            eligible_applications=eligible_apps,
            candidate_beds=candidate_beds,
            system_settings=system_settings,
            seed=used_seed,
        )

        with transaction.atomic():
            draft = AllocationDraft.objects.create(
                allocation_run=run,
                cycle=cycle,
                status=DraftStatus.DRAFT,
            )

            for item in output.assignments:
                assignment = AllocationAssignment(
                    draft=draft,
                    application=item.application,
                    bed=item.bed,
                    total_score=item.total_score,
                    score_breakdown=item.score_breakdown,
                    explanation=item.explanation,
                )
                assignment.full_clean()
                assignment.save()

            # Expire superseded waiting entries from earlier unpublished drafts in this cycle
            WaitlistEntry.objects.filter(cycle=cycle, status=WaitlistStatus.WAITING).update(
                status=WaitlistStatus.EXPIRED
            )

            for wl in output.waitlist:
                entry = WaitlistEntry.objects.create(
                    cycle=cycle,
                    draft=draft,
                    application=wl.application,
                    position=wl.position,
                    status=WaitlistStatus.WAITING,
                    priority_score=wl.priority_score,
                    reason=wl.reason,
                )
                WaitlistMovement.objects.create(
                    waitlist_entry=entry,
                    from_status="",
                    to_status=WaitlistStatus.WAITING,
                    from_position=None,
                    to_position=wl.position,
                    notes=f"Placed on waiting list by allocation run #{run.pk}.",
                    actor=actor if getattr(actor, "is_authenticated", False) else None,
                )

            if simulate_failure_before_commit:
                raise RuntimeError("Simulated mid-transaction allocation failure.")

            if cycle.status in {CycleStatus.OPEN, CycleStatus.CLOSED}:
                cycle.status = CycleStatus.ALLOCATED
                cycle.save(update_fields=["status", "updated_at"])
                lock_preferences_for_cycle(actor, cycle, system_triggered=True)

        run.status = RunStatus.COMPLETED
        run.progress_percent = 100
        run.processed_count = len(eligible_apps)
        run.allocated_count = len(output.assignments)
        run.waitlisted_count = len(output.waitlist)
        run.configuration_snapshot = output.configuration_snapshot
        run.completed_at = timezone.now()
        run.save()

        log_audit_event(
            actor=actor,
            action="ALLOCATION_RUN_COMPLETED",
            entity_type="AllocationRun",
            entity_id=run.pk,
            change_summary=(
                f"Allocation run #{run.pk} for '{cycle.name}' completed ({execution_mode}, seed={used_seed}): "
                f"{run.allocated_count} assigned, {run.waitlisted_count} waitlisted."
            ),
            metadata={"draft_id": draft.pk, "seed": used_seed, "version": ALGORITHM_VERSION},
        )
        return run

    except Exception as exc:
        run.status = RunStatus.FAILED
        run.error_message = str(exc)
        run.completed_at = timezone.now()
        run.save(update_fields=["status", "error_message", "completed_at"])

        log_audit_event(
            actor=actor,
            action="ALLOCATION_RUN_FAILED",
            entity_type="AllocationRun",
            entity_id=run.pk,
            change_summary=f"Allocation run #{run.pk} for '{cycle.name}' failed: {exc}",
            metadata={"seed": used_seed, "execution_mode": execution_mode},
        )
        raise
