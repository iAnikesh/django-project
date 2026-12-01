"""Root URL configuration for the Hostel Management System."""
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="accounts:dashboard", permanent=False), name="home"),
    path("accounts/", include("accounts.urls")),
    path("inventory/", include("inventory.urls")),
    path("cycles/", include("cycles.urls")),
    path("applications/", include("applications.urls")),
    path("eligibility/", include("eligibility.urls")),
    path("preferences/", include("preferences.urls")),
    path("compatibility/", include("compatibility.urls")),
    path("allocation/", include("allocation.urls")),
    path("review/", include("review.urls")),
    path("publication/", include("publication.urls")),
    path("waitlist/", include("waitlist.urls")),
    path("notifications/", include("notifications.urls")),
    path("analytics/", include("analytics.urls")),
    path("audit/", include("audit.urls")),
    path("django-admin/", admin.site.urls),
]
