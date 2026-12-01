"""URL routing for preferences app."""
from django.urls import path

from preferences import views

app_name = "preferences"

urlpatterns = [
    path("application/<int:application_id>/", views.manage_preferences_view, name="manage"),
    path("cycle/<int:cycle_id>/lock/", views.lock_cycle_preferences_view, name="lock_cycle"),
]
