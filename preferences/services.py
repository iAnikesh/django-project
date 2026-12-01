"""Synchronous business services for student ranked preferences and cycle locking."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import Gender, User, UserRole
from accounts.services import get_system_settings
from applications.models import Application, ApplicationStatus
from audit.services import log_audit_event
from config.permissions import assert_hostel_admin
from cycles.models import AllocationCycle
from inventory.models import Hostel, HostelType, RoomType
from preferences.models import HostelPreference, Preference, RoommatePreference


def _hostel_compatible_with_gender(hostel: Hostel, student_gender: str) -> bool:
    if hostel.hostel_type == HostelType.COED:
        return True
    if hostel.hostel_type == HostelType.BOYS:
        return student_gender == Gender.MALE
    if hostel.hostel_type == HostelType.GIRLS:
        return student_gender == Gender.FEMALE
    return False


def assert_preferences_editable(application: Application) -> None:
    """Ensure preferences are neither locked nor edited after cycle close."""
    pref = getattr(application, "preference", None)
    if pref and pref.is_locked:
        raise ValidationError("Preferences are locked and can no longer be modified.")
    if not application.cycle.is_accepting_applications():
        raise ValidationError("Preferences are locked because the allocation cycle window is closed.")
    if application.status in {ApplicationStatus.ALLOCATED, ApplicationStatus.WITHDRAWN}:
        raise ValidationError("Preferences cannot be modified for an allocated or withdrawn application.")


@transaction.atomic
def save_application_preferences(
    *,
    actor: User,
    application: Application,
    ranked_hostel_ids: list[int],
    ranked_room_types: list[str],
    ranked_roommate_usernames_or_ids: list[str],
) -> Preference:
    """Persist ranked hostel, room-type, and optional roommate preferences for owning student."""
    if not getattr(actor, "is_authenticated", False) or actor.pk != application.student_id:
        raise PermissionDenied("Only the owning student may modify these preferences.")

    assert_preferences_editable(application)
    max_prefs = get_system_settings().max_hostel_preferences
    student_profile = application.student.student_profile

    # Validate ranked hostels
    clean_hostel_ids: list[int] = []
    for hid in ranked_hostel_ids:
        if hid and hid not in clean_hostel_ids:
            clean_hostel_ids.append(int(hid))
    if len(clean_hostel_ids) > max_prefs:
        raise ValidationError(f"You may rank at most {max_prefs} hostel(s).")

    hostels_by_id = {h.pk: h for h in Hostel.objects.filter(pk__in=clean_hostel_ids, is_active=True)}
    for hid in clean_hostel_ids:
        hostel = hostels_by_id.get(hid)
        if hostel is None:
            raise ValidationError("Selected hostel is invalid or inactive.")
        if not _hostel_compatible_with_gender(hostel, student_profile.gender):
            raise ValidationError(
                f"Hostel '{hostel.name}' ({hostel.get_hostel_type_display()}) is incompatible with your gender profile."
            )

    # Validate ranked room types
    clean_room_types: list[str] = []
    valid_room_types = set(RoomType.values)
    for rt in ranked_room_types:
        if rt:
            if rt not in valid_room_types:
                raise ValidationError(f"Invalid room type '{rt}'.")
            if rt not in clean_room_types:
                clean_room_types.append(rt)

    # Validate optional roommate preferences
    clean_roommates: list[User] = []
    seen_roommate_ids: set[int] = set()
    for identifier in ranked_roommate_usernames_or_ids:
        token = (identifier or "").strip()
        if not token:
            continue
        candidate = (
            User.objects.filter(role=UserRole.STUDENT, is_active=True)
            .filter(username__iexact=token)
            .first()
        )
        if candidate is None:
            candidate = (
                User.objects.filter(
                    role=UserRole.STUDENT,
                    is_active=True,
                    student_profile__student_id__iexact=token,
                ).first()
            )
        if candidate is None:
            raise ValidationError(f"Preferred roommate '{token}' was not found among active students.")
        if candidate.pk == actor.pk:
            raise ValidationError("You cannot list yourself as a preferred roommate.")
        if candidate.pk not in seen_roommate_ids:
            seen_roommate_ids.add(candidate.pk)
            clean_roommates.append(candidate)

    pref, _ = Preference.objects.get_or_create(application=application)
    pref.ranked_room_types = clean_room_types
    pref.full_clean()
    pref.save()

    pref.hostel_preferences.all().delete()
    for idx, hid in enumerate(clean_hostel_ids, start=1):
        HostelPreference.objects.create(preference=pref, hostel_id=hid, rank=idx)

    pref.roommate_preferences.all().delete()
    for idx, roommate_user in enumerate(clean_roommates, start=1):
        rm_pref = RoommatePreference(preference=pref, preferred_student=roommate_user, rank=idx)
        rm_pref.full_clean()
        rm_pref.save()

    log_audit_event(
        actor=actor,
        action="PREFERENCES_SAVED",
        entity_type="Preference",
        entity_id=pref.pk,
        change_summary=(
            f"Student '{actor.username}' saved preferences for App #{application.pk} "
            f"({len(clean_hostel_ids)} hostel(s), {len(clean_room_types)} room type(s), "
            f"{len(clean_roommates)} roommate preference(s))."
        ),
    )
    return pref


@transaction.atomic
def lock_preferences_for_cycle(actor: User, cycle: AllocationCycle, *, system_triggered: bool = False) -> int:
    """Lock all application preferences in a cycle after close; Hostel Admin or cycle-close hook."""
    if not system_triggered:
        assert_hostel_admin(actor)

    apps = Application.objects.filter(cycle=cycle)
    now = timezone.now()
    for app in apps:
        Preference.objects.get_or_create(application=app)

    locked_count = Preference.objects.filter(application__cycle=cycle, is_locked=False).update(
        is_locked=True,
        locked_at=now,
    )
    if locked_count:
        log_audit_event(
            actor=actor,
            action="CYCLE_PREFERENCES_LOCKED",
            entity_type="AllocationCycle",
            entity_id=cycle.pk,
            change_summary=f"Locked {locked_count} preference record(s) for closed cycle '{cycle.name}'.",
        )
    return locked_count
