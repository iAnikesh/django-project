"""Thin views for triggering synchronous eligibility evaluations."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from applications.models import Application
from config.permissions import hostel_admin_required
from cycles.models import AllocationCycle
from eligibility.services import evaluate_application_eligibility, evaluate_cycle_applications


@require_POST
@hostel_admin_required
def evaluate_application_view(request, application_id: int):
    """Re-evaluate eligibility for a single application (Hostel Admin only)."""
    application = get_object_or_404(Application, pk=application_id)
    passed, _ = evaluate_application_eligibility(actor=request.user, application=application)
    messages.success(
        request,
        f"Eligibility evaluated for App #{application.pk}: {'ELIGIBLE' if passed else 'INELIGIBLE'}.",
    )
    return redirect("applications:detail", application_id=application.pk)


@require_POST
@hostel_admin_required
def evaluate_cycle_view(request, cycle_id: int):
    """Evaluate eligibility across all active applications in a cycle (Hostel Admin only)."""
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    summary = evaluate_cycle_applications(request.user, cycle)
    messages.success(
        request,
        f"Evaluated {summary['total']} application(s): {summary['eligible']} eligible, {summary['ineligible']} ineligible.",
    )
    return redirect("cycles:detail", cycle_id=cycle.pk)
