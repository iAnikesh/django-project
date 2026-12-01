"""Read-only waiting list query services scoped by role."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q, QuerySet

from accounts.models import User, UserRole
from inventory.models import HostelType
from inventory.permissions import get_authorized_hostels
from waitlist.models import WaitlistEntry


def get_waitlist_entries_for_user(user: User) -> QuerySet[WaitlistEntry]:
    """Return ordered waiting-list entries scoped strictly by role."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        raise PermissionDenied("Authentication required.")

    qs = WaitlistEntry.objects.select_related(
        "cycle",
        "draft",
        "application__student__student_profile",
    ).order_by("cycle_id", "position", "id")

    if user.role == UserRole.HOSTEL_ADMIN:
        return qs
    if user.role == UserRole.STUDENT:
        return qs.filter(application__student=user)
    if user.role == UserRole.WARDEN:
        assigned_hostels = list(get_authorized_hostels(user))
        if not assigned_hostels:
            return qs.none()
        assigned_ids = [h.pk for h in assigned_hostels]
        allowed_genders: set[str] = set()
        for hostel in assigned_hostels:
            if hostel.hostel_type == HostelType.COED:
                allowed_genders.update({"MALE", "FEMALE", "OTHER"})
            elif hostel.hostel_type == HostelType.BOYS:
                allowed_genders.add("MALE")
            elif hostel.hostel_type == HostelType.GIRLS:
                allowed_genders.add("FEMALE")
        has_prefs = Q(application__preference__hostel_preferences__isnull=False)
        targets_assigned = Q(application__preference__hostel_preferences__hostel_id__in=assigned_ids)
        fallback = ~has_prefs & Q(application__student__student_profile__gender__in=allowed_genders)
        return qs.filter(targets_assigned | fallback).distinct()
    raise PermissionDenied("Unauthorized role.")
