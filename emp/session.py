"""Employee portal session: the bearer token and the employee behind it.

The portal signs in with the ``portal_otp`` the HR module set on the shared
``hr_employee`` row, so a person hired in ATS, rostered in HR and signed in
here is one identity. The token only carries that employee id; every route
re-reads the row so a rotation or a status change shows immediately.
"""

from django.contrib.auth import get_user_model
from rest_framework import permissions
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from .errors import EmpError
from .models import Employee

User = get_user_model()


def employee_of(request):
    """The live ``hr_employee`` row behind the bearer token, or ``None``."""
    header = request.META.get("HTTP_AUTHORIZATION", "")
    if not header.lower().startswith("bearer "):
        return None
    try:
        payload = AccessToken(header.split(" ", 1)[1])
        employee_id = payload.get("emp_id")
    except (InvalidToken, TokenError, KeyError):
        return None
    if not employee_id:
        return None
    return (
        Employee.objects.select_related("tenant", "department")
        .filter(pk=employee_id)
        .first()
    )


def issue_access_token(employee):
    """JWT for the synthetic portal user of this employee.

    The user only exists so SimpleJWT has a subject; ``emp_id`` is the claim the
    routes actually check.
    """
    user, _ = User.objects.get_or_create(username=f"emp-{employee.pk}")
    refresh = RefreshToken.for_user(user)
    refresh["emp_id"] = employee.pk
    refresh["emp_tenant_id"] = employee.tenant_id
    return str(refresh.access_token)


class HasEmpSession(permissions.BasePermission):
    """Replaces the default ``IsAuthenticated`` for the portal routes."""

    message = "Employee portal session required."

    def has_permission(self, request, view):
        return employee_of(request) is not None


def require_employee(request):
    """The signed-in employee, or a 401 envelope."""
    employee = employee_of(request)
    if employee is None:
        raise EmpError("Employee portal session required.", status=401)
    return employee
