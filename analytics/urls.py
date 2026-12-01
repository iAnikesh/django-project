"""URL routing for analytics app."""
from django.urls import path

from analytics import views

app_name = "analytics"

urlpatterns = [
    path("", views.analytics_dashboard_view, name="dashboard"),
]
