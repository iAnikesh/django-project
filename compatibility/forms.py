"""Forms for consent-gated lifestyle compatibility questionnaire and deletion."""
from django import forms

from config.forms import apply_bootstrap_classes


SLEEP_CHOICES = [
    (1, "1 — Early bird (sleep before 10:00 PM)"),
    (2, "2 — Moderately early (10:00 PM – 11:00 PM)"),
    (3, "3 — Balanced (11:00 PM – 12:00 AM)"),
    (4, "4 — Late evening (12:00 AM – 1:00 AM)"),
    (5, "5 — Night owl (after 1:00 AM)"),
]

STUDY_CHOICES = [
    (1, "1 — Silent solo study only"),
    (2, "2 — Mostly quiet solo study"),
    (3, "3 — Mixed solo & occasional discussion"),
    (4, "4 — Frequent study discussions / low audio"),
    (5, "5 — Collaborative / group study friendly"),
]

CLEANLINESS_CHOICES = [
    (1, "1 — Relaxed / informal tidiness"),
    (2, "2 — Basic tidiness"),
    (3, "3 — Moderately neat"),
    (4, "4 — Consistently neat & organized"),
    (5, "5 — Meticulous / strict cleanliness"),
]

NOISE_CHOICES = [
    (1, "1 — Very quiet environment required"),
    (2, "2 — Low ambient noise preferred"),
    (3, "3 — Moderate everyday noise okay"),
    (4, "4 — Comfortable with lively room"),
    (5, "5 — High noise tolerance"),
]

ROUTINE_CHOICES = [
    (1, "1 — Highly structured fixed schedule"),
    (2, "2 — Mostly predictable routine"),
    (3, "3 — Balanced structure and flexibility"),
    (4, "4 — Mostly flexible routine"),
    (5, "5 — Completely flexible schedule"),
]


class CompatibilityQuestionnaireForm(forms.Form):
    """Student lifestyle compatibility questionnaire requiring explicit consent."""

    consent_given = forms.BooleanField(
        required=True,
        label="I explicitly consent to storing my encrypted lifestyle responses strictly for automated roommate compatibility scoring.",
    )
    sleep_schedule = forms.TypedChoiceField(label="Sleep Schedule", choices=SLEEP_CHOICES, coerce=int)
    study_habits = forms.TypedChoiceField(label="Study Habits", choices=STUDY_CHOICES, coerce=int)
    cleanliness = forms.TypedChoiceField(label="Cleanliness Standard", choices=CLEANLINESS_CHOICES, coerce=int)
    noise_tolerance = forms.TypedChoiceField(label="Noise Tolerance", choices=NOISE_CHOICES, coerce=int)
    daily_routine = forms.TypedChoiceField(label="Daily Routine", choices=ROUTINE_CHOICES, coerce=int)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class QuestionnaireDeletionForm(forms.Form):
    """Student form requesting permanent deletion of encrypted questionnaire data."""

    reason = forms.CharField(
        label="Reason for Deletion (Optional)",
        max_length=200,
        required=False,
    )
    confirm_delete = forms.BooleanField(
        required=True,
        label="Confirm permanent erasure of my compatibility questionnaire data.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)
