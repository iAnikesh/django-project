"""Tests for immutable audit logging and role-scoped visibility."""
import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from accounts.models import User, UserRole
from audit.models import AuditEntry
from audit.services import get_audit_entries_for_user, log_audit_event


@pytest.mark.django_db
def test_audit_entries_are_immutable():
    admin = User.objects.create_user(
        username="audit_admin",
        email="aa@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
    )
    entry = log_audit_event(
        actor=admin,
        action="TEST_ACTION",
        entity_type="SystemSetting",
        entity_id="1",
        change_summary="Initial immutable event.",
    )
    assert entry.actor_username == "audit_admin"
    assert entry.actor_role == UserRole.HOSTEL_ADMIN

    entry.change_summary = "Tampered summary"
    with pytest.raises(PermissionDenied):
        entry.save()

    with pytest.raises(PermissionDenied):
        entry.delete()


@pytest.mark.django_db
def test_audit_visibility_scoped_by_role(client):
    student = User.objects.create_user(username="stu_a", email="stua@uni.edu", password="StrongPassword!9")
    warden = User.objects.create_user(
        username="wrd_a", email="wrda@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
    )
    admin = User.objects.create_user(
        username="adm_a", email="adma@uni.edu", password="StrongPassword!9", role=UserRole.HOSTEL_ADMIN
    )

    log_audit_event(actor=warden, action="WARDEN_EVENT", entity_type="User", entity_id=warden.pk, change_summary="Warden self event")
    log_audit_event(actor=admin, action="ADMIN_SYSTEM_EVENT", entity_type="SystemSetting", entity_id=1, change_summary="Admin system change")

    with pytest.raises(PermissionDenied):
        get_audit_entries_for_user(student)

    warden_qs = get_audit_entries_for_user(warden)
    assert warden_qs.filter(action="WARDEN_EVENT").exists()
    assert not warden_qs.filter(action="ADMIN_SYSTEM_EVENT").exists()

    admin_qs = get_audit_entries_for_user(admin)
    assert admin_qs.filter(action="WARDEN_EVENT").exists()
    assert admin_qs.filter(action="ADMIN_SYSTEM_EVENT").exists()

    client.force_login(admin)
    resp = client.get(reverse("audit:list"), {"q": "ADMIN_SYSTEM_EVENT"})
    assert resp.status_code == 200
    assert "ADMIN_SYSTEM_EVENT" in resp.content.decode()
    assert "WARDEN_EVENT" not in resp.content.decode()
