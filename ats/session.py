"""ATS Admin session: the access token and the HR seat behind it.

The unlock code itself lives in the shared ``hr_atsotp`` table that the VoloSync
HR module owns. A successful unlock mints a normal SimpleJWT access token that
carries the tenant, the code row and the stored role, so every admin route can
re-read the seat from the database and see a rotation immediately.
"""

from django.contrib.auth import get_user_model
from rest_framework import permissions
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from tenants.models import Tenant

from .errors import AtsError
from .models import AtsOtp

User = get_user_model()

# Offer and hire stay behind a Manager seat; ADMIN is kept for tolerance with
# rows written before the Manager/HR split.
MANAGER_ONLY_ROLES = {"ADMIN", "MANAGER"}
MANAGER_OFFER_MESSAGE = (
    "Unlock Admin with the Manager ATS OTP to move candidates to "
    "Offer or Offer accepted."
)


def tenant_of(request):
    """(tenant, token payload) for the bearer token, or (None, None)."""
    header = request.META.get("HTTP_AUTHORIZATION", "")
    if not header.lower().startswith("bearer "):
        return None, None
    try:
        payload = AccessToken(header.split(" ", 1)[1])
        tenant_id = payload.get("ats_tenant_id")
    except (InvalidToken, TokenError, KeyError):
        return None, None
    if not tenant_id:
        return None, None
    return Tenant.objects.filter(pk=tenant_id).first(), payload


def seat_of(request):
    """Resolve the live ``hr_atsotp`` row behind the session.

    Falls back to the tenant's active rows for tokens minted before the role
    claim existed. Returns ``(tenant, None)`` when the code is gone.
    """
    tenant, payload = tenant_of(request)
    if tenant is None:
        return None, None
    if not payload:
        return tenant, None
    row = None
    otp_id = payload.get("ats_otp_id")
    if otp_id:
        row = AtsOtp.objects.filter(pk=otp_id, status="ACTIVE").first()
    if row is None:
        role = str(payload.get("ats_role") or "").upper()
        rows = AtsOtp.objects.filter(tenant=tenant, status="ACTIVE")
        if role:
            row = rows.filter(role=role).first()
        if row is None:
            row = rows.order_by("role").first()
    return tenant, row


def role_of(row):
    return row.role if row else "HR"


def require_manager_seat(row):
    """Offer / offer_accepted / hire need the Manager ATS seat."""
    if role_of(row) not in MANAGER_ONLY_ROLES:
        raise AtsError(MANAGER_OFFER_MESSAGE, status=403)


def issue_access_token(otp_row):
    """JWT for the synthetic ATS service user of the tenant.

    The user only exists so SimpleJWT has a subject; the ATS tenant, code row
    and role travel as claims and are what the routes actually check.
    """
    user, _ = User.objects.get_or_create(username=f"ats-{otp_row.tenant_id}")
    refresh = RefreshToken.for_user(user)
    refresh["ats_tenant_id"] = otp_row.tenant_id
    refresh["ats_otp_id"] = otp_row.pk
    refresh["ats_role"] = otp_row.role
    return str(refresh.access_token)


class HasAtsSession(permissions.BasePermission):
    """Replaces the default ``IsAuthenticated`` for the ATS admin routes."""

    message = "ATS Admin session required."

    def has_permission(self, request, view):
        tenant, _ = tenant_of(request)
        return tenant is not None


def require_seat(request):
    """(tenant, seat) for an authenticated route, or a 401 envelope."""
    tenant, row = seat_of(request)
    if tenant is None:
        raise AtsError("ATS Admin session required.", status=401)
    if row is None:
        raise AtsError(
            "This ATS access code is no longer active. Unlock again with a "
            "code from your Manager.",
            status=401,
        )
    return tenant, row
