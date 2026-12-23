"""Employee portal rules: sign-in throttle, leave balances, approval chain, chat blocks.

The portal is a window onto the HR module in the VoloSync backend, so every rule
here mirrors ``hr/services.py`` there — same step kinds, same workflow cursor,
same balance maths, same notification wording. A request decided in the portal
advances the same ``current_step_index`` the HR console reads.
"""

import math
import re
from datetime import date, datetime, time
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Sum
from django.utils import timezone

from .models import (
    ChatBlock,
    Employee,
    HrWorkflow,
    LeaveBalance,
    LeaveRequest,
    LeaveType,
    Notification,
)

# ------------------------------------------------------------------ shaping

def iso(value):
    """JSON-safe string for dates, datetimes, times and Decimals."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


def num(value):
    """Numeric payload value: JSON number, never a string."""
    return float(Decimal(str(value or 0)))


# ------------------------------------------------------------------ portal code

# HR issues six numeric digits (``hr/views.py:_new_portal_otp``) and the portal
# screen accepts six letters-or-digits, so the shared rule is exactly six
# uppercase alphanumeric characters. The column is ``max_length=10`` plaintext.
PORTAL_CODE_RE = re.compile(r"^[A-Z0-9]{6}$")
PORTAL_CODE_MAX_LENGTH = 10


def normalize_portal_code(raw):
    """Trim, uppercase and drop anything that is not a letter or a digit."""
    return re.sub(r"[^A-Z0-9]", "", str(raw or "").strip().upper())


def is_valid_portal_code(code):
    return bool(PORTAL_CODE_RE.match(code or ""))


# ------------------------------------------------------------------ sign-in throttle
# Five failed attempts per quarter hour, keyed by TIN plus the normalised code,
# so guessing one person's code cannot be spread across many source IPs.

LOGIN_FAIL_LIMIT = 5
LOGIN_WINDOW_SECONDS = 15 * 60


def login_throttle_key(tin, code):
    return f"{(tin or '').strip().upper() or 'any'}:{code or 'empty'}"


def _failures_key(key):
    return f"emp-portal-login-failures:{key}"


def login_blocked_minutes(tin, code):
    """Minutes left before sign-in is allowed again; 0 when not throttled."""
    state = cache.get(_failures_key(login_throttle_key(tin, code)))
    if not state:
        return 0
    remaining = state.get("reset_at", 0) - timezone.now().timestamp()
    if remaining <= 0:
        return 0
    if state.get("count", 0) >= LOGIN_FAIL_LIMIT:
        return max(1, math.ceil(remaining / 60))
    return 0


def note_failed_login(tin, code):
    key = _failures_key(login_throttle_key(tin, code))
    now = timezone.now().timestamp()
    state = cache.get(key)
    if not state or state.get("reset_at", 0) <= now:
        cache.set(
            key,
            {"count": 1, "reset_at": now + LOGIN_WINDOW_SECONDS},
            LOGIN_WINDOW_SECONDS,
        )
        return
    state = dict(state)
    state["count"] = state.get("count", 0) + 1
    cache.set(key, state, max(1, int(state["reset_at"] - now)))


def clear_failed_logins(tin, code):
    cache.delete(_failures_key(login_throttle_key(tin, code)))


ACTIVE_PORTAL_STATUSES = ("ACTIVE", "ON_LEAVE")


def find_employee_by_code(code, tin=""):
    """Portal employees carrying this code, scoped by TIN when one is given."""
    rows = (
        Employee.objects.filter(portal_otp=code)
        .filter(status__in=ACTIVE_PORTAL_STATUSES)
        .filter(portal_otp__isnull=False)
        .select_related("tenant", "department")
        .order_by("pk")
    )
    tin = (tin or "").strip()
    if tin:
        rows = rows.filter(tenant__tin=tin)
    return list(rows[:2])


# ------------------------------------------------------------------ notifications

def notify(employee, kind, title, body="", href="", action_status=""):
    if employee is None:
        return None
    return Notification.objects.create(
        tenant_id=employee.tenant_id,
        employee=employee,
        kind=kind,
        title=title,
        body=body,
        href=href,
        action_status=action_status,
    )


# ------------------------------------------------------------------ leave chain

DEFAULT_LEAVE_STEPS = [{"kind": "manager"}]
LEADER_STEP_KINDS = ("team_leader", "department_leader")
DESK_STEP_KINDS = ("hr", "manager", "admin")
STEP_KINDS = LEADER_STEP_KINDS + DESK_STEP_KINDS
LEADER_POSITION = "leader"


def leave_steps(employee):
    """Configured flow for this employee's department, team-leader first."""
    flows = HrWorkflow.objects.filter(
        tenant_id=employee.tenant_id, request_type="leave", active=True
    )
    flow = None
    if employee.department_id:
        flow = flows.filter(department_id=employee.department_id).first()
    flow = flow or flows.filter(department__isnull=True).first()
    if flow is None:
        return list(DEFAULT_LEAVE_STEPS)
    steps = []
    if flow.require_team_leader_first:
        steps.append({"kind": "team_leader"})
    for step in flow.steps or []:
        kind = step.get("kind") if isinstance(step, dict) else None
        if kind:
            steps.append({"kind": kind})
    return steps or list(DEFAULT_LEAVE_STEPS)


