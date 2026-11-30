"""Accounts, role-based identity, profile, and system settings models."""
from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models


class UserRole(models.TextChoices):
    """Exactly three supported roles in the Hostel Management System."""

    STUDENT = "STUDENT", "Student"
    WARDEN = "WARDEN", "Warden"
    HOSTEL_ADMIN = "HOSTEL_ADMIN", "Hostel Admin"


class Gender(models.TextChoices):
    """Gender classification used for hostel/block/room eligibility and matching."""

    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"
    OTHER = "OTHER", "Other"


class FeeCategory(models.TextChoices):
    """Fee categories used in configurable cycle eligibility policies."""

    REGULAR = "REGULAR", "Regular"
    SCHOLARSHIP = "SCHOLARSHIP", "Scholarship"
    SPONSORED = "SPONSORED", "Sponsored"


class QuotaCategory(models.TextChoices):
    """Quota categories used in configurable cycle eligibility and allocation quotas."""

    GENERAL = "GENERAL", "General"
    RESERVED = "RESERVED", "Reserved"
    INTERNATIONAL = "INTERNATIONAL", "International"
    SPORTS = "SPORTS", "Sports"
    PWD = "PWD", "Persons with Disabilities (PwD)"


class UserManager(BaseUserManager):
    """Custom manager enforcing exact role assignment rules."""

    use_in_migrations = True

    def _create_user(self, username, email, password, **extra_fields):
        if not username:
            raise ValueError("The username must be set.")
        email = self.normalize_email(email)
        role = extra_fields.get("role", UserRole.STUDENT)
        if role not in UserRole.values:
            raise ValidationError(f"Invalid role '{role}'. Must be one of {UserRole.values}.")
        extra_fields["role"] = role
        user = self.model(username=username, email=email, **extra_fields)
        user.set_password(password)
        user.full_clean()
        user.save(using=self._db)
        return user

    def create_user(self, username, email=None, password=None, **extra_fields):
        """Create a regular user, defaulting strictly to STUDENT."""
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("role", UserRole.STUDENT)
        return self._create_user(username, email, password, **extra_fields)

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        """Create an administrative superuser mapped to HOSTEL_ADMIN."""
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", UserRole.HOSTEL_ADMIN)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        if extra_fields.get("role") != UserRole.HOSTEL_ADMIN:
            raise ValueError("Superuser must hold the HOSTEL_ADMIN role.")

        return self._create_user(username, email, password, **extra_fields)


class User(AbstractUser):
    """Custom user model with exactly three enforceable roles."""

    email = models.EmailField("email address", unique=True)
    role = models.CharField(
        max_length=20,
        choices=UserRole.choices,
        default=UserRole.STUDENT,
        db_index=True,
    )
    phone_number = models.CharField(max_length=20, blank=True)

    objects = UserManager()

    class Meta:
        ordering = ["username"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=UserRole.values),
                name="accounts_user_valid_role",
            ),
        ]

    def clean(self):
        super().clean()
        if self.role not in UserRole.values:
            raise ValidationError({"role": "Invalid user role."})

    def __str__(self) -> str:
        return f"{self.username} ({self.get_role_display()})"

    @property
    def is_student(self) -> bool:
        return self.role == UserRole.STUDENT

    @property
    def is_warden(self) -> bool:
        return self.role == UserRole.WARDEN

    @property
    def is_hostel_admin(self) -> bool:
        return self.role == UserRole.HOSTEL_ADMIN


class StudentProfile(models.Model):
    """Academic and hostel-eligibility profile for a STUDENT user."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="student_profile",
    )
    student_id = models.CharField(max_length=32, unique=True)
    programme = models.CharField(max_length=100)
    year_of_study = models.PositiveSmallIntegerField(default=1)
    gender = models.CharField(max_length=20, choices=Gender.choices, default=Gender.OTHER)
    fee_category = models.CharField(
        max_length=30,
        choices=FeeCategory.choices,
        default=FeeCategory.REGULAR,
    )
    quota_category = models.CharField(
        max_length=30,
        choices=QuotaCategory.choices,
        default=QuotaCategory.GENERAL,
    )
    requires_accessibility = models.BooleanField(default=False)
    accessibility_notes = models.TextField(blank=True)
    emergency_contact_name = models.CharField(max_length=120, blank=True)
    emergency_contact_phone = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student_id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(year_of_study__gte=1, year_of_study__lte=10),
                name="accounts_student_valid_year_of_study",
            ),
            models.CheckConstraint(
                condition=models.Q(gender__in=Gender.values),
                name="accounts_student_valid_gender",
            ),
            models.CheckConstraint(
                condition=models.Q(fee_category__in=FeeCategory.values),
                name="accounts_student_valid_fee_category",
            ),
            models.CheckConstraint(
                condition=models.Q(quota_category__in=QuotaCategory.values),
                name="accounts_student_valid_quota_category",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.student_id} - {self.user.get_full_name() or self.user.username}"


class WardenProfile(models.Model):
    """Staff metadata for a WARDEN user."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="warden_profile",
    )
    employee_id = models.CharField(max_length=32, unique=True)
    department = models.CharField(max_length=100, blank=True)
    office_location = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["employee_id"]

    def __str__(self) -> str:
        return f"{self.employee_id} - {self.user.get_full_name() or self.user.username}"


class SystemSetting(models.Model):
    """Global system configuration managed strictly by Hostel Admin."""

    institution_name = models.CharField(max_length=150, default="University Hostel Directorate")
    academic_session_label = models.CharField(max_length=50, default="2026-2027")
    allow_student_registration = models.BooleanField(default=True)
    default_allocation_seed = models.PositiveIntegerField(default=42)
    weight_hostel_preference = models.FloatField(default=0.35)
    weight_room_type_preference = models.FloatField(default=0.25)
    weight_roommate_compatibility = models.FloatField(default=0.25)
    weight_programme_cohort = models.FloatField(default=0.15)
    max_hostel_preferences = models.PositiveSmallIntegerField(default=3)
    email_notifications_enabled = models.BooleanField(default=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_system_settings",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "System Setting"
        verbose_name_plural = "System Settings"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(weight_hostel_preference__gte=0.0),
                name="accounts_sys_weight_hostel_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(weight_room_type_preference__gte=0.0),
                name="accounts_sys_weight_room_type_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(weight_roommate_compatibility__gte=0.0),
                name="accounts_sys_weight_compat_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(weight_programme_cohort__gte=0.0),
                name="accounts_sys_weight_cohort_nonneg",
            ),
            models.CheckConstraint(
                condition=models.Q(max_hostel_preferences__gte=1),
                name="accounts_sys_max_prefs_positive",
            ),
        ]

    def clean(self):
        super().clean()
        total_weight = (
            self.weight_hostel_preference
            + self.weight_room_type_preference
            + self.weight_roommate_compatibility
            + self.weight_programme_cohort
        )
        if abs(total_weight - 1.0) > 1e-6:
            raise ValidationError(
                "Allocation soft-constraint weights must sum to 1.0 (currently %.4f)." % total_weight
            )

    def __str__(self) -> str:
        return f"System Settings ({self.institution_name} - {self.academic_session_label})"
