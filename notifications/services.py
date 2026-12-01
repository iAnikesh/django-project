"""Synchronous notification dispatch (SQLite persistence + Django email)."""
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from accounts.models import User, UserRole
from accounts.services import get_system_settings
from audit.services import log_audit_event
from config.permissions import assert_hostel_admin
from notifications.models import Notification, NotificationCategory


def notify_user(
    *,
    recipient: User,
    title: str,
    message: str,
    category: str = NotificationCategory.SYSTEM,
    related_url: str = "",
    created_by: User | None = None,
    send_email: bool = True,
) -> Notification:
    """Create a SQLite Notification record and dispatch synchronous Django email if enabled."""
    email_sent = False
    if send_email and recipient.email:
        system_settings = get_system_settings()
        if system_settings.email_notifications_enabled:
            sent_count = send_mail(
                subject=f"[{system_settings.institution_name}] {title}",
                message=message,
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "hostel-office@university.edu"),
                recipient_list=[recipient.email],
                fail_silently=True,
            )
            email_sent = sent_count > 0

    return Notification.objects.create(
        recipient=recipient,
        created_by=created_by if getattr(created_by, "is_authenticated", False) else None,
        title=title[:160],
        message=message,
        category=category,
        related_url=related_url[:255],
        email_sent=email_sent,
    )


@transaction.atomic
def mark_notification_read(actor: User, notification: Notification) -> Notification:
    """Mark a single notification as read strictly by its recipient."""
    if not getattr(actor, "is_authenticated", False) or notification.recipient_id != actor.pk:
        raise PermissionDenied("You may only manage your own notifications.")
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at"])
    return notification


@transaction.atomic
def mark_all_notifications_read(actor: User) -> int:
    """Mark all unread notifications for the signed-in user as read."""
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Authentication required.")
    return Notification.objects.filter(recipient=actor, is_read=False).update(
        is_read=True,
        read_at=timezone.now(),
    )


@transaction.atomic
def send_admin_notification(
    *,
    actor: User,
    target_scope: str,
    title: str,
    message: str,
    category: str = NotificationCategory.SYSTEM,
    target_user: User | None = None,
    send_email: bool = True,
) -> int:
    """Broadcast or target a notification; strictly restricted to Hostel Admin."""
    assert_hostel_admin(actor)
    if target_scope == "SINGLE_USER":
        if target_user is None:
            raise ValidationError("Select a target user when sending a single-user notification.")
        recipients = [target_user]
    elif target_scope == "ALL_STUDENTS":
        recipients = list(User.objects.filter(role=UserRole.STUDENT, is_active=True))
    elif target_scope == "ALL_WARDENS":
        recipients = list(User.objects.filter(role=UserRole.WARDEN, is_active=True))
    elif target_scope == "ALL_USERS":
        recipients = list(User.objects.filter(is_active=True))
    else:
        raise ValidationError("Invalid notification target scope.")

    for recipient in recipients:
        notify_user(
            recipient=recipient,
            title=title,
            message=message,
            category=category,
            created_by=actor,
            send_email=send_email,
        )

    log_audit_event(
        actor=actor,
        action="NOTIFICATIONS_DISPATCHED",
        entity_type="Notification",
        entity_id="",
        change_summary=(
            f"Admin '{actor.username}' dispatched '{title}' to scope={target_scope} "
            f"({len(recipients)} recipient(s))."
        ),
    )
    return len(recipients)
