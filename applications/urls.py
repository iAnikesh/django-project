"""URL routing for applications app."""
from django.urls import path

from applications import views

app_name = "applications"

urlpatterns = [
    path("", views.application_list_view, name="list"),
    path("apply/<int:cycle_id>/", views.application_create_view, name="create"),
    path("<int:application_id>/", views.application_detail_view, name="detail"),
    path("<int:application_id>/upload/", views.document_upload_view, name="upload_document"),
    path("<int:application_id>/verify/", views.application_verify_view, name="verify"),
    path("documents/<int:document_id>/download/", views.document_download_view, name="download_document"),
]
