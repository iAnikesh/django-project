"""Thin views for authentication, dashboards, user management, and system settings."""
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.forms import (
    AdminUserCreateForm,
    AdminUserUpdateForm,
    LoginForm,
    StudentProfileUpdateForm,
    StudentRegistrationForm,
    SystemSettingForm,
    UserBasicUpdateForm,
    WardenProfileUpdateForm,
)
from accounts.models import User, UserRole
from accounts.services import (
    create_user_by_admin,
    get_system_settings,
    register_student,
    update_own_profile,
    update_system_settings,
    update_user_by_admin,
)
from audit.models import AuditEntry
from audit.services import get_audit_entries_for_user, log_audit_event
from config.permissions import (
    hostel_admin_required,
    student_required,
    warden_required,
)


def login_view(request):
    """Authenticate user via Django session authentication."""
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    form = LoginForm(request.POST or None, request=request)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        log_audit_event(
            actor=user,
            action="USER_LOGIN",
            entity_type="User",
            entity_id=user.pk,
            change_summary=f"User '{user.username}' signed in.",
        )
        messages.success(request, f"Welcome back, {user.get_full_name() or user.username}.")
        next_url = request.POST.get("next") or request.GET.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect("accounts:dashboard")

    return render(
        request,
        "accounts/login.html",
        {
            "form": form,
            "next": request.GET.get("next", ""),
            "system_settings": get_system_settings(),
        },
    )


@require_POST
@login_required
def logout_view(request):
    """Sign out using POST + CSRF protection."""
    log_audit_event(
        actor=request.user,
        action="USER_LOGOUT",
        entity_type="User",
        entity_id=request.user.pk,
        change_summary=f"User '{request.user.username}' signed out.",
    )
    logout(request)
    messages.info(request, "You have been signed out securely.")
    return redirect("accounts:login")


def register_view(request):
    """Public registration for new students (always defaults strictly to STUDENT)."""
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    system_settings = get_system_settings()
    form = StudentRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            user = register_student(form.cleaned_data)
            login(request, user)
            messages.success(request, "Your student account has been created and signed in.")
            return redirect("accounts:student_dashboard")
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "accounts/register.html",
        {"form": form, "system_settings": system_settings},
    )


@login_required
def dashboard_redirect_view(request):
    """Route authenticated users to their exact role-specific dashboard."""
    if request.user.role == UserRole.HOSTEL_ADMIN:
        return redirect("accounts:admin_dashboard")
    if request.user.role == UserRole.WARDEN:
        return redirect("accounts:warden_dashboard")
    return redirect("accounts:student_dashboard")


@student_required
def student_dashboard_view(request):
    """Personal dashboard strictly for STUDENT users."""
    from django.utils import timezone

    from applications.models import Application
    from cycles.models import AllocationCycle, CycleStatus
    from publication.services import get_published_assignments_for_student
    from waitlist.models import WaitlistEntry, WaitlistStatus

    profile = getattr(request.user, "student_profile", None)
    today = timezone.localdate()
    open_cycles = AllocationCycle.objects.filter(
        status=CycleStatus.OPEN,
        opening_date__lte=today,
        closing_date__gte=today,
    ).order_by("closing_date")
    my_applications = (
        Application.objects.filter(student=request.user)
        .select_related("cycle")
        .order_by("-submitted_at")
    )
    applied_cycle_ids = {app.cycle_id for app in my_applications}
    published_assignments = get_published_assignments_for_student(request.user)
    waiting_entries = WaitlistEntry.objects.filter(
        application__student=request.user,
        status=WaitlistStatus.WAITING,
    ).select_related("cycle")

    return render(
        request,
        "dashboards/student_dashboard.html",
        {
            "profile": profile,
            "open_cycles": open_cycles,
            "my_applications": my_applications,
            "applied_cycle_ids": applied_cycle_ids,
            "published_assignments": published_assignments,
            "waiting_entries": waiting_entries,
            "system_settings": get_system_settings(),
        },
    )


@warden_required
def warden_dashboard_view(request):
    """Assigned-hostel operations dashboard strictly for WARDEN users."""
    from applications.services import get_applications_for_user
    from inventory.models import Bed, BedStatus
    from inventory.permissions import get_authorized_hostels

    profile = getattr(request.user, "warden_profile", None)
    assigned_hostels = get_authorized_hostels(request.user).order_by("name")
    assigned_beds = Bed.objects.filter(room__floor__block__hostel__in=assigned_hostels)
    scoped_apps = get_applications_for_user(request.user)
    inventory_stats = {
        "hostel_count": assigned_hostels.count(),
        "total_beds": assigned_beds.count(),
        "available_beds": assigned_beds.filter(status=BedStatus.AVAILABLE).count(),
        "application_count": scoped_apps.count(),
    }
    recent_audit = get_audit_entries_for_user(request.user)[:5]
    return render(
        request,
        "dashboards/warden_dashboard.html",
        {
            "profile": profile,
            "assigned_hostels": assigned_hostels,
            "inventory_stats": inventory_stats,
            "recent_audit": recent_audit,
            "system_settings": get_system_settings(),
        },
    )


