"""URL routing for applications, documents, and eligibility evaluation."""
from django.urls import path

from apps.applications import views

app_name = "applications"

urlpatterns = [
    path("", views.application_list_view, name="list"),
    path("apply/<int:cycle_id>/", views.application_create_view, name="create"),
    path("<int:application_id>/", views.application_detail_view, name="detail"),
    path("<int:application_id>/upload/", views.document_upload_view, name="upload_document"),
    path("documents/<int:document_id>/download/", views.document_download_view, name="download_document"),
    path("<int:application_id>/verify/", views.application_verify_view, name="verify"),
    path("<int:application_id>/evaluate/", views.evaluate_eligibility_view, name="evaluate"),
    path("<int:application_id>/preferences/", views.preferences_view, name="preferences"),
    path("<int:application_id>/compatibility/", views.questionnaire_view, name="compatibility"),
    path("<int:application_id>/compatibility/delete/", views.delete_questionnaire_view, name="compatibility_delete"),
]
