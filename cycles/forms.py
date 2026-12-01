"""Forms for allocation cycles, reservation quotas, and configurable eligibility rules."""
from django import forms
from django.core.exceptions import ValidationError

from accounts.models import QuotaCategory
from config.forms import apply_bootstrap_classes
from cycles.models import AllocationCycle, RuleOperator, RuleType


class AllocationCycleForm(forms.ModelForm):
    """Create or update an allocation cycle."""

    required_documents_text = forms.CharField(
        label="Required Supporting Documents",
        required=False,
        help_text="Comma-separated list (e.g., Student ID Card, Fee Receipt, Medical Certificate).",
        widget=forms.TextInput(attrs={"placeholder": "Student ID Card, Fee Receipt"}),
    )

    class Meta:
        model = AllocationCycle
        fields = ["name", "academic_year", "opening_date", "closing_date", "status", "description"]
        widgets = {
            "opening_date": forms.DateInput(attrs={"type": "date"}),
            "closing_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and "required_documents_text" not in self.initial:
            self.initial["required_documents_text"] = ", ".join(self.instance.required_documents or [])
        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        raw_docs = cleaned.get("required_documents_text", "")
        docs = [item.strip() for item in raw_docs.split(",") if item.strip()]
        cleaned["required_documents"] = docs
        opening = cleaned.get("opening_date")
        closing = cleaned.get("closing_date")
        if opening and closing and closing < opening:
            self.add_error("closing_date", "Closing date cannot be earlier than opening date.")
        return cleaned


class CycleQuotaForm(forms.Form):
    """Configure reservation seat limit for a quota category in a cycle."""

    quota_category = forms.ChoiceField(choices=QuotaCategory.choices)
    seat_limit = forms.IntegerField(min_value=0, initial=0)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class EligibilityRuleForm(forms.Form):
    """Create a configurable eligibility rule for an allocation cycle."""

    name = forms.CharField(max_length=120, help_text="Descriptive label, e.g., Undergraduate Programmes Only.")
    rule_type = forms.ChoiceField(choices=RuleType.choices)
    operator = forms.ChoiceField(choices=RuleOperator.choices, initial=RuleOperator.IN)
    rule_value_text = forms.CharField(
        label="Rule Target Value(s)",
        required=False,
        help_text=(
            "Comma-separated items for IN/NOT_IN (e.g., B.Tech CSE, M.Tech), "
            "a number for MIN/MAX (e.g., 2), or leave blank for REQUIRED."
        ),
    )
    is_mandatory = forms.BooleanField(required=False, initial=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)

    def clean(self):
        cleaned = super().clean()
        rule_type = cleaned.get("rule_type")
        operator = cleaned.get("operator")
        raw_text = (cleaned.get("rule_value_text") or "").strip()

        if rule_type in {RuleType.DOCUMENT_VERIFICATION, RuleType.ACCESSIBILITY} and operator == RuleOperator.REQUIRED:
            cleaned["rule_value"] = {"required": True}
            return cleaned

        if not raw_text:
            raise ValidationError("Please provide target value(s) for the selected rule operator.")

        if rule_type == RuleType.YEAR_OF_STUDY and operator in {RuleOperator.MIN, RuleOperator.MAX, RuleOperator.EQUALS}:
            try:
                num = int(raw_text)
            except ValueError as exc:
                raise ValidationError("Year of study target must be an integer.") from exc
            cleaned["rule_value"] = {"value": num}
        elif operator in {RuleOperator.IN, RuleOperator.NOT_IN}:
            values = [item.strip() for item in raw_text.split(",") if item.strip()]
            if not values:
                raise ValidationError("Provide at least one comma-separated value.")
            cleaned["rule_value"] = {"values": values}
        else:
            cleaned["rule_value"] = {"value": raw_text}
        return cleaned
