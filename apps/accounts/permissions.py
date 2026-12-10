from functools import wraps

from django.contrib.auth.mixins import AccessMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


def is_staff_user(user) -> bool:
    """Return True if the user is authenticated and holds staff or superuser privileges."""
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def staff_required(view_func):
    """
    Require an authenticated staff or superuser account.
    Anonymous visitors are redirected to login; authenticated customers receive 403 Forbidden.
    """

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not is_staff_user(request.user):
            raise PermissionDenied("Staff privileges are required to access this page.")
        return view_func(request, *args, **kwargs)

    return _wrapped


def superuser_required(view_func):
    """Require an authenticated superuser; customers and non-superusers get 403."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not request.user.is_superuser:
            raise PermissionDenied("Superuser privileges are required to access this page.")
        return view_func(request, *args, **kwargs)

    return _wrapped


class StaffRequiredMixin(AccessMixin):
    """CBV mixin enforcing staff/superuser access with 403 for standard customers."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not is_staff_user(request.user):
            raise PermissionDenied("Staff privileges are required to access this page.")
        return super().dispatch(request, *args, **kwargs)
