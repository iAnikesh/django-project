"""Tests for mandatory-approval publication governance, immutability, and student isolation."""
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, StudentProfile, User, UserRole
from allocation.models import DraftStatus
from allocation.services import execute_allocation_run
from applications.models import ApplicationStatus, VerificationStatus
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
from publication.models import HostelPublication
from publication.services import publish_draft_for_hostel
from review.services import approve_draft_for_hostel, reassign_assignment_bed


@pytest.fixture
def pub_env(db):
    admin = User.objects.create_user(
        username="pub_admin",
        email="pub_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden = User.objects.create_user(
        username="pub_warden", email="pub_warden@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
    )
    hostel = create_hostel(admin, {"name": "Pub Hall", "code": "PH", "hostel_type": HostelType.BOYS})
    block = create_block(admin, hostel, {"name": "P1", "gender_restriction": GenderRestriction.MALE})
    floor = create_floor(admin, block, {"floor_number": 0})
    r1 = create_room(admin, floor, {"room_number": "101", "room_type": RoomType.SINGLE, "capacity": 1})
    bed1 = create_bed(admin, r1, {"bed_number": "1", "status": BedStatus.AVAILABLE})
    r2 = create_room(admin, floor, {"room_number": "102", "room_type": RoomType.SINGLE, "capacity": 1})
    bed2 = create_bed(admin, r2, {"bed_number": "1", "status": BedStatus.AVAILABLE})
    assign_warden_to_hostel(admin, warden=warden, hostel=hostel, is_active=True)

    s1 = User.objects.create_user(username="pub_s1", email="ps1_pub@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s1, student_id="PUB-1", programme="B.Tech", year_of_study=2, gender=Gender.MALE)
    s2 = User.objects.create_user(username="pub_s2", email="ps2_pub@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s2, student_id="PUB-2", programme="B.Tech", year_of_study=2, gender=Gender.MALE)

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "Pub Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": [],
            "description": "",
        },
    )
    a1 = submit_application(s1, cycle)
    verify_application_documents(admin, a1, VerificationStatus.VERIFIED)

    run = execute_allocation_run(actor=admin, cycle=cycle, seed=42)
    draft = run.draft
    assignment = draft.assignments.get(application=a1)
    spare_bed = bed2 if assignment.bed_id == bed1.pk else bed1

    return {
        "admin": admin,
        "warden": warden,
        "hostel": hostel,
        "s1": s1,
        "s2": s2,
        "cycle": cycle,
        "app1": a1,
        "draft": draft,
        "assignment": assignment,
        "spare_bed": spare_bed,
    }


@pytest.mark.django_db
def test_unapproved_draft_cannot_be_published_even_by_hostel_admin(client, pub_env):
    admin = pub_env["admin"]
    warden = pub_env["warden"]
    hostel = pub_env["hostel"]
    draft = pub_env["draft"]
    s1 = pub_env["s1"]

    # Both Hostel Admin and Warden blocked from publishing unapproved draft
    for actor in (admin, warden):
        with pytest.raises(ValidationError):
            publish_draft_for_hostel(actor=actor, draft=draft, hostel=hostel)

    client.force_login(admin)
    client.post(reverse("publication:publish", args=[draft.pk, hostel.pk]))
    draft.refresh_from_db()
    assert draft.status == DraftStatus.DRAFT
    assert not HostelPublication.objects.exists()

    # Student sees NO published allocation prior to publication
    client.force_login(s1)
    res_html = client.get(reverse("publication:student_results")).content.decode()
    assert "No published hostel allocations" in res_html


@pytest.mark.django_db
def test_approved_draft_publishes_becomes_immutable_and_visible_to_owning_student(client, pub_env):
    warden = pub_env["warden"]
    hostel = pub_env["hostel"]
    draft = pub_env["draft"]
    assignment = pub_env["assignment"]
    spare_bed = pub_env["spare_bed"]
    s1 = pub_env["s1"]
    s2 = pub_env["s2"]

    approve_draft_for_hostel(actor=warden, draft=draft, hostel=hostel, comments="Approved")

    client.force_login(warden)
    pub_resp = client.post(reverse("publication:publish", args=[draft.pk, hostel.pk]))
    assert pub_resp.status_code == 302

    draft.refresh_from_db()
    assignment.refresh_from_db()
    assignment.bed.refresh_from_db()
    assignment.application.refresh_from_db()
    pub_env["cycle"].refresh_from_db()

    assert draft.status == DraftStatus.PUBLISHED
    assert pub_env["cycle"].status == CycleStatus.PUBLISHED
    assert assignment.bed.status == BedStatus.ALLOCATED
    assert assignment.application.status == ApplicationStatus.ALLOCATED
    assert HostelPublication.objects.filter(draft=draft, hostel=hostel).exists()

    # Published allocations are immutable through normal workflows
    with pytest.raises(ValidationError):
        reassign_assignment_bed(actor=warden, assignment=assignment, new_bed=spare_bed, reason="Late move")
    with pytest.raises(ValidationError):
        approve_draft_for_hostel(actor=warden, draft=draft, hostel=hostel)

    # Owning student sees published allocation; another student does not
    client.force_login(s1)
    s1_html = client.get(reverse("publication:student_results")).content.decode()
    assert "Pub Hall" in s1_html
    assert 'href="#"' not in s1_html

    client.force_login(s2)
    s2_html = client.get(reverse("publication:student_results")).content.decode()
    assert "Pub Hall" not in s2_html
