"""Hard constraint validators for the hostel allocation engine and overrides."""
from dataclasses import dataclass, field

from accounts.models import Gender
from applications.models import Application, ApplicationStatus
from inventory.models import Bed, BedStatus, GenderRestriction, HostelType


@dataclass
class AllocationState:
    """In-memory state tracking current draft assignments for hard-constraint checks."""

    assigned_app_ids: set[int] = field(default_factory=set)
    assigned_bed_ids: set[int] = field(default_factory=set)
    room_occupants: dict[int, list[Application]] = field(default_factory=dict)
    floor_occupants: dict[int, list[Application]] = field(default_factory=dict)
    quota_counts: dict[str, int] = field(default_factory=dict)
    quota_limits: dict[str, int] = field(default_factory=dict)
    existing_allocated_per_room: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class HardConstraintCheck:
    """Outcome of checking all 7 hard constraints for a candidate (application, bed)."""

    satisfied: bool
    reason: str = ""


def is_gender_compatible_with_bed(student_gender: str, bed: Bed) -> tuple[bool, str]:
    """Check Hostel, Block, and effective Room gender restrictions."""
    room = bed.room
    block = room.floor.block
    hostel = block.hostel

    if hostel.hostel_type == HostelType.BOYS and student_gender != Gender.MALE:
        return False, f"Hostel '{hostel.name}' is restricted to male students."
    if hostel.hostel_type == HostelType.GIRLS and student_gender != Gender.FEMALE:
        return False, f"Hostel '{hostel.name}' is restricted to female students."

    effective_gender = room.effective_gender_restriction
    if effective_gender == GenderRestriction.MALE and student_gender != Gender.MALE:
        return False, f"Room {room.room_number} is restricted to male students."
    if effective_gender == GenderRestriction.FEMALE and student_gender != Gender.FEMALE:
        return False, f"Room {room.room_number} is restricted to female students."

    return True, ""


def check_hard_constraints(
    application: Application,
    bed: Bed,
    state: AllocationState,
    *,
    ignore_app_id: int | None = None,
    ignore_bed_id: int | None = None,
) -> HardConstraintCheck:
    """Enforce all 7 mandatory hard constraints for assigning an Application to a Bed."""
    # Pre-check eligibility status
    if application.status not in {ApplicationStatus.ELIGIBLE, ApplicationStatus.WAITLISTED, ApplicationStatus.ALLOCATED}:
        return HardConstraintCheck(False, "Only eligible applications can be allocated.")

    profile = getattr(application.student, "student_profile", None)
    if profile is None:
        return HardConstraintCheck(False, "Student profile is missing.")

    # 1. One student cannot receive multiple beds in a draft
    if application.pk in state.assigned_app_ids and application.pk != ignore_app_id:
        return HardConstraintCheck(False, "Student already has a bed assigned in this draft.")

    # 2. One bed cannot be assigned to multiple students
    if bed.pk in state.assigned_bed_ids and bed.pk != ignore_bed_id:
        return HardConstraintCheck(False, "Bed is already assigned to another student in this draft.")

    # 6. Only available beds in active rooms/hostels can be assigned
    room = bed.room
    hostel = room.floor.block.hostel
    if bed.status != BedStatus.AVAILABLE and bed.pk != ignore_bed_id:
        return HardConstraintCheck(False, f"Bed status is '{bed.status}', not AVAILABLE.")
    if not room.is_active or not hostel.is_active:
        return HardConstraintCheck(False, "Bed belongs to an inactive room or hostel.")

    # 3. Gender restrictions must be respected
    gender_ok, gender_reason = is_gender_compatible_with_bed(profile.gender, bed)
    if not gender_ok:
        return HardConstraintCheck(False, gender_reason)

    # 4. Quota limits cannot be exceeded (only when current student is not already counted)
    if application.pk != ignore_app_id and profile.quota_category in state.quota_limits:
        limit = state.quota_limits[profile.quota_category]
        used = state.quota_counts.get(profile.quota_category, 0)
        if used >= limit:
            return HardConstraintCheck(
                False,
                f"Quota limit ({limit}) reached for category '{profile.quota_category}'.",
            )

    # 5. Accessibility requirements must be satisfied
    if profile.requires_accessibility and not (bed.is_accessible or room.is_accessible):
        return HardConstraintCheck(False, "Student requires an accessible room or bed.")

    # 7. Room capacity cannot be exceeded
    current_draft_occupants = len(state.room_occupants.get(room.pk, []))
    existing_allocated = state.existing_allocated_per_room.get(room.pk, 0)
    effective_occupied = current_draft_occupants + existing_allocated
    if application.pk == ignore_app_id and bed.room_id == room.pk and ignore_bed_id == bed.pk:
        effective_occupied = max(0, effective_occupied - 1)
    if effective_occupied >= room.capacity:
        return HardConstraintCheck(False, f"Room {room.room_number} capacity ({room.capacity}) reached.")

    return HardConstraintCheck(True, "")
