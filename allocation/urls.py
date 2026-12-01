"""URL routing for allocation app."""
from django.urls import path

from allocation import views

app_name = "allocation"

urlpatterns = [
    path("runs/", views.run_list_view, name="run_list"),
    path("cycles/<int:cycle_id>/run/", views.trigger_cycle_allocation_view, name="trigger_cycle"),
    path("drafts/", views.draft_list_view, name="draft_list"),
    path("drafts/<int:draft_id>/", views.draft_detail_view, name="draft_detail"),
]
