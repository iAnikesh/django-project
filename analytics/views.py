"""Thin views for role-scoped hostel occupancy and allocation analytics."""
from django.shortcuts import render

from analytics.services import get_analytics_summary
from config.permissions import warden_or_admin_required


@warden_or_admin_required
def analytics_dashboard_view(request):
    """Display occupancy and allocation metrics scoped to Warden hostels or global Admin."""
    summary = get_analytics_summary(request.user)
    return render(request, "analytics/dashboard.html", {"summary": summary})
