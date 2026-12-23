from django.conf import settings
from django.db import models

from tenants.models import Tenant


class Profile(models.Model):
    ROLE_CHOICES = (
        ("STORE", "Store"),
        ("FINANCE", "Finance"),
        ("MANAGER", "Manager"),
        ("HR", "HR"),
        ("SALES", "Sales"),
        ("OWNER", "Owner"),
    )

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    tenant = models.ForeignKey(
        Tenant, null=True, blank=True, on_delete=models.CASCADE, related_name="staff"
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="STORE")
    phone = models.CharField(max_length=40, blank=True)
    must_change_password = models.BooleanField(default=False)
    # db_default keeps the shared table writable from the admin console,
    # whose ORM does not know about this volosync-only flag.
    access_password_used = models.BooleanField(default=False, db_default=False)
    # Apex console can switch one staff login off without touching the tenant.
    login_disabled = models.BooleanField(default=False)
    login_disabled_reason = models.CharField(max_length=255, blank=True)
    login_disabled_at = models.DateTimeField(null=True, blank=True)
    login_disabled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="staff_logins_disabled",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} ({self.role})"


def orphan_users():
    """Login users no staff account points at any more.

    Deleting a tenant (or a half-failed delete) removes the profile but leaves
    the User row behind, which keeps the username "taken" forever. Superusers,
    staff, and users that still carry a profile or a legacy sales-agent record
    are never orphans.
    """
    from django.contrib.auth import get_user_model

    return get_user_model().objects.filter(
        profile__isnull=True,
        sales_agent__isnull=True,
        is_superuser=False,
        is_staff=False,
    )


def create_profile(user, tenant, role, phone=""):
    """Insert a Profile row that also satisfies the console's extra columns.

    The shared ``user_profile`` table carries NOT NULL ``login_disabled*``
    columns (owned by the Apex console) that this model does not mirror and
    that have no database default, so ``Profile.objects.create`` fails with a
    500 on the hosted database. A raw INSERT fills them in when they exist.
    """
    from django.db import connection
    from django.utils import timezone

    table = Profile._meta.db_table
    with connection.cursor() as cursor:
        existing = {
            column.name
            for column in connection.introspection.get_table_description(cursor, table)
        }
        columns = {
            "user_id": user.pk,
            "tenant_id": getattr(tenant, "pk", tenant),
            "role": role,
            "phone": phone,
            "must_change_password": False,
            "access_password_used": False,
            "created_at": timezone.now(),
            "login_disabled": False,
            "login_disabled_reason": "",
        }
        columns = {name: value for name, value in columns.items() if name in existing}
        quoted = ", ".join(connection.ops.quote_name(name) for name in columns)
        marks = ", ".join(["%s"] * len(columns))
        cursor.execute(
            f"INSERT INTO {connection.ops.quote_name(table)} ({quoted}) VALUES ({marks})",
            list(columns.values()),
        )
    return Profile.objects.get(user=user)


class NoticeAck(models.Model):
    """Per-user read watermark for a synthesised bell notification.

    Queue notices are recomputed on every poll, so acknowledging stores the
    count that was read; the notice turns unread again once the queue grows.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notice_acks"
    )
    key = models.CharField(max_length=80)
    count = models.PositiveIntegerField(default=0)
    read_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="unique_notice_ack")
        ]

    def __str__(self):
        return f"{self.user_id} · {self.key} · {self.count}"


class LoginAttempt(models.Model):
    """R2 guardrail: an audit row for every login attempt, staff or agent."""

    KINDS = (("STAFF", "Staff"), ("AGENT", "Agent"))

    username = models.CharField(max_length=150)
    ip = models.CharField(max_length=45, blank=True)
    success = models.BooleanField(default=False)
    kind = models.CharField(max_length=10, choices=KINDS, default="STAFF")
    agent = models.ForeignKey(
        "sales.SalesAgent",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="login_attempts",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        verdict = "ok" if self.success else "failed"
        return f"{self.username} ({self.kind}) {verdict}"
