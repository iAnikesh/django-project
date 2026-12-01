"""Context processor providing unread notification badge count across templates."""
from apps.notifications.models import Notification


def unread_notifications(request):
    user = getattr(request, "user", None)
    if getattr(user, "is_authenticated", False):
        count = Notification.objects.filter(recipient=user, is_read=False).count()
    else:
        count = 0
    return {"unread_notifications_count": count}
