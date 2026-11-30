"""Object-level and role-scoped inventory authorization helpers."""
from django.core.exceptions import PermissionDenied

from accounts.models import UserRole
from inventory.models import Hostel, WardenAssignment


def get_assigned_hostel_ids(user) -> set[int]:
    """Return the set of hostel IDs the user is authorized to govern."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return set()
    if user.role == UserRole.HOSTEL_ADMIN:
        return set(Hostel.objects.values_list("pk", flat=True))
    if user.role == UserRole.WARDEN:
        return set(
            WardenAssignment.objects.filter(warden=user, is_active=True).values_list("hostel_id", flat=True)
        )
    return set()


def get_authorized_hostels(user):
    """Return Hostel queryset authorized for Hostel Admin or assigned Warden."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        raise PermissionDenied("Authentication required.")
    if user.role == UserRole.HOSTEL_ADMIN:
        return Hostel.objects.all()
    if user.role == UserRole.WARDEN:
        return Hostel.objects.filter(
            warden_assignments__warden=user,
            warden_assignments__is_active=True,
        ).distinct()
    raise PermissionDenied("Students are not authorized to access hostel inventory administration.")


def assert_can_access_hostel(user, hostel: Hostel) -> None:
    """Enforce Hostel Admin or active assigned Warden permission for a specific hostel."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        raise PermissionDenied("Authentication required.")
    if user.role == UserRole.HOSTEL_ADMIN:
        return
    if user.role == UserRole.WARDEN:
        assigned = WardenAssignment.objects.filter(warden=user, hostel=hostel, is_active=True).exists()
        if assigned:
            return
    raise PermissionDenied("You are not authorized to access or modify this hostel's inventory.")
