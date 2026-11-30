"""Service helpers for immutable audit logging and role-scoped audit queries."""
from django.core.exceptions import PermissionDenied
from django.db.models import Q, QuerySet

from accounts.models import UserRole
from audit.models import AuditEntry


def log_audit_event(
    *,
    actor=None,
    action: str,
    entity_type: str,
    entity_id: str | int = "",
    change_summary: str,
    hostel_id: int | None = None,
    metadata: dict | None = None,
) -> AuditEntry:
    """Create an immutable audit entry."""
    return AuditEntry.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        actor_username=getattr(actor, "username", "") if actor else "",
        actor_role=getattr(actor, "role", "") if actor else "",
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id != "" and entity_id is not None else "",
        hostel_id=hostel_id,
        change_summary=change_summary,
        metadata=metadata or {},
    )


def get_audit_entries_for_user(user) -> QuerySet[AuditEntry]:
    """Return audit entries authorized for the user's role."""
    if not getattr(user, "is_authenticated", False):
        raise PermissionDenied("Authentication required to inspect audit history.")

    qs = AuditEntry.objects.select_related("actor").order_by("-timestamp", "-id")
    if user.role == UserRole.HOSTEL_ADMIN:
        return qs
    if user.role == UserRole.WARDEN:
        from inventory.permissions import get_assigned_hostel_ids

        assigned_hostel_ids = get_assigned_hostel_ids(user)
        return qs.filter(Q(actor=user) | Q(hostel_id__in=assigned_hostel_ids))
    raise PermissionDenied("Students are not authorized to view system audit logs.")
