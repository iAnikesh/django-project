"""Root URL configuration for Hostel Management System."""
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="accounts:dashboard", permanent=False), name="home"),
    path("accounts/", include("apps.accounts.urls")),
    path("hostel/", include("apps.hostel.urls")),
    path("applications/", include("apps.applications.urls")),
    path("allocation/", include("apps.allocation.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("django-admin/", admin.site.urls),
]
