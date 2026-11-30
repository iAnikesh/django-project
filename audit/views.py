"""Thin views for inspecting audit logs."""
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from audit.services import get_audit_entries_for_user
from config.permissions import warden_or_admin_required


@warden_or_admin_required
def audit_list_view(request):
    """Display searchable, paginated audit history scoped to the user's role."""
    query = request.GET.get("q", "").strip()
    entries = get_audit_entries_for_user(request.user)
    if query:
        entries = entries.filter(
            Q(actor_username__icontains=query)
            | Q(action__icontains=query)
            | Q(entity_type__icontains=query)
            | Q(entity_id__icontains=query)
            | Q(change_summary__icontains=query)
        )

    paginator = Paginator(entries, 20)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "audit/audit_list.html",
        {
            "page_obj": page_obj,
            "query": query,
            "total_entries": paginator.count,
        },
    )
