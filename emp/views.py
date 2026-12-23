"""Employee portal REST API.

Each route is a plain DRF view: ``/api/emp/...`` answers the envelope the React
pages read (``{"data": ...}`` or ``{"errors": {...}}``). Everything the portal
touches lives in the shared ``hr_*`` tables, so the person signed in here is the
same employee the HR module hired and rostered, and a decision made here moves
the same approval cursor the HR console reads.
"""

from datetime import date, timedelta

from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .errors import EmpError
from .models import (
    Attendance,
    ChatMember,
    ChatMessage,
    ChatThread,
    Employee,
    Incident,
    IncidentType,
    LeaveRequest,
    LeaveType,
    Notification,
    PayrollEntry,
    ShiftTemplate,
)
from .serializers import (
    ApprovalDecisionSerializer,
    ChatDirectSerializer,
    ChatGroupSerializer,
    ChatMessageSerializer,
    LeaveCreateSerializer,
    LoginSerializer,
    OtpChangeSerializer,
    ProfilePatchSerializer,
    attendance_payload,
    employee_payload,
    field_errors,
    incident_payload,
    leave_payload,
    leave_type_payload,
    message_payload,
    notification_payload,
    payslip_payload,
    peer_payload,
    shift_payload,
    thread_payload,
)
from .session import HasEmpSession, issue_access_token, require_employee

VALID_PORTAL_STATUSES = services.ACTIVE_PORTAL_STATUSES


def _bad_request(serializer):
    return Response({"errors": field_errors(serializer)}, status=400)


def _limit(request, name, default, maximum):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise EmpError(errors={name: "Limit must be a whole number."}, status=400)
    if value < 1:
        return 1
    return min(value, maximum)


def _require_membership(employee, thread_id):
    thread = ChatThread.objects.filter(
        tenant_id=employee.tenant_id, pk=thread_id
    ).first()
    if thread is None:
        raise EmpError("Conversation not found.", status=404)
    if not thread.members.filter(employee=employee).exists():
        raise EmpError("You are not part of that conversation.", status=403)
    return thread


def _my_threads(employee):
    return ChatThread.objects.filter(
        tenant_id=employee.tenant_id, members__employee=employee
    ).distinct()


def _unread_thread_count(employee):
    """Conversations with something newer than my own last read stamp."""
    threads = 0
    for thread in _my_threads(employee).prefetch_related("members", "messages"):
        member = thread.members.filter(employee=employee).first()
        seen = member.last_read_at if member else None
        unread = thread.messages.exclude(sender=employee)
        if seen:
            unread = unread.filter(created_at__gt=seen)
        if unread.exists():
            threads += 1
    return threads


def _open_thread(employee, kind, title, peers, with_manager):
    """Create the thread and seat its members."""
    thread = ChatThread.objects.create(
        tenant_id=employee.tenant_id,
        title=title,
        kind=kind,
        created_by_employee=employee,
        created_by_role="EMPLOYEE",
    )
    ChatMember.objects.create(
        thread=thread,
        employee=employee,
        member_key=f"emp-{employee.pk}",
        employee_name=employee.full_name,
    )
    for peer in peers:
        ChatMember.objects.create(
            thread=thread,
            employee=peer,
            member_key=f"emp-{peer.pk}",
            employee_name=peer.full_name,
        )
    if with_manager:
        ChatMember.objects.create(
            thread=thread,
            is_manager=True,
            member_key="manager-desk",
            employee_name="Manager",
        )
    return thread


# ------------------------------------------------------------------------ sign-in


