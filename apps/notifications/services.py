"""Synchronous SQLite + Django email notification services."""
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.db import transaction

from apps.accounts.models import User, UserRole
from apps.accounts.permissions import assert_hostel_admin
from apps.notifications.models import Notification, NotificationCategory


def notify_user(
    *,
    recipient: User,
    title: str,
    message: str,
    category: str = NotificationCategory.SYSTEM,
    related_url: str = "",
    send_email: bool = True,
) -> Notification:
    """Create a SQLite Notification row and synchronously dispatch Django email if requested."""
    email_sent = False
    if send_email and recipient.email:
        sent = send_mail(
            subject=f"[HostelMS] {title}",
            message=message,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "hostel-office@university.edu"),
            recipient_list=[recipient.email],
            fail_silently=True,
        )
        email_sent = sent > 0

    return Notification.objects.create(
        recipient=recipient,
        title=title[:160],
        message=message,
        category=category,
        related_url=related_url[:255],
        email_sent=email_sent,
    )


@transaction.atomic
def mark_notification_read(actor: User, notification: Notification) -> Notification:
    if notification.recipient_id != actor.pk:
        raise PermissionDenied("Students and staff can only mark their own notifications read.")
    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=["is_read"])
    return notification


@transaction.atomic
def mark_all_notifications_read(actor: User) -> int:
    return Notification.objects.filter(recipient=actor, is_read=False).update(is_read=True)


@transaction.atomic
def dispatch_admin_notification(
    *,
    actor: User,
    audience: str,
    title: str,
    message: str,
    category: str = NotificationCategory.SYSTEM,
    target_user: User | None = None,
    send_email: bool = True,
) -> int:
    assert_hostel_admin(actor)
    if audience == "SINGLE":
        if target_user is None:
            raise ValidationError("Choose a user when audience is Single User.")
        recipients = [target_user]
    elif audience == "STUDENTS":
        recipients = list(User.objects.filter(role=UserRole.STUDENT, is_active=True))
    elif audience == "WARDENS":
        recipients = list(User.objects.filter(role=UserRole.WARDEN, is_active=True))
    elif audience == "ALL":
        recipients = list(User.objects.filter(is_active=True))
    else:
        raise ValidationError("Invalid notification audience.")

    for user in recipients:
        notify_user(
            recipient=user,
            title=title,
            message=message,
            category=category,
            send_email=send_email,
        )
    return len(recipients)
