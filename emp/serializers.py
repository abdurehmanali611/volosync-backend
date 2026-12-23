"""Employee portal payloads and request serializers.

The payload builders below are the wire contract the React pages read: field
names stay camelCase and in the same shape the portal has always answered with.
The serializers validate input only — they never decide the response shape.
"""

from rest_framework import serializers

from .services import (
    iso,
    is_valid_portal_code,
    normalize_portal_code,
)

PORTAL_CODE_HINT = "Access code must be exactly 6 letters or digits."


def employee_payload(employee):
    return {
        "id": employee.pk,
        "companyName": employee.tenant.name if employee.tenant_id else "",
        "fullName": employee.full_name,
        "phone": employee.phone,
        "email": employee.email,
        "department": employee.department.label
        if employee.department_id and employee.department
        else "",
        "jobTitle": employee.job_title,
        "orgPosition": employee.org_position,
        "teamId": employee.team_id,
        "status": (employee.status or "").lower(),
        "mustChangeOtp": employee.must_change_otp,
        "profileImageUrl": employee.profile_image_url,
        "portalFirstLoginAt": iso(employee.portal_first_login_at),
    }


def notification_payload(row):
    return {
        "id": row.pk,
        "kind": row.kind,
        "title": row.title,
        "body": row.body,
        "href": row.href,
        "actionStatus": row.action_status,
        "readAt": iso(row.read_at),
        "createdAt": iso(row.created_at),
    }


def leave_type_payload(row):
    return {"code": row.code, "label": row.label, "paid": row.paid}


def leave_payload(row):
    return {
        "id": row.pk,
        "leaveType": row.leave_type,
        "fromYmd": iso(row.from_ymd),
        "toYmd": iso(row.to_ymd),
        "days": float(row.days),
        "reason": row.reason,
        "status": (row.status or "").lower(),
        "currentStepIndex": row.current_step_index,
        "decidedBy": row.decided_by,
        "decidedAt": iso(row.decided_at),
        "createdAt": iso(row.created_at),
        "employeeName": row.employee.full_name,
    }


def payslip_payload(row):
    period = row.payroll_period
    return {
        "id": row.pk,
        "payslipNumber": f"PS-{period.period_key}-{row.employee.employee_no or row.employee_id}",
        "employeeName": row.employee.full_name,
        "netPayETB": float(row.net),
        "grossSalaryETB": float(row.gross),
        "paymentStatus": (row.status or "").lower(),
        "periodKey": period.period_key,
        "monthName": period.month_name,
        "fromYmd": iso(period.from_ymd),
        "toYmd": iso(period.to_ymd),
        "createdAt": iso(row.created_at),
    }


def attendance_payload(row):
    return {
        "id": row.pk,
        "workDate": iso(row.day),
        "clockInAt": iso(row.check_in),
        "clockOutAt": iso(row.check_out),
        "status": (row.status or "").lower(),
        "notes": row.note,
    }


def incident_payload(row, percent_of_salary=0):
    return {
        "id": row.pk,
        "kind": row.kind,
        "title": row.title,
        "detail": row.detail,
        "occurredYmd": iso(row.occurred_ymd),
        "salaryDeduct": row.salary_deduct,
        "percentOfSalary": float(percent_of_salary or 0),
        "amountETB": float(row.amount_etb),
        "createdAt": iso(row.created_at),
    }


def shift_payload(day, employee, shift):
    return {
        "id": int(day.strftime("%Y%m%d")),
        "workDate": iso(day),
        "department": employee.department.label
        if employee.department_id and employee.department
        else "",
        "startTime": iso(shift.start_time),
        "endTime": iso(shift.end_time),
        "notes": shift.note,
    }


def peer_payload(row):
    return {
        "id": row.pk,
        "fullName": row.full_name,
        "department": row.department.label
        if row.department_id and row.department
        else "",
        "jobTitle": row.job_title,
    }


def message_payload(row):
    return {
        "id": row.pk,
        "threadId": row.thread_id,
        "senderEmployeeId": row.sender_id,
        "senderIsManager": row.sender_is_manager,
        "body": row.body,
        "imageUrl": row.image_url,
        "createdAt": iso(row.created_at),
        "senderName": row.sender_name,
    }


