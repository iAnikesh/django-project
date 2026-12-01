"""Authentication, profile, user management, and three role-based dashboards."""
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.forms import AdminUserForm, LoginForm, ProfileUpdateForm, StudentRegistrationForm
from apps.accounts.models import StudentProfile, User, UserRole
from apps.accounts.permissions import hostel_admin_required, student_required, warden_required


def login_view(request):
    """Session login view."""
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    form = LoginForm(request.POST or None, request=request)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        messages.success(request, f"Welcome back, {user.get_full_name() or user.username}.")
        next_url = request.POST.get("next") or request.GET.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect("accounts:dashboard")

    return render(request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")})


@require_POST
@login_required
def logout_view(request):
    """POST-only session logout."""
    logout(request)
    messages.info(request, "Signed out securely.")
    return redirect("accounts:login")


def register_view(request):
    """Student self-registration (role unconditionally forced to STUDENT)."""
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")

    form = StudentRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            user = User.objects.create_user(
                username=data["username"],
                email=data["email"],
                password=data["password"],
                first_name=data["first_name"],
                last_name=data["last_name"],
                phone_number=data.get("phone_number", ""),
                role=UserRole.STUDENT,
            )
            StudentProfile.objects.create(
                user=user,
                student_id=data["student_id"],
                programme=data["programme"],
                year_of_study=data["year_of_study"],
                gender=data["gender"],
                quota_category=data["quota_category"],
                requires_accessibility=data.get("requires_accessibility", False),
                accessibility_notes=data.get("accessibility_notes", ""),
                emergency_contact=data.get("emergency_contact", ""),
            )
        login(request, user)
        messages.success(request, "Your student account is active.")
        return redirect("accounts:student_dashboard")

    return render(request, "accounts/register.html", {"form": form})


@login_required
def dashboard_redirect_view(request):
    """Redirect signed-in users to their exact role dashboard."""
    if request.user.role == UserRole.HOSTEL_ADMIN:
        return redirect("accounts:admin_dashboard")
    if request.user.role == UserRole.WARDEN:
        return redirect("accounts:warden_dashboard")
    return redirect("accounts:student_dashboard")


@student_required
def student_dashboard_view(request):
    """Student home dashboard showing live open cycles, applications, and profile."""
    from django.utils import timezone
    from apps.applications.models import Application
    from apps.hostel.models import AllocationCycle, CycleStatus

    profile = getattr(request.user, "student_profile", None)
    today = timezone.localdate()
    open_cycles = AllocationCycle.objects.filter(
        status=CycleStatus.OPEN,
        opening_date__lte=today,
        closing_date__gte=today,
    ).order_by("closing_date")
    my_applications = Application.objects.filter(student=request.user).select_related("cycle").order_by("-submitted_at")
    return render(
        request,
        "student/dashboard.html",
        {
            "profile": profile,
            "open_cycles": open_cycles,
            "my_applications": my_applications,
            "applied_cycle_ids": {a.cycle_id for a in my_applications},
        },
    )


@warden_required
def warden_dashboard_view(request):
    """Warden operations dashboard scoped strictly to assigned hostels."""
    from apps.applications.services import get_applications_for_user
    from apps.hostel.services import get_authorized_hostels, get_hostel_occupancy_summary

    assigned_hostels = get_authorized_hostels(request.user)
    occupancy_rows = get_hostel_occupancy_summary(assigned_hostels)
    total_beds = sum(r["total"] for r in occupancy_rows)
    available_beds = sum(r["available"] for r in occupancy_rows)
    return render(
        request,
        "warden/dashboard.html",
        {
            "user_obj": request.user,
            "occupancy_rows": occupancy_rows,
            "hostel_count": len(occupancy_rows),
            "total_beds": total_beds,
            "available_beds": available_beds,
            "application_count": get_applications_for_user(request.user).count(),
        },
    )


@hostel_admin_required
def admin_dashboard_view(request):
    """Hostel Admin system-wide dashboard."""
    from apps.applications.models import Application, VerificationStatus
    from apps.hostel.models import AllocationCycle, Bed, BedStatus, CycleStatus, Hostel
    from apps.hostel.services import get_hostel_occupancy_summary

    stats = {
        "total_users": User.objects.count(),
        "student_count": User.objects.filter(role=UserRole.STUDENT).count(),
        "warden_count": User.objects.filter(role=UserRole.WARDEN).count(),
        "admin_count": User.objects.filter(role=UserRole.HOSTEL_ADMIN).count(),
        "hostel_count": Hostel.objects.count(),
        "total_beds": Bed.objects.count(),
        "available_beds": Bed.objects.filter(status=BedStatus.AVAILABLE).count(),
        "open_cycles": AllocationCycle.objects.filter(status=CycleStatus.OPEN).count(),
        "total_applications": Application.objects.count(),
        "pending_verification": Application.objects.filter(
            document_verification_status=VerificationStatus.PENDING
        ).count(),
    }
    occupancy_rows = get_hostel_occupancy_summary(Hostel.objects.all())
    return render(
        request,
        "admin/dashboard.html",
        {"stats": stats, "occupancy_rows": occupancy_rows},
    )


@login_required
def profile_view(request):
    """Allow authenticated user to view and safely update personal fields only."""
    user = request.user
    profile = getattr(user, "student_profile", None)
    initial = {
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "phone_number": user.phone_number,
    }
    if profile:
        initial["accessibility_notes"] = profile.accessibility_notes
        initial["emergency_contact"] = profile.emergency_contact

    form = ProfileUpdateForm(request.POST or None, initial=initial, user_instance=user)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            user.first_name = data["first_name"]
            user.last_name = data["last_name"]
            user.email = data["email"]
            user.phone_number = data.get("phone_number", "")
            user.save(update_fields=["first_name", "last_name", "email", "phone_number"])
            if profile:
                profile.accessibility_notes = data.get("accessibility_notes", "")
                profile.emergency_contact = data.get("emergency_contact", "")
                profile.save(update_fields=["accessibility_notes", "emergency_contact", "updated_at"])
        messages.success(request, "Profile updated successfully.")
        return redirect("accounts:profile")

    return render(request, "accounts/profile.html", {"form": form, "student_profile": profile})


@hostel_admin_required
def user_list_view(request):
    """List and filter accounts (Hostel Admin only)."""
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
    form = AdminUserForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        role = data["role"]
        with transaction.atomic():
            user = User.objects.create_user(
                username=data["username"],
                email=data["email"],
                password=data["password"],
                first_name=data.get("first_name", ""),
                last_name=data.get("last_name", ""),
                phone_number=data.get("phone_number", ""),
                role=role,
                is_active=data.get("is_active", True),
                is_staff=(role == UserRole.HOSTEL_ADMIN),
            )
            if role == UserRole.STUDENT:
                StudentProfile.objects.create(
                    user=user,
                    student_id=data["student_id"].strip(),
                    programme=data["programme"].strip(),
                    year_of_study=data.get("year_of_study") or 1,
                    gender=data.get("gender") or "OTHER",
                    quota_category=data.get("quota_category") or "GENERAL",
                    requires_accessibility=data.get("requires_accessibility", False),
                )
        messages.success(request, f"Created user '{user.username}' ({user.get_role_display()}).")
        return redirect("accounts:user_list")

    return render(request, "accounts/user_form.html", {"form": form, "mode": "create", "target_user": None})


@hostel_admin_required
def user_edit_view(request, user_id: int):
    """Update an existing user's role, status, and student profile (Hostel Admin only)."""
    target_user = get_object_or_404(User, pk=user_id)
    profile = getattr(target_user, "student_profile", None)
    initial = {
        "username": target_user.username,
        "email": target_user.email,
        "first_name": target_user.first_name,
        "last_name": target_user.last_name,
        "phone_number": target_user.phone_number,
        "role": target_user.role,
        "is_active": target_user.is_active,
    }
    if profile:
        initial.update(
            {
                "student_id": profile.student_id,
                "programme": profile.programme,
                "year_of_study": profile.year_of_study,
                "gender": profile.gender,
                "quota_category": profile.quota_category,
                "requires_accessibility": profile.requires_accessibility,
            }
        )

    form = AdminUserForm(request.POST or None, initial=initial, target_user=target_user)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        role = data["role"]
        with transaction.atomic():
            target_user.email = data["email"]
            target_user.first_name = data.get("first_name", "")
            target_user.last_name = data.get("last_name", "")
            target_user.phone_number = data.get("phone_number", "")
            target_user.role = role
            target_user.is_active = data.get("is_active", True)
            target_user.is_staff = role == UserRole.HOSTEL_ADMIN
            if role != UserRole.HOSTEL_ADMIN:
                target_user.is_superuser = False
            if data.get("password"):
                target_user.set_password(data["password"])
            target_user.full_clean()
            target_user.save()

            if role == UserRole.STUDENT:
                StudentProfile.objects.update_or_create(
                    user=target_user,
                    defaults={
                        "student_id": data["student_id"].strip(),
                        "programme": data["programme"].strip(),
                        "year_of_study": data.get("year_of_study") or 1,
                        "gender": data.get("gender") or "OTHER",
                        "quota_category": data.get("quota_category") or "GENERAL",
                        "requires_accessibility": data.get("requires_accessibility", False),
                    },
                )
        messages.success(request, f"Updated user '{target_user.username}'.")
        return redirect("accounts:user_list")

    return render(
        request,
        "accounts/user_form.html",
        {"form": form, "mode": "edit", "target_user": target_user},
    )
