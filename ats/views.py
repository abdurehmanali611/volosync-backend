"""ATS portal API.

Two audiences on one mount. Candidates reach ``/api/ats/<tin>/…`` anonymously and
see only open roles for that company TIN. The Admin workspace signs in with an
HR or Manager unlock code (``/api/ats/unlock/``), then works against its own
tenant through a SimpleJWT access token that carries the tenant, the code row
and the stored role.

Every response uses the project envelope: ``{"data": …}`` on success,
``{"errors": {…}}`` on failure — see ``config.exceptions``.
"""

from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from tenants.models import Tenant

from .errors import AtsError
from .hiring import hire_application
from .models import (
    AtsApplication,
    AtsDepartment,
    AtsOtp,
    AtsOtpAudit,
    AtsTeam,
    AtsVacancy,
)
from .serializers import (
    ApplicationApplySerializer,
    ApplicationStatusBulkSerializer,
    ApplicationStatusSerializer,
    OtpChangeSerializer,
    UnlockSerializer,
    VacancyCreateSerializer,
    VacancyPatchSerializer,
    application_payload,
    credential_payload,
    field_errors,
    hr_org_payload,
    tenant_payload,
    vacancy_payload,
)
from .session import (
    HasAtsSession,
    issue_access_token,
    require_manager_seat,
    require_seat,
    role_of,
)

PIPELINE_STATUSES = {
    "applied",
    "screening",
    "interview",
    "offer",
    "offer_accepted",
    "hired",
    "rejected",
    "withdrawn",
}
MANAGER_ONLY_STATUSES = {"offer", "offer_accepted"}


def _tenant_by_tin(tin):
    """Careers pages are addressed by the company TIN in the path."""
    return Tenant.objects.filter(tin=(tin or "").strip()).first()


def _pipeline_status(raw):
    status = str(raw or "").strip().lower()
    if status not in PIPELINE_STATUSES:
        raise AtsError(errors={"status": "Unknown pipeline status."}, status=400)
    return status


class TenantBrandView(APIView):
    """Company name and logo for a careers page. Unknown TIN answers null."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, tin):
        tenant = _tenant_by_tin(tin)
        return Response({"data": tenant_payload(tenant) if tenant else None})


class PublicVacancyListView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, tin):
        tenant = _tenant_by_tin(tin)
        if tenant is None:
            return Response({"data": []})
        rows = tenant.vacancies.filter(status="open").order_by("-created_at")
        return Response({"data": [vacancy_payload(row) for row in rows]})


class PublicVacancyDetailView(APIView):
    """One open vacancy. Draft and closed rows are not public."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, tin, vacancy_id):
        tenant = _tenant_by_tin(tin)
        row = (
            tenant.vacancies.filter(pk=vacancy_id, status="open").first()
            if tenant
            else None
        )
        if row is None:
            raise AtsError("Vacancy not found.", status=404)
        return Response({"data": vacancy_payload(row)})


class PublicApplicationCreateView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, tin):
        body = dict(request.data or {})
        if body.get("vacancyId") in (None, "") and body.get("vacancy_id") is not None:
            body["vacancyId"] = body["vacancy_id"]
        serializer = ApplicationApplySerializer(data=body)
        if not serializer.is_valid():
            return Response({"errors": field_errors(serializer)}, status=400)
        data = serializer.validated_data

        tenant = _tenant_by_tin(tin)
        if tenant is None:
            raise AtsError("Unknown company.", status=404)
        vacancy = tenant.vacancies.filter(pk=data["vacancyId"]).first()
        if vacancy is None:
            raise AtsError("Vacancy not found.", status=404)
        if vacancy.status != "open":
            raise AtsError("Vacancy is not open for applications.", status=409)
        if vacancy.require_email and not data["email"]:
            raise AtsError(
                errors={"email": "Email is required for this role."}, status=400
            )
        if vacancy.require_cv and not data["cvSecureUrl"]:
            raise AtsError(
                errors={"cvSecureUrl": "CV upload is required for this role."},
                status=400,
            )

        row = AtsApplication.objects.create(
            tenant=tenant,
            vacancy=vacancy,
            full_name=data["fullName"],
            phone=data["phone"],
            email=data["email"],
            cover_note=data["coverNote"],
            years_experience=data["yearsExperience"],
            education_level=data["educationLevel"],
            cv_secure_url=data["cvSecureUrl"],
            cv_public_id=data["cvPublicId"],
            cv_bytes=int(data["cvBytes"] or 0),
            cv_format=data["cvFormat"],
            cv_original_filename=data["cvOriginalFilename"],
        )
        return Response({"data": {"id": row.pk}}, status=201)


