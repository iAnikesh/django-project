"""Stage 3 tests for Hostel hierarchy, capacity/gender constraints, Warden scoping, and Cycles."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.hostel.models import (
    AllocationCycle,
    Bed,
    BedStatus,
    Block,
    CycleStatus,
    Floor,
    GenderRestriction,
    Hostel,
    HostelType,
    Room,
    RoomType,
    WardenAssignment,
)
from apps.hostel.services import assert_can_access_hostel, get_authorized_hostels


class HostelAndCycleTests(TestCase):
    """Verify Hostel -> Block -> Floor -> Room -> Bed hierarchy, Warden RBAC, and Cycles."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="h_admin", email="ha@uni.edu", password="StrongPassword!9", role=UserRole.HOSTEL_ADMIN, is_staff=True
        )
        self.warden_a = User.objects.create_user(
            username="h_warden_a", email="hwa@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
        )
        self.student = User.objects.create_user(
            username="h_stu", email="hstu@uni.edu", password="StrongPassword!9", role=UserRole.STUDENT
        )
        self.boys_hostel = Hostel.objects.create(name="North Hall", code="NH", hostel_type=HostelType.BOYS)
        self.girls_hostel = Hostel.objects.create(name="South Hall", code="SH", hostel_type=HostelType.GIRLS)
        WardenAssignment.objects.create(warden=self.warden_a, hostel=self.boys_hostel, is_active=True)

    def test_hierarchy_capacity_and_gender_constraints(self):
        # Girls block cannot have MALE gender restriction inside a GIRLS hostel
        bad_block = Block(hostel=self.girls_hostel, name="B1", gender_restriction=GenderRestriction.MALE)
        with self.assertRaises(ValidationError):
            bad_block.full_clean()

        block = Block.objects.create(hostel=self.boys_hostel, name="A", gender_restriction=GenderRestriction.MALE)
        floor = Floor.objects.create(block=block, floor_number=0)
        room = Room.objects.create(floor=floor, room_number="101", room_type=RoomType.SINGLE, capacity=1)
        Bed.objects.create(room=room, bed_number="1", status=BedStatus.AVAILABLE)

        # Adding a second bed exceeds Room.capacity=1
        extra_bed = Bed(room=room, bed_number="2", status=BedStatus.AVAILABLE)
        with self.assertRaises(ValidationError):
            extra_bed.full_clean()

        # Unique (block, floor_number) constraint in SQLite
        with self.assertRaises(IntegrityError):
            Floor.objects.create(block=block, floor_number=0)

    def test_floor_create_view_get_and_post_without_block_shadowing(self):
        block = Block.objects.create(hostel=self.boys_hostel, name="North Wing", gender_restriction=GenderRestriction.MALE)
        self.client.force_login(self.admin)

        get_resp = self.client.get(reverse("hostel:floor_create", args=[block.pk]))
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, "Add Floor to Block North Wing")
        self.assertContains(get_resp, reverse("hostel:hostel_detail", args=[self.boys_hostel.pk]))

        post_resp = self.client.post(reverse("hostel:floor_create", args=[block.pk]), {"floor_number": 1}, follow=True)
        self.assertEqual(post_resp.status_code, 200)
        self.assertTrue(Floor.objects.filter(block=block, floor_number=1).exists())

    def test_warden_scoped_strictly_to_assigned_hostel(self):
        self.assertEqual(list(get_authorized_hostels(self.warden_a)), [self.boys_hostel])
        assert_can_access_hostel(self.warden_a, self.boys_hostel)
        with self.assertRaises(PermissionDenied):
            assert_can_access_hostel(self.warden_a, self.girls_hostel)

        self.client.force_login(self.warden_a)
        self.assertEqual(self.client.get(reverse("hostel:hostel_detail", args=[self.boys_hostel.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("hostel:hostel_detail", args=[self.girls_hostel.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("hostel:hostel_create")).status_code, 403)

        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("hostel:hostel_list")).status_code, 403)

    def test_cycle_creation_and_visibility(self):
        today = timezone.localdate()
        self.client.force_login(self.admin)
        cycle_page = self.client.get(reverse("hostel:cycle_create"))
        self.assertContains(cycle_page, 'data-append-target="id_eligible_programmes"')
        self.assertContains(cycle_page, '<select name="required_documents_text"')
        self.assertContains(cycle_page, "Student ID Card")
        resp = self.client.post(
            reverse("hostel:cycle_create"),
            {
                "name": "Autumn 2026",
                "academic_year": "2026-2027",
                "opening_date": str(today - timedelta(days=1)),
                "closing_date": str(today + timedelta(days=7)),
                "status": CycleStatus.OPEN,
                "required_documents_text": "Student ID Card, Fee Receipt",
                "eligible_programmes": "B.Tech CSE",
                "min_year_of_study": 1,
                "max_year_of_study": 4,
                "require_document_verification": "on",
                "quota_reserved": 10,
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        cycle = AllocationCycle.objects.get(name="Autumn 2026")
        self.assertEqual(cycle.required_documents, ["Student ID Card", "Fee Receipt"])
        self.assertEqual(cycle.quota_limits, {"RESERVED": 10})
        self.assertTrue(cycle.is_accepting_applications())

        # Draft cycle hidden from students
        AllocationCycle.objects.create(
            name="Future Draft",
            academic_year="2027-2028",
            opening_date=today,
            closing_date=today + timedelta(days=10),
            status=CycleStatus.DRAFT,
        )
        self.client.force_login(self.student)
        stu_list = self.client.get(reverse("hostel:cycle_list"))
        self.assertContains(stu_list, "Autumn 2026")
        self.assertNotContains(stu_list, "Future Draft")
