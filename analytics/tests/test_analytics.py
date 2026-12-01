"""Tests for role-scoped hostel occupancy and allocation analytics."""
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, StudentProfile, User, UserRole
from allocation.services import execute_allocation_run
from analytics.services import get_analytics_summary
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
from preferences.services import save_application_preferences
from publication.services import publish_draft_for_hostel
from review.services import approve_draft_for_hostel


@pytest.mark.django_db
def test_analytics_dashboard_rbac_and_scoping(client):
    admin = User.objects.create_user(
        username="an_admin",
        email="an_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden_a = User.objects.create_user(
        username="an_wa",
        email="an_wa@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )

    h_boys = create_hostel(admin, {"name": "Alpha Hall", "code": "ALP", "hostel_type": HostelType.BOYS})
    b_boys = create_block(admin, h_boys, {"name": "North", "gender_restriction": GenderRestriction.MALE})
    f_boys = create_floor(admin, b_boys, {"floor_number": 0})
    r_boys = create_room(admin, f_boys, {"room_number": "101", "room_type": RoomType.DOUBLE, "capacity": 2})
    create_bed(admin, r_boys, {"bed_number": "A", "status": BedStatus.AVAILABLE})
    create_bed(admin, r_boys, {"bed_number": "B", "status": BedStatus.AVAILABLE})
    assign_warden_to_hostel(admin, warden=warden_a, hostel=h_boys, is_active=True)

    h_girls = create_hostel(admin, {"name": "Beta Hall", "code": "BET", "hostel_type": HostelType.GIRLS})
    b_girls = create_block(admin, h_girls, {"name": "South", "gender_restriction": GenderRestriction.FEMALE})
    f_girls = create_floor(admin, b_girls, {"floor_number": 0})
    r_girls = create_room(admin, f_girls, {"room_number": "201", "room_type": RoomType.SINGLE, "capacity": 1})
    create_bed(admin, r_girls, {"bed_number": "1", "status": BedStatus.AVAILABLE})

    s_boy = User.objects.create_user(username="an_sboy", email="ansb@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s_boy, student_id="AN-B1", programme="B.Tech", year_of_study=2, gender=Gender.MALE)

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "Analytics Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": [],
            "description": "",
        },
    )
    app_boy = submit_application(s_boy, cycle)
    save_application_preferences(
        actor=s_boy,
        application=app_boy,
        ranked_hostel_ids=[h_boys.pk],
        ranked_room_types=[RoomType.DOUBLE],
        ranked_roommate_usernames_or_ids=[],
    )
    verify_application_documents(admin, app_boy, VerificationStatus.VERIFIED)

    run = execute_allocation_run(actor=admin, cycle=cycle, seed=42)
    approve_draft_for_hostel(actor=warden_a, draft=run.draft, hostel=h_boys)
    publish_draft_for_hostel(actor=admin, draft=run.draft, hostel=h_boys)

    # Students are strictly blocked from analytics
    with pytest.raises(PermissionDenied):
        get_analytics_summary(s_boy)
    client.force_login(s_boy)
    assert client.get(reverse("analytics:dashboard")).status_code == 403

    # Warden sees Alpha Hall only (50% occupancy: 1/2 beds allocated) and no admin_global funnel
    warden_summary = get_analytics_summary(warden_a)
    assert warden_summary["is_admin"] is False
    assert warden_summary["admin_global"] is None
    assert warden_summary["totals"]["total"] == 2
    assert warden_summary["totals"]["allocated"] == 1
    assert warden_summary["overall_occupancy_pct"] == 50.0
    assert warden_summary["rank1_satisfaction_pct"] == 100.0
    assert [row["hostel"].code for row in warden_summary["hostel_rows"]] == ["ALP"]

    client.force_login(warden_a)
    w_resp = client.get(reverse("analytics:dashboard"))
    assert w_resp.status_code == 200
    w_html = w_resp.content.decode()
    assert "Alpha Hall" in w_html
    assert "Beta Hall" not in w_html
    assert 'href="#"' not in w_html

    # Hostel Admin sees both hostels and global cycle funnel
    admin_summary = get_analytics_summary(admin)
    assert admin_summary["is_admin"] is True
    assert admin_summary["totals"]["total"] == 3
    assert admin_summary["totals"]["allocated"] == 1
    assert admin_summary["admin_global"]["total_cycles"] == 1
    assert admin_summary["admin_global"]["allocated_applications"] == 1
    assert admin_summary["admin_global"]["published_drafts"] == 1

    client.force_login(admin)
    a_resp = client.get(reverse("analytics:dashboard"))
    assert a_resp.status_code == 200
    a_html = a_resp.content.decode()
    assert "Alpha Hall" in a_html
    assert "Beta Hall" in a_html
    assert "Global Cycle &amp; Application Funnel" in a_html
    assert 'href="#"' not in a_html
