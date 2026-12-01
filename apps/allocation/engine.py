"""Deterministic constraint-based hostel allocation engine."""
from dataclasses import dataclass, field
import random

from apps.accounts.models import Gender
from apps.allocation.scoring import score_candidate
from apps.applications.models import Application, ApplicationStatus
from apps.hostel.models import AllocationCycle, Bed, BedStatus, GenderRestriction, HostelType

ALGORITHM_VERSION = "1.0.0"


@dataclass
class AllocationState:
    """In-memory assignment tracking for enforcing hard constraints during allocation & overrides."""

    assigned_app_ids: set[int] = field(default_factory=set)
    assigned_bed_ids: set[int] = field(default_factory=set)
    room_occupants: dict[int, list[Application]] = field(default_factory=dict)
    quota_counts: dict[str, int] = field(default_factory=dict)
    quota_limits: dict[str, int] = field(default_factory=dict)
    existing_allocated_per_room: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class PlannedAssignment:
    application: Application
    bed: Bed
    score: float
    explanation: str


@dataclass(frozen=True)
class PlannedWaitlistItem:
    application: Application
    position: int
    notes: str


@dataclass(frozen=True)
class AllocationEngineOutput:
    assignments: list[PlannedAssignment]
    waitlist: list[PlannedWaitlistItem]
    algorithm_version: str


def check_hard_constraints(
    application: Application,
    bed: Bed,
    state: AllocationState,
    *,
    ignore_app_id: int | None = None,
    ignore_bed_id: int | None = None,
) -> tuple[bool, str]:
    """Enforce all 7 mandatory hard constraints for candidate assignment."""
    if application.status not in {ApplicationStatus.ELIGIBLE, ApplicationStatus.WAITLISTED, ApplicationStatus.ALLOCATED}:
        return False, "Application is not eligible."

    profile = getattr(application.student, "student_profile", None)
    if profile is None:
        return False, "Missing student profile."

    # 1 & 2. One student per bed and one bed per student in a draft
    if application.pk in state.assigned_app_ids and application.pk != ignore_app_id:
        return False, "Student already has a bed in this draft."
    if bed.pk in state.assigned_bed_ids and bed.pk != ignore_bed_id:
        return False, "Bed already assigned in this draft."

    # 3. Bed availability and active status
    room = bed.room
    hostel = room.floor.block.hostel
    if bed.status != BedStatus.AVAILABLE and bed.pk != ignore_bed_id:
        return False, f"Bed is {bed.status}, not AVAILABLE."
    if not room.is_active or not hostel.is_active:
        return False, "Room or hostel is inactive."

    # 4. Gender restrictions (hostel + room/block)
    if hostel.hostel_type == HostelType.BOYS and profile.gender != Gender.MALE:
        return False, f"{hostel.name} is Boys-only."
    if hostel.hostel_type == HostelType.GIRLS and profile.gender != Gender.FEMALE:
        return False, f"{hostel.name} is Girls-only."
    eff_gender = room.effective_gender_restriction
    if eff_gender == GenderRestriction.MALE and profile.gender != Gender.MALE:
        return False, f"Room {room.room_number} is Male-only."
    if eff_gender == GenderRestriction.FEMALE and profile.gender != Gender.FEMALE:
        return False, f"Room {room.room_number} is Female-only."

    # 5. Cycle quota caps
    if application.pk != ignore_app_id and profile.quota_category in state.quota_limits:
        limit = state.quota_limits[profile.quota_category]
        used = state.quota_counts.get(profile.quota_category, 0)
        if used >= limit:
            return False, f"Quota limit ({limit}) reached for {profile.quota_category}."

    # 6. Accessibility requirements
    if profile.requires_accessibility and not (bed.is_accessible or room.is_accessible):
        return False, "Requires accessible bed or room."

    # 7. Room capacity
    draft_occ = len(state.room_occupants.get(room.pk, []))
    existing_occ = state.existing_allocated_per_room.get(room.pk, 0)
    effective = draft_occ + existing_occ
    if application.pk == ignore_app_id and ignore_bed_id == bed.pk:
        effective = max(0, effective - 1)
    if effective >= room.capacity:
        return False, f"Room {room.room_number} capacity ({room.capacity}) full."

    return True, ""


def run_allocation_engine(
    *,
    cycle: AllocationCycle,
    eligible_applications: list[Application],
    candidate_beds: list[Bed],
    seed: int,
) -> AllocationEngineOutput:
    """Generate deterministic assignments and waiting-list entries without touching DB."""
    rng = random.Random(seed)
    existing_per_room: dict[int, int] = {}
    for rid in Bed.objects.filter(status=BedStatus.ALLOCATED).values_list("room_id", flat=True):
        existing_per_room[rid] = existing_per_room.get(rid, 0) + 1

    state = AllocationState(
        quota_limits={k: int(v) for k, v in (cycle.quota_limits or {}).items()},
        existing_allocated_per_room=existing_per_room,
    )

    ordered_apps = sorted(
        eligible_applications,
        key=lambda a: (0 if a.student.student_profile.requires_accessibility else 1, a.submitted_at, a.pk),
    )
    assignments: list[PlannedAssignment] = []
    waitlist: list[PlannedWaitlistItem] = []

    for app in ordered_apps:
        best_bed = None
        best_score_res = None
        best_key = None
        reasons: set[str] = set()

        for bed in candidate_beds:
            ok, reason = check_hard_constraints(app, bed, state)
            if not ok:
                reasons.add(reason)
                continue
            soft = score_candidate(
                application=app,
                bed=bed,
                room_occupants=state.room_occupants.get(bed.room_id, []),
                seed=seed,
            )
            key = (soft.score, rng.random())
            if best_key is None or key > best_key:
                best_key = key
                best_bed = bed
                best_score_res = soft

        if best_bed is not None and best_score_res is not None:
            state.assigned_app_ids.add(app.pk)
            state.assigned_bed_ids.add(best_bed.pk)
            state.room_occupants.setdefault(best_bed.room_id, []).append(app)
            q_cat = app.student.student_profile.quota_category
            state.quota_counts[q_cat] = state.quota_counts.get(q_cat, 0) + 1
            assignments.append(
                PlannedAssignment(
                    application=app,
                    bed=best_bed,
                    score=best_score_res.score,
                    explanation=best_score_res.explanation,
                )
            )
        else:
            pos = len(waitlist) + 1
            note = (
                "No available bed matched constraints."
                if not reasons
                else f"No valid bed ({'; '.join(sorted(reasons)[:2])})."
            )
            waitlist.append(PlannedWaitlistItem(application=app, position=pos, notes=note))

    return AllocationEngineOutput(
        assignments=assignments,
        waitlist=waitlist,
        algorithm_version=ALGORITHM_VERSION,
    )
