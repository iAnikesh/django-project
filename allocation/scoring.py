"""Normalized weighted soft-constraint scoring and explanation generation."""
from dataclasses import dataclass

from accounts.models import SystemSetting
from applications.models import Application
from compatibility.scoring import NEUTRAL_COMPATIBILITY, compute_room_group_compatibility
from inventory.models import Bed


@dataclass(frozen=True)
class SoftScoreResult:
    """Normalized [0.0, 1.0] soft-constraint score breakdown and human-readable explanation."""

    total_score: float
    breakdown: dict[str, float]
    explanation: str


def normalize_weights(settings_obj: SystemSetting) -> dict[str, float]:
    """Return normalized soft-constraint weights summing to 1.0."""
    raw = {
        "hostel": max(0.0, float(settings_obj.weight_hostel_preference)),
        "room_type": max(0.0, float(settings_obj.weight_room_type_preference)),
        "compatibility": max(0.0, float(settings_obj.weight_roommate_compatibility)),
        "cohort": max(0.0, float(settings_obj.weight_programme_cohort)),
    }
    total = sum(raw.values())
    if total <= 0.0:
        return {"hostel": 0.25, "room_type": 0.25, "compatibility": 0.25, "cohort": 0.25}
    return {k: v / total for k, v in raw.items()}


def _score_hostel_preference(application: Application, bed: Bed) -> tuple[float, str]:
    pref = getattr(application, "preference", None)
    if pref is None:
        return 0.5, "No hostel preference submitted (neutral 0.50)"
    ranked = list(pref.hostel_preferences.order_by("rank"))
    if not ranked:
        return 0.5, "No hostel preference ranked (neutral 0.50)"
    hostel_id = bed.room.floor.block.hostel_id
    total = len(ranked)
    for item in ranked:
        if item.hostel_id == hostel_id:
            score = round((total - item.rank + 1) / total, 4)
            return score, f"Hostel preference rank #{item.rank} of {total} ({score:.2f})"
    return 0.0, "Hostel not in ranked choices (0.00)"


def _score_room_type_preference(application: Application, bed: Bed) -> tuple[float, str]:
    pref = getattr(application, "preference", None)
    if pref is None or not pref.ranked_room_types:
        return 0.5, "No room-type preference submitted (neutral 0.50)"
    ranked = list(pref.ranked_room_types)
    room_type = bed.room.room_type
    total = len(ranked)
    for idx, rt in enumerate(ranked, start=1):
        if rt == room_type:
            score = round((total - idx + 1) / total, 4)
            return score, f"Room type {room_type} rank #{idx} of {total} ({score:.2f})"
    return 0.0, f"Room type {room_type} not in ranked choices (0.00)"


def _score_roommate_compatibility(
    application: Application,
    room_occupants: list[Application],
) -> tuple[float, str]:
    if not room_occupants:
        return NEUTRAL_COMPATIBILITY, "First occupant in room (neutral compatibility 0.50)"

    group_score = compute_room_group_compatibility(application, room_occupants)

    # Check explicit roommate preferences (mutual or one-way)
    pref = getattr(application, "preference", None)
    requested_ids = (
        {rp.preferred_student_id for rp in pref.roommate_preferences.all()} if pref else set()
    )
    occupant_user_ids = {occ.student_id for occ in room_occupants}
    mutual_match = False
    one_way_match = bool(requested_ids & occupant_user_ids)
    for occ in room_occupants:
        occ_pref = getattr(occ, "preference", None)
        if occ_pref:
            occ_reqs = {rp.preferred_student_id for rp in occ_pref.roommate_preferences.all()}
            if application.student_id in occ_reqs and occ.student_id in requested_ids:
                mutual_match = True
                break
            if application.student_id in occ_reqs:
                one_way_match = True

    if mutual_match:
        blended = round(min(1.0, 0.65 * group_score + 0.35 * 1.0), 4)
        return blended, f"Mutual roommate preference + group compatibility ({blended:.2f})"
    if one_way_match:
        blended = round(min(1.0, 0.75 * group_score + 0.25 * 0.8), 4)
        return blended, f"Requested roommate match + group compatibility ({blended:.2f})"
    return group_score, f"Room-group compatibility ({group_score:.2f})"


def _score_programme_cohort(
    application: Application,
    room_occupants: list[Application],
    floor_occupants: list[Application],
) -> tuple[float, str]:
    programme = application.student.student_profile.programme.strip().lower()
    if room_occupants:
        matches = sum(
            1 for occ in room_occupants if occ.student.student_profile.programme.strip().lower() == programme
        )
        score = round(matches / len(room_occupants), 4)
        return score, f"Room programme cohort match {matches}/{len(room_occupants)} ({score:.2f})"
    if floor_occupants:
        matches = sum(
            1 for occ in floor_occupants if occ.student.student_profile.programme.strip().lower() == programme
        )
        score = round(0.5 + 0.5 * (matches / len(floor_occupants)), 4)
        return score, f"Floor programme proximity {matches}/{len(floor_occupants)} ({score:.2f})"
    return 0.5, "No existing cohort neighbors yet (neutral 0.50)"


def score_candidate_assignment(
    *,
    application: Application,
    bed: Bed,
    room_occupants: list[Application],
    floor_occupants: list[Application],
    weights: dict[str, float],
    seed: int,
) -> SoftScoreResult:
    """Compute normalized weighted soft-constraint score and human-readable explanation."""
    h_score, h_note = _score_hostel_preference(application, bed)
    rt_score, rt_note = _score_room_type_preference(application, bed)
    c_score, c_note = _score_roommate_compatibility(application, room_occupants)
    p_score, p_note = _score_programme_cohort(application, room_occupants, floor_occupants)

    total = round(
        weights["hostel"] * h_score
        + weights["room_type"] * rt_score
        + weights["compatibility"] * c_score
        + weights["cohort"] * p_score,
        4,
    )
    breakdown = {
        "hostel_preference": h_score,
        "room_type_preference": rt_score,
        "roommate_compatibility": c_score,
        "programme_cohort": p_score,
        "weights": weights,
    }
    hostel = bed.room.floor.block.hostel
    explanation = (
        f"Assigned to {hostel.name} ({hostel.code}), Block {bed.room.floor.block.name}, "
        f"Room {bed.room.room_number} Bed {bed.bed_number}. "
        f"{h_note}; {rt_note}; {c_note}; {p_note}. "
        f"Weighted score={total:.4f} (seed={seed})."
    )
    return SoftScoreResult(total_score=total, breakdown=breakdown, explanation=explanation)
