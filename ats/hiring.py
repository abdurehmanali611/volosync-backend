"""Hiring desk plumbing: HR org lookup and the offer → hire handoff.

Hiring writes the same ``hr_employee`` row the VoloSync HR module and the
employee portal use, then seeds this year's leave balances from the tenant's
active leave quotas so the new starter opens the portal with an entitlement.
"""

import random
import re
from datetime import date
from decimal import Decimal

from django.db import transaction

from .errors import AtsError
from .models import (
    AtsDepartment,
    AtsTeam,
    HrEmployee,
    LeaveBalance,
    LeaveType,
)
from .session import require_manager_seat, role_of


def _slug_code(value, taken):
    base = re.sub(r"[^A-Z0-9]+", "-", (value or "").upper()).strip("-")[:36]
    base = base or "DEPT"
    code, index = base, 2
    while code in taken:
        code = f"{base}-{index}"[:40]
        index += 1
    return code


def _hr_department(tenant, text):
    """Find the tenant's department row, creating it on the first hire into it."""
    text = (text or "").strip()
    if not text:
        return None
    rows = AtsDepartment.objects.filter(tenant=tenant)
    found = rows.filter(code__iexact=text).first() or rows.filter(
        label__iexact=text
    ).first()
    if found:
        return found
    taken = set(rows.values_list("code", flat=True))
    return AtsDepartment.objects.create(
        tenant=tenant, code=_slug_code(text, taken), label=text
    )


def _hr_team(tenant, department, text):
    text = (text or "").strip()
    if not text:
        return None
    rows = AtsTeam.objects.filter(tenant=tenant)
    found = rows.filter(code__iexact=text).first() or rows.filter(
        label__iexact=text
    ).first()
    if found:
        return found
    taken = set(rows.values_list("code", flat=True))
    return AtsTeam.objects.create(
        tenant=tenant,
        department=department,
        code=_slug_code(text, taken),
        label=text,
    )


def _next_employee_no(tenant):
    count = HrEmployee.objects.filter(tenant=tenant).count()
    employee_no = f"EMP-{count + 1:04d}"
    while HrEmployee.objects.filter(tenant=tenant, employee_no=employee_no).exists():
        count += 1
        employee_no = f"EMP-{count + 1:04d}"
    return employee_no


def _new_portal_otp():
    return f"{random.randint(0, 999999):06d}"


def seed_leave_balances(tenant, employee, year=None, note="Seeded on hire from ATS"):
    """Give the new starter this year's entitlement for every active paid quota."""
    year = year or date.today().year
    existing = set(
        LeaveBalance.objects.filter(employee=employee, year=year).values_list(
            "leave_type_id", flat=True
        )
    )
    rows = [
        LeaveBalance(
            tenant=tenant,
            employee=employee,
            leave_type=leave_type,
            year=year,
            entitled_days=leave_type.quota_days,
            adjustment_days=Decimal("0"),
            note=note,
        )
        for leave_type in LeaveType.objects.filter(tenant=tenant, active=True, paid=True)
        if leave_type.pk not in existing
    ]
    if not rows:
        return 0
    LeaveBalance.objects.bulk_create(rows, ignore_conflicts=True)
    return len(rows)


@transaction.atomic
def hire_application(tenant, seat, application_id):
    """Offer → hire: create the roster row, its leave balances and a portal OTP."""
    require_manager_seat(seat)
    row = (
        tenant.applications.select_related("vacancy")
        .filter(pk=application_id)
        .first()
    )
    if row is None:
        raise AtsError("Application not found.", status=404)
    if row.employee_id:
        raise AtsError("This candidate is already on the HR roster.")
    if row.status not in ("offer", "offer_accepted"):
        raise AtsError("Send the candidate an offer before hiring.")
    if not row.full_name.strip():
        raise AtsError("Candidate name is required.")

    parts = row.full_name.strip().split()
    first_name, last_name = parts[0], " ".join(parts[1:])
    vacancy = row.vacancy
    department = _hr_department(tenant, vacancy.department)
    team = _hr_team(tenant, department, vacancy.team)
    portal_otp = _new_portal_otp()
    employee_no = _next_employee_no(tenant)

    employee = HrEmployee.objects.create(
        tenant=tenant,
        employee_no=employee_no,
        first_name=first_name[:120],
        last_name=last_name[:120],
        phone=(row.phone or "")[:40],
        email=(row.email or "")[:255],
        department=department,
        team=team,
        job_title=vacancy.title[:120],
        hired_on=date.today(),
        salary=vacancy.gross_salary_etb or 0,
        status="ACTIVE",
        portal_otp=portal_otp,
        must_change_otp=True,
        org_position="employee",
    )
    seed_leave_balances(tenant, employee)

    row.status = "hired"
    row.employee_id = employee.pk
    row.updated_by_role = role_of(seat)
    row.portal_otp_preview = portal_otp
    row.save(
        update_fields=[
            "status",
            "employee_id",
            "updated_by_role",
            "portal_otp_preview",
            "updated_at",
        ]
    )
    return {
        "employeeId": employee.pk,
        "employeeNo": employee_no,
        "portalOtpPreview": portal_otp,
    }
