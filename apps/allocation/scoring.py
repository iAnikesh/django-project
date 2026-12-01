"""Normalized weighted soft-constraint scoring for allocation candidates."""
from dataclasses import dataclass

from django.conf import settings

from apps.applications.models import Application
from apps.applications.services import NEUTRAL_COMPATIBILITY, compute_room_compatibility
from apps.hostel.models import Bed


@dataclass(frozen=True)
class SoftScoreResult:
    score: float
    explanation: str


def _score_hostel_preference(application: Application, bed: Bed) -> tuple[float, str]:
    pref = getattr(application, "preference", None)
    if pref is None:
        return 0.5, "no hostel preference (0.50)"
    ranked = pref.ranked_hostel_ids()
    if not ranked:
        return 0.5, "no hostel preference (0.50)"
    hostel_id = bed.room.floor.block.hostel_id
    total = len(ranked)
    for idx, hid in enumerate(ranked, start=1):
        if hid == hostel_id:
            score = round((total - idx + 1) / total, 4)
            return score, f"hostel choice #{idx} ({score:.2f})"
    return 0.0, "hostel not in top choices (0.00)"


def _score_room_preference(application: Application, bed: Bed) -> tuple[float, str]:
    pref = getattr(application, "preference", None)
    if pref is None or (not pref.preferred_room_type and not pref.secondary_room_type):
        return 0.5, "no room-type preference (0.50)"
    rt = bed.room.room_type
    if pref.preferred_room_type == rt:
        return 1.0, f"preferred room type {rt} (1.00)"
    if pref.secondary_room_type == rt:
        return 0.6, f"alternative room type {rt} (0.60)"
    return 0.0, f"room type {rt} unmatched (0.00)"


def _score_roommate(application: Application, room_occupants: list[Application]) -> tuple[float, str]:
    if not room_occupants:
        return NEUTRAL_COMPATIBILITY, "first occupant (0.50)"
    compat = compute_room_compatibility(application, room_occupants)
    pref = getattr(application, "preference", None)
    wanted_id = pref.preferred_roommate_id if pref else None
    occupant_ids = {occ.student_id for occ in room_occupants}
    if wanted_id and wanted_id in occupant_ids:
        blended = round(min(1.0, 0.7 * compat + 0.3 * 1.0), 4)
        return blended, f"requested roommate match + compatibility ({blended:.2f})"
    return compat, f"roommate compatibility ({compat:.2f})"


def score_candidate(
    *,
    application: Application,
    bed: Bed,
    room_occupants: list[Application],
    seed: int,
) -> SoftScoreResult:
    """Compute normalized weighted soft score in [0.0, 1.0] with explanation."""
    weights = getattr(
        settings,
        "ALLOCATION_WEIGHTS",
        {"hostel_preference": 0.45, "room_preference": 0.30, "roommate_compatibility": 0.25},
    )
    h_score, h_note = _score_hostel_preference(application, bed)
    r_score, r_note = _score_room_preference(application, bed)
    c_score, c_note = _score_roommate(application, room_occupants)

    total = round(
        weights["hostel_preference"] * h_score
        + weights["room_preference"] * r_score
        + weights["roommate_compatibility"] * c_score,
        4,
    )
    hostel = bed.room.floor.block.hostel
    explanation = (
        f"{hostel.code} Block {bed.room.floor.block.name} Room {bed.room.room_number} Bed {bed.bed_number}: "
        f"{h_note}, {r_note}, {c_note}. Score={total:.4f} (seed={seed})."
    )
    return SoftScoreResult(score=total, explanation=explanation)
