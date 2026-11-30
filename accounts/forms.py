"""Forms for authentication, registration, profile editing, user management, and settings."""
from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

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


def _apply_bootstrap_classes(form: forms.Form) -> None:
    """Apply consistent Bootstrap 5 classes and accessibility hints across form fields."""
    for name, field in form.fields.items():
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs.setdefault("class", "form-check-input")
        elif isinstance(widget, forms.Select):
            widget.attrs.setdefault("class", "form-select")
        else:
            widget.attrs.setdefault("class", "form-control")
        if field.required:
            widget.attrs.setdefault("required", "required")


class LoginForm(forms.Form):
    """Session login form with modern autofill and accessibility attributes."""

    username = forms.CharField(
        label="Username",
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "autocorrect": "off",
                "autocapitalize": "none",
                "spellcheck": "false",
                "enterkeyhint": "next",
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "enterkeyhint": "done",
            }
        ),
    )

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.user_cache = None
        _apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        username = cleaned.get("username")
        password = cleaned.get("password")
        if username and password:
            self.user_cache = authenticate(self.request, username=username, password=password)
            if self.user_cache is None:
                raise ValidationError("Please enter a valid username and password.")
            if not self.user_cache.is_active:
                raise ValidationError("This account is inactive. Please contact Hostel Administration.")
        return cleaned

    def get_user(self):
        return self.user_cache


class StudentRegistrationForm(forms.Form):
    """Self-registration form creating a STUDENT account and StudentProfile."""

    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "autocorrect": "off",
                "autocapitalize": "none",
                "spellcheck": "false",
            }
        ),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={
                "autocomplete": "email",
                "spellcheck": "false",
            }
        ),
    )
    first_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "given-name"}),
    )
    last_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "family-name"}),
    )
    phone_number = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
    )
    student_id = forms.CharField(
        label="Student / Enrollment ID",
        max_length=32,
        widget=forms.TextInput(attrs={"autocorrect": "off", "spellcheck": "false"}),
    )
    programme = forms.CharField(
        max_length=100,
        help_text="Example: B.Tech CSE, M.Tech AI, MBA",
    )
    year_of_study = forms.IntegerField(min_value=1, max_value=10, initial=1)
    gender = forms.ChoiceField(choices=Gender.choices)
    fee_category = forms.ChoiceField(choices=FeeCategory.choices, initial=FeeCategory.REGULAR)
    quota_category = forms.ChoiceField(choices=QuotaCategory.choices, initial=QuotaCategory.GENERAL)
    requires_accessibility = forms.BooleanField(
        required=False,
        label="I require accessible hostel facilities",
    )
    accessibility_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        help_text="Minimum 8 characters; avoid common or purely numeric passwords.",
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "new-password",
                "minlength": "8",
                "enterkeyhint": "done",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_classes(self)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("A user with this username already exists.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email address already exists.")
        return email

    def clean_student_id(self):
        student_id = self.cleaned_data["student_id"].strip()
        if StudentProfile.objects.filter(student_id__iexact=student_id).exists():
            raise ValidationError("This Student / Enrollment ID is already registered.")
        return student_id

    def clean_password(self):
        password = self.cleaned_data["password"]
        validate_password(password)
        return password


class UserBasicUpdateForm(forms.Form):
    """Safe personal details update form for authenticated users."""

    first_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "given-name"}))
    last_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "family-name"}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    phone_number = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
    )

    def __init__(self, *args, user_instance: User, **kwargs):
        self.user_instance = user_instance
        super().__init__(*args, **kwargs)
        _apply_bootstrap_classes(self)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.user_instance.pk).exists():
            raise ValidationError("Another account already uses this email address.")
        return email


