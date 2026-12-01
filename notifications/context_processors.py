"""Template context processor providing unread notification badge count."""
from notifications.models import Notification


def unread_notifications(request):
    """Inject unread notification count for authenticated users."""
    user = getattr(request, "user", None)
    if getattr(user, "is_authenticated", False):
        count = Notification.objects.filter(recipient=user, is_read=False).count()
    else:
        count = 0
    return {"unread_notifications_count": count}