@hostel_admin_required
def admin_dashboard_view(request):
    """Global administrative dashboard strictly for HOSTEL_ADMIN users."""
    from applications.models import Application, VerificationStatus
    from cycles.models import AllocationCycle, CycleStatus
    from inventory.models import Bed, BedStatus, Hostel, Room

    stats = {
        "total_users": User.objects.count(),
        "student_count": User.objects.filter(role=UserRole.STUDENT).count(),
        "warden_count": User.objects.filter(role=UserRole.WARDEN).count(),
        "admin_count": User.objects.filter(role=UserRole.HOSTEL_ADMIN).count(),
        "audit_count": AuditEntry.objects.count(),
        "hostel_count": Hostel.objects.count(),
        "room_count": Room.objects.count(),
        "total_beds": Bed.objects.count(),
        "available_beds": Bed.objects.filter(status=BedStatus.AVAILABLE).count(),
        "open_cycles": AllocationCycle.objects.filter(status=CycleStatus.OPEN).count(),
        "total_applications": Application.objects.count(),
        "pending_verification": Application.objects.filter(
            document_verification_status=VerificationStatus.PENDING
        ).count(),
    }
    recent_audit = get_audit_entries_for_user(request.user)[:8]
    return render(
        request,
        "dashboards/admin_dashboard.html",
        {
            "stats": stats,
            "recent_audit": recent_audit,
            "system_settings": get_system_settings(),
        },
    )


@login_required
def profile_view(request):
    """View and safely update the signed-in user's own profile."""
    user = request.user
    user_initial = {
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "phone_number": user.phone_number,
    }
    user_form = UserBasicUpdateForm(request.POST or None, initial=user_initial, user_instance=user)

    role_form = None
    if user.is_student and hasattr(user, "student_profile"):
        role_form = StudentProfileUpdateForm(request.POST or None, instance=user.student_profile)
    elif user.is_warden and hasattr(user, "warden_profile"):
        role_form = WardenProfileUpdateForm(request.POST or None, instance=user.warden_profile)

    if request.method == "POST":
        role_valid = role_form.is_valid() if role_form is not None else True
        if user_form.is_valid() and role_valid:
            update_own_profile(
                user,
                user_form.cleaned_data,
                role_form.cleaned_data if role_form is not None else None,
            )
            messages.success(request, "Your profile details were updated.")
            return redirect("accounts:profile")

    return render(
        request,
        "accounts/profile.html",
        {
            "user_form": user_form,
            "role_form": role_form,
            "student_profile": getattr(user, "student_profile", None),
            "warden_profile": getattr(user, "warden_profile", None),
        },
    )


@hostel_admin_required
def user_list_view(request):
    """List, search, and filter all user accounts (Hostel Admin only)."""
    query = request.GET.get("q", "").strip()
    role_filter = request.GET.get("role", "").strip()

    users = User.objects.all().order_by("role", "username")
    if query:
        users = users.filter(
            Q(username__icontains=query)
            | Q(email__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
        )
    if role_filter in UserRole.values:
        users = users.filter(role=role_filter)

    paginator = Paginator(users, 15)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "accounts/user_list.html",
        {
            "page_obj": page_obj,
            "query": query,
            "role_filter": role_filter,
            "role_choices": UserRole.choices,
            "total_users": paginator.count,
        },
    )


@hostel_admin_required
def user_create_view(request):
    """Create a user with any of the three roles (Hostel Admin only)."""
    form = AdminUserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            user = create_user_by_admin(request.user, form.cleaned_data)
            messages.success(request, f"Created account '{user.username}' ({user.get_role_display()}).")
            return redirect("accounts:user_list")
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "accounts/user_form.html",
        {"form": form, "mode": "create", "target_user": None},
    )


@hostel_admin_required
def user_edit_view(request, user_id: int):
    """Edit an existing user's role, status, and profile (Hostel Admin only)."""
    target_user = get_object_or_404(User, pk=user_id)
    student_profile = getattr(target_user, "student_profile", None)
    warden_profile = getattr(target_user, "warden_profile", None)

    initial = {
        "email": target_user.email,
        "first_name": target_user.first_name,
        "last_name": target_user.last_name,
        "phone_number": target_user.phone_number,
        "role": target_user.role,
        "is_active": target_user.is_active,
    }
    if student_profile:
        initial.update(
            {
                "student_id": student_profile.student_id,
                "programme": student_profile.programme,
                "year_of_study": student_profile.year_of_study,
                "gender": student_profile.gender,
                "fee_category": student_profile.fee_category,
                "quota_category": student_profile.quota_category,
                "requires_accessibility": student_profile.requires_accessibility,
                "accessibility_notes": student_profile.accessibility_notes,
            }
        )
    if warden_profile:
        initial.update(
            {
                "employee_id": warden_profile.employee_id,
                "department": warden_profile.department,
                "office_location": warden_profile.office_location,
            }
        )

    form = AdminUserUpdateForm(request.POST or None, initial=initial, user_instance=target_user)
    if request.method == "POST" and form.is_valid():
        try:
            updated = update_user_by_admin(request.user, target_user, form.cleaned_data)
            messages.success(request, f"Updated user '{updated.username}' ({updated.get_role_display()}).")
            return redirect("accounts:user_list")
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "accounts/user_form.html",
        {"form": form, "mode": "edit", "target_user": target_user},
    )


@hostel_admin_required
def system_settings_view(request):
    """Configure system-level hostel settings and allocation weights (Hostel Admin only)."""
    setting = get_system_settings()
    form = SystemSettingForm(request.POST or None, instance=setting)
    if request.method == "POST" and form.is_valid():
        try:
            update_system_settings(request.user, form.cleaned_data)
            messages.success(request, "System settings have been saved.")
            return redirect("accounts:system_settings")
        except ValidationError as exc:
            form.add_error(None, exc)

    return render(
        request,
        "accounts/system_settings.html",
        {"form": form, "setting": setting},
    )
