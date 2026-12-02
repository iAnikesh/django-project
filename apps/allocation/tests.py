"""Stage 6 tests for deterministic allocation engine, hard constraints, CLI command, and rollback."""
from datetime import timedelta
from io import StringIO
import tempfile
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Gender, QuotaCategory, StudentProfile, User, UserRole
from apps.allocation.models import (
    AllocationAssignment,
    AllocationDraft,
    AllocationLetter,
    AllocationRun,
    Approval,
    AuditLog,
    DraftStatus,
    Override,
    RunStatus,
    WaitlistEntry,
    WaitlistStatus,
)
from apps.allocation.pdf import WeasyPrintUnavailableError, get_or_generate_allocation_letter
from apps.allocation.services import (
    approve_draft_for_hostel,
    execute_allocation_run,
    get_published_assignments_for_student,
    promote_waitlist_entry,
    publish_draft_for_hostel,
    reassign_assignment_bed,
    remove_waitlist_entry,
)
from apps.notifications.models import Notification, NotificationCategory
from apps.applications.models import Application, ApplicationStatus, VerificationStatus
from apps.applications.services import (
    save_application_preferences,
    save_compatibility_response,
    submit_application,
    verify_application_documents,
)
from apps.hostel.models import (
    AllocationCycle,
    Bed,
    BedStatus,
    Block,
    CycleStatus,
    Floor,
    GenderRestriction,
    Hostel,
    HostelType,
    Room,
    RoomType,
    WardenAssignment,
)


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class AllocationEngineTests(TestCase):
    """Verify deterministic allocation, hard constraints, CLI run_allocation, and atomic rollback."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="eng_admin", email="ea@uni.edu", password="StrongPassword!9", role=UserRole.HOSTEL_ADMIN, is_staff=True
        )
        self.hostel = Hostel.objects.create(name="Cedar Hall", code="CD", hostel_type=HostelType.BOYS)
        block = Block.objects.create(hostel=self.hostel, name="B1", gender_restriction=GenderRestriction.MALE)
        floor = Floor.objects.create(block=block, floor_number=0)
        r1 = Room.objects.create(floor=floor, room_number="101", room_type=RoomType.SINGLE, capacity=1, is_accessible=True)
        self.bed_acc = Bed.objects.create(room=r1, bed_number="1", status=BedStatus.AVAILABLE, is_accessible=True)
        r2 = Room.objects.create(floor=floor, room_number="102", room_type=RoomType.SINGLE, capacity=1, is_accessible=False)
        self.bed_std = Bed.objects.create(room=r2, bed_number="1", status=BedStatus.AVAILABLE, is_accessible=False)

        today = timezone.localdate()
        self.cycle = AllocationCycle.objects.create(
            name="Alloc 2026",
            academic_year="2026-2027",
            opening_date=today - timedelta(days=1),
            closing_date=today + timedelta(days=5),
            status=CycleStatus.OPEN,
            require_document_verification=True,
        )

        # Two eligible male students + 1 female student (cannot take BOYS beds)
        self.s_acc = User.objects.create_user(username="stu_acc", email="sa@uni.edu", password="StrongPassword!9")
        StudentProfile.objects.create(
            user=self.s_acc, student_id="S-ACC", programme="B.Tech", year_of_study=1, gender=Gender.MALE, requires_accessibility=True
        )
        self.s_std = User.objects.create_user(username="stu_std", email="ss@uni.edu", password="StrongPassword!9")
        StudentProfile.objects.create(
            user=self.s_std, student_id="S-STD", programme="B.Tech", year_of_study=1, gender=Gender.MALE
        )
        self.s_fem = User.objects.create_user(username="stu_fem", email="sf@uni.edu", password="StrongPassword!9")
        StudentProfile.objects.create(
            user=self.s_fem, student_id="S-FEM", programme="B.Tech", year_of_study=1, gender=Gender.FEMALE
        )

        for u in (self.s_acc, self.s_std, self.s_fem):
            app = submit_application(u, self.cycle)
            save_application_preferences(u, app, {"preferred_room_type": RoomType.SINGLE})
            save_compatibility_response(
                u, app, {"consent_given": True, "sleep_schedule": 3, "study_habits": 3, "noise_preference": 2, "cleanliness": 4, "daily_routine": 3}
            )
            verify_application_documents(self.admin, app, VerificationStatus.VERIFIED)

    def test_hard_constraints_deterministic_seed_and_waitlist(self):
        run1 = execute_allocation_run(actor=self.admin, cycle=self.cycle, seed=123)
        self.assertEqual(run1.status, RunStatus.COMPLETED)
        self.assertEqual(run1.draft.status, DraftStatus.DRAFT)
        self.assertEqual(run1.allocated_count, 2)
        self.assertEqual(run1.waitlisted_count, 1)

        # Accessibility student got the accessible bed; female student went to waitlist
        acc_assign = AllocationAssignment.objects.get(draft=run1.draft, application__student=self.s_acc)
        self.assertEqual(acc_assign.bed, self.bed_acc)
        wl = WaitlistEntry.objects.get(cycle=self.cycle)
        self.assertEqual(wl.application.student, self.s_fem)

        # Same seed produces identical assignment mapping
        self.cycle.status = CycleStatus.OPEN
        self.cycle.save(update_fields=["status"])
        run2 = execute_allocation_run(actor=self.admin, cycle=self.cycle, seed=123)
        map1 = list(run1.draft.assignments.order_by("application_id").values_list("application_id", "bed_id", "score"))
        map2 = list(run2.draft.assignments.order_by("application_id").values_list("application_id", "bed_id", "score"))
        self.assertEqual(map1, map2)

    def test_failed_run_rolls_back_draft_while_preserving_error(self):
        with self.assertRaises(RuntimeError):
            execute_allocation_run(actor=self.admin, cycle=self.cycle, seed=42, simulate_failure=True)
        run = AllocationRun.objects.order_by("-id").first()
        self.assertEqual(run.status, RunStatus.FAILED)
        self.assertIn("Simulated", run.error_details)
        self.assertEqual(AllocationDraft.objects.count(), 0)
        self.assertEqual(AllocationAssignment.objects.count(), 0)

    def test_management_command_run_allocation(self):
        out = StringIO()
        call_command("run_allocation", cycle_id=self.cycle.pk, seed=99, username=self.admin.username, stdout=out)
        self.assertIn("completed cleanly", out.getvalue())
        self.assertEqual(AllocationRun.objects.count(), 1)
        self.client.force_login(self.s_acc)
        self.assertEqual(self.client.get(reverse("allocation:run_list")).status_code, 403)

    def test_governance_override_approval_and_publication_immutability(self):
        warden = User.objects.create_user(
            username="gov_warden", email="gw@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
        )
        WardenAssignment.objects.create(warden=warden, hostel=self.hostel, is_active=True)

        # Extra bed in Hostel for valid reassignment
        spare_room = Room.objects.create(
            floor=self.bed_std.room.floor,
            room_number="103",
            room_type=RoomType.SINGLE,
            capacity=1,
            is_accessible=True,
        )
        spare_bed = Bed.objects.create(room=spare_room, bed_number="1", status=BedStatus.AVAILABLE, is_accessible=True)

        run = execute_allocation_run(actor=self.admin, cycle=self.cycle, seed=42)
        draft = run.draft
        assign_std = AllocationAssignment.objects.get(draft=draft, application__student=self.s_std)

        # Draft results hidden from student until published
        self.assertEqual(get_published_assignments_for_student(self.s_std).count(), 0)

        # Unapproved draft cannot be published even by Hostel Admin
        with self.assertRaises(ValidationError):
            publish_draft_for_hostel(actor=self.admin, draft=draft, hostel=self.hostel)

        # Hostel Admin cannot self-approve
        with self.assertRaises(PermissionDenied):
            approve_draft_for_hostel(actor=self.admin, draft=draft, hostel=self.hostel)

        # Override requires non-empty reason and checks hard constraints
        with self.assertRaises(ValidationError):
            reassign_assignment_bed(actor=warden, assignment=assign_std, new_bed=spare_bed, reason="   ")
        reassign_assignment_bed(actor=warden, assignment=assign_std, new_bed=spare_bed, reason="Medical quiet wing")
        self.assertEqual(Override.objects.count(), 1)

        # Warden approves and publishes -> bed + app allocated, immutable afterwards
        approve_draft_for_hostel(actor=warden, draft=draft, hostel=self.hostel, comments="Approved by warden")
        publish_draft_for_hostel(actor=warden, draft=draft, hostel=self.hostel)

        draft.refresh_from_db()
        spare_bed.refresh_from_db()
        self.assertEqual(draft.status, DraftStatus.PUBLISHED)
        self.assertEqual(spare_bed.status, BedStatus.ALLOCATED)
        self.assertEqual(get_published_assignments_for_student(self.s_std).count(), 1)

        with self.assertRaises(ValidationError):
            reassign_assignment_bed(actor=warden, assignment=assign_std, new_bed=self.bed_std, reason="Late change")

    def test_waitlist_promotion_pdf_letter_and_lifecycle_notifications(self):
        warden = User.objects.create_user(
            username="wl_warden", email="wlw@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
        )
        WardenAssignment.objects.create(warden=warden, hostel=self.hostel, is_active=True)

        # Third male student will be waitlisted initially (only 2 beds in BOYS hostel initially)
        s_male3 = User.objects.create_user(username="stu_m3", email="sm3@uni.edu", password="StrongPassword!9")
        StudentProfile.objects.create(
            user=s_male3, student_id="S-M3", programme="B.Tech", year_of_study=1, gender=Gender.MALE
        )
        app3 = submit_application(s_male3, self.cycle)
        verify_application_documents(self.admin, app3, VerificationStatus.VERIFIED)

        run = execute_allocation_run(actor=self.admin, cycle=self.cycle, seed=42)
        draft = run.draft
        assign1 = AllocationAssignment.objects.get(draft=draft, application__student=self.s_std)

        # Unpublished assignment cannot generate PDF letter
        with self.assertRaises(ValidationError):
            get_or_generate_allocation_letter(assign1)

        approve_draft_for_hostel(actor=warden, draft=draft, hostel=self.hostel)
        self.assertTrue(
            Notification.objects.filter(recipient=self.admin, category=NotificationCategory.ALLOCATION).exists()
        )
        publish_draft_for_hostel(actor=warden, draft=draft, hostel=self.hostel)
        self.assertTrue(
            Notification.objects.filter(recipient=self.s_std, category=NotificationCategory.PUBLICATION).exists()
        )
        self.assertTrue(
            Notification.objects.filter(recipient=s_male3, category=NotificationCategory.WAITLIST).exists()
        )

        # Other student blocked from downloading s_std's allocation letter
        self.client.force_login(self.s_fem)
        self.assertEqual(self.client.get(reverse("allocation:letter_pdf", args=[assign1.pk])).status_code, 403)

        # Mock WeasyPrint PDF byte generation and verify download returns application/pdf + AllocationLetter
        self.client.force_login(self.s_std)
        with patch(
            "apps.allocation.pdf.generate_pdf_bytes_via_weasyprint",
            return_value=b"%PDF-1.4\n%MockAllocationLetter\n",
        ):
            pdf_resp = self.client.get(reverse("allocation:letter_pdf", args=[assign1.pk]))
            self.assertEqual(pdf_resp.status_code, 200)
            self.assertEqual(pdf_resp["Content-Type"], "application/pdf")
            self.assertEqual(AllocationLetter.objects.filter(assignment=assign1).count(), 1)

        # Promote s_male3 when a new bed is added to Hostel
        extra_room = Room.objects.create(
            floor=self.bed_std.room.floor, room_number="104", room_type=RoomType.SINGLE, capacity=1
        )
        extra_bed = Bed.objects.create(room=extra_room, bed_number="1", status=BedStatus.AVAILABLE)
        wl_m3 = WaitlistEntry.objects.get(cycle=self.cycle, application=app3)
        promoted_assign = promote_waitlist_entry(actor=warden, entry=wl_m3, bed=extra_bed)
        wl_m3.refresh_from_db()
        extra_bed.refresh_from_db()
        self.assertEqual(wl_m3.status, WaitlistStatus.PROMOTED)
        self.assertEqual(extra_bed.status, BedStatus.ALLOCATED)
        self.assertEqual(get_published_assignments_for_student(s_male3).count(), 1)
        self.assertEqual(promoted_assign.bed, extra_bed)

        # Remove female waitlist entry
        wl_fem = WaitlistEntry.objects.get(cycle=self.cycle, application__student=self.s_fem)
        remove_waitlist_entry(actor=self.admin, entry=wl_fem, reason="Moved off campus")
        wl_fem.refresh_from_db()
        self.assertEqual(wl_fem.status, WaitlistStatus.REMOVED)

        # Check graceful fallback when WeasyPrint libpango is unavailable on host
        assign_promoted = AllocationAssignment.objects.get(draft=draft, application=app3)
        self.client.force_login(s_male3)
        with patch(
            "apps.allocation.pdf.generate_pdf_bytes_via_weasyprint",
            side_effect=WeasyPrintUnavailableError("libpango missing"),
        ):
            fallback_resp = self.client.get(reverse("allocation:letter_pdf", args=[assign_promoted.pk]))
            self.assertEqual(fallback_resp.status_code, 200)
            self.assertContains(fallback_resp, "Official Hostel Accommodation Allotment Letter")


@override_settings(MEDIA_ROOT=tempfile.gettempdir())
class CompleteWorkflowHttpIntegrationTest(TestCase):
    """End-to-end HTTP test verifying all 16 Section 7 steps through real views & templates."""

    def test_full_end_to_end_http_workflow_admin_student_warden(self):
        admin = User.objects.create_user(
            username="e2e_admin", email="e2e_a@uni.edu", password="StrongPassword!9", role=UserRole.HOSTEL_ADMIN, is_staff=True
        )
        warden = User.objects.create_user(
            username="e2e_warden", email="e2e_w@uni.edu", password="StrongPassword!9", role=UserRole.WARDEN
        )

        # 1. Admin creates hostel -> block -> floor -> room -> 2 beds and assigns Warden
        self.client.force_login(admin)
        self.client.post(
            reverse("hostel:hostel_create"),
            {"name": "Oak Hall", "code": "OAK", "hostel_type": HostelType.BOYS, "is_active": "on"},
        )
        hostel = Hostel.objects.get(code="OAK")
        self.client.post(
            reverse("hostel:block_create", args=[hostel.pk]),
            {"name": "A", "gender_restriction": GenderRestriction.MALE},
        )
        block = Block.objects.get(hostel=hostel, name="A")
        self.client.post(reverse("hostel:floor_create", args=[block.pk]), {"floor_number": 0})
        floor = Floor.objects.get(block=block, floor_number=0)
        self.client.post(
            reverse("hostel:room_create", args=[floor.pk]),
            {"room_number": "101", "room_type": RoomType.DOUBLE, "capacity": 2, "gender_restriction": "INHERIT", "is_active": "on"},
        )
        room = Room.objects.get(floor=floor, room_number="101")
        self.client.post(reverse("hostel:bed_create", args=[room.pk]), {"bed_number": "A", "status": BedStatus.AVAILABLE})
        self.client.post(reverse("hostel:bed_create", args=[room.pk]), {"bed_number": "B", "status": BedStatus.AVAILABLE})
        self.client.post(reverse("hostel:warden_assignments"), {"warden": warden.pk, "hostel": hostel.pk, "is_active": "on"})

        # 2. Admin creates an OPEN allocation cycle
        today = timezone.localdate()
        self.client.post(
            reverse("hostel:cycle_create"),
            {
                "name": "Spring 2027",
                "academic_year": "2026-2027",
                "opening_date": str(today - timedelta(days=1)),
                "closing_date": str(today + timedelta(days=10)),
                "status": CycleStatus.OPEN,
                "required_documents_text": "Student ID Card",
                "min_year_of_study": 1,
                "max_year_of_study": 5,
                "require_document_verification": "on",
            },
        )
        cycle = AllocationCycle.objects.get(name="Spring 2027")

        # 3-8. Logout admin, then Student registers, applies, uploads PDF, sets preferences, saves questionnaire
        self.client.logout()
        reg_resp = self.client.post(
            reverse("accounts:register"),
            {
                "username": "e2e_stu",
                "email": "e2e_s@uni.edu",
                "first_name": "Rohan",
                "last_name": "Verma",
                "student_id": "E2E-101",
                "programme": "B.Tech CSE",
                "year_of_study": 2,
                "gender": Gender.MALE,
                "quota_category": QuotaCategory.GENERAL,
                "password": "StrongPassword!9",
            },
        )
        self.assertEqual(reg_resp.status_code, 302)
        student = User.objects.get(username="e2e_stu")
        self.client.post(reverse("applications:create", args=[cycle.pk]), {"statement_of_need": "Need hostel"})
        app = Application.objects.get(student=student, cycle=cycle)

        pdf_file = SimpleUploadedFile("idcard.pdf", b"%PDF-1.4\n%valid\n", content_type="application/pdf")
        self.client.post(
            reverse("applications:upload_document", args=[app.pk]),
            {"document_type": "Student ID Card", "file": pdf_file},
        )
        self.client.post(
            reverse("applications:preferences", args=[app.pk]),
            {"preferred_hostel_1": hostel.pk, "preferred_room_type": RoomType.DOUBLE},
        )
        self.client.post(
            reverse("applications:compatibility", args=[app.pk]),
            {
                "consent_given": "on",
                "sleep_schedule": 3,
                "study_habits": 2,
                "noise_preference": 2,
                "cleanliness": 4,
                "daily_routine": 3,
            },
        )

        # 5-6 & 9-10. Admin verifies docs (becomes ELIGIBLE) and runs allocation HTTP trigger
        self.client.force_login(admin)
        self.client.post(
            reverse("applications:verify", args=[app.pk]),
            {"decision": VerificationStatus.VERIFIED, "notes": "ID verified"},
        )
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.ELIGIBLE)

        run_resp = self.client.post(
            reverse("allocation:run_list"),
            {"cycle": cycle.pk, "random_seed": 42},
            follow=True,
        )
        self.assertEqual(run_resp.status_code, 200)
        draft = AllocationDraft.objects.get(cycle=cycle)

        # 11-14. Warden reviews draft, overrides to bed B with reason, approves & publishes
        self.client.force_login(warden)
        draft_resp = self.client.get(reverse("allocation:draft_detail", args=[draft.pk]))
        self.assertEqual(draft_resp.status_code, 200)
        self.assertNotContains(draft_resp, 'href="#"')
        self.client.post(reverse("allocation:start_review", args=[draft.pk]))

        assign = AllocationAssignment.objects.get(draft=draft, application=app)
        other_bed = Bed.objects.filter(room=room).exclude(pk=assign.bed_id).first()
        self.client.post(
            reverse("allocation:reassign", args=[assign.pk]),
            {"new_bed": other_bed.pk, "reason": "Lower bunk request"},
        )
        self.client.post(reverse("allocation:approve", args=[draft.pk, hostel.pk]), {"comments": "Checked"})
        self.client.post(reverse("allocation:publish", args=[draft.pk, hostel.pk]))

        # 15-16. Student sees published allocation, notifications, and downloads PDF letter
        self.client.force_login(student)
        res_resp = self.client.get(reverse("allocation:student_results"))
        self.assertContains(res_resp, "Oak Hall")
        inbox_resp = self.client.get(reverse("notifications:inbox"))
        self.assertContains(inbox_resp, "Allocation Published")
        with patch(
            "apps.allocation.pdf.generate_pdf_bytes_via_weasyprint",
            return_value=b"%PDF-1.4\n%Official\n",
        ):
            pdf_resp = self.client.get(reverse("allocation:letter_pdf", args=[assign.pk]))
            self.assertEqual(pdf_resp.status_code, 200)
            self.assertEqual(pdf_resp["Content-Type"], "application/pdf")
        self.assertTrue(AuditLog.objects.filter(action="ALLOCATION_PUBLISHED").exists())
