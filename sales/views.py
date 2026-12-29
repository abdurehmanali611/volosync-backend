from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Case, Count, IntegerField, Q, Sum, Value, When
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from approvals.services import decide
from config.dates import day_start, day_end
from inventory.views import require_roles, role_of, tenant_of

from .models import SalesAgent, SalesSettlement
from .serializers import SalesAgentSerializer, SalesSettlementSerializer


def sales_role_disabled(request):
    """True when the SALES role is switched off for this tenant (spec §5.4)."""
    if role_of(request.user) != "SALES":
        return False
    tenant = tenant_of(request.user)
    return not (tenant and tenant.sales_role_enabled)


def sales_disabled_response():
    return Response(
        {"errors": {"message": "Sales role is disabled for this tenant."}},
        status=status.HTTP_403_FORBIDDEN,
    )


def sales_access_profile(tenant):
    """The Sales login created in Access, if the tenant has one."""
    from user.models import Profile

    return (
        Profile.objects.filter(tenant=tenant, role="SALES")
        .select_related("user")
        .first()
    )


PENALTY_MESSAGES = {
    "penalty_amount": "A penalty needs an amount greater than zero.",
    "penalty_reason": "A penalty needs a reason.",
    "penalty_over": "A penalty cannot be more than what this sale should have brought in.",
}


def is_penalty_on(value):
    return value is True or str(value).lower() in {"1", "true", "yes", "on"}


def penalty_error(field):
    """Field-keyed envelope that also carries a message the portal can toast."""
    return Response(
        {"errors": {"message": PENALTY_MESSAGES[field], field: PENALTY_MESSAGES[field]}},
        status=status.HTTP_400_BAD_REQUEST,
    )


def read_penalty(data):
    """Finance's penalty verdict: the amount and the reason are a required pair.

    Returns ``(error_response, on, amount, reason)``; ``error_response`` is a
    ready 400 envelope whenever the verdict is unusable.
    """
    if not is_penalty_on(data.get("penalty")):
        return None, False, Decimal("0"), ""
    reason = str(data.get("penalty_reason") or "").strip()
    raw = str(data.get("penalty_amount") or "").strip().replace(",", "")
    try:
        amount = Decimal(raw).quantize(Decimal("0.01"))
    except Exception:
        return penalty_error("penalty_amount"), False, Decimal("0"), ""
    if amount <= 0:
        return penalty_error("penalty_amount"), False, Decimal("0"), ""
    if not reason:
        return penalty_error("penalty_reason"), False, Decimal("0"), ""
    return None, True, amount, reason


def visible_agent_ids(user):
    """Agent rows the caller acts on; ``None`` means every agent in the tenant.

    An agent signing in with their own credentials settles only their own stock.
    The tenant's shared Access Sales account has no agent row of its own, so it
    keeps overseeing the whole team.
    """
    own = SalesAgent.objects.filter(user=user).values_list("id", flat=True).first()
    return [own] if own else None


