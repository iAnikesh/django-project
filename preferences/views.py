"""Thin views for student preference management and cycle preference locking."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from applications.models import Application
from config.permissions import hostel_admin_required, student_required
from cycles.models import AllocationCycle
from preferences.forms import PreferenceForm
from preferences.services import lock_preferences_for_cycle, save_application_preferences


@student_required
def manage_preferences_view(request, application_id: int):
    """Allow owning student to submit or update ranked preferences before cycle closes."""
    application = get_object_or_404(
        Application.objects.select_related("student__student_profile", "cycle", "preference"),
        pk=application_id,
    )
    if application.student_id != request.user.pk:
        raise PermissionDenied("Students may only view or edit their own preferences.")

    pref = getattr(application, "preference", None)
    initial = {}
    if pref:
        for idx, hp in enumerate(pref.hostel_preferences.select_related("hostel").order_by("rank"), start=1):
            initial[f"hostel_rank_{idx}"] = hp.hostel_id
        for idx, rt in enumerate(pref.ranked_room_types or [], start=1):
            if idx <= 3:
                initial[f"room_type_rank_{idx}"] = rt
        for idx, rp in enumerate(pref.roommate_preferences.select_related("preferred_student").order_by("rank"), start=1):
            if idx <= 2:
                initial[f"roommate_{idx}"] = rp.preferred_student.username

    is_locked = bool((pref and pref.is_locked) or not application.cycle.is_accepting_applications())
    form = PreferenceForm(request.POST or None, initial=initial, student_user=request.user)

    if request.method == "POST" and form.is_valid():
        try:
            save_application_preferences(
                actor=request.user,
                application=application,
                ranked_hostel_ids=form.cleaned_data["ranked_hostel_ids"],
                ranked_room_types=form.cleaned_data["ranked_room_types"],
                ranked_roommate_usernames_or_ids=form.cleaned_data["ranked_roommates"],
            )
            messages.success(request, "Your hostel, room-type, and roommate preferences have been saved.")
            return redirect("applications:detail", application_id=application.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "preferences/preference_form.html",
        {
            "application": application,
            "form": form,
            "preference": pref,
            "is_locked": is_locked,
            "hostel_fields": [form[name] for name in form.hostel_field_names],
        },
    )


@require_POST
@hostel_admin_required
def lock_cycle_preferences_view(request, cycle_id: int):
    """Explicitly lock all student preferences for a cycle (Hostel Admin only)."""
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    count = lock_preferences_for_cycle(request.user, cycle)
    messages.success(request, f"Locked {count} preference record(s) for '{cycle.name}'.")
    return redirect("cycles:detail", cycle_id=cycle.pk)
