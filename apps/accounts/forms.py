"""Forms for authentication, student registration, profile updates, and user management."""
from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from apps.accounts.models import Gender, PROGRAMME_CHOICES, QuotaCategory, StudentProfile, User, UserRole


def apply_bootstrap_classes(form: forms.BaseForm) -> None:
    """Apply standard Bootstrap 5 classes to form fields."""
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs.setdefault("class", "form-check-input")
        elif isinstance(widget, forms.Select):
            widget.attrs.setdefault("class", "form-select")
        else:
            widget.attrs.setdefault("class", "form-control")


class LoginForm(forms.Form):
    """Session login form."""

    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autocapitalize": "none"}),
    )
    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        username = cleaned.get("username")
        password = cleaned.get("password")
        if username and password:
            self.user_cache = authenticate(self.request, username=username, password=password)
            if self.user_cache is None:
                raise ValidationError("Invalid username or password.")
            if not self.user_cache.is_active:
                raise ValidationError("This account is inactive.")
        return cleaned

    def get_user(self):
        return self.user_cache


class StudentRegistrationForm(forms.Form):
    """Public self-registration form strictly for STUDENT accounts."""

    username = forms.CharField(max_length=150)
    email = forms.EmailField()
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    phone_number = forms.CharField(max_length=20, required=False)
    student_id = forms.CharField(label="Student ID", max_length=32)
    programme = forms.ChoiceField(choices=PROGRAMME_CHOICES, help_text="Select your academic programme.")
    year_of_study = forms.IntegerField(min_value=1, max_value=10, initial=1)
    gender = forms.ChoiceField(choices=Gender.choices)
    quota_category = forms.ChoiceField(choices=QuotaCategory.choices, initial=QuotaCategory.GENERAL)
    requires_accessibility = forms.BooleanField(
        required=False, label="I require accessible hostel accommodation"
    )
    accessibility_notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    emergency_contact = forms.CharField(max_length=150, required=False)
    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "minlength": "8"}),
        help_text="Minimum 8 characters.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("Username already exists.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("Email already registered.")
        return email

    def clean_student_id(self):
        sid = self.cleaned_data["student_id"].strip()
        if StudentProfile.objects.filter(student_id__iexact=sid).exists():
            raise ValidationError("This Student ID is already registered.")
        return sid

    def clean_password(self):
        password = self.cleaned_data["password"]
        validate_password(password)
        return password


class ProfileUpdateForm(forms.Form):
    """Safe self-service profile form (never allows changing role or eligibility attributes)."""

    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone_number = forms.CharField(max_length=20, required=False)
    accessibility_notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    emergency_contact = forms.CharField(max_length=150, required=False)

    def __init__(self, *args, user_instance: User, **kwargs):
        self.user_instance = user_instance
        super().__init__(*args, **kwargs)
        if not user_instance.is_student:
            self.fields.pop("accessibility_notes")
            self.fields.pop("emergency_contact")
        apply_bootstrap_classes(self)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.user_instance.pk).exists():
            raise ValidationError("Another user already uses this email address.")
        return email


class AdminUserForm(forms.Form):
    """Hostel Admin form for creating or updating STUDENT, WARDEN, or HOSTEL_ADMIN users."""

    username = forms.CharField(max_length=150)
    email = forms.EmailField()
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    phone_number = forms.CharField(max_length=20, required=False)
    role = forms.ChoiceField(choices=UserRole.choices)
    is_active = forms.BooleanField(required=False, initial=True)
    password = forms.CharField(
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Required when creating a user; leave blank on edit to keep existing password.",
    )
    # Student profile fields
    student_id = forms.CharField(max_length=32, required=False)
    programme = forms.ChoiceField(choices=PROGRAMME_CHOICES, required=False)
    year_of_study = forms.IntegerField(min_value=1, max_value=10, required=False, initial=1)
    gender = forms.ChoiceField(choices=Gender.choices, required=False, initial=Gender.OTHER)
    quota_category = forms.ChoiceField(choices=QuotaCategory.choices, required=False, initial=QuotaCategory.GENERAL)
    requires_accessibility = forms.BooleanField(required=False)

    def __init__(self, *args, target_user: User | None = None, **kwargs):
        self.target_user = target_user
        super().__init__(*args, **kwargs)
        existing_prog = (
            getattr(getattr(target_user, "student_profile", None), "programme", "") or ""
        ).strip()
        if existing_prog and existing_prog not in {val for val, _ in PROGRAMME_CHOICES}:
            self.fields["programme"].choices = [*PROGRAMME_CHOICES, (existing_prog, existing_prog)]
        if target_user is not None:
            self.fields["username"].disabled = True
        else:
            self.fields["password"].required = True
        apply_bootstrap_classes(self)

    def clean_username(self):
        if self.target_user is not None:
            return self.target_user.username
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("Username already exists.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.target_user is not None:
            qs = qs.exclude(pk=self.target_user.pk)
        if qs.exists():
            raise ValidationError("Another account already uses this email.")
        return email

    def clean_password(self):
        password = self.cleaned_data.get("password") or ""
        if self.target_user is None and not password:
            raise ValidationError("Password is required when creating a user.")
        if password:
            validate_password(password)
        return password

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        is_active = cleaned.get("is_active", True)

        if self.target_user and self.target_user.role == UserRole.HOSTEL_ADMIN:
            if role != UserRole.HOSTEL_ADMIN or not is_active:
                remaining = (
                    User.objects.filter(role=UserRole.HOSTEL_ADMIN, is_active=True)
                    .exclude(pk=self.target_user.pk)
                    .count()
                )
                if remaining == 0:
                    raise ValidationError("Cannot demote or deactivate the last active Hostel Admin.")

        if role == UserRole.STUDENT:
            sid = (cleaned.get("student_id") or "").strip()
            if not sid:
                self.add_error("student_id", "Student ID is required when role is Student.")
            else:
                qs = StudentProfile.objects.filter(student_id__iexact=sid)
                if self.target_user and hasattr(self.target_user, "student_profile"):
                    qs = qs.exclude(pk=self.target_user.student_profile.pk)
                if qs.exists():
                    self.add_error("student_id", "Student ID is already assigned.")
            if not (cleaned.get("programme") or "").strip():
                self.add_error("programme", "Programme is required when role is Student.")
        return cleaned
