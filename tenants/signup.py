"""Self-signup helpers for the unified backend.

Pricing, platform sales agents, setup payments and crystal names live on
``tenants.models`` with the rest of the console schema. This module keeps the
quote/status helpers the signup views already call.
"""

from .models import (  # noqa: F401 — re-exported for existing signup imports
    CrystalName,
    CrystalNameProposal,
    PlatformSalesAgent,
    PricingPlan,
    SetupPayment,
)


def default_pricing_plan():
    """The plan fees are quoted from: default AND active."""
    return PricingPlan.objects.filter(is_default=True, active=True).first()


def _modules_from_plan_name(name) -> list | None:
    """Port of the console's modulesFromPlanName: Apex auto-names plans from
    their module mix ("Standard plan", "Basic plan", ...), so the name is
    the authoritative module encoding."""
    value = str(name or "").strip()
    if not value:
        return None
    if value == "Base package":
        return []
    if value == "Standard plan":
        return ["Inventory", "HR Module"]
    if value == "Basic plan":
        return ["Inventory", "Sales Role"]
    if value == "Complete plan":
        return ["Inventory", "HR Module", "Sales Role"]
    known = [
        part.strip()
        for part in value.split("+")
        if part.strip() in {"Inventory", "HR Module", "Sales Role"}
    ]
    return known or None


def _plan_modules(plan) -> list:
    """The module mix a catalog plan prices — the console encodes it in the
    plan name first, and falls back to which yearly fees are set."""
    named = _modules_from_plan_name(plan.name)
    if named is not None:
        return named
    mods = []
    if plan.inventory_yearly_fee > 0:
        mods.append("Inventory")
    if plan.hr_yearly_fee > 0:
        mods.append("HR Module")
    if plan.sales_role_yearly_fee > 0:
        mods.append("Sales Role")
    return mods


def quoted_fees(inventory: bool, hr: bool, sales: bool = False):
    """(setup_fee, yearly_fee, plan) for the checked module mix.

    The catalog plans are per-module-mix prices customized by Apex: an exact
    match on the checked modules wins (its setup and yearly fees are the
    price). Without an exact match, the first active plan prices the base and
    each checked module is added on top. Returns (None, None, None) when the
    catalog is empty.
    """
    plans = list(PricingPlan.objects.filter(active=True).order_by("id"))
    if not plans:
        return None, None, None
    wanted = {
        "Inventory" if inventory else None,
        "HR Module" if hr else None,
        "Sales Role" if sales else None,
    } - {None}
    exact = next(
        (p for p in plans if set(_plan_modules(p)) == wanted), None
    )
    if exact is not None:
        return exact.setup_fee, exact.yearly_base_fee, exact
    plan = next((p for p in plans if p.is_default), plans[0])
    yearly = plan.yearly_base_fee
    if inventory:
        yearly += plan.inventory_yearly_fee
    if hr:
        yearly += plan.hr_yearly_fee
    if sales:
        yearly += plan.sales_role_yearly_fee
    return plan.setup_fee, yearly, plan


def latest_setup_payment(tenant_id):
    """The queue row that decides the signup's standing.

    An APPROVED row wins (the console activated the tenant); then any PENDING
    row; otherwise the latest REJECTED row — whose note the signup screen
    shows.
    """
    rows = SetupPayment.objects.filter(tenant_id=tenant_id).order_by("-id")
    for candidate in rows:
        if candidate.status == "APPROVED":
            return candidate
    pending = rows.filter(status="PENDING").first()
    if pending:
        return pending
    return rows.first()


def signup_awaiting_approval(tenant_id) -> bool:
    """True when a self-signup is waiting on (or was rejected by) Apex.

    Only meaningful for a tenant with no active paid year and no trial — the
    console stamps the paid year at approval, so anything else means the
    signup still gates the login.
    """
    return latest_setup_payment(tenant_id) is not None