class LoginView(APIView):
    """Sign in with the portal code HR set on the employee row."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = LoginSerializer(data=request.data or {})
        if not serializer.is_valid():
            return _bad_request(serializer)
        code = services.normalize_portal_code(serializer.validated_data.get("otp"))
        tin = (serializer.validated_data.get("tin") or "").strip()
        if not code:
            raise EmpError("Invalid code.", status=401)

        blocked = services.login_blocked_minutes(tin, code)
        if blocked:
            raise EmpError(
                f"Too many attempts. Try again in {blocked} minute(s).", status=429
            )

        matches = services.find_employee_by_code(code, tin)
        if not matches:
            services.note_failed_login(tin, code)
            raise EmpError("Invalid code.", status=401)
        if len(matches) > 1:
            raise EmpError(
                "This code is used by more than one company. Sign in with your "
                "company TIN.",
                status=403,
            )

        employee = matches[0]
        services.clear_failed_logins(tin, code)
        if employee.portal_first_login_at is None:
            employee.portal_first_login_at = timezone.now()
            employee.save(update_fields=["portal_first_login_at"])
        return Response(
            {
                "data": {
                    "token": issue_access_token(employee),
                    "employee": employee_payload(employee),
                }
            }
        )


class SessionView(APIView):
    """The signed-in employee, re-read from the database."""

    permission_classes = [HasEmpSession]

    def get(self, request):
        return Response({"data": employee_payload(require_employee(request))})

    def patch(self, request):
        employee = require_employee(request)
        serializer = ProfilePatchSerializer(data=request.data or {}, partial=True)
        if not serializer.is_valid():
            return _bad_request(serializer)

        columns = {
            "profileImageUrl": "profile_image_url",
            "phone": "phone",
            "email": "email",
        }
        updated = []
        for key, column in columns.items():
            if key in serializer.validated_data:
                setattr(employee, column, serializer.validated_data[key] or "")
                updated.append(column)
        if updated:
            employee.save(update_fields=updated)
        return Response({"data": employee_payload(employee)})


class OtpChangeView(APIView):
    """The holder replaces their own portal code."""

    permission_classes = [HasEmpSession]

    def post(self, request):
        employee = require_employee(request)
        serializer = OtpChangeSerializer(data=request.data or {})
        if not serializer.is_valid():
            return _bad_request(serializer)

        current = services.normalize_portal_code(
            serializer.validated_data.get("currentOtp")
        )
        new = serializer.validated_data["newOtp"]
        if employee.portal_otp.upper() != current:
            raise EmpError(
                errors={"currentOtp": "Current code is incorrect."}, status=400
            )
        if current == new:
            raise EmpError(
                errors={"newOtp": "Choose a different access code."}, status=400
            )
        employee.portal_otp = new
        employee.must_change_otp = False
        employee.save(update_fields=["portal_otp", "must_change_otp"])
        return Response({"data": {"changed": True}})


# ------------------------------------------------------------------------ inbox


class NotificationListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        rows = Notification.objects.filter(employee=employee)
        if (request.query_params.get("unreadOnly") or "").lower() in ("1", "true"):
            rows = rows.filter(read_at__isnull=True)
        return Response({"data": [notification_payload(row) for row in rows]})


class NotificationReadView(APIView):
    permission_classes = [HasEmpSession]

    def post(self, request, notification_id):
        employee = require_employee(request)
        row = Notification.objects.filter(
            employee=employee, pk=notification_id
        ).first()
        if row is None:
            raise EmpError("Notification not found.", status=404)
        row.read_at = timezone.now()
        row.save(update_fields=["read_at"])
        return Response({"data": notification_payload(row)})


# --------------------------------------------------------------------------- leave


class LeaveTypeListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        rows = LeaveType.objects.filter(tenant_id=employee.tenant_id, active=True)
        return Response({"data": [leave_type_payload(row) for row in rows]})


class LeaveBalanceListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        year = None
        raw = request.query_params.get("year")
        if raw not in (None, ""):
            try:
                year = int(raw)
            except (TypeError, ValueError):
                raise EmpError(errors={"year": "Year must be a number."}, status=400)
        return Response({"data": services.balance_rows(employee, year)})


class LeaveRequestListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        rows = LeaveRequest.objects.filter(employee=employee).select_related(
            "employee"
        )
        return Response({"data": [leave_payload(row) for row in rows]})

    def post(self, request):
        employee = require_employee(request)
        serializer = LeaveCreateSerializer(data=request.data or {})
        if not serializer.is_valid():
            return _bad_request(serializer)
        data = serializer.validated_data

        services.assert_can_request_leave(employee)
        if services.overlaps_existing_leave(employee, data["fromYmd"], data["toYmd"]):
            raise EmpError(
                errors={"toYmd": "You already have leave in that range."}, status=409
            )

        leave_type = LeaveType.objects.filter(
            tenant_id=employee.tenant_id, code=data["leaveType"], active=True
        ).first()
        if leave_type is None:
            raise EmpError(errors={"leaveType": "Choose a leave type."}, status=400)

        days = data.get("days")
        if days is None or float(days) <= 0:
            days = (data["toYmd"] - data["fromYmd"]).days + 1
        if leave_type.paid:
            available = services.available_days(
                employee, leave_type.code, data["fromYmd"].year
            )
            if available is not None and float(days) > float(available):
                raise EmpError(
                    errors={
                        "days": f"Only {float(available):g} day(s) of "
                        f"{leave_type.label} remain."
                    },
                    status=400,
                )

        step_index = services.starting_step_index(employee)
        row = LeaveRequest.objects.create(
            tenant_id=employee.tenant_id,
            employee=employee,
            leave_type=leave_type.code,
            from_ymd=data["fromYmd"],
            to_ymd=data["toYmd"],
            days=days,
            reason=data.get("reason") or "",
            current_step_index=step_index,
        )
        services.notify(
            employee,
            "LEAVE",
            f"{leave_type.label} leave submitted",
            f"{row.from_ymd} → {row.to_ymd} · {row.days} day(s)",
            "/leave",
            "PENDING",
        )
        kind = services.step_kind_at(employee, step_index)
        if kind in services.LEADER_STEP_KINDS:
            services.notify_awaiting_approval(employee, kind, row)
        return Response({"data": leave_payload(row)}, status=201)


class ApprovalListView(APIView):
    """Leave waiting on this employee as a team or department leader."""

    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        return Response(
            {
                "data": [
                    leave_payload(row)
                    for row in services.pending_for_leader(employee)
                ]
            }
        )


class ApprovalDecisionView(APIView):
    permission_classes = [HasEmpSession]

    def post(self, request, request_id):
        employee = require_employee(request)
        serializer = ApprovalDecisionSerializer(data=request.data or {})
        if not serializer.is_valid():
            return _bad_request(serializer)

        row = (
            LeaveRequest.objects.filter(tenant_id=employee.tenant_id, pk=request_id)
            .select_related("employee", "employee__department", "employee__tenant")
            .first()
        )
        if row is None:
            raise EmpError("Request not found.", status=404)
        if row.status != "PENDING":
            raise EmpError("This request is already decided.", status=409)
        try:
            decided = services.decide_leave_by_leader(
                row,
                employee,
                bool(serializer.validated_data["approve"]),
                serializer.validated_data.get("note") or "",
            )
        except PermissionError as exc:
            raise EmpError(str(exc), status=403)
        return Response({"data": leave_payload(decided)})


# ------------------------------------------------------------------- payroll data


class PayslipListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        rows = (
            PayrollEntry.objects.filter(employee=employee)
            .select_related("employee", "payroll_period")
        )
        return Response({"data": [payslip_payload(row) for row in rows]})


class AttendanceListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        limit = _limit(request, "limit", 60, 365)
        rows = Attendance.objects.filter(employee=employee)[:limit]
        return Response({"data": [attendance_payload(row) for row in rows]})


class IncidentListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        limit = _limit(request, "limit", 40, 200)
        percent_by_code = {
            row.code.upper(): row.percent_of_salary
            for row in IncidentType.objects.filter(tenant_id=employee.tenant_id)
        }
        rows = Incident.objects.filter(employee=employee)[:limit]
        return Response(
            {
                "data": [
                    incident_payload(
                        row, percent_by_code.get((row.kind or "").upper(), 0)
                    )
                    for row in rows
                ]
            }
        )


class ShiftListView(APIView):
    """Upcoming rota days generated from the employee's shift template."""

    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        shift = (
            ShiftTemplate.objects.filter(pk=employee.shift_id).first()
            if employee.shift_id
            else None
        )
        if shift is None:
            return Response({"data": []})
        limit = _limit(request, "limit", 30, 90)
        weekdays = shift.weekdays or [1, 2, 3, 4, 5]
        rows = []
        start = date.today()
        day = start
        while len(rows) < limit and (day - start).days < 60:
            if day.isoweekday() % 7 in weekdays:
                rows.append(shift_payload(day, employee, shift))
            day += timedelta(days=1)
        return Response({"data": rows})


