from django.conf import settings
from django.db import models

from tenants.models import Tenant


class Expense(models.Model):
    """One spend Finance registered and may correct. The Manager only reads these."""

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="expenses"
    )
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    reason = models.CharField(max_length=500)
    #: The day the money was spent, which is what every report filters on.
    date = models.DateField()
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-created_at", "-id"]
        indexes = [models.Index(fields=["tenant", "date"])]

    def __str__(self):
        return f"{self.date} {self.amount} {self.reason[:40]}"