def thread_payload(row, employee):
    last = row.messages.order_by("-created_at").first()
    members = [
        {
            "id": member.pk,
            "threadId": row.pk,
            "employeeId": member.employee_id,
            "isManager": member.is_manager,
            "memberKey": member.member_key,
            "joinedAt": iso(member.joined_at),
            "lastReadAt": iso(member.last_read_at),
            "employeeName": member.employee_name or None,
        }
        for member in row.members.all()
    ]
    return {
        "id": row.pk,
        "companyName": employee.tenant.name if employee and employee.tenant_id else "",
        "kind": row.kind,
        "title": row.title,
        "createdByEmployeeId": row.created_by_employee_id,
        "createdByManagerUserId": None,
        "createdAt": iso(row.created_at),
        "updatedAt": iso(row.updated_at),
        "messageCount": row.messages.count(),
        "lastMessage": message_payload(last) if last else None,
        "members": members,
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


class LoginSerializer(serializers.Serializer):
    otp = serializers.CharField(
        required=False, allow_blank=True, max_length=20, trim_whitespace=True
    )
    tin = serializers.CharField(
        required=False, allow_blank=True, max_length=50, trim_whitespace=True
    )


class OtpChangeSerializer(serializers.Serializer):
    currentOtp = serializers.CharField(
        required=False, allow_blank=True, max_length=20, trim_whitespace=True
    )
    newOtp = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=10,
        trim_whitespace=True,
        error_messages={"max_length": PORTAL_CODE_HINT},
    )

    def validate_newOtp(self, value):
        code = normalize_portal_code(value)
        if not is_valid_portal_code(code):
            raise serializers.ValidationError(PORTAL_CODE_HINT)
        return code


class ProfilePatchSerializer(serializers.Serializer):
    profileImageUrl = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=500
    )
    phone = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=40
    )
    email = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=255
    )


class LeaveCreateSerializer(serializers.Serializer):
    leaveType = serializers.CharField(
        required=True,
        allow_blank=True,
        max_length=40,
        trim_whitespace=True,
        error_messages={
            "required": "Choose a leave type.",
            "blank": "Choose a leave type.",
            "null": "Choose a leave type.",
        },
    )
    fromYmd = serializers.DateField(
        required=True,
        error_messages={
            "required": "Choose a start date.",
            "invalid": "Choose a valid start date.",
        },
    )
    toYmd = serializers.DateField(
        required=True,
        error_messages={
            "required": "Choose an end date.",
            "invalid": "Choose a valid end date.",
        },
    )
    days = serializers.DecimalField(
        required=False,
        allow_null=True,
        max_digits=6,
        decimal_places=2,
        min_value=0,
        error_messages={"invalid": "Days must be a number."},
    )
    reason = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=True, default=""
    )

    def validate_leaveType(self, value):
        return (value or "").strip().upper()

    def validate(self, attrs):
        if attrs["toYmd"] < attrs["fromYmd"]:
            raise serializers.ValidationError({"toYmd": "Leave ends before it starts."})
        return attrs


class ApprovalDecisionSerializer(serializers.Serializer):
    approve = serializers.BooleanField(required=True)
    note = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=True, default=""
    )


class ChatDirectSerializer(serializers.Serializer):
    peerEmployeeId = serializers.IntegerField(
        required=True,
        error_messages={
            "required": "Choose a coworker.",
            "invalid": "Choose a coworker.",
        },
    )
    withManager = serializers.BooleanField(required=False, default=False)


class ChatGroupSerializer(serializers.Serializer):
    title = serializers.CharField(
        required=False, allow_blank=True, max_length=255, trim_whitespace=True, default=""
    )
    peerEmployeeIds = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=True,
        allow_empty=False,
        error_messages={
            "required": "Choose at least one coworker.",
            "empty": "Choose at least one coworker.",
        },
    )
    withManager = serializers.BooleanField(required=False, default=False)

    def validate_peerEmployeeIds(self, value):
        seen, ordered = set(), []
        for pk in value or []:
            if pk not in seen:
                seen.add(pk)
                ordered.append(pk)
        return ordered


class ChatMessageSerializer(serializers.Serializer):
    body = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, trim_whitespace=True, default=""
    )
    imageUrl = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=500, trim_whitespace=True, default=""
    )
