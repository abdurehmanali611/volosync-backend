"""ATS payloads and request serializers.

The payload builders below are the wire contract the React pages read: field
names stay camelCase and in the same order the portal has always answered with.
The serializers validate input only — they never decide the response shape.
"""

import re
from decimal import Decimal

from rest_framework import serializers

VACANCY_STATUSES = ("open", "closed", "draft")

ATS_CODE_RE = re.compile(r"^ATS[A-Z0-9]{5}$")
ATS_CODE_HINT = "New code must be ATS followed by five letters or digits."


def tenant_payload(tenant):
    return {
        "tinNumber": tenant.tin,
        "displayName": tenant.name,
        "logoUrl": tenant.logo_url,
    }


def vacancy_payload(row, include_created_at=False):
    payload = {
        "id": row.pk,
        "title": row.title,
        "description": row.description,
        "department": row.department,
        "team": row.team,
        "grossSalaryETB": float(row.gross_salary_etb)
        if row.gross_salary_etb is not None
        else None,
        "addressSpec": row.address_spec,
        "status": row.status,
        "createdByRole": row.created_by_role,
        "requireEmail": row.require_email,
        "requireCv": row.require_cv,
    }
    if include_created_at:
        payload["createdAt"] = (
            row.created_at.isoformat() if row.created_at is not None else None
        )
    return payload


def application_payload(row):
    return {
        "id": row.pk,
        "fullName": row.full_name,
        "phone": row.phone,
        "email": row.email,
        "status": row.status,
        "cvSecureUrl": row.cv_secure_url,
        "updatedByRole": row.updated_by_role,
        "employeeId": row.employee_id,
        "vacancy": {"title": row.vacancy.title},
    }


def credential_payload(tenant, seat, token=None):
    payload = {
        "tinNumber": tenant.tin,
        "role": seat.role,
        "displayName": tenant.name,
        "logoUrl": tenant.logo_url,
        "mustChangeOtp": seat.must_change_otp,
    }
    if token is not None:
        payload["token"] = token
    return payload


def hr_org_payload(departments, teams_by_department):
    """Departments with their teams — the shape the vacancy form consumes."""
    return {
        "departments": [
            {
                "id": department.pk,
                "code": department.code,
                "label": department.label,
                "teams": [
                    {
                        "id": team.pk,
                        "code": team.code,
                        "label": team.label,
                        "departmentId": team.department_id,
                    }
                    for team in teams_by_department.get(department.pk, [])
                ],
            }
            for department in departments
        ]
    }


def field_errors(serializer):
    """Flatten DRF's error structure to ``{field: first message}``."""

    def first(messages):
        if isinstance(messages, dict):
            for value in messages.values():
                return first(value)
            return "Invalid value."
        if isinstance(messages, (list, tuple)):
            return first(messages[0]) if messages else "Invalid value."
        return str(messages)

    return {field: first(messages) for field, messages in serializer.errors.items()}


class UnlockSerializer(serializers.Serializer):
    otp = serializers.CharField(
        required=False, allow_blank=True, max_length=20, trim_whitespace=True
    )
    tin = serializers.CharField(
        required=False, allow_blank=True, max_length=50, trim_whitespace=True
    )


class OtpChangeSerializer(serializers.Serializer):
    currentOtp = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=20,
        trim_whitespace=True,
        error_messages={"max_length": ATS_CODE_HINT},
    )
    newOtp = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=20,
        trim_whitespace=True,
        error_messages={"max_length": ATS_CODE_HINT},
    )

    def validate_newOtp(self, value):
        code = (value or "").strip().upper()
        if not ATS_CODE_RE.match(code):
            raise serializers.ValidationError(ATS_CODE_HINT)
        return code


class VacancySerializerBase(serializers.Serializer):
    """Fields shared by vacancy create and patch."""

    description = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=True
    )
    team = serializers.CharField(
        required=False, allow_blank=True, max_length=120, trim_whitespace=True
    )
    grossSalaryETB = serializers.DecimalField(
        required=False,
        allow_null=True,
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0"),
        error_messages={
            "invalid": "Gross salary must be a non-negative number.",
            "min_value": "Gross salary must be a non-negative number.",
            "max_digits": "Gross salary must be a non-negative number.",
            "max_decimal_places": "Gross salary must be a non-negative number.",
            "max_whole_digits": "Gross salary must be a non-negative number.",
        },
    )
    addressSpec = serializers.CharField(
        required=False, allow_blank=True, max_length=255, trim_whitespace=True
    )
    requireEmail = serializers.BooleanField(required=False)
    requireCv = serializers.BooleanField(required=False)
    status = serializers.CharField(
        required=False, allow_blank=True, max_length=20, trim_whitespace=True
    )

    def _validate_status(self, value, default=None):
        status = (value or "").strip()
        if not status:
            if default is None:
                raise serializers.ValidationError("Invalid vacancy status.")
            return default
        if status not in VACANCY_STATUSES:
            raise serializers.ValidationError("Invalid vacancy status.")
        return status


