"""Thin views for consent-gated encrypted questionnaire and deletion requests."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from applications.models import Application
from compatibility.forms import CompatibilityQuestionnaireForm, QuestionnaireDeletionForm
from compatibility.services import (
    delete_compatibility_response,
    get_own_compatibility_answers,
    save_compatibility_response,
)
from config.permissions import student_required


@student_required
def questionnaire_view(request, application_id: int):
    """Display and save own compatibility questionnaire (never accessible to other users)."""
    application = get_object_or_404(
        Application.objects.select_related("student", "cycle"),
        pk=application_id,
    )
    if application.student_id != request.user.pk:
        raise PermissionDenied("Compatibility questionnaire data is strictly private to the owning student.")

    existing = getattr(application, "compatibility_response", None)
    initial = {}
    if existing and existing.consent_given:
        decrypted = get_own_compatibility_answers(request.user, application)
        if decrypted:
            initial.update(decrypted)
            initial["consent_given"] = True

    is_editable = application.cycle.is_accepting_applications()
    form = CompatibilityQuestionnaireForm(request.POST or None, initial=initial)
    deletion_form = QuestionnaireDeletionForm()

    if request.method == "POST" and form.is_valid():
        try:
            save_compatibility_response(
                actor=request.user,
                application=application,
                consent_given=form.cleaned_data["consent_given"],
                answers={
                    "sleep_schedule": form.cleaned_data["sleep_schedule"],
                    "study_habits": form.cleaned_data["study_habits"],
                    "cleanliness": form.cleaned_data["cleanliness"],
                    "noise_tolerance": form.cleaned_data["noise_tolerance"],
                    "daily_routine": form.cleaned_data["daily_routine"],
                },
            )
            messages.success(request, "Your encrypted compatibility responses have been saved.")
            return redirect("applications:detail", application_id=application.pk)
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "compatibility/questionnaire_form.html",
        {
            "application": application,
            "form": form,
            "deletion_form": deletion_form,
            "existing_response": existing,
            "deletion_logs": application.compatibility_deletion_logs.all()[:5],
            "is_editable": is_editable,
        },
    )


@require_POST
@student_required
def delete_questionnaire_view(request, application_id: int):
    """Process a student's request to permanently delete their questionnaire data."""
    application = get_object_or_404(Application, pk=application_id)
    if application.student_id != request.user.pk:
        raise PermissionDenied("Only the owning student may delete their compatibility questionnaire data.")

    form = QuestionnaireDeletionForm(request.POST)
    if form.is_valid():
        existed = delete_compatibility_response(
            actor=request.user,
            application=application,
            reason=form.cleaned_data.get("reason", ""),
        )
        if existed:
            messages.success(request, "Your compatibility questionnaire data has been permanently erased.")
        else:
            messages.info(request, "No stored questionnaire data remained; deletion confirmation logged.")
    else:
        messages.error(request, "Please confirm permanent deletion before submitting.")
    return redirect("compatibility:questionnaire", application_id=application.pk)
