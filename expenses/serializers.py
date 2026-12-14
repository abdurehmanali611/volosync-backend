from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from .models import Expense


class ExpenseSerializer(serializers.ModelSerializer):
    amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0.01")
    )
    reason = serializers.CharField(max_length=500)
    date = serializers.DateField(required=False)
    entered_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Expense
        fields = ["id", "amount", "reason", "date", "entered_by_name", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("The date cannot be in the future.")
        return value

    def get_entered_by_name(self, obj):
        if not obj.entered_by:
            return ""
        return obj.entered_by.get_full_name() or obj.entered_by.username
