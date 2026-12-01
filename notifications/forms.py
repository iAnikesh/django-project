"""Forms for Hostel Admin notification management."""
from django import forms

from accounts.models import User
from config.forms import apply_bootstrap_classes
from notifications.models import NotificationCategory

TARGET_SCOPE_CHOICES = [
    ("ALL_USERS", "All Active Users"),
    ("ALL_STUDENTS", "All Active Students"),
    ("ALL_WARDENS", "All Active Wardens"),
    ("SINGLE_USER", "Specific User"),
]


class AdminNotificationForm(forms.Form):
    """Hostel Admin form to dispatch SQLite + email notifications."""

    target_scope = forms.ChoiceField(choices=TARGET_SCOPE_CHOICES, label="Audience")
    target_user = forms.ModelChoiceField(
        queryset=User.objects.filter(is_active=True).order_by("username"),
        required=False,
        label="Specific User (when Audience is Specific User)",
    )
    category = forms.ChoiceField(choices=NotificationCategory.choices, initial=NotificationCategory.SYSTEM)
    title = forms.CharField(max_length=160)
    message = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}))
    send_email = forms.BooleanField(required=False, initial=True, label="Also send Django email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("target_scope") == "SINGLE_USER" and not cleaned.get("target_user"):
            self.add_error("target_user", "Please select a specific user.")
        return cleaned
