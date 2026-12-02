"""Forms for hostel inventory, warden assignments, and allocation cycles."""
from django import forms
from django.core.exceptions import ValidationError

from apps.accounts.forms import apply_bootstrap_classes
from apps.accounts.models import PROGRAMME_CHOICES, QuotaCategory, User, UserRole
from apps.hostel.models import (
    AllocationCycle,
    Bed,
    BedStatus,
    Block,
    CYCLE_REQUIRED_DOCUMENT_CHOICES,
    Floor,
    Hostel,
    Room,
)


class HostelForm(forms.ModelForm):
    class Meta:
        model = Hostel
        fields = ["name", "code", "hostel_type", "address", "description", "is_active"]
        widgets = {
            "address": forms.Textarea(attrs={"rows": 2}),
            "description": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class BlockForm(forms.ModelForm):
    class Meta:
        model = Block
        fields = ["name", "gender_restriction"]

    def __init__(self, *args, hostel: Hostel, **kwargs):
        self.hostel = hostel
        super().__init__(*args, **kwargs)
        self.instance.hostel = hostel
        apply_bootstrap_classes(self)

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if Block.objects.filter(hostel=self.hostel, name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f"Block '{name}' already exists in {self.hostel.code}.")
        return name


class FloorForm(forms.ModelForm):
    class Meta:
        model = Floor
        fields = ["floor_number"]

    def __init__(self, *args, block: Block, **kwargs):
        self.block = block
        super().__init__(*args, **kwargs)
        self.instance.block = block
        apply_bootstrap_classes(self)

    def clean_floor_number(self):
        num = self.cleaned_data["floor_number"]
        if Floor.objects.filter(block=self.block, floor_number=num).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f"Floor {num} already exists in {self.block.name}.")
        return num


class RoomForm(forms.ModelForm):
    class Meta:
        model = Room
        fields = ["room_number", "room_type", "capacity", "gender_restriction", "is_accessible", "is_active"]

    def __init__(self, *args, floor: Floor, **kwargs):
        self.floor = floor
        super().__init__(*args, **kwargs)
        self.instance.floor = floor
        apply_bootstrap_classes(self)

    def clean_room_number(self):
        num = self.cleaned_data["room_number"].strip()
        if Room.objects.filter(floor=self.floor, room_number__iexact=num).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f"Room '{num}' already exists on this floor.")
        return num


class BedForm(forms.ModelForm):
    class Meta:
        model = Bed
        fields = ["bed_number", "status", "is_accessible", "notes"]

    def __init__(self, *args, room: Room, **kwargs):
        self.room = room
        super().__init__(*args, **kwargs)
        self.instance.room = room
        if self.instance.pk and self.instance.status == BedStatus.ALLOCATED:
            self.fields["status"].disabled = True
        else:
            self.fields["status"].choices = [c for c in BedStatus.choices if c[0] != BedStatus.ALLOCATED]
        apply_bootstrap_classes(self)

    def clean_bed_number(self):
        num = self.cleaned_data["bed_number"].strip()
        if Bed.objects.filter(room=self.room, bed_number__iexact=num).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f"Bed '{num}' already exists in Room {self.room.room_number}.")
        return num


class WardenAssignmentForm(forms.Form):
    warden = forms.ModelChoiceField(
        queryset=User.objects.filter(role=UserRole.WARDEN, is_active=True).order_by("username")
    )
    hostel = forms.ModelChoiceField(queryset=Hostel.objects.all().order_by("name"))
    is_active = forms.BooleanField(required=False, initial=True, label="Active assignment")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class AllocationCycleForm(forms.ModelForm):
    """Single clean form configuring cycle dates, eligibility criteria, required docs, and quota caps."""

    required_documents_text = forms.ChoiceField(
        label="Required Documents",
        choices=CYCLE_REQUIRED_DOCUMENT_CHOICES,
        required=False,
        help_text="Select required student document(s) for this cycle.",
    )
    quota_reserved = forms.IntegerField(label="Reserved Quota Seats (0 = no cap)", min_value=0, required=False)
    quota_international = forms.IntegerField(label="International Quota Seats (0 = no cap)", min_value=0, required=False)
    quota_sports = forms.IntegerField(label="Sports Quota Seats (0 = no cap)", min_value=0, required=False)
    quota_pwd = forms.IntegerField(label="PwD Quota Seats (0 = no cap)", min_value=0, required=False)

    class Meta:
        model = AllocationCycle
        fields = [
            "name",
            "academic_year",
            "opening_date",
            "closing_date",
            "status",
            "eligible_programmes",
            "min_year_of_study",
            "max_year_of_study",
            "require_document_verification",
            "description",
        ]
        widgets = {
            "opening_date": forms.DateInput(attrs={"type": "date"}),
            "closing_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.preset_programmes = [val for val, _ in PROGRAMME_CHOICES if val and val != "Other"]
        if self.instance and self.instance.pk:
            existing_docs = ", ".join(self.instance.required_documents or [])
            doc_choices = list(CYCLE_REQUIRED_DOCUMENT_CHOICES)
            if existing_docs and existing_docs not in {val for val, _ in doc_choices}:
                doc_choices.append((existing_docs, existing_docs))
            self.fields["required_documents_text"].choices = doc_choices
            self.fields["required_documents_text"].initial = existing_docs
            quotas = self.instance.quota_limits or {}
            self.fields["quota_reserved"].initial = quotas.get(QuotaCategory.RESERVED, 0)
            self.fields["quota_international"].initial = quotas.get(QuotaCategory.INTERNATIONAL, 0)
            self.fields["quota_sports"].initial = quotas.get(QuotaCategory.SPORTS, 0)
            self.fields["quota_pwd"].initial = quotas.get(QuotaCategory.PWD, 0)
        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        raw_docs = cleaned.get("required_documents_text", "")
        cleaned["required_documents"] = [item.strip() for item in raw_docs.split(",") if item.strip()]

        quota_map = {}
        mapping = (
            ("quota_reserved", QuotaCategory.RESERVED),
            ("quota_international", QuotaCategory.INTERNATIONAL),
            ("quota_sports", QuotaCategory.SPORTS),
            ("quota_pwd", QuotaCategory.PWD),
        )
        for fname, cat in mapping:
            val = cleaned.get(fname)
            if val and val > 0:
                quota_map[cat] = val
        cleaned["quota_limits"] = quota_map
        return cleaned

    def save(self, commit=True):
        cycle = super().save(commit=False)
        cycle.required_documents = self.cleaned_data["required_documents"]
        cycle.quota_limits = self.cleaned_data["quota_limits"]
        if commit:
            cycle.save()
        return cycle
