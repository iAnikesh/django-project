"""Pure deterministic hostel allocation engine."""
from dataclasses import dataclass
import random

from accounts.models import SystemSetting
from allocation.constraints import AllocationState, check_hard_constraints
from allocation.scoring import normalize_weights, score_candidate_assignment
from applications.models import Application
from cycles.models import AllocationCycle
from inventory.models import Bed, BedStatus

ALGORITHM_VERSION = "1.0.0"


@dataclass(frozen=True)
class PlannedAssignment:
    """In-memory assignment produced by the engine prior to atomic persistence."""

    application: Application
    bed: Bed
    total_score: float
    score_breakdown: dict
    explanation: str


@dataclass(frozen=True)
class PlannedWaitlistItem:
    """In-memory waitlist entry for an eligible applicant without a valid bed."""

    application: Application
    position: int
    priority_score: float
    reason: str


@dataclass(frozen=True)
class AllocationEngineOutput:
    """Complete deterministic output of one allocation engine run."""

    assignments: list[PlannedAssignment]
    waitlist: list[PlannedWaitlistItem]
    configuration_snapshot: dict
    algorithm_version: str


def _application_sort_key(application: Application) -> tuple:
    """Order eligible candidates deterministically (accessibility priority, then submission time, then ID)."""
    profile = application.student.student_profile
    return (
        0 if profile.requires_accessibility else 1,
        application.submitted_at,
        application.pk,
    )


def run_allocation_engine(
    *,
    cycle: AllocationCycle,
    eligible_applications: list[Application],
    candidate_beds: list[Bed],
    system_settings: SystemSetting,
    seed: int,
) -> AllocationEngineOutput:
    """Execute deterministic policy-driven allocation over eligible applications and available beds."""
    rng = random.Random(seed)
    weights = normalize_weights(system_settings)

    quota_limits = {q.quota_category: q.seat_limit for q in cycle.quotas.all()}
    existing_allocated_per_room: dict[int, int] = {}
    for b in Bed.objects.filter(status=BedStatus.ALLOCATED).values_list("room_id", flat=True):
        existing_allocated_per_room[b] = existing_allocated_per_room.get(b, 0) + 1

    state = AllocationState(
        quota_limits=quota_limits,
        existing_allocated_per_room=existing_allocated_per_room,
    )

    ordered_apps = sorted(eligible_applications, key=_application_sort_key)
    assignments: list[PlannedAssignment] = []
    waitlist: list[PlannedWaitlistItem] = []

    for app in ordered_apps:
        best_candidate = None
        best_key = None
        rejection_reasons: set[str] = set()

        for bed in candidate_beds:
            hc = check_hard_constraints(app, bed, state)
            if not hc.satisfied:
                rejection_reasons.add(hc.reason)
                continue

            room_occs = state.room_occupants.get(bed.room_id, [])
            floor_occs = state.floor_occupants.get(bed.room.floor_id, [])
            soft = score_candidate_assignment(
                application=app,
                bed=bed,
                room_occupants=room_occs,
                floor_occupants=floor_occs,
                weights=weights,
                seed=seed,
            )
            tie_breaker = rng.random()
            candidate_key = (soft.total_score, tie_breaker)
            if best_key is None or candidate_key > best_key:
                best_key = candidate_key
                best_candidate = (bed, soft)

        if best_candidate is not None:
            chosen_bed, soft_result = best_candidate
            state.assigned_app_ids.add(app.pk)
            state.assigned_bed_ids.add(chosen_bed.pk)
            state.room_occupants.setdefault(chosen_bed.room_id, []).append(app)
            state.floor_occupants.setdefault(chosen_bed.room.floor_id, []).append(app)
            q_cat = app.student.student_profile.quota_category
            state.quota_counts[q_cat] = state.quota_counts.get(q_cat, 0) + 1

            assignments.append(
                PlannedAssignment(
                    application=app,
                    bed=chosen_bed,
                    total_score=soft_result.total_score,
                    score_breakdown=soft_result.breakdown,
                    explanation=soft_result.explanation,
                )
            )
        else:
            pos = len(waitlist) + 1
            reason = (
                "No available bed satisfied all hard constraints."
                if not rejection_reasons
                else f"No valid bed available ({'; '.join(sorted(rejection_reasons)[:3])})."
            )
            waitlist.append(
                PlannedWaitlistItem(
                    application=app,
                    position=pos,
                    priority_score=float(1000 - pos),
                    reason=reason,
                )
            )

    snapshot = {
        "cycle_id": cycle.pk,
        "cycle_name": cycle.name,
        "seed": seed,
        "algorithm_version": ALGORITHM_VERSION,
        "weights": weights,
        "quota_limits": quota_limits,
        "eligible_count": len(ordered_apps),
        "candidate_bed_count": len(candidate_beds),
        "allocated_count": len(assignments),
        "waitlisted_count": len(waitlist),
    }
    return AllocationEngineOutput(
        assignments=assignments,
        waitlist=waitlist,
        configuration_snapshot=snapshot,
        algorithm_version=ALGORITHM_VERSION,
    )
