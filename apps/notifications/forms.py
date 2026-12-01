"""Forms for Hostel Admin notification broadcasts."""
from django import forms

from apps.accounts.forms import apply_bootstrap_classes
from apps.accounts.models import User
from apps.notifications.models import NotificationCategory

AUDIENCE_CHOICES = [
    ("ALL", "All Active Users"),
    ("STUDENTS", "All Students"),
    ("WARDENS", "All Wardens"),
    ("SINGLE", "Specific User"),
]


class AdminNotificationForm(forms.Form):
    audience = forms.ChoiceField(choices=AUDIENCE_CHOICES)
    target_user = forms.ModelChoiceField(
        queryset=User.objects.filter(is_active=True).order_by("username"),
        required=False,
    )
    category = forms.ChoiceField(choices=NotificationCategory.choices, initial=NotificationCategory.SYSTEM)
    title = forms.CharField(max_length=160)
    message = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}))
    send_email = forms.BooleanField(required=False, initial=True, label="Send Django email copy")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("audience") == "SINGLE" and not cleaned.get("target_user"):
            self.add_error("target_user", "Select a specific target user.")
        return cleaned