# --------------------------------------------------------------------------- chat


class ChatThreadListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        rows = _my_threads(employee).prefetch_related("members", "messages")
        return Response({"data": [thread_payload(row, employee) for row in rows]})


class ChatUnreadView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        return Response({"data": {"count": _unread_thread_count(employee)}})


class ChatPeerListView(APIView):
    permission_classes = [HasEmpSession]

    def get(self, request):
        employee = require_employee(request)
        rows = (
            Employee.objects.filter(
                tenant_id=employee.tenant_id, status__in=VALID_PORTAL_STATUSES
            )
            .exclude(pk=employee.pk)
            .select_related("department")
        )
        return Response({"data": [peer_payload(row) for row in rows]})


class ManagerThreadView(APIView):
    permission_classes = [HasEmpSession]

    def post(self, request):
        employee = require_employee(request)
        blocks = services.active_blocks(employee.tenant_id)
        try:
            services.assert_can_chat(blocks, employee.pk, [], True)
        except ValueError as exc:
            raise EmpError(str(exc), status=403)
        thread = _open_thread(employee, "MANAGER", "Manager", [], True)
        return Response({"data": thread_payload(thread, employee)}, status=201)


class DirectThreadView(APIView):
    permission_classes = [HasEmpSession]

    def post(self, request):
        employee = require_employee(request)
        serializer = ChatDirectSerializer(data=request.data or {})
        if not serializer.is_valid():
            return _bad_request(serializer)

        peer = Employee.objects.filter(
            tenant_id=employee.tenant_id,
            pk=serializer.validated_data["peerEmployeeId"],
        ).first()
        if peer is None:
            raise EmpError(
                errors={"peerEmployeeId": "Coworker not found."}, status=404
            )

        with_manager = bool(serializer.validated_data["withManager"])
        blocks = services.active_blocks(employee.tenant_id)
        try:
            services.assert_can_chat(blocks, employee.pk, [peer.pk], with_manager)
        except ValueError as exc:
            raise EmpError(str(exc), status=403)

        thread = _open_thread(employee, "DIRECT", peer.full_name, [peer], with_manager)
        return Response({"data": thread_payload(thread, employee)}, status=201)