def step_kind_at(employee, index):
    steps = leave_steps(employee)
    if 0 <= index < len(steps):
        return steps[index]["kind"]
    return steps[-1]["kind"] if steps else "manager"


def leader_candidates(requestee, kind):
    """Leaders who can act on a leader step for this request.

    Team steps resolve on ``team_id``; department steps on ``department_id``.
    The requester is never their own approver.
    """
    if kind not in LEADER_STEP_KINDS:
        return Employee.objects.none()
    rows = Employee.objects.filter(
        tenant_id=requestee.tenant_id,
        org_position__iexact=LEADER_POSITION,
    ).exclude(status="TERMINATED").exclude(pk=requestee.pk)
    if kind == "team_leader":
        if not requestee.team_id:
            return Employee.objects.none()
        return rows.filter(team_id=requestee.team_id)
    if not requestee.department_id:
        return Employee.objects.none()
    return rows.filter(department_id=requestee.department_id)


def step_has_assignees(requestee, kind):
    """Desk steps are always staffed in the HR console; leader steps may be empty."""
    if kind in DESK_STEP_KINDS:
        return True
    return leader_candidates(requestee, kind).exists()


def first_actionable_index(requestee, steps, start=0):
    """Skip steps nobody is staffed on, like the HR flow escalates them."""
    index = start
    while index < len(steps):
        kind = steps[index].get("kind") if isinstance(steps[index], dict) else None
        if step_has_assignees(requestee, kind):
            return index
        index += 1
    return len(steps)


def starting_step_index(employee):
    steps = leave_steps(employee)
    index = first_actionable_index(employee, steps, 0)
    return max(0, min(index, len(steps) - 1))


def can_act_on_step(requestee, kind, actor):
    if kind not in LEADER_STEP_KINDS:
        return False
    return leader_candidates(requestee, kind).filter(pk=actor.pk).exists()


def sync_leave_status(employee):
    today = date.today()
    on_leave = LeaveRequest.objects.filter(
        employee=employee,
        status="APPROVED",
        from_ymd__lte=today,
        to_ymd__gte=today,
    ).exists()
    target = "ON_LEAVE" if on_leave else "ACTIVE"
    if employee.status in ("ACTIVE", "ON_LEAVE") and employee.status != target:
        employee.status = target
        employee.save(update_fields=["status"])


