"""Quản lý tiền cọc: danh sách, thu cọc, quyết toán khi kết thúc hợp đồng, biên bản quyết toán."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .deposits import (
    DeductionInput,
    cancel_deposit_settlement,
    deposit_preview,
    deposit_totals,
    money,
    receive_deposit,
    settle_deposit,
    settlement_summary,
    undo_deposit_receipt,
)
from .forms import DepositReceiveForm, DepositSettleForm
from .handovers import handover_settlement_hint
from .models import Contract
from .permissions import get_accessible_buildings, get_accessible_contracts, is_tenant, require_operator

AWAITING = "awaiting"


def _errors(exc):
    return " ".join(getattr(exc, "messages", None) or [str(exc)])


def _contract(request, contract_id):
    require_operator(request.user)
    return get_object_or_404(
        get_accessible_contracts(request.user).select_related("room__building__owner", "representative"),
        pk=contract_id,
    )


def owner_info(contract):
    owner = contract.room.building.owner
    if not owner:
        return "", ""
    name = f"{owner.last_name} {owner.first_name}".strip() or owner.username
    return name, getattr(owner, "phone", "")


@login_required
@require_GET
def deposit_list(request):
    require_operator(request.user)
    contracts = get_accessible_contracts(request.user)
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    building = request.GET.get("building", "")
    filtered = contracts
    if q:
        filtered = filtered.filter(
            Q(code__icontains=q) | Q(representative__full_name__icontains=q) | Q(room__number__icontains=q)
        )
    if building:
        filtered = filtered.filter(room__building_id=building)
    if status == AWAITING:
        filtered = filtered.filter(
            deposit_status=Contract.DepositStatus.HELD, status__in=Contract.DEPOSIT_SETTLEABLE_STATUSES
        )
    elif status in Contract.DepositStatus.values:
        filtered = filtered.filter(deposit_status=status)
    else:
        status = ""
        # Hợp đồng đã hủy mà chưa thu cọc thì không còn gì để quản lý.
        filtered = filtered.exclude(status=Contract.Status.CANCELLED, deposit_status=Contract.DepositStatus.PENDING)
    filtered = filtered.select_related("room__building", "representative").order_by(
        "-deposit_received_date", "-start_date"
    )
    page_obj = Paginator(filtered, 20).get_page(request.GET.get("page"))
    for contract in page_obj:
        contract.can_settle = contract.deposit_awaiting_settlement
    status_choices = [(AWAITING, "Chờ quyết toán (hợp đồng đã kết thúc)"), *Contract.DepositStatus.choices]
    return render(
        request,
        "rentals/deposit_list.html",
        {
            "objects": page_obj,
            "page_obj": page_obj,
            "paginator": page_obj.paginator,
            "totals": deposit_totals(contracts),
            "q": q,
            "status": status,
            "status_choices": status_choices,
            "selected_building": building,
            "buildings": get_accessible_buildings(request.user).order_by("name"),
        },
    )


def _back(request, contract):
    target = request.POST.get("next", "")
    if target == "deposits":
        return redirect("deposits")
    return redirect(f"{reverse('contract-detail', args=[contract.pk])}#tien-coc")


@login_required
@require_POST
def deposit_receive(request, contract_id):
    contract = _contract(request, contract_id)
    form = DepositReceiveForm(request.POST, contract=contract)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return _back(request, contract)
    data = form.cleaned_data
    try:
        receive_deposit(
            contract,
            amount=data["amount"],
            received_date=data["received_date"],
            method=data["method"],
            reference=data["reference"],
            notes=data["notes"],
            received_by=request.user,
        )
    except ValidationError as exc:
        messages.error(request, _errors(exc))
        return _back(request, contract)
    messages.success(request, f"Đã ghi nhận thu {money(data['amount'])} đ tiền cọc hợp đồng {contract.code}.")
    return _back(request, contract)


@login_required
@require_POST
def deposit_receive_undo(request, contract_id):
    contract = _contract(request, contract_id)
    try:
        undo_deposit_receipt(contract)
        messages.success(request, f"Đã hủy ghi nhận thu cọc hợp đồng {contract.code}.")
    except ValidationError as exc:
        messages.error(request, _errors(exc))
    return _back(request, contract)


@login_required
@require_http_methods(["GET", "POST"])
def deposit_settle(request, contract_id):
    contract = _contract(request, contract_id)
    if contract.deposit_is_settled:
        messages.info(request, f"Tiền cọc hợp đồng {contract.code} đã được quyết toán.")
        return redirect("deposit-document", contract_id=contract.pk)
    if not contract.deposit_awaiting_settlement:
        if contract.deposit_status == Contract.DepositStatus.PENDING:
            messages.error(request, "Hợp đồng chưa ghi nhận thu cọc nên không có gì để quyết toán.")
        else:
            messages.error(request, "Chỉ quyết toán tiền cọc khi hợp đồng đã chấm dứt, hết hạn hoặc đã hủy.")
        return _back(request, contract)
    preview = deposit_preview(contract)
    form = DepositSettleForm(request.POST or None, open_invoices=preview["open_invoices"])
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            settle_deposit(
                contract,
                invoice_ids=data["invoices"],
                deductions=[DeductionInput(**row) for row in data["deductions"]],
                forfeit=data["mode"] == "forfeit",
                settled_date=data["settled_date"],
                refund_method=data["refund_method"],
                refund_reference=data["refund_reference"],
                notes=data["notes"],
                settled_by=request.user,
            )
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            contract.refresh_from_db()
            messages.success(
                request,
                f"Đã quyết toán tiền cọc hợp đồng {contract.code}: hoàn cho khách {money(contract.deposit_refund_amount)} đ.",
            )
            return redirect("deposit-document", contract_id=contract.pk)
    if form.is_bound:
        selected = set(form.data.getlist("invoices"))
        rows = form.deduction_rows
    else:
        selected = {str(inv.pk) for inv in preview["open_invoices"]}
        rows = []
    for inv in preview["open_invoices"]:
        inv.is_selected = str(inv.pk) in selected
    return render(
        request,
        "rentals/deposit_settle.html",
        {
            "contract": contract,
            "preview": preview,
            "form": form,
            "deduction_rows": rows,
            "deduction_kinds": DepositSettleForm.DEDUCTION_KINDS,
            "quick_deductions": DepositSettleForm.QUICK_DEDUCTIONS,
            "handover_check": handover_settlement_hint(contract),
        },
    )


@login_required
@require_POST
def deposit_settle_cancel(request, contract_id):
    contract = _contract(request, contract_id)
    try:
        cancel_deposit_settlement(contract, actor=request.user)
        messages.success(
            request,
            f"Đã hủy quyết toán tiền cọc hợp đồng {contract.code}. Các giao dịch cấn trừ hóa đơn đã được hủy.",
        )
    except ValidationError as exc:
        messages.error(request, _errors(exc))
    return _back(request, contract)


@login_required
@require_GET
def deposit_document(request, contract_id):
    """Biên bản quyết toán tiền cọc: chủ nhà và khách thuê của hợp đồng đều xem được."""
    contract = get_object_or_404(
        get_accessible_contracts(request.user).select_related("room__building__owner", "representative"),
        pk=contract_id,
    )
    if not contract.deposit_is_settled:
        if is_tenant(request.user):
            return redirect("tenant-contracts")
        messages.info(request, "Tiền cọc của hợp đồng này chưa được quyết toán.")
        return redirect(f"{reverse('contract-detail', args=[contract.pk])}#tien-coc")
    owner_name, owner_phone = owner_info(contract)
    return render(
        request,
        "rentals/deposit_document.html",
        {
            "contract": contract,
            "room": contract.room,
            "summary": settlement_summary(contract),
            "owner_name": owner_name,
            "owner_phone": owner_phone,
            "printed_at": timezone.localtime(),
            "is_tenant": is_tenant(request.user),
        },
    )
