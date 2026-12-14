from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from inventory.views import require_roles, tenant_of

from .models import Expense
from .serializers import ExpenseSerializer

MAX_BATCH = 100


def error(message, **extra):
    return Response(
        {"errors": {"message": message, **extra}},
        status=status.HTTP_400_BAD_REQUEST,
    )


class ExpenseListCreateView(APIView):
    """Finance registers expenses; Finance, Manager and Owner read them."""

    @require_roles("FINANCE", "MANAGER")
    def get(self, request):
        tenant = tenant_of(request.user)
        qs = Expense.objects.filter(tenant=tenant).select_related("entered_by")
        for param, lookup in (("from", "date__gte"), ("to", "date__lte")):
            raw = request.query_params.get(param)
            if not raw:
                continue
            try:
                day = parse_date(raw)
            except ValueError:
                day = None
            if day is None:
                return error(f"'{param}' must be a date like 2026-01-31.")
            qs = qs.filter(**{lookup: day})
        return Response({"data": ExpenseSerializer(qs, many=True).data})

    @require_roles("FINANCE")
    def post(self, request):
        """``{"expenses": [{amount, reason, date?}, …]}`` saved all or nothing."""
        tenant = tenant_of(request.user)
        if not tenant:
            return error("This account is not linked to a business.")
        lines = (
            request.data.get("expenses") if isinstance(request.data, dict) else None
        )
        if not isinstance(lines, list) or not lines:
            return error("Add at least one expense.")
        if len(lines) > MAX_BATCH:
            return error(f"Save at most {MAX_BATCH} expenses at a time.")

        serializers = [ExpenseSerializer(data=line) for line in lines]
        for index, serializer in enumerate(serializers, start=1):
            if not serializer.is_valid():
                field, messages = next(iter(serializer.errors.items()))
                detail = messages[0] if isinstance(messages, list) else messages
                return error(f"Expense {index}, {field}: {detail}", line=index)

        today = timezone.localdate()
        with transaction.atomic():
            created = [
                serializer.save(
                    tenant=tenant,
                    entered_by=request.user,
                    date=serializer.validated_data.get("date") or today,
                )
                for serializer in serializers
            ]
        return Response(
            {"data": ExpenseSerializer(created, many=True).data},
            status=status.HTTP_201_CREATED,
        )


def not_found():
    return Response(
        {"errors": {"message": "That expense no longer exists."}},
        status=status.HTTP_404_NOT_FOUND,
    )


class ExpenseDetailView(APIView):
    """Finance corrects or removes a mistake; nobody else can write."""

    @require_roles("FINANCE")
    def patch(self, request, pk):
        expense = Expense.objects.filter(tenant=tenant_of(request.user), pk=pk).first()
        if not expense:
            return not_found()
        serializer = ExpenseSerializer(expense, data=request.data, partial=True)
        if not serializer.is_valid():
            field, messages = next(iter(serializer.errors.items()))
            detail = messages[0] if isinstance(messages, list) else messages
            return error(f"{field}: {detail}")
        serializer.save()
        return Response({"data": serializer.data})

    @require_roles("FINANCE")
    def delete(self, request, pk):
        deleted, _ = Expense.objects.filter(
            tenant=tenant_of(request.user), pk=pk
        ).delete()
        if not deleted:
            return not_found()
        return Response(status=status.HTTP_204_NO_CONTENT)
