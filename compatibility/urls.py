"""URL routing for compatibility app."""
from django.urls import path

from compatibility import views

app_name = "compatibility"

urlpatterns = [
    path("application/<int:application_id>/", views.questionnaire_view, name="questionnaire"),
    path("application/<int:application_id>/delete/", views.delete_questionnaire_view, name="delete"),
]
