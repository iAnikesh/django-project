"""Forms for Warden bed reassignment overrides and draft approvals."""
from django import forms

from config.forms import apply_bootstrap_classes
from inventory.models import Bed, BedStatus


class ReassignBedForm(forms.Form):
    """Warden form to reassign an allocated student to another valid available bed."""

    new_bed = forms.ModelChoiceField(
        queryset=Bed.objects.none(),
        label="Target Bed",
        help_text="Only AVAILABLE beds inside your assigned hostel(s) are selectable.",
    )
    reason = forms.CharField(
        label="Mandatory Override Reason",
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Explain why this bed reassignment is necessary."}),
    )

    def __init__(self, *args, assigned_hostel_ids: set[int], current_bed_id: int, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_bed"].queryset = (
            Bed.objects.filter(
                status=BedStatus.AVAILABLE,
                room__is_active=True,
                room__floor__block__hostel_id__in=assigned_hostel_ids,
                room__floor__block__hostel__is_active=True,
            )
            .exclude(pk=current_bed_id)
            .select_related("room__floor__block__hostel")
            .order_by("room__floor__block__hostel__name", "room__room_number", "bed_number")
        )
        apply_bootstrap_classes(self)

    def clean_reason(self):
        reason = (self.cleaned_data.get("reason") or "").strip()
        if not reason:
            raise forms.ValidationError("A mandatory override reason is required.")
        return reason


class DraftApprovalForm(forms.Form):
    """Warden form to formally approve a draft for an assigned hostel."""

    comments = forms.CharField(
        label="Approval Comments (Optional)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)
