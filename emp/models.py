"""Employee portal models.

The portal is a read/write window onto the HR module that lives in the
VoloSync backend. Every model here is unmanaged and points at the shared
``hr_*`` tables, so a person hired in ATS, rostered in HR and signed in here
is the same row.
"""

from django.db import models

from tenants.models import Tenant


class Department(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=120)
    leader = models.CharField(max_length=255, blank=True)

    class Meta:
        managed = False
        db_table = "hr_department"


class ShiftTemplate(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    weekdays = models.JSONField(default=list, blank=True)
    note = models.CharField(max_length=255, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "hr_shifttemplate"


class Employee(models.Model):
    STATUS = (
        ("ACTIVE", "Active"),
        ("ON_LEAVE", "On leave"),
        ("TERMINATED", "Terminated"),
    )

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    employee_no = models.CharField(max_length=40, blank=True)
    first_name = models.CharField(max_length=120)
    last_name = models.CharField(max_length=120, blank=True)
    sex = models.CharField(max_length=1, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.CharField(max_length=255, blank=True)
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.DO_NOTHING,
        related_name="+", db_constraint=False,
    )
    job_title = models.CharField(max_length=120, blank=True)
    hired_on = models.DateField(null=True, blank=True)
    salary = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=STATUS, default="ACTIVE")
    portal_otp = models.CharField(max_length=10, blank=True)
    shift = models.ForeignKey(
        ShiftTemplate, null=True, blank=True, on_delete=models.DO_NOTHING,
        related_name="+", db_constraint=False,
    )
    team_id = models.IntegerField(null=True, blank=True)
    org_position = models.CharField(max_length=40, blank=True)
    must_change_otp = models.BooleanField(default=True)
    portal_first_login_at = models.DateTimeField(null=True, blank=True)
    profile_image_url = models.URLField(blank=True)
    otp_reset_by = models.CharField(max_length=255, blank=True, default="")
    otp_reset_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_employee"
        ordering = ["first_name", "last_name"]

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def __str__(self):
        return self.full_name


class LeaveType(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=80)
    paid = models.BooleanField(default=True)
    quota_days = models.DecimalField(max_digits=5, decimal_places=1, default=15)
    active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "hr_leavetype"
        ordering = ["label"]


class LeaveRequest(models.Model):
    STATUS = (
        ("PENDING", "Pending"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    )

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="leave_requests"
    )
    leave_type = models.CharField(max_length=40)
    from_ymd = models.DateField()
    to_ymd = models.DateField()
    days = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="PENDING")
    current_step_index = models.IntegerField(default=0)
    decided_by = models.CharField(max_length=255, blank=True)
    decision_note = models.TextField(blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_leaverequest"
        ordering = ["-created_at"]


class LeaveBalance(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="leave_balances"
    )
    leave_type = models.ForeignKey(
        LeaveType, on_delete=models.CASCADE, related_name="+"
    )
    year = models.IntegerField()
    entitled_days = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    adjustment_days = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    note = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_leavebalance"
        unique_together = ("employee", "leave_type", "year")


class HrWorkflow(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    request_type = models.CharField(max_length=40)
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.DO_NOTHING,
        related_name="+", db_constraint=False,
    )
    require_team_leader_first = models.BooleanField(default=False)
    steps = models.JSONField(default=list, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "hr_hrworkflow"
        ordering = ["request_type"]


class Attendance(models.Model):
    STATUS = (
        ("PRESENT", "Present"),
        ("LATE", "Late"),
        ("ABSENT", "Absent"),
        ("HALF_DAY", "Half day"),
        ("ON_LEAVE", "On leave"),
    )

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="attendance"
    )
    day = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS, default="PRESENT")
    check_in = models.TimeField(null=True, blank=True)
    check_out = models.TimeField(null=True, blank=True)
    shift = models.ForeignKey(
        ShiftTemplate, null=True, blank=True, on_delete=models.DO_NOTHING,
        related_name="+", db_constraint=False,
    )
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        managed = False
        db_table = "hr_attendance"
        ordering = ["-day"]
        unique_together = ("employee", "day")