class VacancyCreateSerializer(VacancySerializerBase):
    title = serializers.CharField(
        required=True,
        max_length=255,
        trim_whitespace=True,
        error_messages={
            "required": "Title is required.",
            "blank": "Title is required.",
            "null": "Title is required.",
        },
    )
    department = serializers.CharField(
        required=True,
        max_length=120,
        trim_whitespace=True,
        error_messages={
            "required": "Department is required.",
            "blank": "Department is required.",
            "null": "Department is required.",
        },
    )
    description = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=True, default=""
    )
    team = serializers.CharField(
        required=False, allow_blank=True, max_length=120, trim_whitespace=True, default=""
    )
    addressSpec = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        trim_whitespace=True,
        default="",
    )
    grossSalaryETB = serializers.DecimalField(
        required=False,
        allow_null=True,
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0"),
        default=None,
        error_messages={
            "invalid": "Gross salary must be a non-negative number.",
            "min_value": "Gross salary must be a non-negative number.",
            "max_digits": "Gross salary must be a non-negative number.",
            "max_decimal_places": "Gross salary must be a non-negative number.",
            "max_whole_digits": "Gross salary must be a non-negative number.",
        },
    )
    requireEmail = serializers.BooleanField(required=False, default=True)
    requireCv = serializers.BooleanField(required=False, default=True)
    status = serializers.CharField(
        required=False, allow_blank=True, max_length=20, trim_whitespace=True, default="open"
    )

    def validate_status(self, value):
        return self._validate_status(value, default="open")


class VacancyPatchSerializer(VacancySerializerBase):
    """Partial update: a key that is absent is left untouched."""

    title = serializers.CharField(
        required=False,
        max_length=255,
        trim_whitespace=True,
        error_messages={"blank": "Title is required.", "null": "Title is required."},
    )
    department = serializers.CharField(
        required=False,
        max_length=120,
        trim_whitespace=True,
        error_messages={
            "blank": "Department is required.",
            "null": "Department is required.",
        },
    )

    def validate_status(self, value):
        return self._validate_status(value)


class ApplicationApplySerializer(serializers.Serializer):
    """Candidate form. ``vacancyId`` is normalised by the view."""

    vacancyId = serializers.IntegerField(
        required=False,
        error_messages={
            "required": "Choose a vacancy.",
            "invalid": "Choose a vacancy.",
            "min_value": "Choose a vacancy.",
        },
    )
    fullName = serializers.CharField(
        required=True,
        allow_blank=False,
        max_length=255,
        trim_whitespace=True,
        error_messages={
            "required": "Name is required.",
            "blank": "Name is required.",
            "null": "Name is required.",
            "max_length": "Name is too long.",
        },
    )
    phone = serializers.CharField(
        required=False, allow_blank=True, max_length=40, trim_whitespace=True, default=""
    )
    email = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        trim_whitespace=True,
        error_messages={"max_length": "Email is too long."},
        default="",
    )
    coverNote = serializers.CharField(required=False, allow_blank=True, trim_whitespace=True, default="")
    yearsExperience = serializers.CharField(
        required=True,
        allow_blank=False,
        max_length=20,
        trim_whitespace=True,
        error_messages={
            "required": "Years of experience is required.",
            "blank": "Years of experience is required.",
            "null": "Years of experience is required.",
        },
    )
    educationLevel = serializers.CharField(
        required=True,
        allow_blank=False,
        max_length=60,
        trim_whitespace=True,
        error_messages={
            "required": "Education level is required.",
            "blank": "Education level is required.",
            "null": "Education level is required.",
        },
    )
    cvSecureUrl = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=500,
        trim_whitespace=True,
        default="",
    )
    cvPublicId = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        trim_whitespace=True,
        default="",
    )
    cvBytes = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, default=0
    )
    cvFormat = serializers.CharField(
        required=False, allow_blank=True, max_length=20, trim_whitespace=True, default=""
    )
    cvOriginalFilename = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        trim_whitespace=True,
        default="",
    )


class ApplicationStatusSerializer(serializers.Serializer):
    status = serializers.CharField(
        required=True,
        allow_blank=True,
        max_length=20,
        trim_whitespace=True,
        error_messages={
            "required": "Unknown pipeline status.",
            "blank": "Unknown pipeline status.",
            "null": "Unknown pipeline status.",
        },
    )


class ApplicationStatusBulkSerializer(ApplicationStatusSerializer):
    ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=True,
    )

    def validate_ids(self, value):
        seen, ordered = set(), []
        for pk in value or []:
            if pk not in seen:
                seen.add(pk)
                ordered.append(pk)
        return ordered