class SalesAgentListCreateView(APIView):
    def get(self, request):
        tenant = tenant_of(request.user)
        agents = (
            SalesAgent.objects.filter(tenant=tenant)
            .annotate(
                approved_assignments=Count(
                    "assignments", filter=Q(assignments__request__status="APPROVED")
                )
            )
            # Grouped queries drop Meta.ordering, so it is restated here.
            .order_by("first_name", "last_name")
        )
        access_profile = sales_access_profile(tenant)
        return Response(
            {
                "data": SalesAgentSerializer(agents, many=True).data,
                "sales_username": access_profile.user.username if access_profile else "",
            }
        )

    @require_roles("MANAGER")
    def post(self, request):
        tenant = tenant_of(request.user)
        if not tenant:
            return Response(
                {"errors": {"message": "This account is not linked to a business."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = request.data
        if not str(data.get("first_name", "")).strip():
            return Response(
                {"errors": {"message": "First name is required."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Agents are plain records: they take no credentials. When the tenant
        # has the Sales portal, they sit under its shared Sales login; without
        # it they are still valid for stock-outs and Finance sales approval.
        access_profile = (
            sales_access_profile(tenant) if tenant.sales_role_enabled else None
        )
        agent = SalesAgent.objects.create(
            tenant=tenant,
            login_username=access_profile.user.username if access_profile else "",
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name", ""),
            phone=data.get("phone", ""),
            sex=data.get("sex", ""),
            years_experience=data.get("years_experience", 0) or 0,
        )
        return Response(
            {"data": SalesAgentSerializer(agent).data},
            status=201,
        )


class SalesAgentDetailView(APIView):
    """The manager corrects or removes one agent of their own tenant."""

    def _agent(self, request, pk):
        tenant = tenant_of(request.user)
        if not tenant:
            return None
        return SalesAgent.objects.filter(tenant=tenant, pk=pk).first()

    @require_roles("MANAGER")
    def patch(self, request, pk):
        agent = self._agent(request, pk)
        if agent is None:
            return _agent_error("That agent no longer exists.", 404)
        data = request.data
        changed = []
        for field, label, limit in (
            ("first_name", "First name", 80),
            ("last_name", "Last name", 80),
            ("phone", "Phone number", 40),
        ):
            if field not in data:
                continue
            value = str(data.get(field) or "").strip()
            if field == "first_name" and not value:
                return _agent_error("First name is required.")
            if len(value) > limit:
                return _agent_error(f"{label} is longer than {limit} characters.")
            setattr(agent, field, value)
            changed.append(field)
        if "sex" in data:
            sex = str(data.get("sex") or "")
            if sex not in ("", "M", "F"):
                return _agent_error("Gender must be male or female.")
            agent.sex = sex
            changed.append("sex")
        if "years_experience" in data:
            try:
                years = int(data.get("years_experience") or 0)
            except (TypeError, ValueError):
                return _agent_error("Years of experience must be a whole number.")
            if not 0 <= years <= 80:
                return _agent_error("Years of experience must be between 0 and 80.")
            agent.years_experience = years
            changed.append("years_experience")
        if changed:
            agent.save(update_fields=changed)
        return Response({"data": SalesAgentSerializer(agent).data})

    @require_roles("MANAGER")
    def delete(self, request, pk):
        agent = self._agent(request, pk)
        if agent is None:
            return _agent_error("That agent no longer exists.", 404)
        # Stock still out with the agent has no one to settle it once they are
        # gone, so it has to be settled (or rejected) first.
        open_stock = (
            agent.assignments.filter(settlement__isnull=True)
            .exclude(request__status="REJECTED")
            .count()
        )
        if open_stock:
            noun = "assignment" if open_stock == 1 else "assignments"
            return _agent_error(
                f"{agent.full_name} still has {open_stock} unsettled stock {noun}. "
                "Settle or reject them before deleting."
            )
        with transaction.atomic():
            login = agent.user
            agent.delete()
            # A legacy agent's own login goes too, unless it is also staff.
            if login and not hasattr(login, "profile"):
                login.delete()
        return Response({"data": {"id": pk, "deleted": True}})


def _agent_error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"errors": {"message": message}}, status=code)


class SalesAgentLoginView(APIView):
    """Legacy agents only: shared username + the agent's own password."""

    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "")
        password = request.data.get("password", "")
        candidates = SalesAgent.objects.filter(
            login_username__iexact=username, is_active=True
        ).select_related("user")
        for agent in candidates:
            if agent.user and agent.user.check_password(password):
                refresh = RefreshToken.for_user(agent.user)
                return Response(
                    {
                        "data": {
                            "access": str(refresh.access_token),
                            "refresh": str(refresh),
                            "user": {
                                "id": agent.user_id,
                                "name": agent.full_name,
                                "role": "SALES",
                                "tenant": agent.tenant.name,
                                "must_change_password": agent.must_change_password,
                            },
                        }
                    }
                )
        return Response(
            {"errors": {"message": "Invalid credentials."}},
            status=status.HTTP_401_UNAUTHORIZED,
        )


class SalesAgentChangePasswordView(APIView):
    """First sign-in gate: each agent replaces the password the manager issued."""

    def post(self, request):
        agent = SalesAgent.objects.filter(user=request.user).first()
        if agent is None:
            return Response(
                {"errors": {"message": "Only sales agents can change this password."}},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not agent.tenant.sales_role_enabled:
            return sales_disabled_response()
        current = request.data.get("current_password", "")
        new = request.data.get("new_password", "")
        confirm = request.data.get("confirm_password", new)
        if not agent.user.check_password(current):
            return Response(
                {"errors": {"message": "Current password is not correct."}}, status=400
            )
        if len(new) < 6:
            return Response(
                {"errors": {"message": "Use at least 6 characters."}}, status=400
            )
        if new != confirm:
            return Response(
                {"errors": {"message": "The two new passwords do not match."}}, status=400
            )
        if agent.user.check_password(new):
            return Response(
                {"errors": {"message": "Pick a password you have not used before."}},
                status=400,
            )
        agent.user.set_password(new)
        agent.user.save(update_fields=["password"])
        agent.must_change_password = False
        agent.save(update_fields=["must_change_password"])
        return Response({"data": {"message": "Password changed."}})


class SalesAgentMeView(APIView):
    """Return the SalesAgent record for the currently authenticated agent."""

    def get(self, request):
        if sales_role_disabled(request):
            return sales_disabled_response()
        agent = SalesAgent.objects.filter(user=request.user).first()
        if agent is None:
            return Response(
                {"errors": {"message": "No sales agent found for this session."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response({"data": SalesAgentSerializer(agent).data})


def ranking_period_start(period):
    """Ranking windows in Africa/Addis_Ababa (settings TIME_ZONE).

    weekly   = last 7 days (rolling)
    monthly  = current calendar month
    quarterly= last 3 months (rolling — no calendar-quarter split in v1)
    halfyear = last 6 months (rolling)
    yearly   = current calendar year
    alltime  = no window
    """
    today = timezone.localdate()
    if period == "weekly":
        day = today - timedelta(days=6)
    elif period == "monthly":
        day = today.replace(day=1)
    elif period == "quarterly":
        day = today - timedelta(days=90)
    elif period == "halfyear":
        day = today - timedelta(days=182)
    elif period == "yearly":
        day = today.replace(month=1, day=1)
    else:
        return None
    return timezone.make_aware(datetime.combine(day, time.min))


class SalesAgentRankingView(APIView):
    @require_roles("MANAGER", "FINANCE", "OWNER")
    def get(self, request):
        tenant = tenant_of(request.user)
        qs = SalesSettlement.objects.filter(tenant=tenant, status="APPROVED")
        since = ranking_period_start(request.query_params.get("period", "alltime"))
        if since:
            qs = qs.filter(created_at__gte=since)
        # An explicit window (the reporting period strip) overrides the preset.
        date_from = request.query_params.get("from")
        if date_from:
            qs = qs.filter(created_at__gte=day_start(date_from))
        date_to = request.query_params.get("to")
        if date_to:
            qs = qs.filter(created_at__lte=day_end(date_to))
        rows = (
            qs.values("assignment__sales_agent_id")
            .annotate(
                revenue=Sum("sales_amount"),
                units=Sum("sold_quantity"),
                returned=Sum("returned_quantity"),
                penalties=Sum(
                    Case(
                        When(penalty=True, then=Value(1)),
                        default=Value(0),
                        output_field=IntegerField(),
                    )
                ),
                penalty_amount=Sum("penalty_amount"),
            )
        )
        # Finance writes the reason on every penalty; the panel lists them.
        reasons = {}
        penalised = qs.filter(penalty=True).exclude(penalty_reason="").select_related(
            "assignment__sales_agent", "assignment__lot__item"
        )
        for row in penalised:
            reasons.setdefault(row.assignment.sales_agent_id, []).append(
                {
                    "amount": str(row.penalty_amount.quantize(Decimal("0.01"))),
                    "reason": row.penalty_reason,
                    "item": row.assignment.lot.item.name,
                    "voucher": row.assignment.lot.voucher_number,
                    "at": row.created_at,
                }
            )
        stats = {row["assignment__sales_agent_id"]: row for row in rows}
        data = []
        for agent in SalesAgent.objects.filter(tenant=tenant, is_active=True):
            row = stats.get(agent.id, {})
            revenue = (row.get("revenue") or Decimal("0")).quantize(Decimal("0.01"))
            units = row.get("units") or Decimal("0")
            returned = row.get("returned") or Decimal("0")
            penalties = row.get("penalties") or 0
            penalty_amount = (row.get("penalty_amount") or Decimal("0")).quantize(
                Decimal("0.01")
            )
            data.append(
                {
                    "agent_id": agent.id,
                    "name": agent.full_name,
                    "revenue": str(revenue),
                    "units_sold": str(units),
                    "returned_quantity": str(returned),
                    "penalty_count": penalties,
                    "penalty_amount": str(penalty_amount),
                    "has_penalty": penalties > 0,
                    "penalty_reasons": reasons.get(agent.id, []),
                }
            )
        # Standing is decided by revenue first, then units sold, then penalty amount (less is better).
        data.sort(
            key=lambda row: (
                -Decimal(row["revenue"]),
                -Decimal(row["units_sold"]),
                Decimal(row["penalty_amount"]),
            )
        )
        # Competition ranking: identical scores share a rank and the next
        # distinct score skips the tied places (1, 1, 3 / 1, 1, 1, 4).
        previous_key = None
        previous_rank = 0
        for index, row in enumerate(data, start=1):
            key = (row["revenue"], row["units_sold"], row["penalty_amount"])
            if key != previous_key:
                previous_rank = index
                previous_key = key
            row["rank"] = previous_rank
        return Response({"data": data})


class SettlementListCreateView(APIView):
    def get(self, request):
        if sales_role_disabled(request):
            return sales_disabled_response()
        tenant = tenant_of(request.user)
        qs = SalesSettlement.objects.filter(tenant=tenant).select_related(
            "assignment__sales_agent", "assignment__lot__item", "entered_by"
        )
        # An agent login sees its own settlements; everyone else in the tenant
        # (Finance, Manager, the shared Sales oversight login) sees the team's.
        agent_ids = visible_agent_ids(request.user)
        if agent_ids:
            qs = qs.filter(assignment__sales_agent_id__in=agent_ids)
        if request.query_params.get("queue") == "1":
            wanted = {"FINANCE": "PENDING_FINANCE", "MANAGER": "PENDING_MANAGER"}.get(
                role_of(request.user)
            )
            qs = qs.filter(status=wanted) if wanted else qs.none()
        date_from = request.query_params.get("from")
        if date_from:
            qs = qs.filter(created_at__gte=date_from)
        date_to = request.query_params.get("to")
        if date_to:
            qs = qs.filter(created_at__lte=day_end(date_to))
        agent_id = request.query_params.get("agent_id")
        if agent_id:
            qs = qs.filter(assignment__sales_agent_id=agent_id)
        item_id = request.query_params.get("item_id")
        if item_id:
            qs = qs.filter(assignment__lot_id=item_id)
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        method = request.query_params.get("payment_method")
        if method:
            qs = qs.filter(payment_method__iexact=method)
        return Response({"data": SalesSettlementSerializer(qs, many=True).data})

    @require_roles("FINANCE", "SALES")
    def post(self, request):
        if sales_role_disabled(request):
            return sales_disabled_response()
        tenant = tenant_of(request.user)
        serializer = SalesSettlementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = serializer.validated_data["assignment"]
        if assignment.request.tenant_id != tenant.id:
            return Response({"errors": {"message": "Not found."}}, status=404)
        # An agent settles their own handovers only — never a colleague's.
        agent_ids = visible_agent_ids(request.user)
        if agent_ids and assignment.sales_agent_id not in agent_ids:
            return Response(
                {"errors": {"assignment": "This stock is not assigned to you."}},
                status=status.HTTP_403_FORBIDDEN,
            )
        if assignment.request.status != "APPROVED":
            return Response(
                {"errors": {"assignment": "This assignment is not approved yet."}},
                status=400,
            )
        if hasattr(assignment, "settlement"):
            return Response(
                {"errors": {"assignment": "This assignment is already settled."}},
                status=400,
            )
        unit_price = assignment.unit_sales_at_assignment + assignment.changing_amount
        sold = serializer.validated_data["sold_quantity"]
        if sold > assignment.quantity:
            return Response(
                {"errors": {"sold_quantity": "Cannot sell more than the assigned quantity."}},
                status=400,
            )
        role = role_of(request.user)
        expected = (unit_price * sold).quantize(Decimal("0.01"))
        returned = assignment.quantity - sold
        # A penalty is the cash the agent failed to bring, so it is capped by the
        # expected revenue the sold units should have produced.
        penalty_on, penalty_amount, penalty_reason = False, Decimal("0"), ""
        if role != "SALES":
            error, penalty_on, penalty_amount, penalty_reason = read_penalty(request.data)
            if error:
                return error
            if penalty_on and penalty_amount > expected:
                return penalty_error("penalty_over")
        settlement = serializer.save(
            tenant=tenant,
            returned_quantity=returned,
            sales_amount=expected,
            expected_amount=expected,
            # A penalty is Finance's verdict; an agent raising the request never sets one.
            penalty=penalty_on,
            penalty_amount=penalty_amount,
            penalty_reason=penalty_reason,
            entered_by=request.user,
            status="PENDING_FINANCE" if role == "SALES" else "PENDING_MANAGER",
        )
        return Response({"data": SalesSettlementSerializer(settlement).data}, status=201)


class SettlementDecisionView(APIView):
    def post(self, request, pk):
        tenant = tenant_of(request.user)
        settlement = SalesSettlement.objects.filter(tenant=tenant, pk=pk).first()
        if not settlement:
            return Response({"errors": {"message": "Not found."}}, status=404)
        # The agent's penalty tick is a declaration; Finance owns the verdict.
        # A penalty is the slice of expected revenue the agent never brought in.
        if "penalty" in request.data and settlement.status == "PENDING_FINANCE":
            error, penalty_on, penalty_amount, penalty_reason = read_penalty(request.data)
            if error:
                return error
            if penalty_on and penalty_amount > settlement.expected_amount:
                return penalty_error("penalty_over")
            settlement.penalty = penalty_on
            settlement.penalty_amount = penalty_amount
            settlement.penalty_reason = penalty_reason
            settlement.save(
                update_fields=["penalty", "penalty_amount", "penalty_reason"]
            )
        decide(
            settlement,
            request.user,
            request.data.get("decision"),
            request.data.get("note", ""),
        )
        return Response({"data": SalesSettlementSerializer(settlement).data})


class OpenAssignmentListView(APIView):
    """Everything the Sales-approval form needs: items with unsettled stock and
    the agents those items are assigned to."""

    def get(self, request):
        from inventory.models import StockAssignment

        if sales_role_disabled(request):
            return sales_disabled_response()
        tenant = tenant_of(request.user)
        rows = (
            StockAssignment.objects.filter(
                request__tenant=tenant,
                request__status="APPROVED",
                settlement__isnull=True,
            )
            .select_related("lot__item", "sales_agent", "request")
            .order_by("lot__item__name")
        )
        # An agent login only ever sees its own stock.
        agent_ids = visible_agent_ids(request.user)
        if agent_ids:
            rows = rows.filter(sales_agent_id__in=agent_ids)
        item_param = request.query_params.get("item")

        items, seen = [], set()
        for row in rows:
            if row.lot_id in seen:
                continue
            seen.add(row.lot_id)
            siblings = [r for r in rows if r.lot_id == row.lot_id]
            items.append(
                {
                    "lot": row.lot_id,
                    "item_name": row.lot.item.name,
                    "voucher_number": row.lot.voucher_number,
                    "unit_price": str(
                        (row.unit_sales_at_assignment + row.changing_amount).quantize(
                            Decimal("0.01")
                        )
                    ),
                    "assigned_quantity": str(
                        sum((r.quantity for r in siblings), Decimal("0"))
                    ),
                    "agents": sorted(
                        {
                            r.sales_agent_id
                            for r in siblings
                            if r.sales_agent_id is not None
                        }
                    ),
                }
            )

        scoped = rows.filter(lot_id=item_param) if item_param else rows
        assignments = [
            {
                "assignment": row.pk,
                "lot": row.lot_id,
                "item_name": row.lot.item.name,
                "voucher_number": row.lot.voucher_number,
                "agent": row.sales_agent_id,
                "agent_name": (
                    f"{row.sales_agent.first_name} {row.sales_agent.last_name}".strip()
                    if row.sales_agent
                    else ""
                ),
                "assigned_quantity": str(row.quantity),
                "unit_price": str(
                    (row.unit_sales_at_assignment + row.changing_amount).quantize(
                        Decimal("0.01")
                    )
                ),
                "expected_amount": str(
                    (
                        (row.unit_sales_at_assignment + row.changing_amount)
                        * row.quantity
                    ).quantize(Decimal("0.01"))
                ),
                "date": row.request.date,
            }
            for row in scoped
        ]
        return Response({"data": {"items": items, "assignments": assignments}})
