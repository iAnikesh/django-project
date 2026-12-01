"""URL routing for waitlist app."""
from django.urls import path

from waitlist import views

app_name = "waitlist"

urlpatterns = [
    path("", views.waitlist_list_view, name="list"),
]