class IncidentType(models.Model):
    """Managed incident kind; supplies the percent-of-salary pay impact."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=80)
    deduct = models.BooleanField(default=False)
    percent_of_salary = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    attendance_link = models.CharField(max_length=20, default="NONE")
    active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "hr_incidenttype"
        ordering = ["label"]


class Incident(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    employee = models.ForeignKey(
        Employee, null=True, blank=True, on_delete=models.CASCADE,
        related_name="incidents",
    )
    kind = models.CharField(max_length=60, default="Conduct")
    title = models.CharField(max_length=255)
    detail = models.TextField(blank=True)
    occurred_ymd = models.DateField()
    salary_deduct = models.BooleanField(default=False)
    amount_etb = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, default="OPEN")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_incident"
        ordering = ["-occurred_ymd"]


class PayrollPeriod(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    period_key = models.CharField(max_length=20)
    month_name = models.CharField(max_length=40, blank=True)
    from_ymd = models.DateField()
    to_ymd = models.DateField()
    status = models.CharField(max_length=20, default="OPEN")
    created_by = models.CharField(max_length=255, blank=True, default="")
    decided_by = models.CharField(max_length=255, blank=True, default="")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True, default="")
    closed_by = models.CharField(max_length=255, blank=True, default="")
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_payrollperiod"
        ordering = ["-from_ymd", "-id"]


class PayrollEntry(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    payroll_period = models.ForeignKey(
        PayrollPeriod, on_delete=models.CASCADE, related_name="payslips"
    )
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="payslips"
    )
    gross = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    deductions = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    net = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, default="UNPAID")
    hr_marked_paid_at = models.DateTimeField(null=True, blank=True)
    hr_marked_paid_by = models.CharField(max_length=255, blank=True, default="")
    manager_approved_at = models.DateTimeField(null=True, blank=True)
    manager_approved_by = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_payrollentry"
        ordering = ["-created_at"]


class Notification(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="notifications"
    )
    kind = models.CharField(max_length=40, default="INFO")
    title = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    href = models.CharField(max_length=255, blank=True)
    action_status = models.CharField(max_length=40, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_hrnotification"
        ordering = ["-created_at"]


class ChatThread(models.Model):
    KINDS = (("DIRECT", "Direct"), ("GROUP", "Group"), ("MANAGER", "Manager"))

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=255, blank=True)
    kind = models.CharField(max_length=20, choices=KINDS, default="DIRECT")
    created_by_employee = models.ForeignKey(
        Employee, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+",
    )
    created_by_role = models.CharField(max_length=20, blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_chatthread"
        ordering = ["-last_message_at", "-created_at"]


class ChatMember(models.Model):
    thread = models.ForeignKey(
        ChatThread, on_delete=models.CASCADE, related_name="members"
    )
    employee = models.ForeignKey(
        Employee, null=True, blank=True, on_delete=models.CASCADE,
        related_name="chat_memberships",
    )
    is_manager = models.BooleanField(default=False)
    member_key = models.CharField(max_length=80, blank=True)
    employee_name = models.CharField(max_length=255, blank=True)
    joined_at = models.DateTimeField(auto_now_add=True)
    last_read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "hr_chatmember"
        ordering = ["joined_at"]


class ChatMessage(models.Model):
    thread = models.ForeignKey(
        ChatThread, on_delete=models.CASCADE, related_name="messages"
    )
    sender = models.ForeignKey(
        Employee, null=True, blank=True, on_delete=models.CASCADE,
        related_name="sent_messages",
    )
    sender_is_manager = models.BooleanField(default=False)
    sender_name = models.CharField(max_length=255, blank=True)
    body = models.TextField(blank=True)
    image_url = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_chatmessage"
        ordering = ["created_at"]


class ChatBlock(models.Model):
    """A blocked conversation pair, written by the HR console.

    ``employee_b`` null means that employee may not reach the Manager seat.
    """

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    employee_a = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="chat_blocks_started"
    )
    employee_b = models.ForeignKey(
        Employee, null=True, blank=True, on_delete=models.CASCADE,
        related_name="chat_blocks_received",
    )
    note = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    created_by = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_chatblock"
        ordering = ["-created_at"]
