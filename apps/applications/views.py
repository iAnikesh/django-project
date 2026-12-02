"""Views for student applications, validated document upload/download, verification, and eligibility."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import UserRole
from apps.accounts.permissions import hostel_admin_required, student_required
from apps.applications.forms import (
    ApplicationCreateForm,
    CompatibilityForm,
    DocumentUploadForm,
    DocumentVerificationForm,
    PreferenceForm,
)
from apps.applications.models import Application, ApplicationDocument, ApplicationStatus
from apps.applications.services import (
    assert_can_view_application,
    evaluate_application_eligibility,
    get_applications_for_user,
    save_application_preferences,
    save_compatibility_response,
    submit_application,
    upload_application_document,
    verify_application_documents,
)
from apps.hostel.models import AllocationCycle


@login_required
def application_list_view(request):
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
    return render(
        request,
        "student/application_list.html",
        {
            "page_obj": paginator.get_page(request.GET.get("page")),
            "query": query,
            "status_filter": status_filter,
            "status_choices": ApplicationStatus.choices,
            "total_applications": paginator.count,
        },
    )


@student_required
def application_create_view(request, cycle_id: int):
    cycle = get_object_or_404(AllocationCycle, pk=cycle_id)
    existing = Application.objects.filter(student=request.user, cycle=cycle).first()
    if existing:
        messages.info(request, "You have already applied for this cycle.")
        return redirect("applications:detail", application_id=existing.pk)

    form = ApplicationCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            app = submit_application(request.user, cycle, form.cleaned_data.get("statement_of_need", ""))
            messages.success(request, f"Application #{app.pk} submitted.")
            return redirect("applications:detail", application_id=app.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "student/apply.html",
        {"form": form, "cycle": cycle, "accepting": cycle.is_accepting_applications()},
    )


@login_required
def application_detail_view(request, application_id: int):
    application = get_object_or_404(
        Application.objects.select_related("student__student_profile", "cycle", "verified_by"),
        pk=application_id,
    )
    assert_can_view_application(request.user, application)
    latest_result = application.eligibility_results.first()
    upload_form = (
        DocumentUploadForm(cycle=application.cycle)
        if request.user.pk == application.student_id and application.cycle.is_accepting_applications()
        else None
    )
    verify_form = (
        DocumentVerificationForm(initial={"notes": application.verification_notes})
        if request.user.role == UserRole.HOSTEL_ADMIN
        else None
    )
    preference = getattr(application, "preference", None)
    compat = getattr(application, "compatibility_response", None)
    return render(
        request,
        "student/application_detail.html",
        {
            "application": application,
            "documents": application.documents.all(),
            "latest_result": latest_result,
            "upload_form": upload_form,
            "verify_form": verify_form,
            "preference": preference,
            "compat_completed": bool(compat and compat.consent_given),
        },
    )


@require_POST
@student_required
def document_upload_view(request, application_id: int):
    application = get_object_or_404(Application.objects.select_related("cycle"), pk=application_id)
    if application.student_id != request.user.pk:
        raise PermissionDenied("Students may only upload documents to their own applications.")

    form = DocumentUploadForm(request.POST, request.FILES, cycle=application.cycle)
    if form.is_valid():
        try:
            upload_application_document(
                request.user,
                application,
                form.cleaned_data["document_type"],
                form.cleaned_data["file"],
            )
            messages.success(request, "Document uploaded securely.")
        except ValidationError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "; ".join(str(e) for errs in form.errors.values() for e in errs))
    return redirect("applications:detail", application_id=application.pk)


@login_required
def document_download_view(request, document_id: int):
    doc = get_object_or_404(
        ApplicationDocument.objects.select_related("application__student", "application__cycle"),
        pk=document_id,
    )
    assert_can_view_application(request.user, doc.application)
    if not doc.file or not doc.file.storage.exists(doc.file.name):
        raise Http404("Document not found.")
    return FileResponse(doc.file.open("rb"), as_attachment=True, filename=doc.original_filename or f"doc_{doc.pk}")


@require_POST
@hostel_admin_required
def application_verify_view(request, application_id: int):
    application = get_object_or_404(Application.objects.select_related("cycle"), pk=application_id)
    form = DocumentVerificationForm(request.POST)
    if form.is_valid():
        try:
            verify_application_documents(
                request.user,
                application,
                form.cleaned_data["decision"],
                form.cleaned_data.get("notes", ""),
            )
            messages.success(request, f"Document status updated to {application.document_verification_status}.")
        except ValidationError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Invalid verification form data.")
    return redirect("applications:detail", application_id=application.pk)


@require_POST
@hostel_admin_required
def evaluate_eligibility_view(request, application_id: int):
    application = get_object_or_404(Application.objects.select_related("cycle"), pk=application_id)
    result = evaluate_application_eligibility(actor=request.user, application=application)
    messages.success(request, f"Eligibility evaluated: {'ELIGIBLE' if result.passed else 'INELIGIBLE'}.")
    return redirect("applications:detail", application_id=application.pk)


@student_required
def preferences_view(request, application_id: int):
    application = get_object_or_404(
        Application.objects.select_related("student__student_profile", "cycle", "preference"),
        pk=application_id,
    )
    if application.student_id != request.user.pk:
        raise PermissionDenied("Students may only access their own preferences.")

    pref = getattr(application, "preference", None)
    initial = {}
    if pref:
        initial = {
            "preferred_hostel_1": pref.preferred_hostel_1_id,
            "preferred_hostel_2": pref.preferred_hostel_2_id,
            "preferred_hostel_3": pref.preferred_hostel_3_id,
            "preferred_room_type": pref.preferred_room_type,
            "secondary_room_type": pref.secondary_room_type,
            "roommate_identifier": pref.preferred_roommate.username if pref.preferred_roommate else "",
        }
    is_locked = bool((pref and pref.is_locked) or not application.cycle.is_accepting_applications())
    form = PreferenceForm(request.POST or None, initial=initial, student_user=request.user)

    if request.method == "POST" and form.is_valid():
        try:
            save_application_preferences(request.user, application, form.cleaned_data)
            messages.success(request, "Hostel and room preferences saved.")
            return redirect("applications:detail", application_id=application.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "student/preferences.html",
        {"application": application, "form": form, "is_locked": is_locked},
    )


@student_required
def questionnaire_view(request, application_id: int):
    """Owner-only privacy-protected roommate compatibility questionnaire."""
    application = get_object_or_404(Application.objects.select_related("student", "cycle"), pk=application_id)
    if application.student_id != request.user.pk:
        raise PermissionDenied("Compatibility questionnaire responses are strictly private to the student.")

    existing = getattr(application, "compatibility_response", None)
    initial = {}
    if existing and existing.consent_given:
        initial = {
            "consent_given": True,
            "sleep_schedule": existing.sleep_schedule,
            "study_habits": existing.study_habits,
            "noise_preference": existing.noise_preference,
            "cleanliness": existing.cleanliness,
            "daily_routine": existing.daily_routine,
        }

    is_editable = application.cycle.is_accepting_applications()
    form = CompatibilityForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            save_compatibility_response(request.user, application, form.cleaned_data)
            messages.success(request, "Compatibility questionnaire saved.")
            return redirect("applications:detail", application_id=application.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "student/questionnaire.html",
        {"application": application, "form": form, "existing": existing, "is_editable": is_editable},
    )


@require_POST
@student_required
def delete_questionnaire_view(request, application_id: int):
    application = get_object_or_404(Application, pk=application_id)
    if application.student_id != request.user.pk:
        raise PermissionDenied("Only the owning student may delete their responses.")
    if hasattr(application, "compatibility_response"):
        application.compatibility_response.delete()
        messages.success(request, "Your compatibility questionnaire responses were deleted.")
    return redirect("applications:detail", application_id=application.pk)
