"""Tests for role-scoped read-only ordered waiting list views."""
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, StudentProfile, User, UserRole
from allocation.services import execute_allocation_run
from applications.models import VerificationStatus
from applications.services import submit_application, verify_application_documents
from cycles.models import CycleStatus
from cycles.services import create_cycle
from inventory.models import BedStatus, GenderRestriction, HostelType, RoomType
from inventory.services import (
    assign_warden_to_hostel,
    create_bed,
    create_block,
    create_floor,
    create_hostel,
    create_room,
)


@pytest.mark.django_db
def test_waitlist_view_scoped_by_student_warden_and_admin(client):
    admin = User.objects.create_user(
        username="wl_admin",
        email="wl_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden_b = User.objects.create_user(
        username="wl_wb", email="wl_wb@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
    )
    h_boys = create_hostel(admin, {"name": "WL Boys", "code": "WLB", "hostel_type": HostelType.BOYS})
    b_boys = create_block(admin, h_boys, {"name": "A", "gender_restriction": GenderRestriction.MALE})
    f_boys = create_floor(admin, b_boys, {"floor_number": 0})
    r_boys = create_room(admin, f_boys, {"room_number": "1", "room_type": RoomType.SINGLE, "capacity": 1})
    create_bed(admin, r_boys, {"bed_number": "1", "status": BedStatus.AVAILABLE})
    assign_warden_to_hostel(admin, warden=warden_b, hostel=h_boys, is_active=True)

    s_m1 = User.objects.create_user(username="wl_m1", email="wlm1@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s_m1, student_id="WL-M1", programme="B.Tech", year_of_study=1, gender=Gender.MALE)
    s_m2 = User.objects.create_user(username="wl_m2", email="wlm2@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s_m2, student_id="WL-M2", programme="B.Tech", year_of_study=1, gender=Gender.MALE)
    s_f1 = User.objects.create_user(username="wl_f1", email="wlf1@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s_f1, student_id="WL-F1", programme="B.Tech", year_of_study=1, gender=Gender.FEMALE)

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "WL Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": [],
            "description": "",
        },
    )
    for stu in (s_m1, s_m2, s_f1):
        app = submit_application(stu, cycle)
        verify_application_documents(admin, app, VerificationStatus.VERIFIED)

    execute_allocation_run(actor=admin, cycle=cycle, seed=42)

    # s_m2 sees own waitlist entry, not s_f1
    client.force_login(s_m2)
    s_html = client.get(reverse("waitlist:list")).content.decode()
    assert "WL-M2" in s_html
    assert "WL-F1" not in s_html
    assert 'href="#"' not in s_html

    # Boys warden sees WL-M2, not WL-F1
    client.force_login(warden_b)
    w_html = client.get(reverse("waitlist:list")).content.decode()
    assert "WL-M2" in w_html
    assert "WL-F1" not in w_html

    # Admin sees all waiting-list entries
    client.force_login(admin)
    a_html = client.get(reverse("waitlist:list")).content.decode()
    assert "WL-M2" in a_html
    assert "WL-F1" in a_html
