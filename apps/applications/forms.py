"""Forms for applications, document uploads, verification, preferences, and compatibility."""
from django import forms
from django.core.exceptions import ValidationError

from apps.accounts.forms import apply_bootstrap_classes
from apps.accounts.models import Gender, User, UserRole
from apps.applications.models import VerificationStatus, validate_uploaded_document
from apps.hostel.models import DOCUMENT_TYPE_CHOICES, Hostel, HostelType, RoomType


class ApplicationCreateForm(forms.Form):
    statement_of_need = forms.CharField(
        label="Statement of Need / Accommodation Remarks (Optional)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class DocumentUploadForm(forms.Form):
    """Upload supporting documents using dropdown document types synced with cycle requirements."""

    document_type = forms.ChoiceField(
        label="Document Type",
        choices=DOCUMENT_TYPE_CHOICES,
        help_text="Select the document you are uploading.",
    )
    file = forms.FileField(
        label="File (PDF, JPG, PNG — max 5 MB)",
        widget=forms.ClearableFileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png"}),
    )

    def __init__(self, *args, cycle=None, **kwargs):
        super().__init__(*args, **kwargs)
        choices = list(DOCUMENT_TYPE_CHOICES)
        known = {val.lower() for val, _ in choices if val}
        extra_docs = []
        if cycle is not None:
            for doc_name in cycle.required_documents or []:
                clean_name = (doc_name or "").strip()
                if clean_name and clean_name.lower() not in known:
                    extra_docs.append((clean_name, clean_name))
                    known.add(clean_name.lower())
        elif "id card" not in known:
            extra_docs.append(("ID Card", "ID Card"))
        if extra_docs:
            self.fields["document_type"].choices = [choices[0], *extra_docs, *choices[1:]]
        apply_bootstrap_classes(self)

    def clean_file(self):
        uploaded = self.cleaned_data["file"]
        validate_uploaded_document(uploaded)
        return uploaded


class DocumentVerificationForm(forms.Form):
    decision = forms.ChoiceField(
        choices=[
            (VerificationStatus.VERIFIED, "Verify Documents"),
            (VerificationStatus.REJECTED, "Reject Documents"),
        ]
    )
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class PreferenceForm(forms.Form):
    """Ranked hostel, room type, and optional preferred roommate form."""

    preferred_hostel_1 = forms.ModelChoiceField(queryset=Hostel.objects.none(), required=False, label="1st Choice Hostel")
    preferred_hostel_2 = forms.ModelChoiceField(queryset=Hostel.objects.none(), required=False, label="2nd Choice Hostel")
    preferred_hostel_3 = forms.ModelChoiceField(queryset=Hostel.objects.none(), required=False, label="3rd Choice Hostel")
    preferred_room_type = forms.ChoiceField(
        choices=[("", "---------"), *RoomType.choices], required=False, label="Preferred Room Type"
    )
    secondary_room_type = forms.ChoiceField(
        choices=[("", "---------"), *RoomType.choices], required=False, label="Alternative Room Type"
    )
    roommate_identifier = forms.CharField(
        max_length=150,
        required=False,
        label="Preferred Roommate (Optional username or Student ID)",
    )

    def __init__(self, *args, student_user: User, **kwargs):
        self.student_user = student_user
        super().__init__(*args, **kwargs)
        profile = getattr(student_user, "student_profile", None)
        qs = Hostel.objects.filter(is_active=True).order_by("name")
        if profile:
            if profile.gender == Gender.MALE:
                qs = qs.filter(hostel_type__in=[HostelType.BOYS, HostelType.COED])
            elif profile.gender == Gender.FEMALE:
                qs = qs.filter(hostel_type__in=[HostelType.GIRLS, HostelType.COED])
            else:
                qs = qs.filter(hostel_type=HostelType.COED)
        for fname in ("preferred_hostel_1", "preferred_hostel_2", "preferred_hostel_3"):
            self.fields[fname].queryset = qs
        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        chosen = [
            cleaned.get("preferred_hostel_1"),
            cleaned.get("preferred_hostel_2"),
            cleaned.get("preferred_hostel_3"),
        ]
        selected_ids = [h.pk for h in chosen if h is not None]
        if len(selected_ids) != len(set(selected_ids)):
            raise ValidationError("Please select each hostel at most once.")

        rt1 = cleaned.get("preferred_room_type")
        rt2 = cleaned.get("secondary_room_type")
        if rt1 and rt2 and rt1 == rt2:
            self.add_error("secondary_room_type", "Alternative room type must differ from preferred room type.")

        token = (cleaned.get("roommate_identifier") or "").strip()
        preferred_roommate = None
        if token:
            preferred_roommate = (
                User.objects.filter(role=UserRole.STUDENT, is_active=True, username__iexact=token).first()
                or User.objects.filter(
                    role=UserRole.STUDENT, is_active=True, student_profile__student_id__iexact=token
                ).first()
            )
            if preferred_roommate is None:
                self.add_error("roommate_identifier", f"No active student found matching '{token}'.")
            elif preferred_roommate.pk == self.student_user.pk:
                self.add_error("roommate_identifier", "You cannot select yourself as a preferred roommate.")
        cleaned["preferred_roommate"] = preferred_roommate
        return cleaned


LIKERT_SLEEP = [
    (1, "1 - Very early (before 10 PM)"),
    (2, "2 - Early (10-11 PM)"),
    (3, "3 - Moderate (11 PM-12 AM)"),
    (4, "4 - Late (12-1 AM)"),
    (5, "5 - Night owl (after 1 AM)"),
]
LIKERT_STUDY = [
    (1, "1 - Silent solo study"),
    (2, "2 - Mostly quiet solo"),
    (3, "3 - Mixed solo/discussion"),
    (4, "4 - Discussion friendly"),
    (5, "5 - Group study preferred"),
]
LIKERT_NOISE = [
    (1, "1 - Very quiet required"),
    (2, "2 - Low ambient noise"),
    (3, "3 - Moderate noise okay"),
    (4, "4 - Lively room okay"),
    (5, "5 - High noise tolerance"),
]
LIKERT_CLEAN = [
    (1, "1 - Relaxed"),
    (2, "2 - Basic tidiness"),
    (3, "3 - Moderately neat"),
    (4, "4 - Consistently neat"),
    (5, "5 - Strictly meticulous"),
]
LIKERT_ROUTINE = [
    (1, "1 - Strictly fixed schedule"),
    (2, "2 - Mostly predictable"),
    (3, "3 - Balanced"),
    (4, "4 - Mostly flexible"),
    (5, "5 - Completely flexible"),
]


class CompatibilityForm(forms.Form):
    """5-question lifestyle questionnaire with mandatory explicit consent."""

    consent_given = forms.BooleanField(
        required=True,
        label="I consent to using my lifestyle responses strictly for automated roommate compatibility scoring.",
    )
    sleep_schedule = forms.TypedChoiceField(choices=LIKERT_SLEEP, coerce=int, label="Sleeping Schedule")
    study_habits = forms.TypedChoiceField(choices=LIKERT_STUDY, coerce=int, label="Study Habits")
    noise_preference = forms.TypedChoiceField(choices=LIKERT_NOISE, coerce=int, label="Noise Preference")
    cleanliness = forms.TypedChoiceField(choices=LIKERT_CLEAN, coerce=int, label="Cleanliness")
    daily_routine = forms.TypedChoiceField(choices=LIKERT_ROUTINE, coerce=int, label="Daily Routine")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)
