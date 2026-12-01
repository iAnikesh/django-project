"""SQLite in-app notification model."""
from django.conf import settings
from django.db import models
from django.db.models import Q


class NotificationCategory(models.TextChoices):
    SYSTEM = "SYSTEM", "System"
    APPLICATION = "APPLICATION", "Application"
    ALLOCATION = "ALLOCATION", "Allocation"
    PUBLICATION = "PUBLICATION", "Publication"
    WAITLIST = "WAITLIST", "Waiting List"


class Notification(models.Model):
    """In-app notification persisted in SQLite and optionally mailed via Django email."""

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    title = models.CharField(max_length=160)
    message = models.TextField()
    category = models.CharField(
        max_length=20, choices=NotificationCategory.choices, default=NotificationCategory.SYSTEM, db_index=True
    )
    related_url = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    email_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(category__in=NotificationCategory.values),
                name="notif_valid_category",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.category}] {self.recipient.username}: {self.title}"