class StudentProfileUpdateForm(forms.ModelForm):
    """Safe student-editable profile fields (academic/eligibility classifications remain admin-controlled)."""

    class Meta:
        model = StudentProfile
        fields = ["accessibility_notes", "emergency_contact_name", "emergency_contact_phone"]
        widgets = {
            "accessibility_notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_classes(self)


class WardenProfileUpdateForm(forms.ModelForm):
    """Safe warden-editable office details."""

    class Meta:
        model = WardenProfile
        fields = ["department", "office_location"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_classes(self)


class AdminUserCreateForm(forms.Form):
    """Hostel Admin form to create a STUDENT, WARDEN, or HOSTEL_ADMIN user."""

    username = forms.CharField(max_length=150)
    email = forms.EmailField()
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    phone_number = forms.CharField(max_length=20, required=False)
    role = forms.ChoiceField(choices=UserRole.choices)
    is_active = forms.BooleanField(required=False, initial=True)
    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "minlength": "8"}),
    )
    # Student-specific optional fields
    student_id = forms.CharField(max_length=32, required=False)
    programme = forms.CharField(max_length=100, required=False)
    year_of_study = forms.IntegerField(min_value=1, max_value=10, required=False, initial=1)
    gender = forms.ChoiceField(choices=Gender.choices, required=False, initial=Gender.OTHER)
    fee_category = forms.ChoiceField(choices=FeeCategory.choices, required=False, initial=FeeCategory.REGULAR)
    quota_category = forms.ChoiceField(choices=QuotaCategory.choices, required=False, initial=QuotaCategory.GENERAL)
    requires_accessibility = forms.BooleanField(required=False)
    accessibility_notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    # Warden-specific optional fields
    employee_id = forms.CharField(max_length=32, required=False)
    department = forms.CharField(max_length=100, required=False)
    office_location = forms.CharField(max_length=120, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_classes(self)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("A user with this username already exists.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email address already exists.")
        return email

    def clean_password(self):
        password = self.cleaned_data["password"]
        validate_password(password)
        return password

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        if role == UserRole.STUDENT:
            student_id = (cleaned.get("student_id") or "").strip()
            if not student_id:
                self.add_error("student_id", "Student ID is required when creating a Student.")
            elif StudentProfile.objects.filter(student_id__iexact=student_id).exists():
                self.add_error("student_id", "This Student ID is already assigned.")
            if not (cleaned.get("programme") or "").strip():
                self.add_error("programme", "Programme is required when creating a Student.")
        elif role == UserRole.WARDEN:
            employee_id = (cleaned.get("employee_id") or "").strip()
            if not employee_id:
                self.add_error("employee_id", "Employee ID is required when creating a Warden.")
            elif WardenProfile.objects.filter(employee_id__iexact=employee_id).exists():
                self.add_error("employee_id", "This Employee ID is already assigned.")
        return cleaned


class AdminUserUpdateForm(forms.Form):
    """Hostel Admin form to edit an existing user's role, status, and profile."""

    email = forms.EmailField()
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    phone_number = forms.CharField(max_length=20, required=False)
    role = forms.ChoiceField(choices=UserRole.choices)
    is_active = forms.BooleanField(required=False)
    # Student fields
    student_id = forms.CharField(max_length=32, required=False)
    programme = forms.CharField(max_length=100, required=False)
    year_of_study = forms.IntegerField(min_value=1, max_value=10, required=False)
    gender = forms.ChoiceField(choices=Gender.choices, required=False)
    fee_category = forms.ChoiceField(choices=FeeCategory.choices, required=False)
    quota_category = forms.ChoiceField(choices=QuotaCategory.choices, required=False)
    requires_accessibility = forms.BooleanField(required=False)
    accessibility_notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    # Warden fields
    employee_id = forms.CharField(max_length=32, required=False)
    department = forms.CharField(max_length=100, required=False)
    office_location = forms.CharField(max_length=120, required=False)

    def __init__(self, *args, user_instance: User, **kwargs):
        self.user_instance = user_instance
        super().__init__(*args, **kwargs)
        _apply_bootstrap_classes(self)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.user_instance.pk).exists():
            raise ValidationError("Another account already uses this email address.")
        return email

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        if role == UserRole.STUDENT and cleaned.get("student_id"):
            qs = StudentProfile.objects.filter(student_id__iexact=cleaned["student_id"].strip())
            if hasattr(self.user_instance, "student_profile"):
                qs = qs.exclude(pk=self.user_instance.student_profile.pk)
            if qs.exists():
                self.add_error("student_id", "This Student ID belongs to another student.")
        if role == UserRole.WARDEN and cleaned.get("employee_id"):
            qs = WardenProfile.objects.filter(employee_id__iexact=cleaned["employee_id"].strip())
            if hasattr(self.user_instance, "warden_profile"):
                qs = qs.exclude(pk=self.user_instance.warden_profile.pk)
            if qs.exists():
                self.add_error("employee_id", "This Employee ID belongs to another warden.")
        return cleaned


class SystemSettingForm(forms.ModelForm):
    """Hostel Admin system settings form."""

    class Meta:
        model = SystemSetting
        fields = [
            "institution_name",
            "academic_session_label",
            "allow_student_registration",
            "default_allocation_seed",
            "weight_hostel_preference",
            "weight_room_type_preference",
            "weight_roommate_compatibility",
            "weight_programme_cohort",
            "max_hostel_preferences",
            "email_notifications_enabled",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_classes(self)
