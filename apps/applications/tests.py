"""Stage 4 tests for applications, document security, verification, and eligibility evaluation."""
from datetime import timedelta
import tempfile

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Gender, StudentProfile, User, UserRole
from apps.applications.models import ApplicationStatus, VerificationStatus
from apps.applications.services import (
    compute_pairwise_compatibility,
    save_application_preferences,
    save_compatibility_response,
    submit_application,
    upload_application_document,
    verify_application_documents,
)
from apps.hostel.models import AllocationCycle, CycleStatus, Hostel, HostelType, RoomType


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class ApplicationsDocumentsEligibilityTests(TestCase):
    """Verify duplicate prevention, magic-byte file security, isolation, and eligibility checks."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="app_admin", email="aa@uni.edu", password="StrongPassword!9", role=UserRole.HOSTEL_ADMIN, is_staff=True
        )
        self.s1 = User.objects.create_user(username="app_s1", email="as1@uni.edu", password="StrongPassword!9")
        StudentProfile.objects.create(
            user=self.s1, student_id="2026A1", programme="B.Tech CSE", year_of_study=2, gender=Gender.MALE
        )
        self.s2 = User.objects.create_user(username="app_s2", email="as2@uni.edu", password="StrongPassword!9")
        StudentProfile.objects.create(
            user=self.s2, student_id="2026A2", programme="BA History", year_of_study=2, gender=Gender.FEMALE
        )
        today = timezone.localdate()
        self.cycle = AllocationCycle.objects.create(
            name="Intake 2026",
            academic_year="2026-2027",
            opening_date=today - timedelta(days=1),
            closing_date=today + timedelta(days=5),
            status=CycleStatus.OPEN,
            required_documents=["ID Card"],
            eligible_programmes="B.Tech CSE",
            min_year_of_study=1,
            max_year_of_study=4,
            require_document_verification=True,
        )

    def test_duplicate_rejected_and_document_magic_bytes_and_download_isolation(self):
        app = submit_application(self.s1, self.cycle)
        with self.assertRaises(ValidationError):
            submit_application(self.s1, self.cycle)

        # Fake PDF payload rejected by magic-byte check
        fake_pdf = SimpleUploadedFile("id.pdf", b"NOT_A_PDF_BYTES", content_type="application/pdf")
        with self.assertRaises(ValidationError):
            upload_application_document(self.s1, app, "ID Card", fake_pdf)

        valid_pdf = SimpleUploadedFile("id.pdf", b"%PDF-1.4\n%test\n", content_type="application/pdf")
        doc = upload_application_document(self.s1, app, "ID Card", valid_pdf)

        # Other student blocked from downloading document (403)
        self.client.force_login(self.s2)
        self.assertEqual(self.client.get(reverse("applications:download_document", args=[doc.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("applications:detail", args=[app.pk])).status_code, 403)

        # Admin verification marks s1 ELIGIBLE
        verify_application_documents(self.admin, app, VerificationStatus.VERIFIED, "Looks good")
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.ELIGIBLE)

        # Programme mismatch makes s2 INELIGIBLE even after upload/verification
        app2 = submit_application(self.s2, self.cycle)
        valid_pdf2 = SimpleUploadedFile("id2.pdf", b"%PDF-1.4\n%s2\n", content_type="application/pdf")
        upload_application_document(self.s2, app2, "ID Card", valid_pdf2)
        verify_application_documents(self.admin, app2, VerificationStatus.VERIFIED)
        app2.refresh_from_db()
        self.assertEqual(app2.status, ApplicationStatus.INELIGIBLE)

    def test_preferences_gender_validation_and_compatibility_privacy_and_scoring(self):
        boys_h = Hostel.objects.create(name="Boys Hall", code="BH", hostel_type=HostelType.BOYS)
        girls_h = Hostel.objects.create(name="Girls Hall", code="GH", hostel_type=HostelType.GIRLS)

        app1 = submit_application(self.s1, self.cycle)
        app2 = submit_application(self.s2, self.cycle)

        # Male student cannot pick a girls hostel
        with self.assertRaises(ValidationError):
            save_application_preferences(self.s1, app1, {"preferred_hostel_1": girls_h})

        pref = save_application_preferences(
            self.s1,
            app1,
            {
                "preferred_hostel_1": boys_h,
                "preferred_room_type": RoomType.DOUBLE,
            },
        )
        self.assertEqual(pref.ranked_hostel_ids(), [boys_h.pk])

        # Consent mandatory for questionnaire
        with self.assertRaises(ValidationError):
            save_compatibility_response(
                self.s1,
                app1,
                {
                    "consent_given": False,
                    "sleep_schedule": 3,
                    "study_habits": 3,
                    "noise_preference": 2,
                    "cleanliness": 4,
                    "daily_routine": 3,
                },
            )

        save_compatibility_response(
            self.s1,
            app1,
            {
                "consent_given": True,
                "sleep_schedule": 2,
                "study_habits": 2,
                "noise_preference": 2,
                "cleanliness": 4,
                "daily_routine": 3,
            },
        )
        save_compatibility_response(
            self.s2,
            app2,
            {
                "consent_given": True,
                "sleep_schedule": 2,
                "study_habits": 2,
                "noise_preference": 2,
                "cleanliness": 4,
                "daily_routine": 3,
            },
        )
        app1.refresh_from_db()
        app2.refresh_from_db()
        self.assertEqual(compute_pairwise_compatibility(app1, app2), 1.0)

        # Privacy isolation: neither Admin nor Student 2 may open Student 1's questionnaire
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("applications:compatibility", args=[app1.pk])).status_code, 403)
        self.client.force_login(self.s2)
        self.assertEqual(self.client.get(reverse("applications:compatibility", args=[app1.pk])).status_code, 403)

        # Student 1 can view and delete own questionnaire
        self.client.force_login(self.s1)
        self.assertEqual(self.client.get(reverse("applications:compatibility", args=[app1.pk])).status_code, 200)
        self.client.post(reverse("applications:compatibility_delete", args=[app1.pk]))
        app1.refresh_from_db()
        self.assertIsNone(getattr(app1, "compatibility_response", None))

        # Document upload form renders Document Type as a dropdown with Student ID Card and cycle docs
        detail_resp = self.client.get(reverse("applications:detail", args=[app1.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, '<select name="document_type"')
        self.assertContains(detail_resp, "Student ID Card")
        self.assertContains(detail_resp, "ID Card")
