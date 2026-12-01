"""URL routing for publication app."""
from django.urls import path

from publication import views

app_name = "publication"

urlpatterns = [
    path("drafts/<int:draft_id>/hostels/<int:hostel_id>/publish/", views.publish_hostel_draft_view, name="publish"),
    path("my-allocation/", views.student_allocation_results_view, name="student_results"),
]
