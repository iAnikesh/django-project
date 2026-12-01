"""Tests for allocation cycles, quotas, eligibility rule config, and RBAC."""
from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import QuotaCategory, User, UserRole
from cycles.models import AllocationCycle, CycleQuota, CycleStatus, EligibilityRule, RuleOperator, RuleType
from cycles.services import create_cycle, create_eligibility_rule, set_cycle_quota


@pytest.fixture
def cycle_users(db):
    admin = User.objects.create_user(
        username="cyc_admin",
        email="cyc_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden = User.objects.create_user(
        username="cyc_warden",
        email="cyc_warden@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )
    student = User.objects.create_user(
        username="cyc_student",
        email="cyc_student@uni.edu",
        password="StrongPassword!9",
        role=UserRole.STUDENT,
    )
    return {"admin": admin, "warden": warden, "student": student}


@pytest.mark.django_db
def test_cycle_quota_rule_creation_and_sqlite_constraints(cycle_users):
    admin = cycle_users["admin"]
    today = timezone.localdate()

    cycle = create_cycle(
        admin,
        {
            "name": "Autumn 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=10),
            "status": CycleStatus.OPEN,
            "required_documents": ["Student ID Card", "Fee Receipt"],
            "description": "Main intake",
        },
    )
    assert cycle.is_accepting_applications()

    set_cycle_quota(admin, cycle, QuotaCategory.GENERAL, 100)
    set_cycle_quota(admin, cycle, QuotaCategory.PWD, 10)
    assert CycleQuota.objects.filter(cycle=cycle).count() == 2

    rule = create_eligibility_rule(
        admin,
        cycle,
        {
            "name": "BTech/MTech Only",
            "rule_type": RuleType.PROGRAMME,
            "operator": RuleOperator.IN,
            "rule_value": {"values": ["B.Tech CSE", "M.Tech"]},
            "is_mandatory": True,
            "is_active": True,
        },
    )
    assert EligibilityRule.objects.filter(cycle=cycle, pk=rule.pk).exists()

    # SQLite CheckConstraint blocks closing_date < opening_date
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO cycles_allocationcycle
                    (name, academic_year, opening_date, closing_date, status, required_documents, description, created_at, updated_at)
                    VALUES ('BadWindow', '2026-2027', '2026-08-10', '2026-08-01', 'DRAFT', '[]', '', '2026-01-01', '2026-01-01')
                    """
                )


@pytest.mark.django_db
def test_cycle_permissions_and_draft_visibility(client, cycle_users):
    admin = cycle_users["admin"]
    today = timezone.localdate()
    draft_cycle = create_cycle(
        admin,
        {
            "name": "Hidden Draft Cycle",
            "academic_year": "2026-2027",
            "opening_date": today,
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.DRAFT,
            "required_documents": [],
            "description": "",
        },
    )

    for role_user in (cycle_users["student"], cycle_users["warden"]):
        client.force_login(role_user)
        assert client.get(reverse("cycles:create")).status_code == 403
        assert client.get(reverse("cycles:edit", args=[draft_cycle.pk])).status_code == 403
        assert client.post(reverse("cycles:quota_upsert", args=[draft_cycle.pk])).status_code == 403
        assert client.post(reverse("cycles:rule_create", args=[draft_cycle.pk])).status_code == 403
        assert client.get(reverse("cycles:detail", args=[draft_cycle.pk])).status_code == 403
        assert "Hidden Draft Cycle" not in client.get(reverse("cycles:list")).content.decode()

    client.force_login(admin)
    resp = client.post(
        reverse("cycles:create"),
        data={
            "name": "Spring 2027",
            "academic_year": "2026-2027",
            "opening_date": today.isoformat(),
            "closing_date": (today + timedelta(days=14)).isoformat(),
            "status": CycleStatus.OPEN,
            "required_documents_text": "ID Card, Fee Receipt",
            "description": "Spring intake",
        },
    )
    assert resp.status_code == 302
    created = AllocationCycle.objects.get(name="Spring 2027")
    assert created.required_documents == ["ID Card", "Fee Receipt"]
