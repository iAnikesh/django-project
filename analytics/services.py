"""Role-scoped SQLite occupancy, cycle funnel, and allocation analytics services."""
from django.core.exceptions import PermissionDenied
from django.db.models import Avg, Count, Q

from accounts.models import User, UserRole
from allocation.models import AllocationAssignment, AllocationDraft, DraftStatus
from applications.models import Application, ApplicationStatus, VerificationStatus
from cycles.models import AllocationCycle
from inventory.models import Bed, BedStatus, RoomType
from inventory.permissions import get_authorized_hostels
from preferences.models import HostelPreference
from review.models import Override
from waitlist.models import WaitlistEntry, WaitlistStatus


def get_analytics_summary(user: User) -> dict:
    """Compute real database analytics scoped strictly to Warden hostels or global Admin."""
    if not getattr(user, "is_authenticated", False) or user.role == UserRole.STUDENT:
        raise PermissionDenied("Students are not authorized to view hostel analytics reports.")

    authorized_hostels = get_authorized_hostels(user).order_by("name")
    hostel_ids = list(authorized_hostels.values_list("pk", flat=True))

    # Per-hostel occupancy breakdown
    hostel_rows = []
    totals = {"total": 0, "available": 0, "allocated": 0, "reserved": 0, "maintenance": 0}
    for hostel in authorized_hostels:
        agg = Bed.objects.filter(room__floor__block__hostel=hostel).aggregate(
            total=Count("id"),
            available=Count("id", filter=Q(status=BedStatus.AVAILABLE)),
            allocated=Count("id", filter=Q(status=BedStatus.ALLOCATED)),
            reserved=Count("id", filter=Q(status=BedStatus.RESERVED)),
            maintenance=Count("id", filter=Q(status=BedStatus.UNDER_MAINTENANCE)),
        )
        total = agg["total"] or 0
        allocated = agg["allocated"] or 0
        occupancy_pct = round((allocated / total) * 100, 1) if total > 0 else 0.0
        hostel_rows.append(
            {
                "hostel": hostel,
                "total": total,
                "available": agg["available"] or 0,
                "allocated": allocated,
                "reserved": agg["reserved"] or 0,
                "maintenance": agg["maintenance"] or 0,
                "occupancy_pct": occupancy_pct,
            }
        )
        for key in totals:
            totals[key] += agg[key] or 0

    overall_occupancy_pct = round((totals["allocated"] / totals["total"]) * 100, 1) if totals["total"] > 0 else 0.0

    # Room-type distribution across authorized hostels
    room_type_rows = []
    for rt_value, rt_label in RoomType.choices:
        agg = Bed.objects.filter(
            room__floor__block__hostel_id__in=hostel_ids,
            room__room_type=rt_value,
        ).aggregate(
            total=Count("id"),
            allocated=Count("id", filter=Q(status=BedStatus.ALLOCATED)),
            available=Count("id", filter=Q(status=BedStatus.AVAILABLE)),
        )
        if agg["total"]:
            room_type_rows.append(
                {
                    "label": rt_label,
                    "total": agg["total"],
                    "allocated": agg["allocated"] or 0,
                    "available": agg["available"] or 0,
                }
            )

    # Scoped assignment & override metrics
    scoped_assignments = AllocationAssignment.objects.filter(
        is_active=True,
        bed__room__floor__block__hostel_id__in=hostel_ids,
    )
    avg_score = scoped_assignments.aggregate(avg=Avg("total_score"))["avg"]
    override_count = Override.objects.filter(
        original_assignment__bed__room__floor__block__hostel_id__in=hostel_ids
    ).count()

    # Rank-1 hostel preference satisfaction across scoped assignments
    total_with_prefs = 0
    rank1_matches = 0
    for item in scoped_assignments.select_related("application__preference", "bed__room__floor__block"):
        pref = getattr(item.application, "preference", None)
        if pref:
            top = HostelPreference.objects.filter(preference=pref, rank=1).first()
            if top:
                total_with_prefs += 1
                if top.hostel_id == item.bed.room.floor.block.hostel_id:
                    rank1_matches += 1
    rank1_pct = round((rank1_matches / total_with_prefs) * 100, 1) if total_with_prefs > 0 else None

    admin_global = None
    if user.role == UserRole.HOSTEL_ADMIN:
        admin_global = {
            "total_cycles": AllocationCycle.objects.count(),
            "total_applications": Application.objects.count(),
            "verified_applications": Application.objects.filter(
                document_verification_status=VerificationStatus.VERIFIED
            ).count(),
            "eligible_applications": Application.objects.filter(status=ApplicationStatus.ELIGIBLE).count(),
            "ineligible_applications": Application.objects.filter(status=ApplicationStatus.INELIGIBLE).count(),
            "allocated_applications": Application.objects.filter(status=ApplicationStatus.ALLOCATED).count(),
            "active_waitlist": WaitlistEntry.objects.filter(status=WaitlistStatus.WAITING).count(),
            "published_drafts": AllocationDraft.objects.filter(status=DraftStatus.PUBLISHED).count(),
        }

    return {
        "is_admin": user.role == UserRole.HOSTEL_ADMIN,
        "hostel_rows": hostel_rows,
        "room_type_rows": room_type_rows,
        "totals": totals,
        "overall_occupancy_pct": overall_occupancy_pct,
        "scoped_assignment_count": scoped_assignments.count(),
        "avg_allocation_score": round(avg_score, 4) if avg_score is not None else None,
        "override_count": override_count,
        "rank1_satisfaction_pct": rank1_pct,
        "admin_global": admin_global,
    }
