"""Tests for Warden draft review, mandatory-reason bed overrides, and approvals."""
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, StudentProfile, User, UserRole
from allocation.models import DraftStatus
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
from review.models import Approval, Override
from review.services import approve_draft_for_hostel, reassign_assignment_bed


@pytest.fixture
def review_env(db):
    admin = User.objects.create_user(
        username="rev_admin",
        email="rev_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden_a = User.objects.create_user(
        username="rev_wa", email="rev_wa@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
    )
    warden_b = User.objects.create_user(
        username="rev_wb", email="rev_wb@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
    )

    h_a = create_hostel(admin, {"name": "Hostel A", "code": "HA", "hostel_type": HostelType.BOYS})
    b_a = create_block(admin, h_a, {"name": "A", "gender_restriction": GenderRestriction.MALE})
    f_a = create_floor(admin, b_a, {"floor_number": 0})
    r_a1 = create_room(admin, f_a, {"room_number": "A1", "room_type": RoomType.SINGLE, "capacity": 1, "is_accessible": True})
    bed_a1 = create_bed(admin, r_a1, {"bed_number": "1", "status": BedStatus.AVAILABLE, "is_accessible": True})
    r_a2 = create_room(admin, f_a, {"room_number": "A2", "room_type": RoomType.SINGLE, "capacity": 1, "is_accessible": True})
    bed_a2 = create_bed(admin, r_a2, {"bed_number": "1", "status": BedStatus.AVAILABLE, "is_accessible": True})
    r_a3_noa11y = create_room(admin, f_a, {"room_number": "A3", "room_type": RoomType.SINGLE, "capacity": 1, "is_accessible": False})
    bed_a3_noa11y = create_bed(admin, r_a3_noa11y, {"bed_number": "1", "status": BedStatus.AVAILABLE, "is_accessible": False})
    assign_warden_to_hostel(admin, warden=warden_a, hostel=h_a, is_active=True)

    h_b = create_hostel(admin, {"name": "Hostel B", "code": "HB", "hostel_type": HostelType.GIRLS})
    b_b = create_block(admin, h_b, {"name": "B", "gender_restriction": GenderRestriction.FEMALE})
    f_b = create_floor(admin, b_b, {"floor_number": 0})
    r_b1 = create_room(admin, f_b, {"room_number": "B1", "room_type": RoomType.SINGLE, "capacity": 1})
    bed_b1 = create_bed(admin, r_b1, {"bed_number": "1", "status": BedStatus.AVAILABLE})
    assign_warden_to_hostel(admin, warden=warden_b, hostel=h_b, is_active=True)

    stu_m = User.objects.create_user(username="rev_sm", email="rsm@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(
        user=stu_m, student_id="RM-1", programme="B.Tech", year_of_study=1, gender=Gender.MALE, requires_accessibility=True
    )

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "Review Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": [],
            "description": "",
        },
    )
    app_m = submit_application(stu_m, cycle)
    verify_application_documents(admin, app_m, VerificationStatus.VERIFIED)

    run = execute_allocation_run(actor=admin, cycle=cycle, seed=42)
    draft = run.draft
    assignment = draft.assignments.get(application=app_m)
    alt_bed = bed_a2 if assignment.bed_id == bed_a1.pk else bed_a1

    return {
        "admin": admin,
        "warden_a": warden_a,
        "warden_b": warden_b,
        "h_a": h_a,
        "h_b": h_b,
        "alt_bed": alt_bed,
        "bed_a3_noa11y": bed_a3_noa11y,
        "bed_b1": bed_b1,
        "stu_m": stu_m,
        "draft": draft,
        "assignment": assignment,
    }


@pytest.mark.django_db
def test_override_requires_reason_and_enforces_hard_constraints(client, review_env):
    warden_a = review_env["warden_a"]
    warden_b = review_env["warden_b"]
    admin = review_env["admin"]
    stu_m = review_env["stu_m"]
    assignment = review_env["assignment"]
    alt_bed = review_env["alt_bed"]

    # Override without a reason rejected by service & SQLite constraint
    with pytest.raises(ValidationError):
        reassign_assignment_bed(actor=warden_a, assignment=assignment, new_bed=alt_bed, reason="   ")

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO review_override (original_assignment_id, warden_id, old_bed_id, new_bed_id, reason, overridden_at)
                    VALUES (%s, %s, %s, %s, '', '2026-01-01 00:00:00')
                    """,
                    [assignment.pk, warden_a.pk, assignment.bed_id, alt_bed.pk],
                )

    # Hard constraint (accessibility) cannot be bypassed by override
    with pytest.raises(ValidationError):
        reassign_assignment_bed(
            actor=warden_a,
            assignment=assignment,
            new_bed=review_env["bed_a3_noa11y"],
            reason="Attempt non-accessible bed",
        )

    # Unauthorized warden, student, and admin cannot perform warden overrides
    for bad_actor in (warden_b, stu_m, admin):
        with pytest.raises(PermissionDenied):
            reassign_assignment_bed(actor=bad_actor, assignment=assignment, new_bed=alt_bed, reason="Unauthorized")

    # Valid override via HTTP POST succeeds
    client.force_login(warden_a)
    resp = client.post(
        reverse("review:reassign", args=[assignment.pk]),
        data={"new_bed": alt_bed.pk, "reason": "Closer to medical ramp"},
    )
    assert resp.status_code == 302
    assignment.refresh_from_db()
    assert assignment.bed_id == alt_bed.pk
    assert assignment.is_override is True
    assert Override.objects.filter(original_assignment=assignment, warden=warden_a, new_bed=alt_bed).exists()


@pytest.mark.django_db
def test_warden_approval_governance_and_admin_cannot_self_approve(client, review_env):
    warden_a = review_env["warden_a"]
    warden_b = review_env["warden_b"]
    admin = review_env["admin"]
    draft = review_env["draft"]
    h_a = review_env["h_a"]

    # Admin & unauthorized warden cannot approve draft
    for bad_actor in (admin, warden_b):
        with pytest.raises(PermissionDenied):
            approve_draft_for_hostel(actor=bad_actor, draft=draft, hostel=h_a, comments="Nope")

    client.force_login(admin)
    assert client.post(reverse("review:approve", args=[draft.pk, h_a.pk]), data={"comments": "Bypass"}).status_code == 403

    # Assigned warden approves draft -> status transitions to APPROVED
    client.force_login(warden_a)
    resp = client.post(
        reverse("review:approve", args=[draft.pk, h_a.pk]),
        data={"comments": "Reviewed and verified"},
    )
    assert resp.status_code == 302
    draft.refresh_from_db()
    assert draft.status == DraftStatus.APPROVED
    assert Approval.objects.filter(draft=draft, hostel=h_a, approving_warden=warden_a).exists()
