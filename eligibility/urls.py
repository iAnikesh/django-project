"""URL routing for eligibility app."""
from django.urls import path

from eligibility import views

app_name = "eligibility"

urlpatterns = [
    path("application/<int:application_id>/evaluate/", views.evaluate_application_view, name="evaluate_application"),
    path("cycle/<int:cycle_id>/evaluate/", views.evaluate_cycle_view, name="evaluate_cycle"),
]
