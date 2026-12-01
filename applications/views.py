"""Thin views for student applications, secure document uploads, and verification."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import UserRole
from applications.forms import ApplicationCreateForm, DocumentVerificationForm, SupportingDocumentUploadForm
from applications.models import Application, ApplicationStatus, SupportingDocument
from applications.services import (
    assert_can_view_application,
    get_applications_for_user,
    submit_application,
    upload_supporting_document,
    verify_application_documents,
)
from config.permissions import hostel_admin_required, student_required
from cycles.models import AllocationCycle


@login_required
def application_list_view(request):
    """List searchable, paginated applications scoped to the user's role."""
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip()

    apps = get_applications_for_user(request.user)
    if query:
        apps = apps.filter(
            Q(student__username__icontains=query)
            | Q(student__student_profile__student_id__icontains=query)
            | Q(cycle__name__icontains=query)
        )
    if status_filter in ApplicationStatus.values:
        apps = apps.filter(status=status_filter)

    paginator = Paginator(apps, 15)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "applications/application_list.html",
        {
            "page_obj": page_obj,
            "query": query,
            "status_filter": status_filter,
            "status_choices": ApplicationStatus.choices,
            "total_applications": paginator.count,
        },
    )


@student_required
def application_create_view(request, cycle_id: int):
    """Submit a new student application for an open allocation cycle."""
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    existing = Application.objects.filter(student=request.user, cycle=cycle).first()
    if existing:
        messages.info(request, "You have already applied to this cycle.")
        return redirect("applications:detail", application_id=existing.pk)

    form = ApplicationCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            application = submit_application(
                request.user,
                cycle,
                statement_of_need=form.cleaned_data.get("statement_of_need", ""),
            )
            messages.success(request, f"Application #{application.pk} submitted for '{cycle.name}'.")
            return redirect("applications:detail", application_id=application.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "applications/application_form.html",
        {
            "form": form,
            "cycle": cycle,
            "accepting_applications": cycle.is_accepting_applications(),
        },
    )


@login_required
def application_detail_view(request, application_id: int):
    """Inspect application details, documents, verification state, and eligibility explanations."""
    application = get_object_or_404(
        Application.objects.select_related("student__student_profile", "cycle", "verified_by"),
        pk=application_id,
    )
    assert_can_view_application(request.user, application)

    documents = application.documents.all()
    all_results = list(application.eligibility_results.all())
    latest_batch = all_results[0].evaluation_batch if all_results else None
    latest_results = [r for r in all_results if r.evaluation_batch == latest_batch]

    upload_form = (
        SupportingDocumentUploadForm()
        if request.user.pk == application.student_id and application.cycle.is_accepting_applications()
        else None
    )
    verification_form = (
        DocumentVerificationForm(initial={"notes": application.verification_notes})
        if request.user.role == UserRole.HOSTEL_ADMIN
        else None
    )

    preference = getattr(application, "preference", None)
    hostel_prefs = preference.hostel_preferences.select_related("hostel").order_by("rank") if preference else []
    roommate_prefs = (
        preference.roommate_preferences.select_related("preferred_student").order_by("rank") if preference else []
    )
    compat_response = getattr(application, "compatibility_response", None)

    return render(
        request,
        "applications/application_detail.html",
        {
            "application": application,
            "profile": getattr(application.student, "student_profile", None),
            "documents": documents,
            "latest_results": latest_results,
            "upload_form": upload_form,
            "verification_form": verification_form,
            "preference": preference,
            "hostel_prefs": hostel_prefs,
            "roommate_prefs": roommate_prefs,
            "compat_completed": bool(compat_response and compat_response.consent_given),
            "compat_timestamp": compat_response.consent_timestamp if compat_response else None,
        },
    )


@require_POST
@student_required
def document_upload_view(request, application_id: int):
    """Upload a supporting document strictly for the owning student's application."""
    application = get_object_or_404(Application.objects.select_related("cycle"), pk=application_id)
    if application.student_id != request.user.pk:
        raise PermissionDenied("You cannot upload documents to another student's application.")

    form = SupportingDocumentUploadForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            upload_supporting_document(
                request.user,
                application,
                document_type=form.cleaned_data["document_type"],
                uploaded_file=form.cleaned_data["file"],
            )
            messages.success(request, "Supporting document uploaded securely.")
        except ValidationError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "; ".join([str(e) for errs in form.errors.values() for e in errs]))
    return redirect("applications:detail", application_id=application.pk)


@login_required
def document_download_view(request, document_id: int):
    """Download a supporting document only after verifying object-level authorization."""
    doc = get_object_or_404(SupportingDocument.objects.select_related("application__student", "application__cycle"), pk=document_id)
    assert_can_view_application(request.user, doc.application)

    if not doc.file or not doc.file.storage.exists(doc.file.name):
        raise Http404("Document file not found.")

    filename = doc.original_filename or f"document_{doc.pk}"
    return FileResponse(doc.file.open("rb"), as_attachment=True, filename=filename)


@require_POST
@hostel_admin_required
def application_verify_view(request, application_id: int):
    """Verify or reject application supporting documents (Hostel Admin only)."""
    application = get_object_or_404(Application.objects.select_related("cycle"), pk=application_id)
    form = DocumentVerificationForm(request.POST)
    if form.is_valid():
        try:
            verify_application_documents(
                request.user,
                application,
                decision=form.cleaned_data["decision"],
                notes=form.cleaned_data.get("notes", ""),
            )
            messages.success(request, f"Updated verification status to {application.document_verification_status}.")
        except ValidationError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Invalid verification form input.")
    return redirect("applications:detail", application_id=application.pk)
