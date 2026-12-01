"""PDF allocation letter generation using WeasyPrint (strictly for published allocations)."""
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.template.loader import render_to_string
from django.utils import timezone

from apps.allocation.models import AllocationAssignment, AllocationLetter, Approval


class WeasyPrintUnavailableError(RuntimeError):
    """Raised when native WeasyPrint system libraries (e.g., libpango) are missing on host."""


def render_allocation_letter_html(assignment: AllocationAssignment, letter_number: str) -> str:
    """Render official HTML content for an allocation letter."""
    return render_to_string(
        "components/allocation_letter.html",
        {
            "assignment": assignment,
            "student": assignment.application.student,
            "profile": assignment.application.student.student_profile,
            "hostel": assignment.bed.room.floor.block.hostel,
            "room": assignment.bed.room,
            "bed": assignment.bed,
            "cycle": assignment.draft.cycle,
            "letter_number": letter_number,
            "issued_at": timezone.now(),
        },
    )


def generate_pdf_bytes_via_weasyprint(html_string: str) -> bytes:
    """Convert rendered HTML string to PDF bytes via WeasyPrint."""
    try:
        import weasyprint
    except OSError as exc:
        raise WeasyPrintUnavailableError(
            "WeasyPrint native libraries (libpango) are missing on this system; install Pango or use browser print."
        ) from exc
    return weasyprint.HTML(string=html_string).write_pdf()


def get_or_generate_allocation_letter(assignment: AllocationAssignment) -> AllocationLetter:
    """Generate and store an AllocationLetter PDF strictly for a published assignment."""
    hostel = assignment.bed.room.floor.block.hostel
    if not Approval.objects.filter(draft=assignment.draft, hostel=hostel, published_at__isnull=False).exists():
        raise ValidationError("Allocation letters can only be generated after official publication.")

    existing = getattr(assignment, "letter", None)
    if existing and existing.pdf_file and existing.pdf_file.storage.exists(existing.pdf_file.name):
        return existing

    letter_number = f"HMS-{assignment.draft.cycle_id}-{assignment.pk:04d}"
    html = render_allocation_letter_html(assignment, letter_number)
    pdf_bytes = generate_pdf_bytes_via_weasyprint(html)

    letter, _ = AllocationLetter.objects.get_or_create(
        assignment=assignment,
        defaults={"letter_number": letter_number},
    )
    letter.pdf_file.save(f"{letter_number}.pdf", ContentFile(pdf_bytes), save=True)
    return letter
