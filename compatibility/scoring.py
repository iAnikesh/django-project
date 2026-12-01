"""Normalized [0, 1] pairwise and room-group roommate compatibility scoring."""
from itertools import combinations

from applications.models import Application
from compatibility.encryption import decrypt_questionnaire

DIMENSIONS = (
    "sleep_schedule",
    "study_habits",
    "cleanliness",
    "noise_tolerance",
    "daily_routine",
)

MIN_SCORE = 1
MAX_SCORE = 5
MAX_DIFF = float(MAX_SCORE - MIN_SCORE)
NEUTRAL_COMPATIBILITY = 0.5


def get_decrypted_vector_if_consented(application: Application) -> dict[str, int] | None:
    """Return in-memory questionnaire vector only if consented response exists."""
    response = getattr(application, "compatibility_response", None)
    if response is None or not response.consent_given or not response.encrypted_payload:
        return None
    try:
        return decrypt_questionnaire(response.encrypted_payload)
    except Exception:
        return None


def compute_vector_compatibility(vec_a: dict[str, int] | None, vec_b: dict[str, int] | None) -> float:
    """Compute normalized compatibility score in [0.0, 1.0] between two vectors."""
    if not vec_a or not vec_b:
        return NEUTRAL_COMPATIBILITY

    total_sim = 0.0
    count = 0
    for dim in DIMENSIONS:
        if dim in vec_a and dim in vec_b:
            diff = abs(int(vec_a[dim]) - int(vec_b[dim]))
            sim = max(0.0, min(1.0, 1.0 - (diff / MAX_DIFF)))
            total_sim += sim
            count += 1
    if count == 0:
        return NEUTRAL_COMPATIBILITY
    return round(max(0.0, min(1.0, total_sim / count)), 4)


def compute_pairwise_compatibility(app_a: Application, app_b: Application) -> float:
    """Compute normalized [0.0, 1.0] pairwise compatibility between two applications."""
    vec_a = get_decrypted_vector_if_consented(app_a)
    vec_b = get_decrypted_vector_if_consented(app_b)
    return compute_vector_compatibility(vec_a, vec_b)


def compute_room_group_compatibility(
    candidate_app: Application,
    occupant_apps: list[Application],
) -> float:
    """Compute normalized [0.0, 1.0] room-group compatibility across candidate + occupants."""
    if not occupant_apps:
        return NEUTRAL_COMPATIBILITY

    group = [candidate_app, *occupant_apps]
    vectors = {app.pk: get_decrypted_vector_if_consented(app) for app in group}
    pair_scores = [
        compute_vector_compatibility(vectors[a.pk], vectors[b.pk])
        for a, b in combinations(group, 2)
    ]
    if not pair_scores:
        return NEUTRAL_COMPATIBILITY
    return round(max(0.0, min(1.0, sum(pair_scores) / len(pair_scores))), 4)
