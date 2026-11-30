"""Synchronous business services for accounts, roles, profiles, and system settings."""
from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.models import (
    FeeCategory,
    Gender,
    QuotaCategory,
    StudentProfile,
    SystemSetting,
    User,
    UserRole,
    WardenProfile,
)
from audit.services import log_audit_event
from config.permissions import assert_hostel_admin


def get_system_settings() -> SystemSetting:
    """Return the singleton SystemSetting row, initializing defaults if absent."""
    setting, _ = SystemSetting.objects.get_or_create(pk=1)
    return setting


@transaction.atomic
def register_student(cleaned_data: dict) -> User:
    """Register a new student account; role is unconditionally forced to STUDENT."""
    system_settings = get_system_settings()
    if not system_settings.allow_student_registration:
        raise ValidationError("Student self-registration is currently closed by administration.")

    user = User.objects.create_user(
        username=cleaned_data["username"],
        email=cleaned_data["email"],
        password=cleaned_data["password"],
        first_name=cleaned_data["first_name"],
        last_name=cleaned_data["last_name"],
        phone_number=cleaned_data.get("phone_number", ""),
        role=UserRole.STUDENT,
        is_staff=False,
        is_superuser=False,
    )
    StudentProfile.objects.create(
        user=user,
        student_id=cleaned_data["student_id"],
        programme=cleaned_data["programme"],
        year_of_study=cleaned_data["year_of_study"],
        gender=cleaned_data["gender"],
        fee_category=cleaned_data.get("fee_category", FeeCategory.REGULAR),
        quota_category=cleaned_data.get("quota_category", QuotaCategory.GENERAL),
        requires_accessibility=cleaned_data.get("requires_accessibility", False),
        accessibility_notes=cleaned_data.get("accessibility_notes", ""),
        emergency_contact_name=cleaned_data.get("emergency_contact_name", ""),
        emergency_contact_phone=cleaned_data.get("emergency_contact_phone", ""),
    )
    log_audit_event(
        actor=user,
        action="USER_REGISTERED",
        entity_type="User",
        entity_id=user.pk,
        change_summary=f"Student '{user.username}' registered with student ID {cleaned_data['student_id']}.",
    )
    return user


@transaction.atomic
def create_user_by_admin(actor: User, cleaned_data: dict) -> User:
    """Create a user with an explicit role; restricted to Hostel Admin."""
    assert_hostel_admin(actor)

    role = cleaned_data["role"]
    if role not in UserRole.values:
        raise ValidationError("Invalid role specified.")

    user = User.objects.create_user(
        username=cleaned_data["username"],
        email=cleaned_data["email"],
        password=cleaned_data["password"],
        first_name=cleaned_data.get("first_name", ""),
        last_name=cleaned_data.get("last_name", ""),
        phone_number=cleaned_data.get("phone_number", ""),
        role=role,
        is_active=cleaned_data.get("is_active", True),
        is_staff=(role == UserRole.HOSTEL_ADMIN),
        is_superuser=False,
    )

    if role == UserRole.STUDENT:
        StudentProfile.objects.create(
            user=user,
            student_id=cleaned_data["student_id"],
            programme=cleaned_data.get("programme") or "General",
            year_of_study=cleaned_data.get("year_of_study") or 1,
            gender=cleaned_data.get("gender") or Gender.OTHER,
            fee_category=cleaned_data.get("fee_category") or FeeCategory.REGULAR,
            quota_category=cleaned_data.get("quota_category") or QuotaCategory.GENERAL,
            requires_accessibility=cleaned_data.get("requires_accessibility", False),
            accessibility_notes=cleaned_data.get("accessibility_notes", ""),
        )
    elif role == UserRole.WARDEN:
        WardenProfile.objects.create(
            user=user,
            employee_id=cleaned_data["employee_id"],
            department=cleaned_data.get("department", ""),
            office_location=cleaned_data.get("office_location", ""),
        )

    log_audit_event(
        actor=actor,
        action="USER_CREATED_BY_ADMIN",
        entity_type="User",
        entity_id=user.pk,
        change_summary=f"Admin '{actor.username}' created user '{user.username}' with role {role}.",
        metadata={"role": role},
    )
    return user


