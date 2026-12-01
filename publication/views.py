"""Thin views for approved allocation publication and student result viewing."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from allocation.models import AllocationDraft
from config.permissions import student_required, warden_or_admin_required
from inventory.models import Hostel
from publication.services import get_published_assignments_for_student, publish_draft_for_hostel


@require_POST
@warden_or_admin_required
def publish_hostel_draft_view(request, draft_id: int, hostel_id: int):
    """Publish an approved hostel slice of an allocation draft."""
    draft = get_object_or_404(AllocationDraft, pk=draft_id)
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    try:
        publish_draft_for_hostel(actor=request.user, draft=draft, hostel=hostel)
        messages.success(request, f"Published allocation for '{hostel.name}' on Draft #{draft.pk}.")
    except ValidationError as exc:
        messages.error(request, str(exc))
    return redirect("allocation:draft_detail", draft_id=draft.pk)


@student_required
def student_allocation_results_view(request):
    """Display the signed-in student's published hostel allocation results."""
    published_assignments = get_published_assignments_for_student(request.user)
    return render(
        request,
        "publication/student_results.html",
        {"published_assignments": published_assignments},
    )
