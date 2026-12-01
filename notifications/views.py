"""Thin views for user notification inbox and Admin notification dispatch."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from config.permissions import hostel_admin_required
from notifications.forms import AdminNotificationForm
from notifications.models import Notification
from notifications.services import (
    mark_all_notifications_read,
    mark_notification_read,
    send_admin_notification,
)


@login_required
def inbox_view(request):
    """Display personal notifications stored in SQLite for the signed-in user."""
    unread_only = request.GET.get("unread") == "1"
    qs = Notification.objects.filter(recipient=request.user).order_by("-created_at", "-id")
    if unread_only:
        qs = qs.filter(is_read=False)

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "notifications/inbox.html",
        {
            "page_obj": page_obj,
            "unread_only": unread_only,
            "total_count": paginator.count,
        },
    )


@require_POST
@login_required
def mark_read_view(request, notification_id: int):
    """Mark one notification read for its owning recipient."""
    notification = get_object_or_404(Notification, pk=notification_id)
    mark_notification_read(request.user, notification)
    return redirect("notifications:inbox")


@require_POST
@login_required
def mark_all_read_view(request):
    """Mark all notifications read for the signed-in user."""
    updated = mark_all_notifications_read(request.user)
    messages.success(request, f"Marked {updated} notification(s) as read.")
    return redirect("notifications:inbox")


@hostel_admin_required
def manage_notifications_view(request):
    """Send notifications and inspect recent dispatched messages (Hostel Admin only)."""
    form = AdminNotificationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            count = send_admin_notification(
                actor=request.user,
                target_scope=form.cleaned_data["target_scope"],
                target_user=form.cleaned_data.get("target_user"),
                title=form.cleaned_data["title"],
                message=form.cleaned_data["message"],
                category=form.cleaned_data["category"],
                send_email=form.cleaned_data["send_email"],
            )
            messages.success(request, f"Sent notification to {count} user(s).")
            return redirect("notifications:manage")
        except ValidationError as exc:
            form.add_error(None, exc)

    recent_sent = Notification.objects.select_related("recipient", "created_by").order_by("-created_at", "-id")[:25]
    return render(
        request,
        "notifications/manage.html",
        {"form": form, "recent_sent": recent_sent},
    )
