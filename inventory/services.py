"""Synchronous business services for hostel inventory and warden assignments."""
from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.models import User
from audit.services import log_audit_event
from config.permissions import assert_hostel_admin
from inventory.models import Bed, BedStatus, Block, Floor, Hostel, Room, WardenAssignment
from inventory.permissions import assert_can_access_hostel


@transaction.atomic
def create_hostel(actor: User, cleaned_data: dict) -> Hostel:
    """Create a hostel; strictly restricted to Hostel Admin."""
    assert_hostel_admin(actor)
    hostel = Hostel(**cleaned_data)
    hostel.full_clean()
    hostel.save()
    log_audit_event(
        actor=actor,
        action="HOSTEL_CREATED",
        entity_type="Hostel",
        entity_id=hostel.pk,
        hostel_id=hostel.pk,
        change_summary=f"Created hostel '{hostel.name}' ({hostel.code}, {hostel.hostel_type}).",
    )
    return hostel


@transaction.atomic
def update_hostel(actor: User, hostel: Hostel, cleaned_data: dict) -> Hostel:
    """Update hostel metadata; strictly restricted to Hostel Admin."""
    assert_hostel_admin(actor)
    for field, value in cleaned_data.items():
        setattr(hostel, field, value)
    hostel.full_clean()
    hostel.save()
    log_audit_event(
        actor=actor,
        action="HOSTEL_UPDATED",
        entity_type="Hostel",
        entity_id=hostel.pk,
        hostel_id=hostel.pk,
        change_summary=f"Updated hostel '{hostel.name}' ({hostel.code}, active={hostel.is_active}).",
    )
    return hostel


@transaction.atomic
def create_block(actor: User, hostel: Hostel, cleaned_data: dict) -> Block:
    """Create a block under a hostel; strictly restricted to Hostel Admin."""
    assert_hostel_admin(actor)
    block = Block(hostel=hostel, **cleaned_data)
    block.full_clean()
    block.save()
    log_audit_event(
        actor=actor,
        action="BLOCK_CREATED",
        entity_type="Block",
        entity_id=block.pk,
        hostel_id=hostel.pk,
        change_summary=f"Added block '{block.name}' ({block.gender_restriction}) to '{hostel.name}'.",
    )
    return block


@transaction.atomic
def create_floor(actor: User, block: Block, cleaned_data: dict) -> Floor:
    """Create a floor under a block; strictly restricted to Hostel Admin."""
    assert_hostel_admin(actor)
    floor = Floor(block=block, **cleaned_data)
    floor.full_clean()
    floor.save()
    log_audit_event(
        actor=actor,
        action="FLOOR_CREATED",
        entity_type="Floor",
        entity_id=floor.pk,
        hostel_id=block.hostel_id,
        change_summary=f"Added floor {floor.floor_number} to block '{block.name}' in '{block.hostel.name}'.",
    )
    return floor


@transaction.atomic
def create_room(actor: User, floor: Floor, cleaned_data: dict) -> Room:
    """Create a room on a floor; strictly restricted to Hostel Admin."""
    assert_hostel_admin(actor)
    room = Room(floor=floor, **cleaned_data)
    room.full_clean()
    room.save()
    log_audit_event(
        actor=actor,
        action="ROOM_CREATED",
        entity_type="Room",
        entity_id=room.pk,
        hostel_id=floor.block.hostel_id,
        change_summary=(
            f"Added room {room.room_number} ({room.room_type}, capacity={room.capacity}) "
            f"to '{floor.block.hostel.name}'."
        ),
    )
    return room


@transaction.atomic
def update_room(actor: User, room: Room, cleaned_data: dict) -> Room:
    """Update a room; permitted for Hostel Admin or assigned Warden."""
    hostel = room.floor.block.hostel
    assert_can_access_hostel(actor, hostel)
    for field, value in cleaned_data.items():
        setattr(room, field, value)
    room.full_clean()
    room.save()
    log_audit_event(
        actor=actor,
        action="ROOM_UPDATED",
        entity_type="Room",
        entity_id=room.pk,
        hostel_id=hostel.pk,
        change_summary=f"Updated room {room.room_number} in '{hostel.name}' (active={room.is_active}).",
    )
    return room


@transaction.atomic
def create_bed(actor: User, room: Room, cleaned_data: dict) -> Bed:
    """Create a bed inside a room within room capacity; permitted for Hostel Admin or assigned Warden."""
    hostel = room.floor.block.hostel
    assert_can_access_hostel(actor, hostel)
    bed = Bed(room=room, **cleaned_data)
    bed.full_clean()
    bed.save()
    log_audit_event(
        actor=actor,
        action="BED_CREATED",
        entity_type="Bed",
        entity_id=bed.pk,
        hostel_id=hostel.pk,
        change_summary=f"Added bed {bed.bed_number} ({bed.status}) to room {room.room_number} in '{hostel.name}'.",
    )
    return bed


@transaction.atomic
def update_bed(actor: User, bed: Bed, cleaned_data: dict) -> Bed:
    """Update bed attributes/status; permitted for Hostel Admin or assigned Warden."""
    hostel = bed.room.floor.block.hostel
    assert_can_access_hostel(actor, hostel)
    old_status = bed.status
    new_status = cleaned_data.get("status", bed.status)
    if old_status == BedStatus.ALLOCATED and new_status != BedStatus.ALLOCATED:
        raise ValidationError("Allocated beds cannot be manually reassigned through inventory editing.")
    for field, value in cleaned_data.items():
        setattr(bed, field, value)
    bed.full_clean()
    bed.save()
    log_audit_event(
        actor=actor,
        action="BED_UPDATED",
        entity_type="Bed",
        entity_id=bed.pk,
        hostel_id=hostel.pk,
        change_summary=(
            f"Updated bed {bed.bed_number} in room {bed.room.room_number} "
            f"(status: {old_status} -> {bed.status})."
        ),
    )
    return bed


@transaction.atomic
def assign_warden_to_hostel(actor: User, warden: User, hostel: Hostel, is_active: bool = True) -> WardenAssignment:
    """Assign or update a Warden's authorization for a Hostel; strictly Hostel Admin only."""
    assert_hostel_admin(actor)
    assignment, created = WardenAssignment.objects.get_or_create(
        warden=warden,
        hostel=hostel,
        defaults={"assigned_by": actor, "is_active": is_active},
    )
    if not created:
        assignment.is_active = is_active
        assignment.assigned_by = actor
    assignment.full_clean()
    assignment.save()
    log_audit_event(
        actor=actor,
        action="WARDEN_ASSIGNMENT_UPDATED",
        entity_type="WardenAssignment",
        entity_id=assignment.pk,
        hostel_id=hostel.pk,
        change_summary=(
            f"Admin '{actor.username}' set warden '{warden.username}' assignment for "
            f"'{hostel.name}' to active={is_active}."
        ),
    )
    return assignment
