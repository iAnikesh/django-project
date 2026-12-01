"""Django Admin registration for notifications."""
from django.contrib import admin

from notifications.models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("title", "recipient", "category", "is_read", "email_sent", "created_at")
    list_filter = ("category", "is_read", "email_sent")
    search_fields = ("title", "message", "recipient__username")
