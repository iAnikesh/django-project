"""SQLite-persisted in-app notification model."""
from django.conf import settings
from django.db import models
from django.db.models import Q


class NotificationCategory(models.TextChoices):
    """Domain categories for user notifications."""

    SYSTEM = "SYSTEM", "System Announcement"
    APPLICATION = "APPLICATION", "Application"
    ELIGIBILITY = "ELIGIBILITY", "Eligibility"
    ALLOCATION = "ALLOCATION", "Allocation"
    PUBLICATION = "PUBLICATION", "Publication"
    WAITLIST = "WAITLIST", "Waiting List"


class Notification(models.Model):
    """In-app notification stored in SQLite and optionally paired with Django email."""

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_notifications",
    )
    title = models.CharField(max_length=160)
    message = models.TextField()
    category = models.CharField(
        max_length=24,
        choices=NotificationCategory.choices,
        default=NotificationCategory.SYSTEM,
        db_index=True,
    )
    related_url = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    email_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(category__in=NotificationCategory.values),
                name="notifications_valid_category",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.category}] {self.recipient.username}: {self.title}"
