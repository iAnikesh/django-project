"""Views for notification inbox and Admin announcement dispatch."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import hostel_admin_required
from apps.notifications.forms import AdminNotificationForm
from apps.notifications.models import Notification
from apps.notifications.services import (
    dispatch_admin_notification,
    mark_all_notifications_read,
    mark_notification_read,
)


@login_required
def inbox_view(request):
    unread_only = request.GET.get("unread") == "1"
    qs = Notification.objects.filter(recipient=request.user)
    if unread_only:
        qs = qs.filter(is_read=False)
    paginator = Paginator(qs, 20)
    return render(
        request,
        "notifications/inbox.html",
        {
            "page_obj": paginator.get_page(request.GET.get("page")),
            "unread_only": unread_only,
            "total_count": paginator.count,
        },
    )


@require_POST
@login_required
def mark_read_view(request, notification_id: int):
    notification = get_object_or_404(Notification, pk=notification_id)
    mark_notification_read(request.user, notification)
    return redirect("notifications:inbox")


@require_POST
@login_required
def mark_all_read_view(request):
    updated = mark_all_notifications_read(request.user)
    messages.success(request, f"Marked {updated} notification(s) as read.")
    return redirect("notifications:inbox")


@hostel_admin_required
def manage_notifications_view(request):
    form = AdminNotificationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            count = dispatch_admin_notification(
                actor=request.user,
                audience=form.cleaned_data["audience"],
                target_user=form.cleaned_data.get("target_user"),
                title=form.cleaned_data["title"],
                message=form.cleaned_data["message"],
                category=form.cleaned_data["category"],
                send_email=form.cleaned_data["send_email"],
            )
            messages.success(request, f"Dispatched notification to {count} user(s).")
            return redirect("notifications:manage")
        except ValidationError as exc:
            form.add_error(None, exc)

    recent = Notification.objects.select_related("recipient").all()[:25]
    return render(request, "notifications/manage.html", {"form": form, "recent": recent})
