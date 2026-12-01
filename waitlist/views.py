"""Thin views for viewing ordered waiting lists scoped by role."""
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from waitlist.models import WaitlistStatus
from waitlist.services import get_waitlist_entries_for_user


@login_required
def waitlist_list_view(request):
    """Display ordered waiting-list entries and student waiting-list positions."""
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip()

    entries = get_waitlist_entries_for_user(request.user)
    if query:
        entries = entries.filter(
            Q(application__student__username__icontains=query)
            | Q(application__student__student_profile__student_id__icontains=query)
            | Q(cycle__name__icontains=query)
        )
    if status_filter in WaitlistStatus.values:
        entries = entries.filter(status=status_filter)

    paginator = Paginator(entries, 20)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "waitlist/waitlist_list.html",
        {
            "page_obj": page_obj,
            "query": query,
            "status_filter": status_filter,
            "status_choices": WaitlistStatus.choices,
            "total_entries": paginator.count,
        },
    )
