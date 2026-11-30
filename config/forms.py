"""Shared Django form styling helpers."""
from django import forms


def apply_bootstrap_classes(form: forms.BaseForm) -> None:
    """Apply consistent Bootstrap 5 classes and required markers across form fields."""
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs.setdefault("class", "form-check-input")
        elif isinstance(widget, forms.Select):
            widget.attrs.setdefault("class", "form-select")
        else:
            widget.attrs.setdefault("class", "form-control")
        if field.required:
            widget.attrs.setdefault("required", "required")