class UnlockView(APIView):
    """Sign in with an HR or Manager ATS code issued by the VoloSync HR module."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = UnlockSerializer(data=request.data or {})
        if not serializer.is_valid():
            return Response({"errors": field_errors(serializer)}, status=400)
        otp = (serializer.validated_data.get("otp") or "").strip()
        tin = (serializer.validated_data.get("tin") or "").strip()
        if not otp:
            raise AtsError("Invalid code.", status=401)

        rows = AtsOtp.objects.filter(
            code__iexact=otp, status="ACTIVE"
        ).select_related("tenant")
        if tin:
            rows = rows.filter(tenant__tin__iexact=tin)
        matches = list(rows[:2])
        if not matches:
            raise AtsError("Invalid code.", status=401)
        if len(matches) > 1:
            raise AtsError(
                "Two active codes match — sign in with your company TIN.", status=409
            )

        seat = matches[0]
        if seat.used_at is None:
            AtsOtp.objects.filter(pk=seat.pk).update(used_at=timezone.now())
            seat.refresh_from_db()
        token = issue_access_token(seat)
        return Response({"data": credential_payload(seat.tenant, seat, token)})


class MeView(APIView):
    """The session seat re-read from the database, so a rotation shows at once."""

    permission_classes = [HasAtsSession]

    def get(self, request):
        tenant, seat = require_seat(request)
        return Response({"data": credential_payload(tenant, seat)})


class OtpChangeView(APIView):
    """The holder replaces their own unlock code; every change is audited."""

    permission_classes = [HasAtsSession]

    def post(self, request):
        serializer = OtpChangeSerializer(data=request.data or {})
        if not serializer.is_valid():
            return Response({"errors": field_errors(serializer)}, status=400)
        tenant, seat = require_seat(request)

        current = (serializer.validated_data.get("currentOtp") or "").strip().upper()
        new = serializer.validated_data["newOtp"]
        if seat.code.upper() != current:
            raise AtsError(errors={"currentOtp": "Current code is incorrect."}, status=400)
        if current == new:
            raise AtsError(
                errors={"newOtp": "Choose a different access code."}, status=400
            )
        if AtsOtp.objects.filter(code__iexact=new, status="ACTIVE").exclude(
            pk=seat.pk
        ).exists():
            raise AtsError(
                errors={"newOtp": "That code is already in use — choose another."},
                status=409,
            )

        AtsOtp.objects.filter(pk=seat.pk).update(code=new, must_change_otp=False)
        AtsOtpAudit.objects.create(
            tenant=tenant,
            role=seat.role,
            code=new,
            action="RESET",
            actor=f"{seat.role} ATS",
        )
        return Response({"data": True})


class VacancyListView(APIView):
    """Every vacancy of the signed-in tenant, plus posting a new one."""

    permission_classes = [HasAtsSession]

    def get(self, request):
        tenant, _ = require_seat(request)
        rows = tenant.vacancies.all().order_by("-created_at")
        return Response(
            {
                "data": [
                    vacancy_payload(row, include_created_at=True) for row in rows
                ]
            }
        )

    def post(self, request):
        tenant, seat = require_seat(request)
        serializer = VacancyCreateSerializer(data=request.data or {})
        if not serializer.is_valid():
            return Response({"errors": field_errors(serializer)}, status=400)
        data = serializer.validated_data
        row = AtsVacancy.objects.create(
            tenant=tenant,
            title=data["title"],
            description=data["description"],
            department=data["department"],
            team=data["team"],
            gross_salary_etb=data["grossSalaryETB"],
            address_spec=data["addressSpec"],
            require_email=data["requireEmail"],
            require_cv=data["requireCv"],
            status=data["status"],
            created_by_role=role_of(seat),
        )
        return Response({"data": {"id": row.pk}}, status=201)


class VacancyDetailView(APIView):
    """Patch any editable field of one of the tenant's vacancies."""

    permission_classes = [HasAtsSession]

    def patch(self, request, vacancy_id):
        tenant, seat = require_seat(request)
        row = tenant.vacancies.filter(pk=vacancy_id).first()
        if row is None:
            raise AtsError("Vacancy not found.", status=404)

        serializer = VacancyPatchSerializer(data=request.data or {}, partial=True)
        if not serializer.is_valid():
            return Response({"errors": field_errors(serializer)}, status=400)
        data = serializer.validated_data

        fields = []
        for key, column in (
            ("title", "title"),
            ("description", "description"),
            ("department", "department"),
            ("team", "team"),
            ("grossSalaryETB", "gross_salary_etb"),
            ("addressSpec", "address_spec"),
            ("requireEmail", "require_email"),
            ("requireCv", "require_cv"),
            ("status", "status"),
        ):
            if key in data:
                setattr(row, column, data[key])
                fields.append(column)
        if fields:
            row.save(update_fields=fields)
        return Response({"data": vacancy_payload(row, include_created_at=True)})


