"""Lập / sửa / in biên bản bàn giao phòng."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .billing_views import _error_text, _parse_day
from .deposit_views import owner_info
from .handovers import KIND_SLUGS, MAX_PHOTOS, apply_post, comparison, initial_values
from .models import Contract, RoomHandover
from .permissions import get_accessible_contracts, is_tenant, require_operator


def _kind(slug):
    kind = KIND_SLUGS.get(slug)
    if kind is None:
        raise Http404
    return kind


def _contract(request, contract_id):
    return get_object_or_404(
        get_accessible_contracts(request.user).select_related("room__building__owner", "representative"),
        pk=contract_id,
    )


def _parse_handover_day(raw):
    try:
        return _parse_day(raw)
    except ValidationError:
        raise ValidationError("Ngày bàn giao không hợp lệ (dd/mm/yyyy).") from None


@login_required
@require_http_methods(["GET", "POST"])
def handover_edit(request, contract_id, kind_slug):
    require_operator(request.user)
    kind = _kind(kind_slug)
    contract = _contract(request, contract_id)
    if contract.status == Contract.Status.DRAFT:
        messages.error(request, "Hợp đồng nháp chưa thể lập biên bản bàn giao.")
        return redirect("contract-detail", contract_id=contract.pk)
    handover = contract.handovers.filter(kind=kind).first()
    is_new = handover is None
    if is_new:
        defaults = initial_values(contract, kind)
        handover = RoomHandover(
            contract=contract, kind=kind, items=defaults["items"], key_count=defaults["key_count"],
            electricity_reading=defaults["electricity_reading"], water_reading=defaults["water_reading"],
            handover_date=(contract.start_date if kind == RoomHandover.Kind.CHECK_IN
                           else contract.move_out_date or timezone.localdate()),
        )
    error = ""
    if request.method == "POST":
        try:
            apply_post(handover, request.POST, _parse_handover_day)
            if is_new:
                handover.created_by = request.user
            handover.save()
        except ValidationError as exc:
            error = _error_text(exc)
        else:
            messages.success(request, f"Đã lưu biên bản {handover.get_kind_display().lower()} hợp đồng {contract.code}.")
            return redirect("handover-document", contract_id=contract.pk, kind_slug=kind_slug)
    check_in = contract.handovers.filter(kind=RoomHandover.Kind.CHECK_IN).first() if kind == RoomHandover.Kind.CHECK_OUT else None
    return render(request, "rentals/handover_form.html", {
        "contract": contract,
        "handover": handover,
        "kind_slug": kind_slug,
        "is_new": is_new,
        "error": error,
        "conditions": RoomHandover.Condition.choices,
        "check_in": check_in,
        "max_photos": MAX_PHOTOS,
    })


@login_required
@require_GET
def handover_document(request, contract_id, kind_slug):
    kind = _kind(kind_slug)
    contract = _contract(request, contract_id)
    handover = contract.handovers.filter(kind=kind).first()
    if handover is None:
        if is_tenant(request.user):
            return redirect("tenant-contracts")
        return redirect("handover-edit", contract_id=contract.pk, kind_slug=kind_slug)
    check_in = contract.handovers.filter(kind=RoomHandover.Kind.CHECK_IN).first()
    owner_name, owner_phone = owner_info(contract)
    return render(request, "rentals/handover_document.html", {
        "contract": contract,
        "room": contract.room,
        "handover": handover,
        "kind_slug": kind_slug,
        "compare": comparison(check_in, handover) if kind == RoomHandover.Kind.CHECK_OUT else None,
        "owner_name": owner_name,
        "owner_phone": owner_phone,
        "is_tenant": is_tenant(request.user),
    })


@login_required
@require_POST
def handover_delete(request, contract_id, kind_slug):
    require_operator(request.user)
    kind = _kind(kind_slug)
    contract = _contract(request, contract_id)
    deleted, _ = contract.handovers.filter(kind=kind).delete()
    if deleted:
        messages.success(request, f"Đã xóa biên bản {RoomHandover.Kind(kind).label.lower()}.")
    return redirect(f"{reverse('contract-detail', args=[contract.pk])}#ban-giao")
