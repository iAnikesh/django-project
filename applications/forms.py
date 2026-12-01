"""Forms for student hostel applications, document uploads, and verification."""
from django import forms

from applications.models import VerificationStatus
from applications.validators import validate_uploaded_document
from config.forms import apply_bootstrap_classes


class ApplicationCreateForm(forms.Form):
    """Student form to submit a hostel application for an open cycle."""

    statement_of_need = forms.CharField(
        label="Statement of Need / Remarks (Optional)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Describe any housing or accessibility context."}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)


class SupportingDocumentUploadForm(forms.Form):
    """Secure upload form for supporting verification documents."""

    document_type = forms.CharField(
        label="Document Type",
        max_length=100,
        help_text="Enter the document label (e.g., Student ID Card, Fee Receipt).",
        widget=forms.TextInput(attrs={"list": "required-doc-suggestions"}),
    )
    file = forms.FileField(
        label="Document File (PDF, JPG, PNG — max 5 MB)",
        widget=forms.ClearableFileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)

    def clean_file(self):
        uploaded = self.cleaned_data["file"]
        validate_uploaded_document(uploaded)
        return uploaded


class DocumentVerificationForm(forms.Form):
    """Hostel Admin form to verify or reject an application's documents."""

    decision = forms.ChoiceField(
        choices=[
            (VerificationStatus.VERIFIED, "Verify Documents"),
            (VerificationStatus.REJECTED, "Reject Documents"),
        ]
    )
    notes = forms.CharField(
        label="Verification Notes",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_bootstrap_classes(self)
