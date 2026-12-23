"""ATS data models.

Vacancies and applications are owned here; everything the ATS shares with the
VoloSync HR module (unlock codes, departments, teams, roster, leave) is an
unmanaged mirror of the same MySQL table the HR service writes, so a candidate
hired in ATS is the same row the employee portal signs into.
"""

from django.db import models

from tenants.models import Tenant


# ATS reads/writes the HR org directly so a vacancy department, a hire and the
# HR roster all point at the same row. Every model below that mirrors an HR
# table is unmanaged: the VoloSync HR service owns that schema.
class AtsDepartment(models.Model):
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="tenant_id",
        related_name="ats_departments",
    )
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=120)
    leader = models.CharField(max_length=255, blank=True)

    class Meta:
        managed = False
        db_table = "hr_department"
        ordering = ["label"]
        unique_together = ("tenant", "code")

    def __str__(self):
        return self.label


class AtsTeam(models.Model):
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="tenant_id",
        related_name="ats_teams",
    )
    department = models.ForeignKey(
        AtsDepartment,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="department_id",
        related_name="teams",
        null=True,
        blank=True,
    )
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=120)
    leader = models.CharField(max_length=255, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "hr_team"
        ordering = ["label"]
        unique_together = ("tenant", "code")

    def __str__(self):
        return self.label


class HrEmployee(models.Model):
    """Unmanaged view of the HR roster row created when a candidate is hired."""

    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="tenant_id",
        related_name="+",
    )
    employee_no = models.CharField(max_length=40, blank=True)
    first_name = models.CharField(max_length=120)
    last_name = models.CharField(max_length=120, blank=True)
    sex = models.CharField(max_length=1, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.CharField(max_length=255, blank=True)
    department = models.ForeignKey(
        AtsDepartment,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="department_id",
        related_name="+",
        null=True,
        blank=True,
    )
    team = models.ForeignKey(
        AtsTeam,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="team_id",
        related_name="+",
        null=True,
        blank=True,
    )
    job_title = models.CharField(max_length=120, blank=True)
    hired_on = models.DateField(null=True, blank=True)
    salary = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, default="ACTIVE")
    portal_otp = models.CharField(max_length=10, blank=True)
    org_position = models.CharField(max_length=40, blank=True)
    must_change_otp = models.BooleanField(default=True)
    portal_first_login_at = models.DateTimeField(null=True, blank=True)
    profile_image_url = models.CharField(max_length=500, blank=True, default="")
    otp_reset_by = models.CharField(max_length=255, blank=True, default="")
    otp_reset_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_employee"
        ordering = ["first_name", "last_name"]

    def __str__(self):
        return f"{self.first_name} {self.last_name}".strip()


class AtsOtp(models.Model):
    """Unmanaged mirror of ``hr_atsotp`` — the hiring-desk unlock codes.

    The VoloSync HR module generates and rotates these codes (one live row per
    tenant and role), so the ATS portal authenticates against them instead of
    keeping its own copy of a plaintext code.
    """

    ROLE = (("HR", "HR"), ("MANAGER", "Manager"))
    STATUS = (("ACTIVE", "Active"), ("USED", "Used"), ("REVOKED", "Revoked"))

    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="tenant_id",
        related_name="ats_otps",
    )
    role = models.CharField(max_length=20, choices=ROLE, default="HR")
    code = models.CharField(max_length=12)
    status = models.CharField(max_length=20, choices=STATUS, default="ACTIVE")
    must_change_otp = models.BooleanField(default=True)
    generated_by = models.CharField(max_length=255, blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "hr_atsotp"
        ordering = ["role"]
        unique_together = ("tenant", "role")

    def __str__(self):
        return f"{self.tenant_id} ({self.role})"


class AtsOtpAudit(models.Model):
    """Unmanaged mirror of ``hr_atsotpaudit``: who touched which ATS code."""

    ACTIONS = (("CREATED", "Created"), ("RESET", "Reset"), ("DELETED", "Deleted"))

    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="tenant_id",
        related_name="ats_otp_audit",
    )
    role = models.CharField(max_length=20, choices=AtsOtp.ROLE, default="HR")
    code = models.CharField(max_length=12, blank=True)
    action = models.CharField(max_length=20, choices=ACTIONS, default="CREATED")
    actor = models.CharField(max_length=255, blank=True)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_atsotpaudit"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.role} {self.action} {self.created_at:%Y-%m-%d}"


class LeaveType(models.Model):
    """Unmanaged mirror of ``hr_leavetype`` — the per-tenant leave quotas."""

    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="tenant_id",
        related_name="ats_leave_types",
    )
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=80)
    paid = models.BooleanField(default=True)
    quota_days = models.DecimalField(max_digits=5, decimal_places=1, default=15)
    active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "hr_leavetype"
        ordering = ["label"]
        unique_together = ("tenant", "code")

    def __str__(self):
        return self.label


class LeaveBalance(models.Model):
    """Unmanaged mirror of ``hr_leavebalance`` — entitlement for one year.

    A hire seeds this from the tenant's active leave types so the employee
    portal opens with a balance instead of an empty ledger.
    """

    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="tenant_id",
        related_name="ats_leave_balances",
    )
    employee = models.ForeignKey(
        HrEmployee,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="employee_id",
        related_name="leave_balances",
    )
    leave_type = models.ForeignKey(
        LeaveType,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        db_column="leave_type_id",
        related_name="balances",
    )
    year = models.IntegerField()
    entitled_days = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    adjustment_days = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    note = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_leavebalance"
        ordering = ["-year", "leave_type__label"]
        unique_together = ("employee", "leave_type", "year")

    def __str__(self):
        return f"employee {self.employee_id} · {self.year}"


class AtsVacancy(models.Model):
    STATUS = (
        ("open", "Open"),
        ("closed", "Closed"),
        ("draft", "Draft"),
    )

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="vacancies")
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    department = models.CharField(max_length=120, blank=True)
    team = models.CharField(max_length=120, blank=True)
    gross_salary_etb = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    address_spec = models.CharField(max_length=255, blank=True)
    require_email = models.BooleanField(default=True)
    require_cv = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=STATUS, default="open")
    created_by_role = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class AtsApplication(models.Model):
    STATUS = (
        ("applied", "Applied"),
        ("screening", "Screening"),
        ("interview", "Interview"),
        ("offer", "Offer"),
        ("offer_accepted", "Offer accepted"),
        ("hired", "Hired"),
        ("rejected", "Rejected"),
        ("withdrawn", "Withdrawn"),
    )

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="applications"
    )
    vacancy = models.ForeignKey(
        AtsVacancy, on_delete=models.CASCADE, related_name="applications"
    )
    full_name = models.CharField(max_length=255)
    phone = models.CharField(max_length=40, blank=True)
    email = models.CharField(max_length=255, blank=True)
    cover_note = models.TextField(blank=True)
    years_experience = models.CharField(max_length=20, blank=True)
    education_level = models.CharField(max_length=60, blank=True)
    cv_secure_url = models.CharField(max_length=500, blank=True)
    cv_public_id = models.CharField(max_length=255, blank=True)
    cv_bytes = models.BigIntegerField(default=0)
    cv_format = models.CharField(max_length=20, blank=True)
    cv_original_filename = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="applied")
    updated_by_role = models.CharField(max_length=20, blank=True)
    employee_id = models.IntegerField(null=True, blank=True)
    portal_otp_preview = models.CharField(max_length=12, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.full_name} · {self.vacancy.title}"
