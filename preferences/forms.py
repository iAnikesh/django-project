"""Forms for ranked hostel, room-type, and optional roommate preferences."""
from django import forms
from django.core.exceptions import ValidationError

from accounts.models import Gender
from accounts.services import get_system_settings
from config.forms import apply_bootstrap_classes
from inventory.models import Hostel, HostelType, RoomType


class PreferenceForm(forms.Form):
    """Student ranked hostel, room-type, and optional roommate preference form."""

    room_type_rank_1 = forms.ChoiceField(
        label="Room Type Preference #1",
        choices=[("", "---------"), *RoomType.choices],
        required=False,
    )
    room_type_rank_2 = forms.ChoiceField(
        label="Room Type Preference #2",
        choices=[("", "---------"), *RoomType.choices],
        required=False,
    )
    room_type_rank_3 = forms.ChoiceField(
        label="Room Type Preference #3",
        choices=[("", "---------"), *RoomType.choices],
        required=False,
    )
    roommate_1 = forms.CharField(
        label="Preferred Roommate #1 (Optional)",
        max_length=150,
        required=False,
        help_text="Enter another student's username or Student ID.",
    )
    roommate_2 = forms.CharField(
        label="Preferred Roommate #2 (Optional)",
        max_length=150,
        required=False,
        help_text="Optional second roommate preference.",
    )

    def __init__(self, *args, student_user, **kwargs):
        self.student_user = student_user
        super().__init__(*args, **kwargs)
        self.max_hostels = get_system_settings().max_hostel_preferences

        profile = getattr(student_user, "student_profile", None)
        hostel_qs = Hostel.objects.filter(is_active=True).order_by("name")
        if profile:
            if profile.gender == Gender.MALE:
                hostel_qs = hostel_qs.filter(hostel_type__in=[HostelType.BOYS, HostelType.COED])
            elif profile.gender == Gender.FEMALE:
                hostel_qs = hostel_qs.filter(hostel_type__in=[HostelType.GIRLS, HostelType.COED])
            else:
                hostel_qs = hostel_qs.filter(hostel_type=HostelType.COED)

        # Insert dynamic hostel rank fields cleanly
        self.hostel_field_names: list[str] = []
        for rank in range(1, self.max_hostels + 1):
            fname = f"hostel_rank_{rank}"
            self.hostel_field_names.append(fname)
            self.fields[fname] = forms.ModelChoiceField(
                label=f"Hostel Preference #{rank}",
                queryset=hostel_qs,
                required=False,
                empty_label="---------",
            )
            if self.initial.get(fname) is not None and fname not in self.data:
                self.fields[fname].initial = self.initial[fname]

        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        ranked_hostel_ids: list[int] = []
        for fname in self.hostel_field_names:
            hostel = cleaned.get(fname)
            if hostel is not None:
                if hostel.pk in ranked_hostel_ids:
                    self.add_error(fname, "Each hostel can only appear once in your ranking.")
                else:
                    ranked_hostel_ids.append(hostel.pk)
        cleaned["ranked_hostel_ids"] = ranked_hostel_ids

        ranked_room_types: list[str] = []
        for fname in ("room_type_rank_1", "room_type_rank_2", "room_type_rank_3"):
            rt = cleaned.get(fname)
            if rt:
                if rt in ranked_room_types:
                    self.add_error(fname, "Each room type can only appear once in your ranking.")
                else:
                    ranked_room_types.append(rt)
        cleaned["ranked_room_types"] = ranked_room_types

        roommates: list[str] = []
        for fname in ("roommate_1", "roommate_2"):
            token = (cleaned.get(fname) or "").strip()
            if token:
                if token in roommates:
                    self.add_error(fname, "Duplicate roommate preference.")
                else:
                    roommates.append(token)
        cleaned["ranked_roommates"] = roommates
        return cleaned
