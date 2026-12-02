"""Stage 1 & 2 tests for accounts, RBAC, registration, profiles, and three dashboards."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Gender, QuotaCategory, StudentProfile, User, UserRole
from apps.accounts.permissions import assert_hostel_admin, assert_warden_or_admin, user_has_role


class AccountsFoundationAndAuthTests(TestCase):
    """Verify User model, SQLite constraints, auth workflows, RBAC, and dashboards."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin1",
            email="admin1@uni.edu",
            password="StrongPassword!9",
            role=UserRole.HOSTEL_ADMIN,
            is_staff=True,
        )
        self.warden = User.objects.create_user(
            username="warden1",
            email="warden1@uni.edu",
            password="StrongPassword!9",
            role=UserRole.WARDEN,
        )
        self.student = User.objects.create_user(
            username="stu1",
            email="stu1@uni.edu",
            password="StrongPassword!9",
            role=UserRole.STUDENT,
        )
        StudentProfile.objects.create(
            user=self.student,
            student_id="2026CS01",
            programme="B.Tech CSE",
            year_of_study=2,
            gender=Gender.MALE,
            quota_category=QuotaCategory.GENERAL,
        )

    def test_exact_three_roles_and_sqlite_foreign_keys_enabled(self):
        self.assertEqual(UserRole.values, ["STUDENT", "WARDEN", "HOSTEL_ADMIN"])
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA foreign_keys;")
            self.assertEqual(cursor.fetchone()[0], 1)

    def test_create_user_defaults_to_student_and_superuser_maps_to_hostel_admin(self):
        default_user = User.objects.create_user(
            username="default_u",
            email="default_u@uni.edu",
            password="StrongPassword!9",
        )
        self.assertEqual(default_user.role, UserRole.STUDENT)
        self.assertFalse(default_user.is_staff)

        sup = User.objects.create_superuser(
            username="sup_u",
            email="sup_u@uni.edu",
            password="StrongPassword!9",
        )
        self.assertEqual(sup.role, UserRole.HOSTEL_ADMIN)
        self.assertTrue(sup.is_staff)
        self.assertTrue(sup.is_superuser)

    def test_invalid_role_rejected_by_validation_and_sqlite_constraint(self):
        with self.assertRaises(ValidationError):
            User.objects.create_user(
                username="badrole",
                email="bad@uni.edu",
                password="StrongPassword!9",
                role="DEAN",
            )
        with self.assertRaises(IntegrityError):
            User.objects.filter(pk=self.student.pk).update(role="DEAN")

    def test_permission_helpers(self):
        self.assertTrue(user_has_role(self.student, UserRole.STUDENT))
        self.assertFalse(user_has_role(self.student, UserRole.WARDEN))
        with self.assertRaises(PermissionDenied):
            assert_hostel_admin(self.warden)
        with self.assertRaises(PermissionDenied):
            assert_warden_or_admin(self.student)
        assert_warden_or_admin(self.warden)
        assert_hostel_admin(self.admin)

    def test_student_registration_ignores_role_tampering(self):
        resp = self.client.post(
            reverse("accounts:register"),
            {
                "username": "newstu",
                "email": "newstu@uni.edu",
                "first_name": "Asha",
                "last_name": "Rao",
                "student_id": "2026EE09",
                "programme": "B.Tech EE",
                "year_of_study": 1,
                "gender": Gender.FEMALE,
                "quota_category": QuotaCategory.GENERAL,
                "password": "StrongPassword!9",
                "role": UserRole.HOSTEL_ADMIN,  # Tampering attempt
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        created = User.objects.get(username="newstu")
        self.assertEqual(created.role, UserRole.STUDENT)
        self.assertEqual(created.student_profile.student_id, "2026EE09")

    def test_login_post_logout_and_role_dashboard_isolation(self):
        # Login routes student cleanly to student dashboard
        resp = self.client.post(
            reverse("accounts:login"),
            {"username": "stu1", "password": "StrongPassword!9"},
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Student Dashboard")
        self.assertNotContains(resp, 'href="#"')

        # Student blocked from Warden and Admin routes
        self.assertEqual(self.client.get(reverse("accounts:warden_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("accounts:admin_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("accounts:user_list")).status_code, 403)

        # GET logout rejected (405), POST logs out
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.client.post(reverse("accounts:logout"))

        # Warden dashboard works; Admin user list blocked
        self.client.force_login(self.warden)
        w_resp = self.client.get(reverse("accounts:warden_dashboard"))
        self.assertEqual(w_resp.status_code, 200)
        self.assertNotContains(w_resp, 'href="#"')
        self.assertEqual(self.client.get(reverse("accounts:admin_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("accounts:user_list")).status_code, 403)

    def test_profile_post_cannot_escalate_role_and_admin_cannot_remove_last_admin(self):
        self.client.force_login(self.student)
        self.client.post(
            reverse("accounts:profile"),
            {
                "first_name": "Updated",
                "last_name": "Name",
                "email": "stu1@uni.edu",
                "phone_number": "9999911111",
                "role": UserRole.HOSTEL_ADMIN,
            },
        )
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, UserRole.STUDENT)
        self.assertEqual(self.student.first_name, "Updated")

        # Hostel Admin cannot demote the last active Hostel Admin
        self.client.force_login(self.admin)
        admin_dash = self.client.get(reverse("accounts:admin_dashboard"))
        self.assertEqual(admin_dash.status_code, 200)
        self.assertNotContains(admin_dash, 'href="#"')

        edit_resp = self.client.post(
            reverse("accounts:user_edit", args=[self.admin.pk]),
            {
                "email": "admin1@uni.edu",
                "role": UserRole.WARDEN,
                "is_active": "on",
            },
        )
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, UserRole.HOSTEL_ADMIN)
        self.assertContains(edit_resp, "Cannot demote or deactivate the last active Hostel Admin")

    def test_programme_renders_as_dropdown_in_registration_and_user_forms(self):
        reg_page = self.client.get(reverse("accounts:register"))
        self.assertEqual(reg_page.status_code, 200)
        self.assertContains(reg_page, '<select name="programme"')
        self.assertContains(reg_page, "B.Tech CSE")
        self.assertContains(reg_page, "MCA")
        self.assertContains(reg_page, "MBA")

        self.client.force_login(self.admin)
        create_page = self.client.get(reverse("accounts:user_create"))
        self.assertEqual(create_page.status_code, 200)
        self.assertContains(create_page, '<select name="programme"')