def notify_awaiting_approval(requestee, kind, row, actor_name=""):
    """Approver-side inbox: the same note the requester sees, sent upstream."""
    for leader in leader_candidates(requestee, kind):
        notify(
            leader,
            "LEAVE",
            f"Leave awaiting your approval · {requestee.full_name}",
            f"{row.leave_type} · {row.from_ymd} → {row.to_ymd} · {row.days} day(s)"
            + (f" · from {actor_name}" if actor_name else ""),
            "/approvals",
            "PENDING",
        )


def decide_leave_by_leader(row, actor, approve, note=""):
    """Advance or reject a request the actor is assigned to.

    Mirrors the HR module's ``decide_leave``: the decision is recorded on the
    request row itself, the cursor moves to the next staffed step, and the final
    approval flips the status that leave balances are computed from.
    """
    steps = leave_steps(row.employee)
    index = row.current_step_index
    if not (0 <= index < len(steps)):
        index = 0
    kind = steps[index].get("kind") if isinstance(steps[index], dict) else None

    if kind not in LEADER_STEP_KINDS:
        raise PermissionError(
            f"This request is waiting on the {str(kind or 'manager').replace('_', ' ')} desk."
        )
    if not can_act_on_step(row.employee, kind, actor):
        raise PermissionError("This request is not waiting on you.")

    note = (note or "").strip()
    who = actor.full_name

    if not approve:
        row.status = "REJECTED"
        row.decided_by = who
        row.decided_at = timezone.now()
        row.decision_note = note
        row.save(
            update_fields=["status", "decided_by", "decided_at", "decision_note"]
        )
        notify(
            row.employee,
            "LEAVE",
            f"{row.leave_type} leave declined",
            note or f"{row.from_ymd} → {row.to_ymd}",
            "/leave",
            "REJECTED",
        )
        return row

    next_index = first_actionable_index(row.employee, steps, index + 1)
    if next_index < len(steps):
        # Same write the HR module makes mid-chain: move the cursor only, so a
        # still-pending request never shows a final decision in the HR console.
        row.current_step_index = next_index
        row.save(update_fields=["current_step_index"])
        next_kind = steps[next_index]["kind"]
        notify(
            row.employee,
            "LEAVE",
            f"{row.leave_type} leave moved to {next_kind.replace('_', ' ')}",
            f"{row.from_ymd} → {row.to_ymd}",
            "/leave",
            "PENDING",
        )
        if next_kind in LEADER_STEP_KINDS:
            notify_awaiting_approval(row.employee, next_kind, row, who)
        return row

    row.status = "APPROVED"
    row.decided_by = who
    row.decided_at = timezone.now()
    row.decision_note = note
    row.save(
        update_fields=[
            "status",
            "current_step_index",
            "decided_by",
            "decided_at",
            "decision_note",
        ]
    )
    sync_leave_status(row.employee)
    notify(
        row.employee,
        "LEAVE",
        f"{row.leave_type} leave approved",
        f"{row.from_ymd} → {row.to_ymd} · {row.days} day(s)",
        "/leave",
        "APPROVED",
    )
    return row


# ------------------------------------------------------------------ balances
# Entitlement is stored (hr_leavebalance override) plus the type's quota; what is
# spent is computed from the approved requests. Nothing here writes a balance row,
# so the HR console and this portal can never double-count the same days.

def days_used(employee, leave_type_code, year, status):
    total = LeaveRequest.objects.filter(
        employee=employee,
        leave_type=leave_type_code,
        status=status,
        from_ymd__year=year,
    ).aggregate(total=Sum("days"))["total"]
    return Decimal(total or 0)


