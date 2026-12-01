"""Thin views for allocation cycles, quotas, and eligibility rule configuration."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import UserRole
from applications.models import Application
from config.permissions import hostel_admin_required
from cycles.forms import AllocationCycleForm, CycleQuotaForm, EligibilityRuleForm
from cycles.models import AllocationCycle, CycleStatus, EligibilityRule
from cycles.services import (
    create_cycle,
    create_eligibility_rule,
    get_visible_cycles_for_user,
    set_cycle_quota,
    toggle_eligibility_rule,
    update_cycle,
)


@login_required
def cycle_list_view(request):
    """List searchable, paginated allocation cycles visible to the current user role."""
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip()

    cycles = get_visible_cycles_for_user(request.user)
    if query:
        cycles = cycles.filter(Q(name__icontains=query) | Q(academic_year__icontains=query))
    if status_filter in CycleStatus.values:
        cycles = cycles.filter(status=status_filter)

    paginator = Paginator(cycles, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    applied_cycle_ids = set()
    if request.user.role == UserRole.STUDENT:
        applied_cycle_ids = set(
            Application.objects.filter(student=request.user).values_list("cycle_id", flat=True)
        )

    return render(
        request,
        "cycles/cycle_list.html",
        {
            "page_obj": page_obj,
            "query": query,
            "status_filter": status_filter,
            "status_choices": CycleStatus.choices,
            "total_cycles": paginator.count,
            "applied_cycle_ids": applied_cycle_ids,
        },
    )


@login_required
def cycle_detail_view(request, cycle_id: int):
    """Display cycle windows, quotas, eligibility policies, and role-relevant actions."""
    cycle = get_object_or_404(AllocationCycle.objects.prefetch_related("quotas", "eligibility_rules"), pk=cycle_id)
    if not get_visible_cycles_for_user(request.user).filter(pk=cycle.pk).exists():
        raise PermissionDenied("You are not authorized to view this allocation cycle.")

    student_application = None
    if request.user.role == UserRole.STUDENT:
        student_application = Application.objects.filter(student=request.user, cycle=cycle).first()

    quota_form = CycleQuotaForm() if request.user.role == UserRole.HOSTEL_ADMIN else None
    rule_form = EligibilityRuleForm() if request.user.role == UserRole.HOSTEL_ADMIN else None

    return render(
        request,
        "cycles/cycle_detail.html",
        {
            "cycle": cycle,
            "quotas": cycle.quotas.all(),
            "rules": cycle.eligibility_rules.all(),
            "student_application": student_application,
            "quota_form": quota_form,
            "rule_form": rule_form,
            "accepting_applications": cycle.is_accepting_applications(),
        },
    )


@hostel_admin_required
def cycle_create_view(request):
    """Create an allocation cycle (Hostel Admin only)."""
    form = AllocationCycleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            data = {
                "name": form.cleaned_data["name"],
                "academic_year": form.cleaned_data["academic_year"],
                "opening_date": form.cleaned_data["opening_date"],
                "closing_date": form.cleaned_data["closing_date"],
                "status": form.cleaned_data["status"],
                "required_documents": form.cleaned_data["required_documents"],
                "description": form.cleaned_data["description"],
            }
            cycle = create_cycle(request.user, data)
            messages.success(request, f"Created allocation cycle '{cycle.name}'.")
            return redirect("cycles:detail", cycle_id=cycle.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "cycles/cycle_form.html", {"form": form, "mode": "create", "cycle": None})


@hostel_admin_required
def cycle_edit_view(request, cycle_id: int):
    """Edit an allocation cycle (Hostel Admin only)."""
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    form = AllocationCycleForm(request.POST or None, instance=cycle)
    if request.method == "POST" and form.is_valid():
        try:
            data = {
                "name": form.cleaned_data["name"],
                "academic_year": form.cleaned_data["academic_year"],
                "opening_date": form.cleaned_data["opening_date"],
                "closing_date": form.cleaned_data["closing_date"],
                "status": form.cleaned_data["status"],
                "required_documents": form.cleaned_data["required_documents"],
                "description": form.cleaned_data["description"],
            }
            update_cycle(request.user, cycle, data)
            messages.success(request, f"Updated cycle '{cycle.name}'.")
            return redirect("cycles:detail", cycle_id=cycle.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "cycles/cycle_form.html", {"form": form, "mode": "edit", "cycle": cycle})


@require_POST
@hostel_admin_required
def cycle_quota_upsert_view(request, cycle_id: int):
    """Add or update a reservation quota on a cycle (Hostel Admin only)."""
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    form = CycleQuotaForm(request.POST)
    if form.is_valid():
        try:
            set_cycle_quota(
                request.user,
                cycle,
                quota_category=form.cleaned_data["quota_category"],
                seat_limit=form.cleaned_data["seat_limit"],
            )
            messages.success(request, "Saved cycle reservation quota.")
        except ValidationError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Invalid quota configuration.")
    return redirect("cycles:detail", cycle_id=cycle.pk)


@require_POST
@hostel_admin_required
def cycle_rule_create_view(request, cycle_id: int):
    """Add a configurable eligibility rule to a cycle (Hostel Admin only)."""
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    form = EligibilityRuleForm(request.POST)
    if form.is_valid():
        try:
            create_eligibility_rule(
                request.user,
                cycle,
                {
                    "name": form.cleaned_data["name"],
                    "rule_type": form.cleaned_data["rule_type"],
                    "operator": form.cleaned_data["operator"],
                    "rule_value": form.cleaned_data["rule_value"],
                    "is_mandatory": form.cleaned_data["is_mandatory"],
                    "is_active": True,
                },
            )
            messages.success(request, "Added eligibility rule.")
        except ValidationError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "; ".join([str(e) for errs in form.errors.values() for e in errs]))
    return redirect("cycles:detail", cycle_id=cycle.pk)


@require_POST
@hostel_admin_required
def cycle_rule_toggle_view(request, rule_id: int):
    """Enable or disable an eligibility rule (Hostel Admin only)."""
    rule = get_object_or_404(EligibilityRule.objects.select_related("cycle"), pk=rule_id)
    toggle_eligibility_rule(request.user, rule)
    messages.success(request, f"Updated rule '{rule.name}' active={rule.is_active}.")
    return redirect("cycles:detail", cycle_id=rule.cycle_id)
