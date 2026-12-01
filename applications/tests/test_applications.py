"""Tests for student applications, duplicate rejection, document security, and RBAC."""
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import Gender, StudentProfile, User, UserRole
from applications.models import Application, ApplicationStatus, SupportingDocument, VerificationStatus
from applications.services import submit_application, upload_supporting_document, verify_application_documents
from cycles.models import CycleStatus, EligibilityRule, RuleOperator, RuleType
from cycles.services import create_cycle, create_eligibility_rule
from inventory.models import HostelType
from inventory.services import assign_warden_to_hostel, create_hostel


@pytest.fixture
def app_setup(db, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    admin = User.objects.create_user(
        username="app_admin",
        email="app_admin@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    warden_boys = User.objects.create_user(
        username="app_warden_b",
        email="app_wb@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )
    boys_hostel = create_hostel(admin, {"name": "Boys Hall", "code": "BH1", "hostel_type": HostelType.BOYS})
    assign_warden_to_hostel(admin, warden=warden_boys, hostel=boys_hostel, is_active=True)

    stu_male = User.objects.create_user(
        username="stu_m", email="stum@uni.edu", password="StrongPassword!9", role=UserRole.STUDENT
    )
    StudentProfile.objects.create(
        user=stu_male, student_id="S-M1", programme="B.Tech CSE", year_of_study=2, gender=Gender.MALE
    )
    stu_female = User.objects.create_user(
        username="stu_f", email="stuf@uni.edu", password="StrongPassword!9", role=UserRole.STUDENT
    )
    StudentProfile.objects.create(
        user=stu_female, student_id="S-F1", programme="B.Tech CSE", year_of_study=2, gender=Gender.FEMALE
    )

    today = timezone.localdate()
    open_cycle = create_cycle(
        admin,
        {
            "name": "Open Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=1),
            "closing_date": today + timedelta(days=5),
            "status": CycleStatus.OPEN,
            "required_documents": ["Student ID Card"],
            "description": "",
        },
    )
    create_eligibility_rule(
        admin,
        open_cycle,
        {
            "name": "Documents Must Be Verified",
            "rule_type": RuleType.DOCUMENT_VERIFICATION,
            "operator": RuleOperator.REQUIRED,
            "rule_value": {"required": True},
            "is_mandatory": True,
            "is_active": True,
        },
    )
    closed_cycle = create_cycle(
        admin,
        {
            "name": "Closed Cycle 2026",
            "academic_year": "2026-2027",
            "opening_date": today - timedelta(days=10),
            "closing_date": today - timedelta(days=2),
            "status": CycleStatus.CLOSED,
            "required_documents": [],
            "description": "",
        },
    )
    return {
        "admin": admin,
        "warden_boys": warden_boys,
        "stu_male": stu_male,
        "stu_female": stu_female,
        "open_cycle": open_cycle,
        "closed_cycle": closed_cycle,
    }


@pytest.mark.django_db
def test_duplicate_and_closed_applications_rejected(app_setup):
    stu = app_setup["stu_male"]
    open_cycle = app_setup["open_cycle"]
    closed_cycle = app_setup["closed_cycle"]

    app = submit_application(stu, open_cycle, "Need campus housing")
    assert app.status == ApplicationStatus.INELIGIBLE  # docs not yet verified

    with pytest.raises(ValidationError):
        submit_application(stu, open_cycle, "Duplicate attempt")

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Application.objects.create(student=stu, cycle=open_cycle)

    with pytest.raises(ValidationError):
        submit_application(stu, closed_cycle, "Late attempt")


@pytest.mark.django_db
def test_document_upload_security_student_isolation_and_admin_verification(client, app_setup):
    stu_m = app_setup["stu_male"]
    stu_f = app_setup["stu_female"]
    admin = app_setup["admin"]
    warden_boys = app_setup["warden_boys"]
    open_cycle = app_setup["open_cycle"]

    app_m = submit_application(stu_m, open_cycle)
    app_f = submit_application(stu_f, open_cycle)

    # Admin cannot mark VERIFIED while required document is missing
    with pytest.raises(ValidationError):
        verify_application_documents(admin, app_m, VerificationStatus.VERIFIED, "Looks ok")

    # Reject spoofed / invalid file uploads
    bad_exe = SimpleUploadedFile("malware.exe", b"MZ\x90\x00", content_type="application/octet-stream")
    with pytest.raises(ValidationError):
        upload_supporting_document(stu_m, app_m, "Student ID Card", bad_exe)

    fake_pdf = SimpleUploadedFile("fake.pdf", b"NOT_A_PDF_FILE", content_type="application/pdf")
    with pytest.raises(ValidationError):
        upload_supporting_document(stu_m, app_m, "Student ID Card", fake_pdf)

    # Valid PDF upload succeeds
    valid_pdf = SimpleUploadedFile("id_card.pdf", b"%PDF-1.4\n%Valid sample", content_type="application/pdf")
    doc = upload_supporting_document(stu_m, app_m, "Student ID Card", valid_pdf)
    assert SupportingDocument.objects.filter(pk=doc.pk, application=app_m).exists()

    # Student F cannot access, upload to, or download Student M's application/document
    client.force_login(stu_f)
    assert client.get(reverse("applications:detail", args=[app_m.pk])).status_code == 403
    assert client.get(reverse("applications:download_document", args=[doc.pk])).status_code == 403
    assert (
        client.post(
            reverse("applications:upload_document", args=[app_m.pk]),
            data={"document_type": "Student ID Card", "file": SimpleUploadedFile("x.pdf", b"%PDF-1.4")},
        ).status_code
        == 403
    )

    # Boys hostel warden can inspect male student's application, blocked from female student's and verification
    client.force_login(warden_boys)
    assert client.get(reverse("applications:detail", args=[app_m.pk])).status_code == 200
    assert client.get(reverse("applications:detail", args=[app_f.pk])).status_code == 403
    assert (
        client.post(
            reverse("applications:verify", args=[app_m.pk]),
            data={"decision": VerificationStatus.VERIFIED},
        ).status_code
        == 403
    )

    # Student M can download own document and view dashboard without dead links
    client.force_login(stu_m)
    dl = client.get(reverse("applications:download_document", args=[doc.pk]))
    assert dl.status_code == 200
    assert b"%PDF-1.4" in b"".join(dl.streaming_content)
    assert 'href="#"' not in client.get(reverse("accounts:student_dashboard")).content.decode()

    # Admin verifies documents -> application automatically re-evaluated as ELIGIBLE
    client.force_login(admin)
    resp = client.post(
        reverse("applications:verify", args=[app_m.pk]),
        data={"decision": VerificationStatus.VERIFIED, "notes": "ID verified"},
    )
    assert resp.status_code == 302
    app_m.refresh_from_db()
    assert app_m.document_verification_status == VerificationStatus.VERIFIED
    assert app_m.status == ApplicationStatus.ELIGIBLE
