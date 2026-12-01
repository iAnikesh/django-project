"""Thin views for allocation run history, synchronous triggers, and draft inspection."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import UserRole
from allocation.forms import AllocationRunTriggerForm
from allocation.models import AllocationAssignment, AllocationDraft, AllocationRun, ExecutionMode
from allocation.services import execute_allocation_run
from config.permissions import hostel_admin_required, warden_or_admin_required
from cycles.models import AllocationCycle
from inventory.permissions import get_assigned_hostel_ids


@hostel_admin_required
def run_list_view(request):
    """Display allocation run history and synchronous run trigger form (Hostel Admin only)."""
    form = AllocationRunTriggerForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            run = execute_allocation_run(
                actor=request.user,
                cycle=form.cleaned_data["cycle"],
                seed=form.cleaned_data.get("random_seed"),
                execution_mode=ExecutionMode.HTTP_SYNC,
            )
            messages.success(
                request,
                f"Allocation run #{run.pk} completed: {run.allocated_count} assigned, {run.waitlisted_count} waitlisted.",
            )
            return redirect("allocation:draft_detail", draft_id=run.draft.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    query = request.GET.get("q", "").strip()
    runs = AllocationRun.objects.select_related("cycle", "triggered_by", "draft").order_by("-started_at", "-id")
    if query:
        runs = runs.filter(Q(cycle__name__icontains=query) | Q(status__icontains=query))

    paginator = Paginator(runs, 15)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "allocation/run_list.html",
        {
            "form": form,
            "page_obj": page_obj,
            "query": query,
            "total_runs": paginator.count,
        },
    )


@require_POST
@hostel_admin_required
def trigger_cycle_allocation_view(request, cycle_id: int):
    """Trigger a synchronous allocation run directly from a cycle page (Hostel Admin only)."""
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    raw_seed = (request.POST.get("random_seed") or "").strip()
    seed = None
    if raw_seed:
        try:
            seed = int(raw_seed)
            if seed < 0:
                raise ValueError
        except ValueError:
            messages.error(request, "Random seed must be a non-negative integer.")
            return redirect("cycles:detail", cycle_id=cycle.pk)

    try:
        run = execute_allocation_run(
            actor=request.user,
            cycle=cycle,
            seed=seed,
            execution_mode=ExecutionMode.HTTP_SYNC,
        )
        messages.success(
            request,
            f"Generated draft #{run.draft.pk} ({run.allocated_count} assigned, {run.waitlisted_count} waitlisted).",
        )
        return redirect("allocation:draft_detail", draft_id=run.draft.pk)
    except ValidationError as exc:
        messages.error(request, str(exc))
        return redirect("cycles:detail", cycle_id=cycle.pk)


@warden_or_admin_required
def draft_list_view(request):
    """List allocation drafts visible to Hostel Admin or Wardens."""
    drafts = AllocationDraft.objects.select_related("cycle", "allocation_run").order_by("-created_at", "-id")
    if request.user.role == UserRole.WARDEN:
        assigned_ids = get_assigned_hostel_ids(request.user)
        if not assigned_ids:
            drafts = drafts.none()
        else:
            drafts = drafts.filter(assignments__bed__room__floor__block__hostel_id__in=assigned_ids).distinct()

    paginator = Paginator(drafts, 15)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "allocation/draft_list.html",
        {"page_obj": page_obj, "total_drafts": paginator.count},
    )


@warden_or_admin_required
def draft_detail_view(request, draft_id: int):
    """Inspect draft assignments, explanations, and waitlist; Wardens scoped to assigned hostels."""
    draft = get_object_or_404(
        AllocationDraft.objects.select_related("cycle", "allocation_run", "allocation_run__triggered_by"),
        pk=draft_id,
    )
    assignments = (
        AllocationAssignment.objects.filter(draft=draft, is_active=True)
        .select_related(
            "application__student__student_profile",
            "bed__room__floor__block__hostel",
        )
        .order_by("bed__room__floor__block__hostel__name", "bed__room__room_number", "bed__bed_number")
    )

    if request.user.role == UserRole.WARDEN:
        assigned_ids = get_assigned_hostel_ids(request.user)
        if not assigned_ids or not assignments.filter(bed__room__floor__block__hostel_id__in=assigned_ids).exists():
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied("You are not authorized to inspect this allocation draft.")
        assignments = assignments.filter(bed__room__floor__block__hostel_id__in=assigned_ids)

    query = request.GET.get("q", "").strip()
    if query:
        assignments = assignments.filter(
            Q(application__student__username__icontains=query)
            | Q(application__student__student_profile__student_id__icontains=query)
            | Q(bed__room__floor__block__hostel__name__icontains=query)
            | Q(bed__room__room_number__icontains=query)
        )

    paginator = Paginator(assignments, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    waitlist_entries = (
        draft.waitlist_entries.select_related("application__student__student_profile").order_by("position")
        if request.user.role == UserRole.HOSTEL_ADMIN
        else []
    )

    from inventory.models import Hostel
    from publication.models import HostelPublication
    from review.forms import DraftApprovalForm
    from review.models import Approval

    visible_hostel_ids = set(
        assignments.values_list("bed__room__floor__block__hostel_id", flat=True).distinct()
    )
    approvals_by_hostel = {
        a.hostel_id: a for a in Approval.objects.filter(draft=draft).select_related("approving_warden")
    }
    pubs_by_hostel = {
        p.hostel_id: p for p in HostelPublication.objects.filter(draft=draft).select_related("published_by")
    }
    hostel_governance = []
    for h in Hostel.objects.filter(pk__in=visible_hostel_ids).order_by("name"):
        approval = approvals_by_hostel.get(h.pk)
        pub = pubs_by_hostel.get(h.pk)
        hostel_governance.append(
            {
                "hostel": h,
                "approval": approval,
                "publication": pub,
                "can_approve": request.user.role == UserRole.WARDEN and approval is None and pub is None,
                "can_publish": approval is not None and pub is None,
            }
        )

    return render(
        request,
        "allocation/draft_detail.html",
        {
            "draft": draft,
            "run": draft.allocation_run,
            "page_obj": page_obj,
            "query": query,
            "assignment_count": paginator.count,
            "waitlist_entries": waitlist_entries,
            "hostel_governance": hostel_governance,
            "published_hostel_ids": set(pubs_by_hostel.keys()),
            "approval_form": DraftApprovalForm() if request.user.role == UserRole.WARDEN else None,
        },
    )
