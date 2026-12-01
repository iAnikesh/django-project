"""Tests for synchronous SQLite notifications, Django email dispatch, and lifecycle triggers."""
from datetime import timedelta

import pytest
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, StudentProfile, User, UserRole
from accounts.services import get_system_settings
from allocation.services import execute_allocation_run
from applications.models import VerificationStatus
from applications.services import submit_application, verify_application_documents
from audit.models import AuditEntry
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
from notifications.models import Notification, NotificationCategory
from notifications.services import mark_notification_read, notify_user
from publication.services import publish_draft_for_hostel
from review.services import approve_draft_for_hostel


@pytest.mark.django_db
def test_notify_user_persists_sqlite_and_respects_email_setting():
    student = User.objects.create_user(
        username="notif_stu1",
        email="notif_stu1@uni.edu",
        password="StrongPassword!9",
        role=UserRole.STUDENT,
    )
    mail.outbox.clear()

    n1 = notify_user(
        recipient=student,
        title="Welcome Alert",
        message="Hostel portal is open.",
        category=NotificationCategory.SYSTEM,
    )
    assert n1.email_sent is True
    assert len(mail.outbox) == 1
    assert "Welcome Alert" in mail.outbox[0].subject
    assert mail.outbox[0].to == ["notif_stu1@uni.edu"]

    cfg = get_system_settings()
    cfg.email_notifications_enabled = False
    cfg.save(update_fields=["email_notifications_enabled"])

    mail.outbox.clear()
    n2 = notify_user(
        recipient=student,
        title="In-App Only",
        message="Stored in SQLite only when email toggle is off.",
        category=NotificationCategory.SYSTEM,
    )
    assert n2.email_sent is False
    assert Notification.objects.filter(recipient=student).count() == 2
    assert len(mail.outbox) == 0


@pytest.mark.django_db
def test_lifecycle_hooks_emit_notifications_across_submission_approval_publication_and_waitlist():
    admin = User.objects.create_user(
        username="notif_admin",
        email="notif_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden = User.objects.create_user(
        username="notif_warden",
        email="notif_warden@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )
    hostel = create_hostel(admin, {"name": "Notif Hall", "code": "NH", "hostel_type": HostelType.BOYS})
    block = create_block(admin, hostel, {"name": "B1", "gender_restriction": GenderRestriction.MALE})
    floor = create_floor(admin, block, {"floor_number": 0})
    room = create_room(admin, floor, {"room_number": "101", "room_type": RoomType.SINGLE, "capacity": 1})
    create_bed(admin, room, {"bed_number": "1", "status": BedStatus.AVAILABLE})
    assign_warden_to_hostel(admin, warden=warden, hostel=hostel, is_active=True)

    s1 = User.objects.create_user(username="ns_alloc", email="nsa@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s1, student_id="NA-1", programme="B.Tech", year_of_study=1, gender=Gender.MALE)
    s2 = User.objects.create_user(username="ns_wait", email="nsw@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=s2, student_id="NA-2", programme="B.Tech", year_of_study=1, gender=Gender.MALE)

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "Notif Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": [],
            "description": "",
        },
    )

    a1 = submit_application(s1, cycle)
    assert Notification.objects.filter(recipient=s1, category=NotificationCategory.APPLICATION).count() == 1

    verify_application_documents(admin, a1, VerificationStatus.VERIFIED)
    assert Notification.objects.filter(recipient=s1, category=NotificationCategory.ELIGIBILITY).count() == 1

    a2 = submit_application(s2, cycle)
    verify_application_documents(admin, a2, VerificationStatus.VERIFIED)

    run = execute_allocation_run(actor=admin, cycle=cycle, seed=42)
    draft = run.draft
    approve_draft_for_hostel(actor=warden, draft=draft, hostel=hostel, comments="Ready")
    assert Notification.objects.filter(recipient=admin, category=NotificationCategory.ALLOCATION).count() == 1

    publish_draft_for_hostel(actor=admin, draft=draft, hostel=hostel)
    assert Notification.objects.filter(category=NotificationCategory.PUBLICATION).count() == 1
    assert Notification.objects.filter(category=NotificationCategory.WAITLIST).count() == 1


@pytest.mark.django_db
def test_notification_inbox_isolation_rbac_and_admin_dispatch(client):
    admin = User.objects.create_user(
        username="nd_admin",
        email="nd_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden = User.objects.create_user(
        username="nd_warden",
        email="nd_warden@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )
    s1 = User.objects.create_user(username="nd_s1", email="nds1@uni.edu", password="StrongPassword!9")
    s2 = User.objects.create_user(username="nd_s2", email="nds2@uni.edu", password="StrongPassword!9")

    n_s1 = notify_user(recipient=s1, title="Private S1", message="Only for s1")
    notify_user(recipient=s2, title="Private S2", message="Only for s2")

    # Student 2 cannot mark Student 1's notification read
    with pytest.raises(PermissionDenied):
        mark_notification_read(s2, n_s1)

    client.force_login(s2)
    resp = client.post(reverse("notifications:mark_read", args=[n_s1.pk]))
    assert resp.status_code == 403

    # Student 1 sees unread badge and own inbox only (no dead href="#")
    client.force_login(s1)
    inbox_html = client.get(reverse("notifications:inbox")).content.decode()
    assert "Private S1" in inbox_html
    assert "Private S2" not in inbox_html
    assert 'href="#"' not in inbox_html

    client.post(reverse("notifications:mark_read", args=[n_s1.pk]))
    n_s1.refresh_from_db()
    assert n_s1.is_read is True

    # Student and Warden cannot access Admin broadcast view
    assert client.get(reverse("notifications:manage")).status_code == 403
    client.force_login(warden)
    assert client.get(reverse("notifications:manage")).status_code == 403

    # Hostel Admin can broadcast to all students
    client.force_login(admin)
    manage_resp = client.get(reverse("notifications:manage"))
    assert manage_resp.status_code == 200
    assert 'href="#"' not in manage_resp.content.decode()

    mail.outbox.clear()
    post_resp = client.post(
        reverse("notifications:manage"),
        {
            "target_scope": "ALL_STUDENTS",
            "category": NotificationCategory.SYSTEM,
            "title": "Check-in Desk Schedule",
            "message": "Bring college ID card.",
            "send_email": "on",
        },
        follow=True,
    )
    assert post_resp.status_code == 200
    assert Notification.objects.filter(recipient=s1, title="Check-in Desk Schedule").exists()
    assert Notification.objects.filter(recipient=s2, title="Check-in Desk Schedule").exists()
    assert len(mail.outbox) == 2
    assert AuditEntry.objects.filter(action="NOTIFICATIONS_DISPATCHED").exists()

    # Mark all read for s1
    client.force_login(s1)
    client.post(reverse("notifications:mark_all_read"))
    assert Notification.objects.filter(recipient=s1, is_read=False).count() == 0
