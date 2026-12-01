"""Forms for triggering allocation runs."""
from django import forms
from django.conf import settings

from apps.accounts.forms import apply_bootstrap_classes
from apps.hostel.models import AllocationCycle, Bed, BedStatus, CycleStatus


class AllocationRunForm(forms.Form):
    cycle = forms.ModelChoiceField(
        queryset=AllocationCycle.objects.filter(
            status__in=[CycleStatus.OPEN, CycleStatus.CLOSED, CycleStatus.ALLOCATED]
        ).order_by("-opening_date")
    )
    random_seed = forms.IntegerField(min_value=0, initial=getattr(settings, "DEFAULT_ALLOCATION_SEED", 42))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class ReassignBedForm(forms.Form):
    """Warden bed override form requiring a valid target bed and mandatory reason."""

    new_bed = forms.ModelChoiceField(queryset=Bed.objects.none(), label="Target Bed")
    reason = forms.CharField(
        label="Mandatory Override Reason",
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "State justification for reassignment."}),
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
    comments = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)
