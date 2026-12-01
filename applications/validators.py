"""Upload security validators for supporting student documents."""
import os
from uuid import uuid4

from django.core.exceptions import ValidationError

ALLOWED_DOCUMENT_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
MAX_DOCUMENT_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


def application_document_upload_path(instance, filename: str) -> str:
    """Generate a safe, non-guessable storage path without trusting raw client paths."""
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        ext = ".bin"
    cycle_id = instance.application.cycle_id if instance.application_id else "unassigned"
    student_id = instance.application.student_id if instance.application_id else "unknown"
    return f"applications/cycle_{cycle_id}/student_{student_id}/{uuid4().hex}{ext}"


def validate_uploaded_document(uploaded_file) -> None:
    """Validate file size, extension, and basic file signature."""
    if not uploaded_file:
        raise ValidationError("No file provided.")

    if uploaded_file.size > MAX_DOCUMENT_SIZE_BYTES:
        raise ValidationError("Document exceeds the maximum allowed size of 5 MB.")

    ext = os.path.splitext(uploaded_file.name or "")[1].lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise ValidationError("Unsupported file format. Allowed formats: PDF, JPG, JPEG, PNG.")

    pos = uploaded_file.tell()
    header = uploaded_file.read(8)
    uploaded_file.seek(pos)

    if ext == ".pdf" and not header.startswith(b"%PDF"):
        raise ValidationError("File content does not appear to be a valid PDF document.")
    if ext in {".jpg", ".jpeg"} and not header.startswith(b"\xff\xd8\xff"):
        raise ValidationError("File content does not appear to be a valid JPEG image.")
    if ext == ".png" and not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValidationError("File content does not appear to be a valid PNG image.")
