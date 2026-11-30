"""Thin views for hostel inventory management and warden assignments."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from config.permissions import hostel_admin_required, warden_or_admin_required
from inventory.forms import BedForm, BlockForm, FloorForm, HostelForm, RoomForm, WardenAssignmentForm
from inventory.models import Bed, BedStatus, Block, Floor, Hostel, HostelType, Room, WardenAssignment
from inventory.permissions import assert_can_access_hostel, get_authorized_hostels
from inventory.services import (
    assign_warden_to_hostel,
    create_bed,
    create_block,
    create_floor,
    create_hostel,
    create_room,
    update_bed,
    update_hostel,
    update_room,
)


@warden_or_admin_required
def hostel_list_view(request):
    """List searchable, paginated hostels scoped by user role."""
    query = request.GET.get("q", "").strip()
    hostel_type = request.GET.get("hostel_type", "").strip()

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
        hostels = hostels.filter(Q(name__icontains=query) | Q(code__icontains=query) | Q(address__icontains=query))
    if hostel_type in HostelType.values:
        hostels = hostels.filter(hostel_type=hostel_type)

    paginator = Paginator(hostels, 12)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "inventory/hostel_list.html",
        {
            "page_obj": page_obj,
            "query": query,
            "hostel_type": hostel_type,
            "hostel_type_choices": HostelType.choices,
            "total_hostels": paginator.count,
        },
    )


@warden_or_admin_required
def hostel_detail_view(request, hostel_id: int):
    """Display full Hostel -> Block -> Floor -> Room -> Bed hierarchy."""
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    assert_can_access_hostel(request.user, hostel)

    blocks = hostel.blocks.prefetch_related("floors__rooms__beds").order_by("name")
    assigned_wardens = hostel.warden_assignments.select_related("warden").filter(is_active=True)

    bed_counts = Bed.objects.filter(room__floor__block__hostel=hostel).aggregate(
        total=Count("id"),
        available=Count("id", filter=Q(status=BedStatus.AVAILABLE)),
        reserved=Count("id", filter=Q(status=BedStatus.RESERVED)),
        allocated=Count("id", filter=Q(status=BedStatus.ALLOCATED)),
        maintenance=Count("id", filter=Q(status=BedStatus.UNDER_MAINTENANCE)),
    )
    return render(
        request,
        "inventory/hostel_detail.html",
        {
            "hostel": hostel,
            "blocks": blocks,
            "assigned_wardens": assigned_wardens,
            "bed_counts": bed_counts,
        },
    )


@hostel_admin_required
def hostel_create_view(request):
    """Create a new hostel (Hostel Admin only)."""
    form = HostelForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            hostel = create_hostel(request.user, form.cleaned_data)
            messages.success(request, f"Created hostel '{hostel.name}'.")
            return redirect("inventory:hostel_detail", hostel_id=hostel.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "inventory/hostel_form.html", {"form": form, "mode": "create", "hostel": None})


@hostel_admin_required
def hostel_edit_view(request, hostel_id: int):
    """Edit hostel metadata (Hostel Admin only)."""
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    form = HostelForm(request.POST or None, instance=hostel)
    if request.method == "POST" and form.is_valid():
        try:
            update_hostel(request.user, hostel, form.cleaned_data)
            messages.success(request, f"Updated hostel '{hostel.name}'.")
            return redirect("inventory:hostel_detail", hostel_id=hostel.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "inventory/hostel_form.html", {"form": form, "mode": "edit", "hostel": hostel})


@hostel_admin_required
def block_create_view(request, hostel_id: int):
    """Create a block within a hostel (Hostel Admin only)."""
    hostel = get_object_or_404(Hostel, pk=hostel_id)
    form = BlockForm(request.POST or None, hostel=hostel)
    if request.method == "POST" and form.is_valid():
        try:
            block = create_block(request.user, hostel, form.cleaned_data)
            messages.success(request, f"Added block '{block.name}' to '{hostel.name}'.")
            return redirect("inventory:hostel_detail", hostel_id=hostel.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "inventory/block_form.html", {"form": form, "hostel": hostel})


@hostel_admin_required
def floor_create_view(request, block_id: int):
    """Create a floor within a block (Hostel Admin only)."""
    block = get_object_or_404(Block.objects.select_related("hostel"), pk=block_id)
    form = FloorForm(request.POST or None, block=block)
    if request.method == "POST" and form.is_valid():
        try:
            floor = create_floor(request.user, block, form.cleaned_data)
            messages.success(request, f"Added floor {floor.floor_number} to '{block.name}'.")
            return redirect("inventory:hostel_detail", hostel_id=block.hostel_id)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "inventory/floor_form.html", {"form": form, "block": block})


@hostel_admin_required
def room_create_view(request, floor_id: int):
    """Create a room on a floor (Hostel Admin only)."""
    floor = get_object_or_404(Floor.objects.select_related("block__hostel"), pk=floor_id)
    form = RoomForm(request.POST or None, floor=floor)
    if request.method == "POST" and form.is_valid():
        try:
            room = create_room(request.user, floor, form.cleaned_data)
            messages.success(request, f"Created room {room.room_number}.")
            return redirect("inventory:hostel_detail", hostel_id=floor.block.hostel_id)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "inventory/room_form.html", {"form": form, "floor": floor, "room": None, "mode": "create"})


@warden_or_admin_required
def room_edit_view(request, room_id: int):
    """Update a room (Hostel Admin or assigned Warden)."""
    room = get_object_or_404(Room.objects.select_related("floor__block__hostel"), pk=room_id)
    assert_can_access_hostel(request.user, room.floor.block.hostel)

    form = RoomForm(request.POST or None, instance=room, floor=room.floor)
    if request.method == "POST" and form.is_valid():
        try:
            update_room(request.user, room, form.cleaned_data)
            messages.success(request, f"Updated room {room.room_number}.")
            return redirect("inventory:hostel_detail", hostel_id=room.floor.block.hostel_id)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "inventory/room_form.html", {"form": form, "floor": room.floor, "room": room, "mode": "edit"})


@warden_or_admin_required
def bed_create_view(request, room_id: int):
    """Create a bed inside a room (Hostel Admin or assigned Warden)."""
    room = get_object_or_404(Room.objects.select_related("floor__block__hostel"), pk=room_id)
    assert_can_access_hostel(request.user, room.floor.block.hostel)

    form = BedForm(request.POST or None, room=room)
    if request.method == "POST" and form.is_valid():
        try:
            bed = create_bed(request.user, room, form.cleaned_data)
            messages.success(request, f"Added bed {bed.bed_number} to room {room.room_number}.")
            return redirect("inventory:hostel_detail", hostel_id=room.floor.block.hostel_id)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "inventory/bed_form.html", {"form": form, "room": room, "bed": None, "mode": "create"})


@warden_or_admin_required
def bed_edit_view(request, bed_id: int):
    """Update a bed inside a room (Hostel Admin or assigned Warden)."""
    bed = get_object_or_404(Bed.objects.select_related("room__floor__block__hostel"), pk=bed_id)
    assert_can_access_hostel(request.user, bed.room.floor.block.hostel)

    form = BedForm(request.POST or None, instance=bed, room=bed.room)
    if request.method == "POST" and form.is_valid():
        try:
            update_bed(request.user, bed, form.cleaned_data)
            messages.success(request, f"Updated bed {bed.bed_number} in room {bed.room.room_number}.")
            return redirect("inventory:hostel_detail", hostel_id=bed.room.floor.block.hostel_id)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(request, "inventory/bed_form.html", {"form": form, "room": bed.room, "bed": bed, "mode": "edit"})


@hostel_admin_required
def warden_assignment_list_view(request):
    """Assign wardens to hostels and toggle assignment status (Hostel Admin only)."""
    form = WardenAssignmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            assignment = assign_warden_to_hostel(
                request.user,
                warden=form.cleaned_data["warden"],
                hostel=form.cleaned_data["hostel"],
                is_active=form.cleaned_data["is_active"],
            )
            messages.success(
                request,
                f"Saved warden assignment: {assignment.warden.username} -> {assignment.hostel.name}.",
            )
            return redirect("inventory:warden_assignments")
        except ValidationError as exc:
            form.add_error(None, exc)

    query = request.GET.get("q", "").strip()
    assignments = WardenAssignment.objects.select_related("warden", "hostel", "assigned_by").order_by(
        "hostel__name", "warden__username"
    )
    if query:
        assignments = assignments.filter(
            Q(warden__username__icontains=query)
            | Q(hostel__name__icontains=query)
            | Q(hostel__code__icontains=query)
        )

    paginator = Paginator(assignments, 15)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "inventory/warden_assignment_list.html",
        {
            "form": form,
            "page_obj": page_obj,
            "query": query,
            "total_assignments": paginator.count,
        },
    )


@require_POST
@hostel_admin_required
def warden_assignment_toggle_view(request, assignment_id: int):
    """Toggle an existing warden assignment's active flag (Hostel Admin only)."""
    assignment = get_object_or_404(WardenAssignment.objects.select_related("warden", "hostel"), pk=assignment_id)
    assign_warden_to_hostel(
        request.user,
        warden=assignment.warden,
        hostel=assignment.hostel,
        is_active=not assignment.is_active,
    )
    messages.success(
        request,
        f"Updated assignment for {assignment.warden.username} on {assignment.hostel.name}.",
    )
    return redirect("inventory:warden_assignments")