class GroupThreadView(APIView):
    permission_classes = [HasEmpSession]

    def post(self, request):
        employee = require_employee(request)
        serializer = ChatGroupSerializer(data=request.data or {})
        if not serializer.is_valid():
            return _bad_request(serializer)

        ids = serializer.validated_data["peerEmployeeIds"]
        peers = list(Employee.objects.filter(tenant_id=employee.tenant_id, pk__in=ids))
        if len(peers) != len(set(ids)):
            raise EmpError(
                errors={
                    "peerEmployeeIds": "Every group member must belong to your company."
                },
                status=400,
            )

        with_manager = bool(serializer.validated_data["withManager"])
        blocks = services.active_blocks(employee.tenant_id)
        try:
            services.assert_can_chat(
                blocks, employee.pk, [peer.pk for peer in peers], with_manager
            )
        except ValueError as exc:
            raise EmpError(str(exc), status=403)

        thread = _open_thread(
            employee,
            "GROUP",
            serializer.validated_data.get("title") or "Group chat",
            peers,
            with_manager,
        )
        return Response({"data": thread_payload(thread, employee)}, status=201)


class ThreadMessageView(APIView):
    """One conversation's history, and the way to add to it."""

    permission_classes = [HasEmpSession]

    def get(self, request, thread_id):
        employee = require_employee(request)
        thread = _require_membership(employee, thread_id)
        limit = _limit(request, "limit", 200, 500)
        rows = thread.messages.order_by("-created_at")[:limit]
        return Response(
            {"data": [message_payload(row) for row in reversed(list(rows))]}
        )

    def post(self, request, thread_id):
        employee = require_employee(request)
        thread = _require_membership(employee, thread_id)
        serializer = ChatMessageSerializer(data=request.data or {})
        if not serializer.is_valid():
            return _bad_request(serializer)

        body = (serializer.validated_data.get("body") or "").strip()
        image = (serializer.validated_data.get("imageUrl") or "").strip()
        if not body and not image:
            raise EmpError(errors={"body": "Write a message first."}, status=400)

        row = ChatMessage.objects.create(
            thread=thread,
            sender=employee,
            sender_name=employee.full_name,
            body=body,
            image_url=image,
        )
        thread.last_message_at = row.created_at
        thread.save(update_fields=["last_message_at", "updated_at"])
        for member in thread.members.exclude(employee=employee).filter(
            employee__isnull=False
        ):
            services.notify(
                member.employee,
                "CHAT",
                f"New message in {thread.title or 'chat'}",
                body[:140],
                "/home",
            )
        return Response({"data": message_payload(row)}, status=201)


class ThreadReadView(APIView):
    permission_classes = [HasEmpSession]

    def post(self, request, thread_id):
        employee = require_employee(request)
        thread = _require_membership(employee, thread_id)
        member = thread.members.filter(employee=employee).first()
        member.last_read_at = timezone.now()
        member.save(update_fields=["last_read_at"])
        return Response({"data": thread_payload(thread, employee)})
