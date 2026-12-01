"""Role-based access control decorators and helpers."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from apps.accounts.models import UserRole


def user_has_role(user, *allowed_roles: str) -> bool:
    """Return True only for active authenticated users holding an allowed role."""
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    return user.role in allowed_roles


def role_required(*allowed_roles: str):
    """Require authentication and exact backend role membership."""

    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not user_has_role(request.user, *allowed_roles):
                raise PermissionDenied("You do not have permission to access this resource.")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator


student_required = role_required(UserRole.STUDENT)
warden_required = role_required(UserRole.WARDEN)
hostel_admin_required = role_required(UserRole.HOSTEL_ADMIN)
warden_or_admin_required = role_required(UserRole.WARDEN, UserRole.HOSTEL_ADMIN)


def assert_hostel_admin(actor) -> None:
    """Enforce HOSTEL_ADMIN permission inside service functions."""
    if not user_has_role(actor, UserRole.HOSTEL_ADMIN):
        raise PermissionDenied("Only Hostel Admin users may perform this action.")


def assert_warden_or_admin(actor) -> None:
    """Enforce WARDEN or HOSTEL_ADMIN permission inside service functions."""
    if not user_has_role(actor, UserRole.WARDEN, UserRole.HOSTEL_ADMIN):
        raise PermissionDenied("Only Wardens or Hostel Admin users may perform this action.")
