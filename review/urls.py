"""URL routing for review app."""
from django.urls import path

from review import views

app_name = "review"

urlpatterns = [
    path("drafts/<int:draft_id>/start/", views.start_review_view, name="start_review"),
    path("assignments/<int:assignment_id>/reassign/", views.reassign_assignment_view, name="reassign"),
    path("drafts/<int:draft_id>/hostels/<int:hostel_id>/approve/", views.approve_hostel_draft_view, name="approve"),
]
