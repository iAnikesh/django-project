"""Forms for triggering synchronous allocation runs."""
from django import forms

from accounts.services import get_system_settings
from config.forms import apply_bootstrap_classes
from cycles.models import AllocationCycle, CycleStatus


class AllocationRunTriggerForm(forms.Form):
    """Hostel Admin form to launch a synchronous allocation run for a cycle."""

    cycle = forms.ModelChoiceField(
        queryset=AllocationCycle.objects.filter(
            status__in=[CycleStatus.OPEN, CycleStatus.CLOSED, CycleStatus.ALLOCATED]
        ).order_by("-opening_date"),
        label="Allocation Cycle",
    )
    random_seed = forms.IntegerField(
        min_value=0,
        required=False,
        label="Deterministic Random Seed (Optional)",
        help_text="Leave blank to use the global SystemSetting seed.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "random_seed" not in self.initial:
            self.fields["random_seed"].widget.attrs["placeholder"] = str(
                get_system_settings().default_allocation_seed
            )
        apply_bootstrap_classes(self)
