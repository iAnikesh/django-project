"""Central backend role-based access control (RBAC) primitives."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied

from accounts.models import UserRole


def user_has_role(user, *allowed_roles: str) -> bool:
    """Return True if an authenticated active user holds one of the allowed roles."""
    if not user or not user.is_authenticated or not user.is_active:
        return False
    return user.role in allowed_roles


def role_required(*allowed_roles: str):
    """Decorator enforcing session login and exact backend role authorization."""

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


class RoleRequiredMixin(LoginRequiredMixin):
    """Class-based view mixin enforcing exact role membership."""

    allowed_roles: tuple[str, ...] = ()

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not user_has_role(request.user, *self.allowed_roles):
            raise PermissionDenied("You do not have permission to access this resource.")
        return super().dispatch(request, *args, **kwargs)


def assert_hostel_admin(actor) -> None:
    """Enforce Hostel Admin authorization inside service functions."""
    if not user_has_role(actor, UserRole.HOSTEL_ADMIN):
        raise PermissionDenied("Only Hostel Admin users may perform this operation.")


def assert_warden_or_admin(actor) -> None:
    """Enforce Warden or Hostel Admin authorization inside service functions."""
    if not user_has_role(actor, UserRole.WARDEN, UserRole.HOSTEL_ADMIN):
        raise PermissionDenied("Only Wardens or Hostel Admin users may perform this operation.")
