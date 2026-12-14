from decimal import Decimal

from rest_framework import serializers

from approvals.models import Approval

from .models import SalesAgent, SalesSettlement


class SalesAgentSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="full_name", read_only=True)
    assigned_count = serializers.SerializerMethodField()

    class Meta:
        model = SalesAgent
        fields = [
            "id",
            "name",
            "login_username",
            "first_name",
            "last_name",
            "phone",
            "sex",
            "years_experience",
            "is_active",
            "must_change_password",
            "assigned_count",
        ]

    def get_assigned_count(self, obj):
        # The list view annotates this so a team is one query, not one each.
        annotated = getattr(obj, "approved_assignments", None)
        if annotated is not None:
            return annotated
        return obj.assignments.filter(request__status="APPROVED").count()


class SalesSettlementSerializer(serializers.ModelSerializer):
    agent_name = serializers.CharField(source="assignment.sales_agent.full_name", read_only=True)
    agent_id = serializers.IntegerField(source="assignment.sales_agent_id", read_only=True)
    item_name = serializers.CharField(source="assignment.lot.item.name", read_only=True)
    category = serializers.CharField(source="assignment.lot.item.category", read_only=True)
    voucher_number = serializers.CharField(source="assignment.lot.voucher_number", read_only=True)
    lot = serializers.IntegerField(source="assignment.lot_id", read_only=True)
    unit_cost = serializers.DecimalField(
        source="assignment.lot.unit_cost", max_digits=18, decimal_places=2, read_only=True
    )
    vat_rate = serializers.DecimalField(
        source="assignment.lot.vat_rate", max_digits=5, decimal_places=2, read_only=True
    )
    assigned_quantity = serializers.DecimalField(
        source="assignment.quantity", max_digits=14, decimal_places=3, read_only=True
    )
    entered_by_name = serializers.SerializerMethodField()
    entered_at = serializers.DateTimeField(source="created_at", read_only=True)
    variance = serializers.SerializerMethodField()
    collected_amount = serializers.SerializerMethodField()
    unit_price = serializers.SerializerMethodField()
    finance_approval = serializers.SerializerMethodField()
    manager_approval = serializers.SerializerMethodField()

    class Meta:
        model = SalesSettlement
        fields = [
            "id",
            "assignment",
            "lot",
            "voucher_number",
            "item_name",
            "category",
            "agent_name",
            "agent_id",
            "assigned_quantity",
            "sold_quantity",
            "returned_quantity",
            "payment_method",
            "sales_amount",
            "expected_amount",
            "collected_amount",
            "unit_price",
            "variance",
            "penalty",
            "penalty_amount",
            "penalty_reason",
            "unit_cost",
            "vat_rate",
            "note",
            "status",
            "entered_by",
            "entered_by_name",
            "entered_at",
            "created_at",
            "finance_approval",
            "manager_approval",
        ]
        read_only_fields = [
            "returned_quantity",
            "expected_amount",
            "sales_amount",
            "status",
            "entered_by",
            "created_at",
        ]

    def get_entered_by_name(self, obj):
        if not obj.entered_by:
            return ""
        return obj.entered_by.get_full_name() or obj.entered_by.username

    def get_variance(self, obj):
        return str((obj.sales_amount - obj.expected_amount).quantize(Decimal("0.01")))

    def get_collected_amount(self, obj):
        """What the agent actually brought in: the expected gross less any penalty."""
        shortfall = obj.penalty_amount if obj.penalty else Decimal("0")
        collected = max(obj.expected_amount - shortfall, Decimal("0"))
        return str(collected.quantize(Decimal("0.01")))

    def get_unit_price(self, obj):
        assignment = obj.assignment
        price = assignment.unit_sales_at_assignment + assignment.changing_amount
        return str(price.quantize(Decimal("0.01")))

    def _approvals_for(self, obj):
        """Latest decision per (settlement, step), read once for a whole list.

        With ``many=True`` this one serializer renders every row, so asking per
        row would cost two queries (plus one per approver) for each of them.
        """
        cache = getattr(self, "_approval_cache", None)
        if cache is None or obj.pk not in cache[0]:
            rows = self.parent.instance if self.parent is not None else [obj]
            ids = {row.pk for row in rows}
            latest = {}
            for approval in (
                Approval.objects.filter(entity_type="SETTLEMENT", entity_id__in=ids)
                .select_related("actor")
                .order_by("-decided_at")
            ):
                latest.setdefault((approval.entity_id, approval.step), approval)
            cache = self._approval_cache = (ids, latest)
        return cache[1]

    def _approval_stamp(self, obj, step):
        row = self._approvals_for(obj).get((obj.pk, step))
        if not row:
            return None
        actor = row.actor
        return {
            "decision": row.decision,
            "decided_by": actor.get_full_name() or actor.username if actor else "",
            "decided_at": row.decided_at,
            "note": row.note,
        }

    def get_finance_approval(self, obj):
        return self._approval_stamp(obj, "FINANCE")

    def get_manager_approval(self, obj):
        return self._approval_stamp(obj, "MANAGER")
