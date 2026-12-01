"""Thin views for Warden draft review, bed overrides, and approvals."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from allocation.models import AllocationAssignment, AllocationDraft
from config.permissions import warden_or_admin_required, warden_required
from inventory.models import Hostel
from inventory.permissions import assert_can_access_hostel, get_assigned_hostel_ids
from review.forms import DraftApprovalForm, ReassignBedForm
from review.services import approve_draft_for_hostel, reassign_assignment_bed, start_draft_review


@require_POST
@warden_or_admin_required
def start_review_view(request, draft_id: int):
    """Transition a DRAFT into UNDER_REVIEW."""
    draft = get_object_or_404(AllocationDraft, pk=draft_id)
    try:
        start_draft_review(request.user, draft)
        messages.success(request, f"Draft #{draft.pk} is now under review.")
    except ValidationError as exc:
        messages.error(request, str(exc))
    return redirect("allocation:draft_detail", draft_id=draft.pk)


@warden_required
def reassign_assignment_view(request, assignment_id: int):
    """Reassign a student's draft bed with a mandatory override reason (assigned Warden only)."""
    assignment = get_object_or_404(
        AllocationAssignment.objects.select_related(
            "draft__cycle",
            "application__student__student_profile",
            "bed__room__floor__block__hostel",
        ),
        pk=assignment_id,
    )
    hostel = assignment.bed.room.floor.block.hostel
    assert_can_access_hostel(request.user, hostel)
    assigned_ids = get_assigned_hostel_ids(request.user)

    form = ReassignBedForm(
        request.POST or None,
        assigned_hostel_ids=assigned_ids,
        current_bed_id=assignment.bed_id,
    )
    if request.method == "POST" and form.is_valid():
        try:
            reassign_assignment_bed(
                actor=request.user,
                assignment=assignment,
                new_bed=form.cleaned_data["new_bed"],
                reason=form.cleaned_data["reason"],
            )
            messages.success(request, "Bed assignment updated and override reason recorded.")
            return redirect("allocation:draft_detail", draft_id=assignment.draft_id)
        except ValidationError as exc:
            form.add_error(None, exc)

    overrides = assignment.overrides.select_related("warden", "old_bed__room", "new_bed__room").all()
    return render(
        request,
        "review/reassign_form.html",
        {
            "assignment": assignment,
            "draft": assignment.draft,
            "form": form,
            "overrides": overrides,
        },
    )


@require_POST
@warden_required
def approve_hostel_draft_view(request, draft_id: int, hostel_id: int):
    """Record mandatory Warden approval for an assigned hostel slice of a draft."""
    draft = get_object_or_404(AllocationDraft, pk=draft_id)
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    form = DraftApprovalForm(request.POST)
    if form.is_valid():
        try:
            approve_draft_for_hostel(
                actor=request.user,
                draft=draft,
                hostel=hostel,
                comments=form.cleaned_data.get("comments", ""),
            )
            messages.success(request, f"Recorded Warden approval for '{hostel.name}' on Draft #{draft.pk}.")
        except ValidationError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Invalid approval input.")
    return redirect("allocation:draft_detail", draft_id=draft.pk)