class HrOrgView(APIView):
    """Departments and teams the vacancy form offers, scoped to the tenant."""

    permission_classes = [HasAtsSession]

    def get(self, request):
        tenant, _ = require_seat(request)
        departments = AtsDepartment.objects.filter(tenant=tenant).order_by("label")
        teams = AtsTeam.objects.filter(tenant=tenant, active=True).order_by("label")
        by_department = {}
        for team in teams:
            by_department.setdefault(team.department_id, []).append(team)
        return Response({"data": hr_org_payload(departments, by_department)})


class ApplicationListView(APIView):
    """Applications of the tenant, filterable by pipeline stage and vacancy."""

    permission_classes = [HasAtsSession]

    def get(self, request):
        tenant, _ = require_seat(request)
        rows = tenant.applications.select_related("vacancy")

        status = (request.query_params.get("status") or "").strip().lower()
        if status and status in PIPELINE_STATUSES:
            rows = rows.filter(status=status)
        elif status:
            raise AtsError(errors={"status": "Unknown pipeline status."}, status=400)

        raw_vacancy = request.query_params.get("vacancy_id")
        if raw_vacancy is None:
            raw_vacancy = request.query_params.get("vacancyId")
        if raw_vacancy not in (None, ""):
            try:
                vacancy_id = int(raw_vacancy)
            except (TypeError, ValueError):
                raise AtsError(
                    errors={"vacancy_id": "Unknown vacancy."}, status=400
                ) from None
            rows = rows.filter(vacancy_id=vacancy_id)

        return Response({"data": [application_payload(row) for row in rows]})


class ApplicationStatusBulkView(APIView):
    """Pass / MultiPass / Reject / Withdrawn for the selected rows."""

    permission_classes = [HasAtsSession]

    def post(self, request):
        tenant, seat = require_seat(request)
        serializer = ApplicationStatusBulkSerializer(data=request.data or {})
        if not serializer.is_valid():
            return Response({"errors": field_errors(serializer)}, status=400)
        status = _pipeline_status(serializer.validated_data["status"])
        ids = serializer.validated_data.get("ids") or []

        if status in MANAGER_ONLY_STATUSES:
            require_manager_seat(seat)
        rows = tenant.applications.filter(pk__in=ids)
        if status == "hired":
            raise AtsError("Use the hire action to onboard a candidate.")
        updated = rows.update(
            status=status,
            updated_by_role=role_of(seat),
            updated_at=timezone.now(),
        )
        return Response({"data": updated})


class ApplicationStatusView(APIView):
    """Single-row version of the pipeline move."""

    permission_classes = [HasAtsSession]

    def post(self, request, application_id):
        tenant, seat = require_seat(request)
        serializer = ApplicationStatusSerializer(data=request.data or {})
        if not serializer.is_valid():
            return Response({"errors": field_errors(serializer)}, status=400)
        status = _pipeline_status(serializer.validated_data["status"])

        if status in MANAGER_ONLY_STATUSES:
            require_manager_seat(seat)
        row = tenant.applications.select_related("vacancy").filter(
            pk=application_id
        ).first()
        if row is None:
            raise AtsError("Application not found.", status=404)
        if status == "hired":
            raise AtsError("Use the hire action to onboard a candidate.")

        row.status = status
        row.updated_by_role = role_of(seat)
        row.save(update_fields=["status", "updated_by_role", "updated_at"])
        return Response({"data": application_payload(row)})


class ApplicationHireView(APIView):
    """Offer → hire: creates the HR roster row, its leave balances and OTP."""

    permission_classes = [HasAtsSession]

    def post(self, request, application_id):
        tenant, seat = require_seat(request)
        return Response({"data": hire_application(tenant, seat, application_id)})
