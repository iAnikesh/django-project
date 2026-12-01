"""URL routing for allocation runs, drafts, review, waitlist, PDF letters, and audit log."""
from django.urls import path

from apps.allocation import views

app_name = "allocation"

urlpatterns = [
    path("runs/", views.run_list_view, name="run_list"),
    path("drafts/", views.draft_list_view, name="draft_list"),
    path("drafts/<int:draft_id>/", views.draft_detail_view, name="draft_detail"),
    path("drafts/<int:draft_id>/start-review/", views.start_review_view, name="start_review"),
    path("assignments/<int:assignment_id>/reassign/", views.reassign_assignment_view, name="reassign"),
    path("drafts/<int:draft_id>/hostels/<int:hostel_id>/approve/", views.approve_hostel_draft_view, name="approve"),
    path("drafts/<int:draft_id>/hostels/<int:hostel_id>/publish/", views.publish_hostel_draft_view, name="publish"),
    path("my-allocation/", views.student_results_view, name="student_results"),
    path("letters/<int:assignment_id>/pdf/", views.letter_download_view, name="letter_pdf"),
    path("waitlist/", views.waitlist_list_view, name="waitlist_list"),
    path("waitlist/<int:entry_id>/promote/", views.waitlist_promote_view, name="waitlist_promote"),
    path("waitlist/<int:entry_id>/remove/", views.waitlist_remove_view, name="waitlist_remove"),
    path("audit/", views.audit_log_view, name="audit_list"),
]
