"""Crystal names: the approved item-name list stores pick from.

Stores propose names they typed that are not on the list (rows written by the
tenant app); Apex either approves one as new or merges it into an existing
crystal name, which renames it everywhere it is used.
"""

from django.db import transaction
from django.db.models import Q
from rest_framework.response import Response
from rest_framework.views import APIView

from inventory.models import Item, RegistrationLine
from user.platform import require_platform_admin

from .models import CrystalName, CrystalNameProposal
from .platform_views import log


def _error(message, status=400):
    return Response({"errors": {"message": message}}, status=status)


def _name_of(request):
    return " ".join(str(request.data.get("name") or "").split())


def _name_row(row):
    return {"id": row.pk, "name": row.name, "created_at": row.created_at}


def _proposal_row(row):
    return {
        "id": row.pk,
        "name": row.name,
        "tenant_name": row.tenant_name,
        "times_used": row.times_used,
        "created_at": row.created_at,
    }


def _taken(name, exclude_pk=None):
    rows = CrystalName.objects.filter(name__iexact=name)
    if exclude_pk:
        rows = rows.exclude(pk=exclude_pk)
    return rows.exists()


class CrystalNameListCreateView(APIView):
    @require_platform_admin
    def get(self, request):
        rows = CrystalName.objects.all()
        return Response({"data": [_name_row(row) for row in rows]})

    @require_platform_admin
    def post(self, request):
        """One ``{"name"}`` or many ``{"names": [...]}``, saved all or nothing."""
        raw = request.data.get("names")
        if raw is None:
            raw = [request.data.get("name")]
        if not isinstance(raw, list) or not raw:
            return _error("Add at least one item name.")
        if len(raw) > 100:
            return _error("Add at most 100 names at a time.")
        names, seen = [], set()
        for index, value in enumerate(raw, start=1):
            name = " ".join(str(value or "").split())
            if not name:
                return _error(f"Line {index}: item name is required.")
            if len(name) > 255:
                return _error(f"Line {index}: item name is too long.")
            if name.lower() in seen:
                return _error(f"Line {index}: '{name}' is repeated in this list.")
            if _taken(name):
                return _error(f"Line {index}: '{name}' is already a crystal name.")
            seen.add(name.lower())
            names.append(name)
        with transaction.atomic():
            rows = [CrystalName.objects.create(name=name) for name in names]
            for name in names:
                CrystalNameProposal.objects.filter(name__iexact=name).delete()
        for row in rows:
            log(request.user, "CRYSTAL_NAME_CREATED", "crystal_name", row.pk, row.name)
        return Response({"data": [_name_row(row) for row in rows]}, status=201)


class CrystalNameDetailView(APIView):
    @require_platform_admin
    def patch(self, request, pk):
        row = CrystalName.objects.filter(pk=pk).first()
        if row is None:
            return _error("Not found.", 404)
        name = _name_of(request)
        if not name:
            return _error("Item name is required.")
        if len(name) > 255:
            return _error("Item name is too long.")
        if _taken(name, exclude_pk=row.pk):
            return _error(f"'{name}' is already a crystal name.")
        before = row.name
        row.name = name
        row.save(update_fields=["name"])
        log(request.user, "CRYSTAL_NAME_UPDATED", "crystal_name", row.pk, f"{before} → {name}")
        return Response({"data": _name_row(row)})

    @require_platform_admin
    def delete(self, request, pk):
        row = CrystalName.objects.filter(pk=pk).first()
        if row is None:
            return _error("Not found.", 404)
        name = row.name
        row.delete()
        log(request.user, "CRYSTAL_NAME_DELETED", "crystal_name", pk, name)
        return Response({"data": {"id": int(pk), "deleted": True}})


class CrystalProposalListView(APIView):
    @require_platform_admin
    def get(self, request):
        rows = CrystalNameProposal.objects.all()
        return Response({"data": [_proposal_row(row) for row in rows]})


class CrystalProposalApproveView(APIView):
    """Approve a proposed name as a brand-new crystal name."""

    @require_platform_admin
    def post(self, request, pk):
        proposal = CrystalNameProposal.objects.filter(pk=pk).first()
        if proposal is None:
            return _error("That proposal is already resolved.", 404)
        with transaction.atomic():
            existing = CrystalName.objects.filter(name__iexact=proposal.name).first()
            row = existing or CrystalName.objects.create(name=proposal.name)
            proposal.delete()
        log(request.user, "CRYSTAL_NAME_APPROVED", "crystal_name", row.pk, row.name)
        return Response({"data": _name_row(row)})


class CrystalProposalMergeView(APIView):
    """Merge a proposed name into an existing crystal name.

    Every item and registration line that carries the proposed name is renamed
    to the crystal name, then the proposal is dropped.
    """

    @require_platform_admin
    def post(self, request, pk):
        proposal = CrystalNameProposal.objects.filter(pk=pk).first()
        if proposal is None:
            return _error("That proposal is already resolved.", 404)
        target = CrystalName.objects.filter(pk=request.data.get("crystal_name")).first()
        if target is None:
            return _error("Choose the crystal name to merge into.")
        match = Q(name__iexact=proposal.name)
        with transaction.atomic():
            items = 0
            for item in Item.objects.filter(match):
                # An item is unique per tenant + name + category, so when the
                # tenant already has one under the crystal name, fold the lots
                # into it instead of renaming into a collision.
                twin = (
                    Item.objects.filter(
                        tenant_id=item.tenant_id,
                        category=item.category,
                        name__iexact=target.name,
                    )
                    .exclude(pk=item.pk)
                    .first()
                )
                if twin:
                    item.lots.update(item=twin)
                    item.delete()
                    if twin.name != target.name:
                        Item.objects.filter(pk=twin.pk).update(name=target.name)
                else:
                    item.name = target.name
                    item.save(update_fields=["name"])
                items += 1
            lines = RegistrationLine.objects.filter(
                Q(item_name__iexact=proposal.name)
            ).update(item_name=target.name)
            proposal.delete()
        log(
            request.user,
            "CRYSTAL_NAME_MERGED",
            "crystal_name",
            target.pk,
            f"{proposal.name} → {target.name} · {items} items, {lines} lines",
        )
        return Response(
            {"data": {"merged_into": _name_row(target), "items": items, "lines": lines}}
        )
