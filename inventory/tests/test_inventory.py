"""Tests for inventory hierarchy, SQLite constraints, warden scoping, and RBAC."""
import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.urls import reverse

from accounts.models import User, UserRole, WardenProfile
from audit.models import AuditEntry
from inventory.models import (
    Bed,
    BedStatus,
    Block,
    Floor,
    GenderRestriction,
    Hostel,
    HostelType,
    Room,
    RoomGenderRestriction,
    RoomType,
    WardenAssignment,
)
from inventory.services import (
    assign_warden_to_hostel,
    create_bed,
    create_block,
    create_floor,
    create_hostel,
    create_room,
    update_bed,
    update_room,
)


@pytest.fixture
def users(db):
    admin = User.objects.create_user(
        username="inv_admin",
        email="inv_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden_a = User.objects.create_user(
        username="warden_a",
        email="warden_a@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )
    WardenProfile.objects.create(user=warden_a, employee_id="EMP-WA")
    warden_b = User.objects.create_user(
        username="warden_b",
        email="warden_b@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )
    WardenProfile.objects.create(user=warden_b, employee_id="EMP-WB")
    student = User.objects.create_user(
        username="inv_stu",
        email="inv_stu@uni.edu",
        password="StrongPassword!9",
        role=UserRole.STUDENT,
    )
    return {"admin": admin, "warden_a": warden_a, "warden_b": warden_b, "student": student}


@pytest.mark.django_db
def test_inventory_hierarchy_crud_and_capacity_constraints(users):
    admin = users["admin"]
    hostel = create_hostel(
        admin,
        {
            "name": "Aryabhata Bhawan",
            "code": "ABH",
            "hostel_type": HostelType.BOYS,
            "address": "North Campus",
            "is_active": True,
        },
    )
    block = create_block(admin, hostel, {"name": "North Wing", "gender_restriction": GenderRestriction.MALE})
    floor = create_floor(admin, block, {"floor_number": 0})
    room = create_room(
        admin,
        floor,
        {
            "room_number": "G01",
            "room_type": RoomType.DOUBLE,
            "capacity": 2,
            "gender_restriction": RoomGenderRestriction.INHERIT,
            "is_accessible": True,
            "is_active": True,
        },
    )
    assert room.effective_gender_restriction == GenderRestriction.MALE

    bed1 = create_bed(admin, room, {"bed_number": "A", "status": BedStatus.AVAILABLE, "is_accessible": True})
    bed2 = create_bed(admin, room, {"bed_number": "B", "status": BedStatus.AVAILABLE, "is_accessible": False})
    assert room.beds.count() == 2

    # Exceeding room capacity rejected
    with pytest.raises(ValidationError):
        create_bed(admin, room, {"bed_number": "C", "status": BedStatus.AVAILABLE})

    # Reducing room capacity below existing bed count rejected
    with pytest.raises(ValidationError):
        update_room(admin, room, {"capacity": 1})

    # Gender mismatch rejected (FEMALE block in BOYS hostel, FEMALE room in MALE block)
    with pytest.raises(ValidationError):
        create_block(admin, hostel, {"name": "Invalid Block", "gender_restriction": GenderRestriction.FEMALE})
    with pytest.raises(ValidationError):
        create_room(
            admin,
            floor,
            {
                "room_number": "G02",
                "room_type": RoomType.SINGLE,
                "capacity": 1,
                "gender_restriction": RoomGenderRestriction.FEMALE,
            },
        )

    # Allocated bed cannot be manually changed via basic inventory service
    bed1.status = BedStatus.ALLOCATED
    bed1.save()
    with pytest.raises(ValidationError):
        update_bed(admin, bed1, {"status": BedStatus.AVAILABLE})


@pytest.mark.django_db
def test_sqlite_check_and_unique_constraints(users):
    admin = users["admin"]
    hostel = create_hostel(admin, {"name": "Kalpana Bhawan", "code": "KBH", "hostel_type": HostelType.GIRLS})
    block = create_block(admin, hostel, {"name": "East", "gender_restriction": GenderRestriction.FEMALE})
    floor = create_floor(admin, block, {"floor_number": 1})
    room = create_room(admin, floor, {"room_number": "101", "room_type": RoomType.SINGLE, "capacity": 1})
    create_bed(admin, room, {"bed_number": "1", "status": BedStatus.AVAILABLE})

    # Duplicate bed number in same room hits IntegrityError
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Bed.objects.create(room=room, bed_number="1", status=BedStatus.AVAILABLE)

    # Invalid bed status blocked at SQLite constraint level
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO inventory_bed (room_id, bed_number, is_accessible, status, notes, created_at, updated_at)
                    VALUES (%s, '99', 0, 'INVALID_STATUS', '', '2026-01-01 00:00:00', '2026-01-01 00:00:00')
                    """,
                    [room.pk],
                )

    # Zero room capacity blocked at SQLite constraint level
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO inventory_room
                    (floor_id, room_number, room_type, capacity, is_accessible, accessibility_notes, gender_restriction, is_active, created_at, updated_at)
                    VALUES (%s, '102', 'SINGLE', 0, 0, '', 'INHERIT', 1, '2026-01-01 00:00:00', '2026-01-01 00:00:00')
                    """,
                    [floor.pk],
                )


@pytest.mark.django_db
def test_warden_assignment_rejects_non_warden_role(users):
    admin = users["admin"]
    hostel = create_hostel(admin, {"name": "Tagore Hall", "code": "TAG", "hostel_type": HostelType.COED})

    with pytest.raises(ValidationError):
        assign_warden_to_hostel(admin, warden=users["student"], hostel=hostel)

    with pytest.raises(ValidationError):
        assign_warden_to_hostel(admin, warden=admin, hostel=hostel)


@pytest.mark.django_db
def test_student_blocked_from_all_inventory_views(client, users):
    admin = users["admin"]
    hostel = create_hostel(admin, {"name": "Raman Bhawan", "code": "RAM", "hostel_type": HostelType.BOYS})
    block = create_block(admin, hostel, {"name": "A", "gender_restriction": GenderRestriction.MALE})
    floor = create_floor(admin, block, {"floor_number": 0})
    room = create_room(admin, floor, {"room_number": "001", "room_type": RoomType.SINGLE, "capacity": 1})
    bed = create_bed(admin, room, {"bed_number": "A", "status": BedStatus.AVAILABLE})

    client.force_login(users["student"])
    for url in (
        reverse("inventory:hostel_list"),
        reverse("inventory:hostel_create"),
        reverse("inventory:hostel_detail", args=[hostel.pk]),
        reverse("inventory:hostel_edit", args=[hostel.pk]),
        reverse("inventory:block_create", args=[hostel.pk]),
        reverse("inventory:floor_create", args=[block.pk]),
        reverse("inventory:room_create", args=[floor.pk]),
        reverse("inventory:room_edit", args=[room.pk]),
        reverse("inventory:bed_create", args=[room.pk]),
        reverse("inventory:bed_edit", args=[bed.pk]),
        reverse("inventory:warden_assignments"),
    ):
        assert client.get(url).status_code == 403


@pytest.mark.django_db
def test_warden_scoped_strictly_to_assigned_hostels_and_audit(client, users):
    admin = users["admin"]
    warden_a = users["warden_a"]

    hostel_a = create_hostel(admin, {"name": "Hostel Alpha", "code": "HA", "hostel_type": HostelType.BOYS})
    block_a = create_block(admin, hostel_a, {"name": "A1", "gender_restriction": GenderRestriction.MALE})
    floor_a = create_floor(admin, block_a, {"floor_number": 0})
    room_a = create_room(admin, floor_a, {"room_number": "A101", "room_type": RoomType.DOUBLE, "capacity": 2})
    bed_a = create_bed(admin, room_a, {"bed_number": "1", "status": BedStatus.AVAILABLE})

    hostel_b = create_hostel(admin, {"name": "Hostel Beta", "code": "HB", "hostel_type": HostelType.GIRLS})
    block_b = create_block(admin, hostel_b, {"name": "B1", "gender_restriction": GenderRestriction.FEMALE})
    floor_b = create_floor(admin, block_b, {"floor_number": 0})
    room_b = create_room(admin, floor_b, {"room_number": "B101", "room_type": RoomType.SINGLE, "capacity": 1})
    bed_b = create_bed(admin, room_b, {"bed_number": "1", "status": BedStatus.AVAILABLE})

    assign_warden_to_hostel(admin, warden=warden_a, hostel=hostel_a, is_active=True)

    client.force_login(warden_a)

    # Warden A sees Hostel Alpha in list & dashboard, not Hostel Beta
    list_html = client.get(reverse("inventory:hostel_list")).content.decode()
    assert "Hostel Alpha" in list_html
    assert "Hostel Beta" not in list_html

    dash_html = client.get(reverse("accounts:warden_dashboard")).content.decode()
    assert "Hostel Alpha" in dash_html
    assert "Hostel Beta" not in dash_html

    # Warden A can inspect and edit beds/rooms in Hostel Alpha
    assert client.get(reverse("inventory:hostel_detail", args=[hostel_a.pk])).status_code == 200
    bed_resp = client.post(
        reverse("inventory:bed_edit", args=[bed_a.pk]),
        data={"bed_number": "1", "status": BedStatus.UNDER_MAINTENANCE, "is_accessible": True, "notes": "Painting"},
    )
    assert bed_resp.status_code == 302
    bed_a.refresh_from_db()
    assert bed_a.status == BedStatus.UNDER_MAINTENANCE

    # Warden A is blocked (403) from Hostel Beta & admin-only structural/assignment endpoints
    for forbidden_url in (
        reverse("inventory:hostel_detail", args=[hostel_b.pk]),
        reverse("inventory:room_edit", args=[room_b.pk]),
        reverse("inventory:bed_create", args=[room_b.pk]),
        reverse("inventory:bed_edit", args=[bed_b.pk]),
        reverse("inventory:hostel_create"),
        reverse("inventory:hostel_edit", args=[hostel_a.pk]),
        reverse("inventory:block_create", args=[hostel_a.pk]),
        reverse("inventory:floor_create", args=[block_a.pk]),
        reverse("inventory:room_create", args=[floor_a.pk]),
        reverse("inventory:warden_assignments"),
    ):
        assert client.get(forbidden_url).status_code == 403

    with pytest.raises(PermissionDenied):
        update_bed(warden_a, bed_b, {"status": BedStatus.UNDER_MAINTENANCE})

    # Warden audit scope includes Hostel Alpha events (even admin-created), never Hostel Beta
    audit_html = client.get(reverse("audit:list")).content.decode()
    assert "Hostel Alpha" in audit_html
    assert "Hostel Beta" not in audit_html

    # Deactivating assignment immediately revokes access
    assignment = WardenAssignment.objects.get(warden=warden_a, hostel=hostel_a)
    client.force_login(admin)
    toggle_resp = client.post(reverse("inventory:warden_assignment_toggle", args=[assignment.pk]))
    assert toggle_resp.status_code == 302

    client.force_login(warden_a)
    assert client.get(reverse("inventory:hostel_detail", args=[hostel_a.pk])).status_code == 403
    assert AuditEntry.objects.filter(hostel_id=hostel_a.pk).exists()


@pytest.mark.django_db
def test_admin_http_inventory_hierarchy_and_warden_assignment_flow(client, users):
    admin = users["admin"]
    warden_b = users["warden_b"]
    client.force_login(admin)

    create_hostel_resp = client.post(
        reverse("inventory:hostel_create"),
        data={
            "name": "Sarojini Bhawan",
            "code": "SBH",
            "hostel_type": HostelType.GIRLS,
            "address": "South Campus",
            "description": "Postgraduate wing",
            "is_active": True,
        },
    )
    assert create_hostel_resp.status_code == 302
    hostel = Hostel.objects.get(code="SBH")

    assert client.post(
        reverse("inventory:block_create", args=[hostel.pk]),
        data={"name": "Block S", "gender_restriction": GenderRestriction.FEMALE},
    ).status_code == 302
    block = Block.objects.get(hostel=hostel, name="Block S")

    assert client.post(
        reverse("inventory:floor_create", args=[block.pk]),
        data={"floor_number": 1},
    ).status_code == 302
    floor = Floor.objects.get(block=block, floor_number=1)

    assert client.post(
        reverse("inventory:room_create", args=[floor.pk]),
        data={
            "room_number": "S101",
            "room_type": RoomType.DOUBLE,
            "capacity": 2,
            "gender_restriction": RoomGenderRestriction.INHERIT,
            "is_accessible": True,
            "accessibility_notes": "Wide doorway",
            "is_active": True,
        },
    ).status_code == 302
    room = Room.objects.get(floor=floor, room_number="S101")

    assert client.post(
        reverse("inventory:bed_create", args=[room.pk]),
        data={"bed_number": "1", "status": BedStatus.AVAILABLE, "is_accessible": True, "notes": "Window side"},
    ).status_code == 302

    assert client.post(
        reverse("inventory:warden_assignments"),
        data={"warden": warden_b.pk, "hostel": hostel.pk, "is_active": True},
    ).status_code == 302
    assert WardenAssignment.objects.filter(warden=warden_b, hostel=hostel, is_active=True).exists()

    detail_html = client.get(reverse("inventory:hostel_detail", args=[hostel.pk])).content.decode()
    assert "Sarojini Bhawan" in detail_html
    assert "S101" in detail_html
    assert 'href="#"' not in detail_html

    dash_html = client.get(reverse("accounts:admin_dashboard")).content.decode()
    assert "1 hostels" in dash_html
    assert "1 / 1" in dash_html

