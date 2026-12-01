"""URL routing for notifications app."""
from django.urls import path

from notifications import views

app_name = "notifications"

urlpatterns = [
    path("", views.inbox_view, name="inbox"),
    path("<int:notification_id>/read/", views.mark_read_view, name="mark_read"),
    path("read-all/", views.mark_all_read_view, name="mark_all_read"),
    path("manage/", views.manage_notifications_view, name="manage"),
]
