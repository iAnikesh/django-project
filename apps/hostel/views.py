"""Views for hostel inventory hierarchy, warden assignments, and allocation cycles."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import UserRole
from apps.accounts.permissions import hostel_admin_required, warden_or_admin_required
from apps.hostel.forms import (
    AllocationCycleForm,
    BedForm,
    BlockForm,
    FloorForm,
    HostelForm,
    RoomForm,
    WardenAssignmentForm,
)
from apps.hostel.models import (
    AllocationCycle,
    Bed,
    BedStatus,
    Block,
    CycleStatus,
    Floor,
    Hostel,
    HostelType,
    Room,
    WardenAssignment,
)
from apps.hostel.services import assert_can_access_hostel, get_authorized_hostels, get_visible_cycles_for_user


@warden_or_admin_required
def hostel_list_view(request):
    query = request.GET.get("q", "").strip()
    hostels = (
        get_authorized_hostels(request.user)
        .annotate(
            block_count=Count("blocks", distinct=True),
            room_count=Count("blocks__floors__rooms", distinct=True),
            bed_count=Count("blocks__floors__rooms__beds", distinct=True),
            available_bed_count=Count(
                "blocks__floors__rooms__beds",
                filter=Q(blocks__floors__rooms__beds__status=BedStatus.AVAILABLE),
                distinct=True,
            ),
        )
        .order_by("name")
    )
    if query:
        hostels = hostels.filter(Q(name__icontains=query) | Q(code__icontains=query))
    paginator = Paginator(hostels, 12)
    return render(
        request,
        "admin/hostel_list.html",
        {
            "page_obj": paginator.get_page(request.GET.get("page")),
            "query": query,
            "total_hostels": paginator.count,
        },
    )


@warden_or_admin_required
def hostel_detail_view(request, hostel_id: int):
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    assert_can_access_hostel(request.user, hostel)
    blocks = hostel.blocks.prefetch_related("floors__rooms__beds").order_by("name")
    wardens = hostel.warden_assignments.select_related("warden").filter(is_active=True)
    bed_counts = Bed.objects.filter(room__floor__block__hostel=hostel).aggregate(
        total=Count("id"),
        available=Count("id", filter=Q(status=BedStatus.AVAILABLE)),
        allocated=Count("id", filter=Q(status=BedStatus.ALLOCATED)),
        maintenance=Count("id", filter=Q(status=BedStatus.MAINTENANCE)),
    )
    return render(
        request,
        "admin/hostel_detail.html",
        {"hostel": hostel, "blocks": blocks, "wardens": wardens, "bed_counts": bed_counts},
    )


@hostel_admin_required
def hostel_create_view(request):
    form = HostelForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        hostel = form.save()
        messages.success(request, f"Created hostel '{hostel.name}'.")
        return redirect("hostel:hostel_detail", hostel_id=hostel.pk)
    return render(request, "admin/hostel_form.html", {"form": form, "mode": "create", "hostel": None})


@hostel_admin_required
def hostel_edit_view(request, hostel_id: int):
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    form = HostelForm(request.POST or None, instance=hostel)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Updated hostel '{hostel.name}'.")
        return redirect("hostel:hostel_detail", hostel_id=hostel.pk)
    return render(request, "admin/hostel_form.html", {"form": form, "mode": "edit", "hostel": hostel})


@hostel_admin_required
def block_create_view(request, hostel_id: int):
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    form = BlockForm(request.POST or None, hostel=hostel)
    if request.method == "POST" and form.is_valid():
        block = form.save()
        messages.success(request, f"Added block '{block.name}' to '{hostel.name}'.")
        return redirect("hostel:hostel_detail", hostel_id=hostel.pk)
    return render(request, "admin/block_form.html", {"form": form, "hostel": hostel})


@hostel_admin_required
def floor_create_view(request, block_id: int):
    block = get_object_or_404(Block.objects.select_related("hostel"), pk=block_id)
    form = FloorForm(request.POST or None, block=block)
    if request.method == "POST" and form.is_valid():
        floor = form.save()
        messages.success(request, f"Added floor {floor.floor_number} to '{block.name}'.")
        return redirect("hostel:hostel_detail", hostel_id=block.hostel_id)
    return render(request, "admin/floor_form.html", {"form": form, "hostel_block": block})


@hostel_admin_required
def room_create_view(request, floor_id: int):
    floor = get_object_or_404(Floor.objects.select_related("block__hostel"), pk=floor_id)
    form = RoomForm(request.POST or None, floor=floor)
    if request.method == "POST" and form.is_valid():
        room = form.save()
        messages.success(request, f"Added room {room.room_number}.")
        return redirect("hostel:hostel_detail", hostel_id=floor.block.hostel_id)
    return render(request, "admin/room_form.html", {"form": form, "floor": floor, "room": None, "mode": "create"})


@warden_or_admin_required
def room_edit_view(request, room_id: int):
    room = get_object_or_404(Room.objects.select_related("floor__block__hostel"), pk=room_id)
    assert_can_access_hostel(request.user, room.floor.block.hostel)
    form = RoomForm(request.POST or None, instance=room, floor=room.floor)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Updated room {room.room_number}.")
        return redirect("hostel:hostel_detail", hostel_id=room.floor.block.hostel_id)
    return render(request, "admin/room_form.html", {"form": form, "floor": room.floor, "room": room, "mode": "edit"})


@warden_or_admin_required
def bed_create_view(request, room_id: int):
    room = get_object_or_404(Room.objects.select_related("floor__block__hostel"), pk=room_id)
    assert_can_access_hostel(request.user, room.floor.block.hostel)
    form = BedForm(request.POST or None, room=room)
    if request.method == "POST" and form.is_valid():
        try:
            bed = form.save()
            messages.success(request, f"Added bed {bed.bed_number} to room {room.room_number}.")
            return redirect("hostel:hostel_detail", hostel_id=room.floor.block.hostel_id)
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "admin/bed_form.html", {"form": form, "room": room, "bed": None, "mode": "create"})


@warden_or_admin_required
def bed_edit_view(request, bed_id: int):
    bed = get_object_or_404(Bed.objects.select_related("room__floor__block__hostel"), pk=bed_id)
    assert_can_access_hostel(request.user, bed.room.floor.block.hostel)
    form = BedForm(request.POST or None, instance=bed, room=bed.room)
    if request.method == "POST" and form.is_valid():
        if bed.status == BedStatus.ALLOCATED and form.cleaned_data.get("status") != BedStatus.ALLOCATED:
            form.add_error("status", "Allocated beds cannot be changed directly via inventory edit.")
        else:
            form.save()
            messages.success(request, f"Updated bed {bed.bed_number}.")
            return redirect("hostel:hostel_detail", hostel_id=bed.room.floor.block.hostel_id)
    return render(request, "admin/bed_form.html", {"form": form, "room": bed.room, "bed": bed, "mode": "edit"})


@hostel_admin_required
def warden_assignments_view(request):
    form = WardenAssignmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        assignment, created = WardenAssignment.objects.get_or_create(
            warden=form.cleaned_data["warden"],
            hostel=form.cleaned_data["hostel"],
            defaults={"is_active": form.cleaned_data["is_active"]},
        )
        if not created:
            assignment.is_active = form.cleaned_data["is_active"]
            assignment.save(update_fields=["is_active"])
        messages.success(request, f"Saved warden assignment: {assignment.warden.username} -> {assignment.hostel.code}.")
        return redirect("hostel:warden_assignments")

    assignments = WardenAssignment.objects.select_related("warden", "hostel").order_by("hostel__name", "warden__username")
    return render(request, "admin/warden_assignments.html", {"form": form, "assignments": assignments})


@require_POST
@hostel_admin_required
def warden_assignment_toggle_view(request, assignment_id: int):
    assignment = get_object_or_404(WardenAssignment, pk=assignment_id)
    assignment.is_active = not assignment.is_active
    assignment.save(update_fields=["is_active"])
    messages.success(request, f"Updated assignment for {assignment.warden.username}.")
    return redirect("hostel:warden_assignments")


@login_required
def cycle_list_view(request):
    query = request.GET.get("q", "").strip()
    cycles = get_visible_cycles_for_user(request.user)
    if query:
        cycles = cycles.filter(Q(name__icontains=query) | Q(academic_year__icontains=query))
    paginator = Paginator(cycles, 12)
    return render(
        request,
        "admin/cycle_list.html",
        {"page_obj": paginator.get_page(request.GET.get("page")), "query": query, "total_cycles": paginator.count},
    )


@login_required
def cycle_detail_view(request, cycle_id: int):
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    if not get_visible_cycles_for_user(request.user).filter(pk=cycle.pk).exists():
        raise PermissionDenied("You cannot view this allocation cycle.")
    return render(
        request,
        "admin/cycle_detail.html",
        {"cycle": cycle, "accepting_applications": cycle.is_accepting_applications()},
    )


@hostel_admin_required
def cycle_create_view(request):
    form = AllocationCycleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cycle = form.save(commit=False)
        cycle.created_by = request.user
        cycle.save()
        messages.success(request, f"Created cycle '{cycle.name}'.")
        return redirect("hostel:cycle_detail", cycle_id=cycle.pk)
    return render(request, "admin/cycle_form.html", {"form": form, "mode": "create", "cycle": None})


@hostel_admin_required
def cycle_edit_view(request, cycle_id: int):
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    form = AllocationCycleForm(request.POST or None, instance=cycle)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Updated cycle '{cycle.name}'.")
        return redirect("hostel:cycle_detail", cycle_id=cycle.pk)
    return render(request, "admin/cycle_form.html", {"form": form, "mode": "edit", "cycle": cycle})
