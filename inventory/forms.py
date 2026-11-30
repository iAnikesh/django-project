"""Forms for hostel inventory and warden assignment management."""
from django import forms
from django.core.exceptions import ValidationError

from accounts.models import User, UserRole
from config.forms import apply_bootstrap_classes
from inventory.models import Bed, BedStatus, Block, Floor, Hostel, Room, WardenAssignment


class HostelForm(forms.ModelForm):
    """Create or edit a Hostel."""

    class Meta:
        model = Hostel
        fields = ["name", "code", "hostel_type", "address", "description", "is_active"]
        widgets = {
            "address": forms.Textarea(attrs={"rows": 2}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class BlockForm(forms.ModelForm):
    """Create a Block under a specific Hostel."""

    class Meta:
        model = Block
        fields = ["name", "gender_restriction"]

    def __init__(self, *args, hostel: Hostel, **kwargs):
        self.hostel = hostel
        super().__init__(*args, **kwargs)
        self.instance.hostel = hostel
        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        name = (cleaned.get("name") or "").strip()
        if name and Block.objects.filter(hostel=self.hostel, name__iexact=name).exclude(pk=self.instance.pk).exists():
            self.add_error("name", f"Block '{name}' already exists in {self.hostel.name}.")
        return cleaned


class FloorForm(forms.ModelForm):
    """Create a Floor under a specific Block."""

    class Meta:
        model = Floor
        fields = ["floor_number"]

    def __init__(self, *args, block: Block, **kwargs):
        self.block = block
        super().__init__(*args, **kwargs)
        self.instance.block = block
        apply_bootstrap_classes(self)

    def clean_floor_number(self):
        floor_number = self.cleaned_data["floor_number"]
        if Floor.objects.filter(block=self.block, floor_number=floor_number).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f"Floor {floor_number} already exists in {self.block.name}.")
        return floor_number


class RoomForm(forms.ModelForm):
    """Create or update a Room on a Floor."""

    class Meta:
        model = Room
        fields = [
            "room_number",
            "room_type",
            "capacity",
            "gender_restriction",
            "is_accessible",
            "accessibility_notes",
            "is_active",
        ]
        widgets = {
            "accessibility_notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, floor: Floor, **kwargs):
        self.floor = floor
        super().__init__(*args, **kwargs)
        self.instance.floor = floor
        apply_bootstrap_classes(self)

    def clean_room_number(self):
        room_number = self.cleaned_data["room_number"].strip()
        if Room.objects.filter(floor=self.floor, room_number__iexact=room_number).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f"Room '{room_number}' already exists on this floor.")
        return room_number


class BedForm(forms.ModelForm):
    """Create or update a Bed inside a Room."""

    class Meta:
        model = Bed
        fields = ["bed_number", "status", "is_accessible", "notes"]

    def __init__(self, *args, room: Room, **kwargs):
        self.room = room
        super().__init__(*args, **kwargs)
        self.instance.room = room
        if self.instance.pk and self.instance.status == BedStatus.ALLOCATED:
            # Prevent manual override of an already allocated bed via basic inventory form
            self.fields["status"].disabled = True
        else:
            # Manual inventory creation/editing does not assign ALLOCATED directly
            self.fields["status"].choices = [
                choice for choice in BedStatus.choices if choice[0] != BedStatus.ALLOCATED
            ]
        apply_bootstrap_classes(self)

    def clean_bed_number(self):
        bed_number = self.cleaned_data["bed_number"].strip()
        if Bed.objects.filter(room=self.room, bed_number__iexact=bed_number).exclude(pk=self.instance.pk).exists():
            raise ValidationError(f"Bed '{bed_number}' already exists in room {self.room.room_number}.")
        return bed_number


class WardenAssignmentForm(forms.Form):
    """Hostel Admin form to assign a Warden to a Hostel."""

    warden = forms.ModelChoiceField(
        queryset=User.objects.filter(role=UserRole.WARDEN, is_active=True).order_by("username"),
    )
    hostel = forms.ModelChoiceField(
        queryset=Hostel.objects.all().order_by("name"),
    )
    is_active = forms.BooleanField(required=False, initial=True, label="Active assignment")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)
