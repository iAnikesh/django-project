"""Views for synchronous allocation execution, draft inspection, and audit logs."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import UserRole
from apps.accounts.permissions import hostel_admin_required, student_required, warden_or_admin_required, warden_required
from apps.allocation.forms import AllocationRunForm, DraftApprovalForm, ReassignBedForm
from apps.allocation.models import AllocationAssignment, AllocationDraft, AllocationRun, Approval, AuditLog, WaitlistEntry, WaitlistStatus
from apps.allocation.pdf import (
    WeasyPrintUnavailableError,
    get_or_generate_allocation_letter,
    render_allocation_letter_html,
)
from apps.allocation.services import (
    approve_draft_for_hostel,
    execute_allocation_run,
    get_published_assignments_for_student,
    get_waitlist_entries_for_user,
    promote_waitlist_entry,
    publish_draft_for_hostel,
    reassign_assignment_bed,
    remove_waitlist_entry,
    start_draft_review,
)
from apps.hostel.models import Bed, BedStatus, Hostel
from apps.hostel.services import assert_can_access_hostel, get_assigned_hostel_ids


@hostel_admin_required
def run_list_view(request):
    form = AllocationRunForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            run = execute_allocation_run(
                actor=request.user,
                cycle=form.cleaned_data["cycle"],
                seed=form.cleaned_data["random_seed"],
            )
            messages.success(
                request,
                f"Run #{run.pk} completed: {run.allocated_count} assigned, {run.waitlisted_count} waitlisted.",
            )
            return redirect("allocation:draft_detail", draft_id=run.draft.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    runs = AllocationRun.objects.select_related("cycle", "triggered_by", "draft").all()
    paginator = Paginator(runs, 15)
    return render(
        request,
        "admin/run_list.html",
        {"form": form, "page_obj": paginator.get_page(request.GET.get("page"))},
    )


@warden_or_admin_required
def draft_list_view(request):
    drafts = AllocationDraft.objects.select_related("cycle", "allocation_run").all()
    if request.user.role == UserRole.WARDEN:
        assigned_ids = get_assigned_hostel_ids(request.user)
        drafts = (
            drafts.filter(assignments__bed__room__floor__block__hostel_id__in=assigned_ids).distinct()
            if assigned_ids
            else drafts.none()
        )
    paginator = Paginator(drafts, 15)
    return render(
        request,
        "warden/draft_list.html",
        {"page_obj": paginator.get_page(request.GET.get("page"))},
    )


@warden_or_admin_required
def draft_detail_view(request, draft_id: int):
    draft = get_object_or_404(
        AllocationDraft.objects.select_related("cycle", "allocation_run", "published_by"),
        pk=draft_id,
    )
    assignments = (
        AllocationAssignment.objects.filter(draft=draft)
        .select_related("application__student__student_profile", "bed__room__floor__block__hostel")
        .order_by("bed__room__floor__block__hostel__name", "bed__room__room_number", "bed__bed_number")
    )
    if request.user.role == UserRole.WARDEN:
        assigned_ids = get_assigned_hostel_ids(request.user)
        if not assigned_ids or not assignments.filter(bed__room__floor__block__hostel_id__in=assigned_ids).exists():
            raise PermissionDenied("You are not assigned to any hostel in this draft.")
        assignments = assignments.filter(bed__room__floor__block__hostel_id__in=assigned_ids)

    query = request.GET.get("q", "").strip()
    if query:
        assignments = assignments.filter(
            Q(application__student__username__icontains=query)
            | Q(application__student__student_profile__student_id__icontains=query)
            | Q(bed__room__room_number__icontains=query)
        )
    paginator = Paginator(assignments, 25)
    visible_hostel_ids = set(assignments.values_list("bed__room__floor__block__hostel_id", flat=True).distinct())
    approvals_by_hostel = {
        a.hostel_id: a for a in Approval.objects.filter(draft=draft).select_related("warden", "published_by")
    }
    hostel_governance = []
    for h in Hostel.objects.filter(pk__in=visible_hostel_ids).order_by("name"):
        app_row = approvals_by_hostel.get(h.pk)
        published = bool(app_row and app_row.published_at)
        hostel_governance.append(
            {
                "hostel": h,
                "approval": app_row,
                "is_published": published,
                "can_approve": request.user.role == UserRole.WARDEN and app_row is None,
                "can_publish": app_row is not None and not published,
            }
        )
    published_hostel_ids = {hid for hid, app_row in approvals_by_hostel.items() if app_row.published_at}
    return render(
        request,
        "warden/draft_detail.html",
        {
            "draft": draft,
            "run": draft.allocation_run,
            "page_obj": paginator.get_page(request.GET.get("page")),
            "query": query,
            "assignment_count": paginator.count,
            "waitlist_entries": draft.waitlist_entries.select_related("application__student__student_profile").all(),
            "hostel_governance": hostel_governance,
            "published_hostel_ids": published_hostel_ids,
        },
    )


@require_POST
@warden_or_admin_required
def start_review_view(request, draft_id: int):
    draft = get_object_or_404(AllocationDraft, pk=draft_id)
    try:
        start_draft_review(request.user, draft)
        messages.success(request, f"Draft #{draft.pk} is now under review.")
    except ValidationError as exc:
        messages.error(request, str(exc))
    return redirect("allocation:draft_detail", draft_id=draft.pk)


@warden_required
def reassign_assignment_view(request, assignment_id: int):
    assignment = get_object_or_404(
        AllocationAssignment.objects.select_related(
            "draft__cycle", "application__student__student_profile", "bed__room__floor__block__hostel"
        ),
        pk=assignment_id,
    )
    assert_can_access_hostel(request.user, assignment.bed.room.floor.block.hostel)
    assigned_ids = get_assigned_hostel_ids(request.user)
    form = ReassignBedForm(
        request.POST or None, assigned_hostel_ids=assigned_ids, current_bed_id=assignment.bed_id
    )
    if request.method == "POST" and form.is_valid():
        try:
            reassign_assignment_bed(
                actor=request.user,
                assignment=assignment,
                new_bed=form.cleaned_data["new_bed"],
                reason=form.cleaned_data["reason"],
            )
            messages.success(request, "Bed reassignment saved with mandatory override reason.")
            return redirect("allocation:draft_detail", draft_id=assignment.draft_id)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "warden/override_form.html",
        {
            "assignment": assignment,
            "form": form,
            "overrides": assignment.overrides.select_related("warden", "old_bed__room", "new_bed__room").all(),
        },
    )


@require_POST
@warden_required
def approve_hostel_draft_view(request, draft_id: int, hostel_id: int):
    draft = get_object_or_404(AllocationDraft, pk=draft_id)
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    form = DraftApprovalForm(request.POST)
    if form.is_valid():
        try:
            approve_draft_for_hostel(
                actor=request.user, draft=draft, hostel=hostel, comments=form.cleaned_data.get("comments", "")
            )
            messages.success(request, f"Recorded Warden approval for {hostel.name}.")
        except ValidationError as exc:
            messages.error(request, str(exc))
    return redirect("allocation:draft_detail", draft_id=draft.pk)


@require_POST
@warden_or_admin_required
def publish_hostel_draft_view(request, draft_id: int, hostel_id: int):
    draft = get_object_or_404(AllocationDraft, pk=draft_id)
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    try:
        publish_draft_for_hostel(actor=request.user, draft=draft, hostel=hostel)
        messages.success(request, f"Published allocation for {hostel.name}.")
    except ValidationError as exc:
        messages.error(request, str(exc))
    return redirect("allocation:draft_detail", draft_id=draft.pk)


@student_required
def student_results_view(request):
    return render(
        request,
        "student/allocation_result.html",
        {"published_assignments": get_published_assignments_for_student(request.user)},
    )


@login_required
def letter_download_view(request, assignment_id: int):
    """Download official PDF allocation letter strictly for owning student or authorized staff."""
    assignment = get_object_or_404(
        AllocationAssignment.objects.select_related(
            "draft__cycle",
            "application__student__student_profile",
            "bed__room__floor__block__hostel",
        ),
        pk=assignment_id,
    )
    hostel = assignment.bed.room.floor.block.hostel
    if request.user.role == UserRole.STUDENT:
        if assignment.application.student_id != request.user.pk:
            raise PermissionDenied("You may only download your own allocation letter.")
    elif request.user.role == UserRole.WARDEN:
        assert_can_access_hostel(request.user, hostel)
    elif request.user.role != UserRole.HOSTEL_ADMIN:
        raise PermissionDenied("Unauthorized role.")

    try:
        letter = get_or_generate_allocation_letter(assignment)
        return FileResponse(
            letter.pdf_file.open("rb"),
            as_attachment=True,
            filename=f"{letter.letter_number}.pdf",
            content_type="application/pdf",
        )
    except ValidationError as exc:
        messages.error(request, str(exc))
        return redirect("accounts:dashboard")
    except WeasyPrintUnavailableError as exc:
        messages.warning(request, str(exc))
        letter_number = f"HMS-{assignment.draft.cycle_id}-{assignment.pk:04d}"
        return render(
            request,
            "components/allocation_letter.html",
            {
                "assignment": assignment,
                "student": assignment.application.student,
                "profile": assignment.application.student.student_profile,
                "hostel": hostel,
                "room": assignment.bed.room,
                "bed": assignment.bed,
                "cycle": assignment.draft.cycle,
                "letter_number": letter_number,
                "printable_preview": True,
            },
        )


@login_required
def waitlist_list_view(request):
    entries = get_waitlist_entries_for_user(request.user)
    paginator = Paginator(entries, 20)
    available_beds = []
    if request.user.role == UserRole.WARDEN:
        assigned_ids = get_assigned_hostel_ids(request.user)
        available_beds = list(
            Bed.objects.filter(
                status=BedStatus.AVAILABLE,
                room__is_active=True,
                room__floor__block__hostel_id__in=assigned_ids,
                room__floor__block__hostel__is_active=True,
            )
            .select_related("room__floor__block__hostel")
            .order_by("room__floor__block__hostel__name", "room__room_number", "bed_number")
        )
    return render(
        request,
        "warden/waitlist_list.html",
        {
            "page_obj": paginator.get_page(request.GET.get("page")),
            "total_entries": paginator.count,
            "available_beds": available_beds,
        },
    )


@require_POST
@warden_required
def waitlist_promote_view(request, entry_id: int):
    entry = get_object_or_404(WaitlistEntry.objects.select_related("application__student", "draft"), pk=entry_id)
    bed_id = request.POST.get("bed_id")
    if not bed_id:
        messages.error(request, "Select an available bed to promote this student.")
        return redirect("allocation:waitlist_list")
    bed = get_object_or_404(Bed.objects.select_related("room__floor__block__hostel"), pk=bed_id)
    try:
        promote_waitlist_entry(actor=request.user, entry=entry, bed=bed)
        messages.success(request, f"Promoted {entry.application.student.username} to {bed}.")
    except ValidationError as exc:
        messages.error(request, str(exc))
    return redirect("allocation:waitlist_list")


@require_POST
@warden_or_admin_required
def waitlist_remove_view(request, entry_id: int):
    entry = get_object_or_404(WaitlistEntry, pk=entry_id)
    remove_waitlist_entry(actor=request.user, entry=entry, reason=request.POST.get("reason", ""))
    messages.success(request, f"Removed waitlist entry #{entry.pk}.")
    return redirect("allocation:waitlist_list")


@warden_or_admin_required
def audit_log_view(request):
    logs = AuditLog.objects.select_related("actor", "hostel").all()
    if request.user.role == UserRole.WARDEN:
        assigned_ids = get_assigned_hostel_ids(request.user)
        logs = logs.filter(Q(actor=request.user) | Q(hostel_id__in=assigned_ids))
    paginator = Paginator(logs, 25)
    return render(request, "admin/audit_log.html", {"page_obj": paginator.get_page(request.GET.get("page"))})
