"""Tests for configurable eligibility engine and stored rule explanations."""
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from accounts.models import FeeCategory, Gender, QuotaCategory, StudentProfile, User, UserRole
from applications.models import ApplicationStatus, VerificationStatus
from applications.services import submit_application, upload_supporting_document, verify_application_documents
from cycles.models import CycleStatus, RuleOperator, RuleType
from cycles.services import create_cycle, create_eligibility_rule
from eligibility.models import EligibilityResult
from eligibility.services import evaluate_application_eligibility, evaluate_cycle_applications
from inventory.models import BedStatus, GenderRestriction, HostelType, RoomType
from inventory.services import create_bed, create_block, create_floor, create_hostel, create_room


@pytest.mark.django_db
def test_eligibility_engine_evaluates_all_configurable_dimensions_and_stores_explanations(client, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    admin = User.objects.create_user(
        username="elig_admin",
        email="elig_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    stu_pass = User.objects.create_user(
        username="stu_pass", email="spass@uni.edu", password="StrongPassword!9", role=UserRole.STUDENT
    )
    StudentProfile.objects.create(
        user=stu_pass,
        student_id="E-001",
        programme="B.Tech CSE",
        year_of_study=2,
        gender=Gender.MALE,
        fee_category=FeeCategory.REGULAR,
        quota_category=QuotaCategory.PWD,
        requires_accessibility=True,
    )
    stu_fail = User.objects.create_user(
        username="stu_fail", email="sfail@uni.edu", password="StrongPassword!9", role=UserRole.STUDENT
    )
    StudentProfile.objects.create(
        user=stu_fail,
        student_id="E-002",
        programme="MBA",
        year_of_study=1,
        gender=Gender.MALE,
        fee_category=FeeCategory.SPONSORED,
        quota_category=QuotaCategory.GENERAL,
        requires_accessibility=False,
    )

    # Create accessible bed inventory for ACCESSIBILITY rule check
    hostel = create_hostel(admin, {"name": "Main Hall", "code": "MH", "hostel_type": HostelType.COED})
    block = create_block(admin, hostel, {"name": "A", "gender_restriction": GenderRestriction.MIXED})
    floor = create_floor(admin, block, {"floor_number": 0})
    room = create_room(admin, floor, {"room_number": "G1", "room_type": RoomType.SINGLE, "capacity": 1, "is_accessible": True})
    create_bed(admin, room, {"bed_number": "1", "status": BedStatus.AVAILABLE, "is_accessible": True})

    today = timezone.localdate()
    cycle = create_cycle(
        admin,
        {
            "name": "Policy Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": ["ID Card"],
            "description": "",
        },
    )
    create_eligibility_rule(
        admin,
        cycle,
        {
            "name": "Engineering Programmes",
            "rule_type": RuleType.PROGRAMME,
            "operator": RuleOperator.IN,
            "rule_value": {"values": ["B.Tech CSE", "M.Tech"]},
        },
    )
    create_eligibility_rule(
        admin,
        cycle,
        {
            "name": "Minimum Year 2",
            "rule_type": RuleType.YEAR_OF_STUDY,
            "operator": RuleOperator.MIN,
            "rule_value": {"value": 2},
        },
    )
    create_eligibility_rule(
        admin,
        cycle,
        {
            "name": "Exclude Sponsored Fee",
            "rule_type": RuleType.FEE_CATEGORY,
            "operator": RuleOperator.NOT_IN,
            "rule_value": {"values": [FeeCategory.SPONSORED]},
        },
    )
    create_eligibility_rule(
        admin,
        cycle,
        {
            "name": "Allowed Quotas",
            "rule_type": RuleType.QUOTA_CATEGORY,
            "operator": RuleOperator.IN,
            "rule_value": {"values": [QuotaCategory.GENERAL, QuotaCategory.PWD]},
        },
    )
    create_eligibility_rule(
        admin,
        cycle,
        {
            "name": "Accessibility Bed Availability",
            "rule_type": RuleType.ACCESSIBILITY,
            "operator": RuleOperator.REQUIRED,
            "rule_value": {"required": True},
        },
    )
    create_eligibility_rule(
        admin,
        cycle,
        {
            "name": "Document Verification Required",
            "rule_type": RuleType.DOCUMENT_VERIFICATION,
            "operator": RuleOperator.REQUIRED,
            "rule_value": {"required": True},
        },
    )

    app_pass = submit_application(stu_pass, cycle)
    app_fail = submit_application(stu_fail, cycle)

    upload_supporting_document(
        stu_pass,
        app_pass,
        "ID Card",
        SimpleUploadedFile("id.pdf", b"%PDF-1.4\nSample", content_type="application/pdf"),
    )
    verify_application_documents(admin, app_pass, VerificationStatus.VERIFIED)

    summary = evaluate_cycle_applications(admin, cycle)
    assert summary == {"total": 2, "eligible": 1, "ineligible": 1}

    app_pass.refresh_from_db()
    app_fail.refresh_from_db()
    assert app_pass.status == ApplicationStatus.ELIGIBLE
    assert app_fail.status == ApplicationStatus.INELIGIBLE

    latest_batch = app_fail.eligibility_results.first().evaluation_batch
    fail_results = EligibilityResult.objects.filter(application=app_fail, evaluation_batch=latest_batch)
    assert fail_results.count() == 6
    assert fail_results.filter(passed=False).count() == 4  # programme, year, fee, doc verification
    for res in fail_results:
        assert res.rule_name
        assert res.explanation
        assert res.evaluated_at is not None

    # Student cannot trigger manual eligibility evaluation (403)
    client.force_login(stu_pass)
    assert client.post(reverse("eligibility:evaluate_application", args=[app_pass.pk])).status_code == 403
    assert client.post(reverse("eligibility:evaluate_cycle", args=[cycle.pk])).status_code == 403

    # Student sees rule-by-rule explanations on own application detail page
    detail_html = client.get(reverse("applications:detail", args=[app_pass.pk])).content.decode()
    assert "Engineering Programmes" in detail_html
    assert "Minimum Year 2" in detail_html
    assert 'href="#"' not in detail_html