def balance_rows(employee, year=None):
    """Camel-case balance cards: entitlement, pending, available."""
    year = year or date.today().year
    types = LeaveType.objects.filter(tenant_id=employee.tenant_id, active=True)
    overrides = {
        row.leave_type_id: row
        for row in LeaveBalance.objects.filter(employee=employee, year=year)
    }
    rows = []
    for leave_type in types:
        override = overrides.get(leave_type.pk)
        entitled = (
            override.entitled_days if override is not None else leave_type.quota_days
        )
        adjustment = override.adjustment_days if override is not None else Decimal(0)
        entitled = Decimal(entitled or 0)
        adjustment = Decimal(adjustment or 0)
        used = days_used(employee, leave_type.code, year, "APPROVED")
        pending = days_used(employee, leave_type.code, year, "PENDING")
        granted = entitled + adjustment
        rows.append(
            {
                "leaveType": leave_type.code,
                "label": leave_type.label,
                "paid": leave_type.paid,
                "balanceDays": float(granted),
                "pendingDays": float(pending),
                "availableDays": float(granted - used - pending),
            }
        )
    return rows


def available_days(employee, leave_type_code, year=None):
    for row in balance_rows(employee, year):
        if row["leaveType"] == leave_type_code:
            return Decimal(str(row["availableDays"]))
    return None


# ------------------------------------------------------------------ leave rules

def assert_can_request_leave(employee):
    """Terminated staff cannot ask; nobody asks while already on approved leave."""
    if (employee.status or "").upper() == "TERMINATED":
        raise ValueError("Terminated employees cannot request leave.")
    today = date.today()
    active = LeaveRequest.objects.filter(
        employee=employee,
        status="APPROVED",
        from_ymd__lte=today,
        to_ymd__gte=today,
    ).first()
    if active is not None:
        raise ValueError(
            f"You are on leave ({active.from_ymd} → {active.to_ymd}) "
            "and cannot request another leave."
        )


def overlaps_existing_leave(employee, from_ymd, to_ymd):
    return LeaveRequest.objects.filter(
        employee=employee,
        status__in=("PENDING", "APPROVED"),
        from_ymd__lte=to_ymd,
        to_ymd__gte=from_ymd,
    ).exists()


# ------------------------------------------------------------------ chat blocks
# hr_chatblock is written by the Manager desk. A row with employee_b is a blocked
# pair (either direction); a row with employee_b null bars that employee from the
# Manager seat. The portal only reads them — it never lets an employee edit HR data.

def active_blocks(tenant_id):
    return list(
        ChatBlock.objects.filter(tenant_id=tenant_id, active=True).select_related(
            "employee_a", "employee_b"
        )
    )


def pair_blocked(blocks, employee_id_a, employee_id_b):
    a, b = int(employee_id_a), int(employee_id_b)
    for row in blocks:
        if row.employee_b_id is None:
            continue
        x, y = row.employee_a_id, row.employee_b_id
        if (x == a and y == b) or (x == b and y == a):
            return True
    return False


def manager_blocked(blocks, employee_id):
    e = int(employee_id)
    return any(
        row.employee_b_id is None and row.employee_a_id == e for row in blocks
    )


def assert_can_chat(blocks, me_id, peer_ids, with_manager):
    for peer in peer_ids:
        if pair_blocked(blocks, me_id, peer):
            raise ValueError("Chat with this coworker is blocked by management.")
    for i, first in enumerate(peer_ids):
        for second in peer_ids[i + 1 :]:
            if pair_blocked(blocks, first, second):
                raise ValueError("A chat block prevents this group.")
    if with_manager and manager_blocked(blocks, me_id):
        raise ValueError("Chat with Manager is blocked for you.")


# ------------------------------------------------------------------ approvals queue

def pending_for_leader(me):
    """Requests whose current step names this employee as the approver."""
    if (me.org_position or "").strip().lower() != LEADER_POSITION:
        return []
    rows = (
        LeaveRequest.objects.filter(
            tenant_id=me.tenant_id, status="PENDING"
        )
        .exclude(employee=me)
        .select_related("employee", "employee__department")
        .order_by("created_at")[:100]
    )
    out = []
    for row in rows:
        kind = step_kind_at(row.employee, row.current_step_index)
        if kind in LEADER_STEP_KINDS and can_act_on_step(row.employee, kind, me):
            out.append(row)
    return out
