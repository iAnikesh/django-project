"""Custom User model with three roles and StudentProfile."""
from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class UserRole(models.TextChoices):
    """Fixed set of user roles supported by the Hostel Management System."""

    STUDENT = "STUDENT", "Student"
    WARDEN = "WARDEN", "Warden"
    HOSTEL_ADMIN = "HOSTEL_ADMIN", "Hostel Admin"


class Gender(models.TextChoices):
    """Student gender classification for hostel/room allocation rules."""

    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"
    OTHER = "OTHER", "Other"


class QuotaCategory(models.TextChoices):
    """Reservation quota categories for student profiles and allocation cycles."""

    GENERAL = "GENERAL", "General"
    RESERVED = "RESERVED", "Reserved"
    INTERNATIONAL = "INTERNATIONAL", "International"
    SPORTS = "SPORTS", "Sports"
    PWD = "PWD", "Persons with Disabilities (PwD)"


PROGRAMME_CHOICES = [
    ("", "Select programme..."),
    ("B.Tech CSE", "B.Tech CSE"),
    ("B.Tech ECE", "B.Tech ECE"),
    ("B.Tech EE", "B.Tech EE"),
    ("B.Tech ME", "B.Tech ME"),
    ("MCA", "MCA"),
    ("MBA", "MBA"),
    ("M.Tech", "M.Tech"),
    ("B.Sc", "B.Sc"),
    ("M.Sc", "M.Sc"),
    ("BA", "BA"),
    ("Other", "Other"),
]


class UserManager(BaseUserManager):
    """Manager enforcing default STUDENT role and HOSTEL_ADMIN superusers."""

    use_in_migrations = True

    def _create_user(self, username, email, password, **extra_fields):
        if not username:
            raise ValueError("Username is required.")
        email = self.normalize_email(email)
        role = extra_fields.get("role", UserRole.STUDENT)
        if role not in UserRole.values:
            raise ValidationError(f"Invalid role '{role}'. Expected one of {UserRole.values}.")
        extra_fields["role"] = role

        user = self.model(username=username, email=email, **extra_fields)
        user.set_password(password)
        user.full_clean()
        user.save(using=self._db)
        return user

    def create_user(self, username, email=None, password=None, **extra_fields):
        """Create a regular user defaulting to STUDENT."""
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
    """Custom user model supporting exactly three roles."""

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
                condition=Q(role__in=UserRole.values),
                name="accounts_user_valid_role",
            ),
        ]

    @property
    def is_student(self) -> bool:
        return self.role == UserRole.STUDENT

    @property
    def is_warden(self) -> bool:
        return self.role == UserRole.WARDEN

    @property
    def is_hostel_admin(self) -> bool:
        return self.role == UserRole.HOSTEL_ADMIN

    def clean(self):
        super().clean()
        if self.role not in UserRole.values:
            raise ValidationError({"role": "Invalid user role."})

    def __str__(self) -> str:
        return f"{self.username} ({self.get_role_display()})"


class StudentProfile(models.Model):
    """Academic and hostel-eligibility attributes for a STUDENT user."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="student_profile",
    )
    student_id = models.CharField(max_length=32, unique=True)
    programme = models.CharField(max_length=100)
    year_of_study = models.PositiveSmallIntegerField(default=1)
    gender = models.CharField(max_length=20, choices=Gender.choices, default=Gender.OTHER)
    quota_category = models.CharField(
        max_length=30,
        choices=QuotaCategory.choices,
        default=QuotaCategory.GENERAL,
    )
    requires_accessibility = models.BooleanField(default=False)
    accessibility_notes = models.TextField(blank=True)
    emergency_contact = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student_id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(year_of_study__gte=1, year_of_study__lte=10),
                name="accounts_student_valid_year",
            ),
            models.CheckConstraint(
                condition=Q(gender__in=Gender.values),
                name="accounts_student_valid_gender",
            ),
            models.CheckConstraint(
                condition=Q(quota_category__in=QuotaCategory.values),
                name="accounts_student_valid_quota",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.student_id} - {self.user.get_full_name() or self.user.username}"
