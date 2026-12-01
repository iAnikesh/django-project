"""URL routing for cycles app."""
from django.urls import path

from cycles import views

app_name = "cycles"

urlpatterns = [
    path("", views.cycle_list_view, name="list"),
    path("create/", views.cycle_create_view, name="create"),
    path("<int:cycle_id>/", views.cycle_detail_view, name="detail"),
    path("<int:cycle_id>/edit/", views.cycle_edit_view, name="edit"),
    path("<int:cycle_id>/quotas/", views.cycle_quota_upsert_view, name="quota_upsert"),
    path("<int:cycle_id>/rules/add/", views.cycle_rule_create_view, name="rule_create"),
    path("rules/<int:rule_id>/toggle/", views.cycle_rule_toggle_view, name="rule_toggle"),
]
