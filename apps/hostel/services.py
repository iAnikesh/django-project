"""Shared authorization scoping helpers and occupancy summaries for hostels."""
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q

from apps.accounts.models import Gender, UserRole
from apps.hostel.models import Bed, BedStatus, CycleStatus, Hostel, HostelType, AllocationCycle, WardenAssignment


def get_assigned_hostel_ids(user) -> set[int]:
    """Return hostel IDs accessible to Hostel Admin (all) or active assigned Warden."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return set()
    if user.role == UserRole.HOSTEL_ADMIN:
        return set(Hostel.objects.values_list("pk", flat=True))
    if user.role == UserRole.WARDEN:
        return set(WardenAssignment.objects.filter(warden=user, is_active=True).values_list("hostel_id", flat=True))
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
    raise PermissionDenied("Students are not authorized to access hostel administration.")


def assert_can_access_hostel(user, hostel: Hostel) -> None:
    """Enforce Hostel Admin or active assigned Warden authorization for a hostel."""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        raise PermissionDenied("Authentication required.")
    if user.role == UserRole.HOSTEL_ADMIN:
        return
    if user.role == UserRole.WARDEN:
        if WardenAssignment.objects.filter(warden=user, hostel=hostel, is_active=True).exists():
            return
    raise PermissionDenied("You are not authorized to access this hostel.")


def get_allowed_genders_for_hostels(hostels) -> set[str]:
    """Derive student genders matched by a collection of hostels (shared across apps)."""
    genders: set[str] = set()
    for hostel in hostels:
        if hostel.hostel_type == HostelType.COED:
            genders.update({Gender.MALE, Gender.FEMALE, Gender.OTHER})
        elif hostel.hostel_type == HostelType.BOYS:
            genders.add(Gender.MALE)
        elif hostel.hostel_type == HostelType.GIRLS:
            genders.add(Gender.FEMALE)
    return genders


def get_visible_cycles_for_user(user):
    """Return allocation cycles visible to the signed-in role."""
    qs = AllocationCycle.objects.order_by("-opening_date", "-id")
    if user.role == UserRole.HOSTEL_ADMIN:
        return qs
    if user.role == UserRole.WARDEN:
        return qs.exclude(status=CycleStatus.DRAFT)
    return qs.filter(status__in=[CycleStatus.OPEN, CycleStatus.CLOSED, CycleStatus.ALLOCATED, CycleStatus.PUBLISHED])


def get_hostel_occupancy_summary(hostels_qs) -> list[dict]:
    """Compute bed occupancy counts and percentages for dashboard/inventory display."""
    rows = []
    for hostel in hostels_qs.order_by("name"):
        agg = Bed.objects.filter(room__floor__block__hostel=hostel).aggregate(
            total=Count("id"),
            available=Count("id", filter=Q(status=BedStatus.AVAILABLE)),
            allocated=Count("id", filter=Q(status=BedStatus.ALLOCATED)),
            maintenance=Count("id", filter=Q(status=BedStatus.MAINTENANCE)),
        )
        total = agg["total"] or 0
        allocated = agg["allocated"] or 0
        pct = round((allocated / total) * 100, 1) if total > 0 else 0.0
        rows.append(
            {
                "hostel": hostel,
                "total": total,
                "available": agg["available"] or 0,
                "allocated": allocated,
                "maintenance": agg["maintenance"] or 0,
                "occupancy_pct": pct,
            }
        )
    return rows
