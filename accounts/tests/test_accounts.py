"""Tests for accounts models, registration, RBAC permissions, services, and views."""
import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection
from django.urls import reverse

from accounts.models import StudentProfile, SystemSetting, User, UserRole, WardenProfile
from accounts.services import create_user_by_admin, get_system_settings, update_user_by_admin
from audit.models import AuditEntry


@pytest.mark.django_db
def test_exact_three_roles_and_sqlite_foreign_keys():
    assert UserRole.values == ["STUDENT", "WARDEN", "HOSTEL_ADMIN"]
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA foreign_keys;")
        assert cursor.fetchone()[0] == 1


@pytest.mark.django_db
def test_invalid_role_rejected_by_model_and_db_constraint():
    with pytest.raises(ValidationError):
        User.objects.create_user(username="badrole", email="bad@uni.edu", password="StrongPassword!9", role="DEAN")

    with pytest.raises(IntegrityError):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO accounts_user
                (password, is_superuser, username, first_name, last_name, email, is_staff, is_active, date_joined, role, phone_number)
                VALUES ('pbkdf2_sha256$x', 0, 'rawbad', '', '', 'rawbad@uni.edu', 0, 1, '2026-01-01 00:00:00', 'CHIEF_WARDEN', '')
                """
            )


@pytest.mark.django_db
def test_create_user_defaults_to_student_and_superuser_requires_hostel_admin():
    stu = User.objects.create_user(username="stu1", email="stu1@uni.edu", password="StrongPassword!9")
    assert stu.role == UserRole.STUDENT
    assert not stu.is_staff
    assert not stu.is_superuser

    admin = User.objects.create_superuser(username="adm1", email="adm1@uni.edu", password="StrongPassword!9")
    assert admin.role == UserRole.HOSTEL_ADMIN
    assert admin.is_staff
    assert admin.is_superuser

    with pytest.raises(ValueError):
        User.objects.create_superuser(
            username="badadm",
            email="badadm@uni.edu",
            password="StrongPassword!9",
            role=UserRole.WARDEN,
        )


@pytest.mark.django_db
def test_student_registration_ignores_role_tampering_and_logs_audit(client):
    response = client.post(
        reverse("accounts:register"),
        data={
            "username": "newstudent",
            "email": "newstudent@uni.edu",
            "first_name": "Asha",
            "last_name": "Verma",
            "phone_number": "9876543210",
            "student_id": "STU-2026-001",
            "programme": "B.Tech CSE",
            "year_of_study": 2,
            "gender": "FEMALE",
            "fee_category": "REGULAR",
            "quota_category": "GENERAL",
            "requires_accessibility": False,
            "password": "StrongPassword!9",
            # Tampered privilege escalation attempt:
            "role": "HOSTEL_ADMIN",
            "is_staff": "True",
            "is_superuser": "True",
        },
    )
    assert response.status_code == 302
    assert response.url == reverse("accounts:student_dashboard")

    user = User.objects.get(username="newstudent")
    assert user.role == UserRole.STUDENT
    assert not user.is_staff
    assert not user.is_superuser
    assert StudentProfile.objects.filter(user=user, student_id="STU-2026-001").exists()
    assert AuditEntry.objects.filter(action="USER_REGISTERED", entity_id=str(user.pk)).exists()


@pytest.mark.django_db
def test_student_cannot_access_warden_admin_settings_or_audit(client):
    student = User.objects.create_user(username="s1", email="s1@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=student, student_id="S-001", programme="B.Tech", year_of_study=1)
    client.force_login(student)

    assert client.get(reverse("accounts:student_dashboard")).status_code == 200
    assert client.get(reverse("accounts:profile")).status_code == 200

    for url_name in (
        "accounts:warden_dashboard",
        "accounts:admin_dashboard",
        "accounts:user_list",
        "accounts:user_create",
        "accounts:system_settings",
        "audit:list",
    ):
        assert client.get(reverse(url_name)).status_code == 403


@pytest.mark.django_db
def test_student_cannot_escalate_role_or_eligibility_via_profile_post(client):
    student = User.objects.create_user(username="s2", email="s2@uni.edu", password="StrongPassword!9")
    profile = StudentProfile.objects.create(
        user=student,
        student_id="S-002",
        programme="B.Tech",
        year_of_study=1,
        quota_category="GENERAL",
    )
    client.force_login(student)

    response = client.post(
        reverse("accounts:profile"),
        data={
            "first_name": "Updated",
            "last_name": "Student",
            "email": "s2@uni.edu",
            "phone_number": "9999999999",
            "accessibility_notes": "Ground floor preferred",
            "emergency_contact_name": "Parent",
            "emergency_contact_phone": "8888888888",
            # Tampering attempts:
            "role": UserRole.HOSTEL_ADMIN,
            "student_id": "FAKE-999",
            "quota_category": "PWD",
        },
    )
    assert response.status_code == 302
    student.refresh_from_db()
    profile.refresh_from_db()
    assert student.role == UserRole.STUDENT
    assert profile.student_id == "S-002"
    assert profile.quota_category == "GENERAL"
    assert profile.accessibility_notes == "Ground floor preferred"


@pytest.mark.django_db
def test_warden_cannot_access_admin_users_settings_or_create_hostel_admin(client):
    warden = User.objects.create_user(
        username="w1",
        email="w1@uni.edu",
        password="StrongPassword!9",
        role=UserRole.WARDEN,
    )
    WardenProfile.objects.create(user=warden, employee_id="EMP-01")
    client.force_login(warden)

    assert client.get(reverse("accounts:warden_dashboard")).status_code == 200
    assert client.get(reverse("audit:list")).status_code == 200
    assert client.get(reverse("accounts:student_dashboard")).status_code == 403
    assert client.get(reverse("accounts:admin_dashboard")).status_code == 403
    assert client.get(reverse("accounts:user_list")).status_code == 403
    assert client.get(reverse("accounts:user_create")).status_code == 403
    assert client.get(reverse("accounts:system_settings")).status_code == 403

    with pytest.raises(PermissionDenied):
        create_user_by_admin(
            warden,
            {
                "username": "rogueadmin",
                "email": "rogue@uni.edu",
                "password": "StrongPassword!9",
                "role": UserRole.HOSTEL_ADMIN,
            },
        )

    other = User.objects.create_user(username="s_target", email="st@uni.edu", password="StrongPassword!9")
    with pytest.raises(PermissionDenied):
        update_user_by_admin(
            warden,
            other,
            {"email": other.email, "role": UserRole.HOSTEL_ADMIN, "is_active": True},
        )


@pytest.mark.django_db
def test_hostel_admin_manages_users_roles_and_system_settings(client):
    admin = User.objects.create_user(
        username="admin1",
        email="admin1@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    client.force_login(admin)

    assert client.get(reverse("accounts:admin_dashboard")).status_code == 200
    assert client.get(reverse("accounts:student_dashboard")).status_code == 403
    assert client.get(reverse("accounts:warden_dashboard")).status_code == 403

    # Create a Warden via Admin view
    resp = client.post(
        reverse("accounts:user_create"),
        data={
            "username": "warden_new",
            "email": "warden_new@uni.edu",
            "first_name": "Ramesh",
            "last_name": "Nair",
            "role": UserRole.WARDEN,
            "is_active": True,
            "password": "StrongPassword!9",
            "employee_id": "EMP-100",
            "department": "Hostels",
            "office_location": "Block A",
        },
    )
    assert resp.status_code == 302
    created_warden = User.objects.get(username="warden_new")
    assert created_warden.role == UserRole.WARDEN
    assert WardenProfile.objects.filter(user=created_warden, employee_id="EMP-100").exists()

    # Update system settings (invalid weight sum rejected, valid accepted)
    bad_settings = client.post(
        reverse("accounts:system_settings"),
        data={
            "institution_name": "National Tech University",
            "academic_session_label": "2026-2027",
            "allow_student_registration": True,
            "default_allocation_seed": 77,
            "weight_hostel_preference": 0.9,
            "weight_room_type_preference": 0.5,
            "weight_roommate_compatibility": 0.2,
            "weight_programme_cohort": 0.1,
            "max_hostel_preferences": 4,
            "email_notifications_enabled": True,
        },
    )
    assert bad_settings.status_code == 200
    assert get_system_settings().default_allocation_seed == 42

    good_settings = client.post(
        reverse("accounts:system_settings"),
        data={
            "institution_name": "National Tech University",
            "academic_session_label": "2026-2027",
            "allow_student_registration": True,
            "default_allocation_seed": 77,
            "weight_hostel_preference": 0.4,
            "weight_room_type_preference": 0.2,
            "weight_roommate_compatibility": 0.25,
            "weight_programme_cohort": 0.15,
            "max_hostel_preferences": 4,
            "email_notifications_enabled": True,
        },
    )
    assert good_settings.status_code == 302
    refreshed = SystemSetting.objects.get(pk=1)
    assert refreshed.institution_name == "National Tech University"
    assert refreshed.default_allocation_seed == 77
    assert refreshed.updated_by == admin


@pytest.mark.django_db
def test_cannot_demote_last_active_hostel_admin():
    admin = User.objects.create_user(
        username="only_admin",
        email="only@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
    )
    with pytest.raises(ValidationError):
        update_user_by_admin(
            admin,
            admin,
            {"email": admin.email, "role": UserRole.WARDEN, "is_active": True},
        )


@pytest.mark.django_db
def test_logout_requires_post_and_dashboards_have_no_dead_links(client):
    student = User.objects.create_user(username="s_ui", email="sui@uni.edu", password="StrongPassword!9")
    StudentProfile.objects.create(user=student, student_id="S-UI", programme="B.Tech", year_of_study=1)
    client.force_login(student)

    dash_html = client.get(reverse("accounts:student_dashboard")).content.decode()
    assert 'href="#"' not in dash_html
    assert client.get(reverse("accounts:logout")).status_code == 405
    assert client.post(reverse("accounts:logout")).status_code == 302


@pytest.mark.django_db
def test_login_flow_registration_toggle_and_admin_user_edit(client):
    admin = User.objects.create_user(
        username="adm_flow",
        email="admflow@uni.edu",
        password="StrongPassword!9",
        role=UserRole.HOSTEL_ADMIN,
        is_staff=True,
    )
    student = User.objects.create_user(
        username="stu_flow",
        email="stuflow@uni.edu",
        password="StrongPassword!9",
    )
    StudentProfile.objects.create(user=student, student_id="S-FLOW", programme="MCA", year_of_study=1)

    # Invalid login shows error without redirect
    bad_login = client.post(reverse("accounts:login"), data={"username": "stu_flow", "password": "WrongPassword!"})
    assert bad_login.status_code == 200
    assert "Please enter a valid username and password." in bad_login.content.decode()

    # Valid login routes student to student dashboard
    good_login = client.post(
        reverse("accounts:login"),
        data={"username": "stu_flow", "password": "StrongPassword!9"},
        follow=True,
    )
    assert good_login.status_code == 200
    assert "Student Dashboard" in good_login.content.decode()
    client.post(reverse("accounts:logout"))

    # Admin filters user list and edits student user
    client.force_login(admin)
    list_resp = client.get(reverse("accounts:user_list"), {"q": "stu_flow", "role": UserRole.STUDENT})
    assert list_resp.status_code == 200
    assert "stu_flow" in list_resp.content.decode()

    edit_page = client.get(reverse("accounts:user_edit", args=[student.pk]))
    assert edit_page.status_code == 200

    edit_resp = client.post(
        reverse("accounts:user_edit", args=[student.pk]),
        data={
            "email": "stuflow_updated@uni.edu",
            "first_name": "Kiran",
            "last_name": "Rao",
            "phone_number": "9000011111",
            "role": UserRole.WARDEN,
            "is_active": True,
            "employee_id": "EMP-FLOW",
            "department": "North Wing",
            "office_location": "Ground Office",
        },
    )
    assert edit_resp.status_code == 302
    student.refresh_from_db()
    assert student.role == UserRole.WARDEN
    assert WardenProfile.objects.filter(user=student, employee_id="EMP-FLOW").exists()

    # Registration closed toggle prevents new registration
    setting = get_system_settings()
    setting.allow_student_registration = False
    setting.save()
    client.post(reverse("accounts:logout"))
    reg_closed = client.post(
        reverse("accounts:register"),
        data={
            "username": "blocked_stu",
            "email": "blocked@uni.edu",
            "first_name": "A",
            "last_name": "B",
            "student_id": "S-BLK",
            "programme": "B.Tech",
            "year_of_study": 1,
            "gender": "OTHER",
            "fee_category": "REGULAR",
            "quota_category": "GENERAL",
            "password": "StrongPassword!9",
        },
    )
    assert reg_closed.status_code == 200
    assert not User.objects.filter(username="blocked_stu").exists()