@transaction.atomic
def update_user_by_admin(actor: User, target_user: User, cleaned_data: dict) -> User:
    """Update user role, status, and role profile; restricted to Hostel Admin."""
    assert_hostel_admin(actor)

    old_role = target_user.role
    old_active = target_user.is_active
    new_role = cleaned_data["role"]
    new_active = cleaned_data.get("is_active", True)

    if new_role not in UserRole.values:
        raise ValidationError("Invalid role specified.")

    # Prevent locking out the last active Hostel Admin
    if old_role == UserRole.HOSTEL_ADMIN and (new_role != UserRole.HOSTEL_ADMIN or not new_active):
        remaining_admins = (
            User.objects.filter(role=UserRole.HOSTEL_ADMIN, is_active=True)
            .exclude(pk=target_user.pk)
            .count()
        )
        if remaining_admins == 0:
            raise ValidationError("Cannot demote or deactivate the last active Hostel Admin.")

    target_user.first_name = cleaned_data.get("first_name", "")
    target_user.last_name = cleaned_data.get("last_name", "")
    target_user.email = cleaned_data["email"]
    target_user.phone_number = cleaned_data.get("phone_number", "")
    target_user.role = new_role
    target_user.is_active = new_active
    target_user.is_staff = new_role == UserRole.HOSTEL_ADMIN
    if new_role != UserRole.HOSTEL_ADMIN:
        target_user.is_superuser = False
    target_user.full_clean()
    target_user.save()

    if new_role == UserRole.STUDENT:
        profile, _ = StudentProfile.objects.get_or_create(
            user=target_user,
            defaults={
                "student_id": cleaned_data.get("student_id") or f"STU-{target_user.pk}",
                "programme": cleaned_data.get("programme") or "General",
                "year_of_study": cleaned_data.get("year_of_study") or 1,
                "gender": cleaned_data.get("gender") or Gender.OTHER,
            },
        )
        if cleaned_data.get("student_id"):
            profile.student_id = cleaned_data["student_id"]
        if cleaned_data.get("programme"):
            profile.programme = cleaned_data["programme"]
        if cleaned_data.get("year_of_study"):
            profile.year_of_study = cleaned_data["year_of_study"]
        if cleaned_data.get("gender"):
            profile.gender = cleaned_data["gender"]
        if cleaned_data.get("fee_category"):
            profile.fee_category = cleaned_data["fee_category"]
        if cleaned_data.get("quota_category"):
            profile.quota_category = cleaned_data["quota_category"]
        if "requires_accessibility" in cleaned_data:
            profile.requires_accessibility = cleaned_data["requires_accessibility"]
        if "accessibility_notes" in cleaned_data:
            profile.accessibility_notes = cleaned_data["accessibility_notes"]
        profile.full_clean()
        profile.save()
    elif new_role == UserRole.WARDEN:
        profile, _ = WardenProfile.objects.get_or_create(
            user=target_user,
            defaults={
                "employee_id": cleaned_data.get("employee_id") or f"WRD-{target_user.pk}",
            },
        )
        if cleaned_data.get("employee_id"):
            profile.employee_id = cleaned_data["employee_id"]
        if "department" in cleaned_data:
            profile.department = cleaned_data["department"]
        if "office_location" in cleaned_data:
            profile.office_location = cleaned_data["office_location"]
        profile.full_clean()
        profile.save()

    log_audit_event(
        actor=actor,
        action="USER_UPDATED_BY_ADMIN",
        entity_type="User",
        entity_id=target_user.pk,
        change_summary=(
            f"Admin '{actor.username}' updated user '{target_user.username}' "
            f"(role: {old_role} -> {new_role}, active: {old_active} -> {new_active})."
        ),
        metadata={"old_role": old_role, "new_role": new_role, "is_active": new_active},
    )
    return target_user


@transaction.atomic
def update_own_profile(user: User, user_data: dict, profile_data: dict | None = None) -> User:
    """Allow an authenticated user to update safe personal fields only (never role)."""
    user.first_name = user_data.get("first_name", user.first_name)
    user.last_name = user_data.get("last_name", user.last_name)
    user.email = user_data.get("email", user.email)
    user.phone_number = user_data.get("phone_number", user.phone_number)
    user.full_clean()
    user.save()

    if profile_data is not None:
        if user.is_student and hasattr(user, "student_profile"):
            profile = user.student_profile
            for field in ("accessibility_notes", "emergency_contact_name", "emergency_contact_phone"):
                if field in profile_data:
                    setattr(profile, field, profile_data[field])
            profile.full_clean()
            profile.save()
        elif user.is_warden and hasattr(user, "warden_profile"):
            profile = user.warden_profile
            for field in ("department", "office_location"):
                if field in profile_data:
                    setattr(profile, field, profile_data[field])
            profile.full_clean()
            profile.save()

    log_audit_event(
        actor=user,
        action="PROFILE_UPDATED",
        entity_type="User",
        entity_id=user.pk,
        change_summary=f"User '{user.username}' updated personal profile details.",
    )
    return user


@transaction.atomic
def update_system_settings(actor: User, cleaned_data: dict) -> SystemSetting:
    """Update global system settings; restricted strictly to Hostel Admin."""
    assert_hostel_admin(actor)
    setting = get_system_settings()
    for field, value in cleaned_data.items():
        setattr(setting, field, value)
    setting.updated_by = actor
    setting.full_clean()
    setting.save()

    log_audit_event(
        actor=actor,
        action="SYSTEM_SETTINGS_UPDATED",
        entity_type="SystemSetting",
        entity_id=setting.pk,
        change_summary=(
            f"Admin '{actor.username}' updated system settings "
            f"(session={setting.academic_session_label}, seed={setting.default_allocation_seed})."
        ),
    )
    return setting
