"""Quản lý tiền cọc: thu cọc, quyết toán khi kết thúc hợp đồng (cấn trừ công nợ, khấu trừ, hoàn trả
hoặc không hoàn), hủy quyết toán và tổng hợp số liệu."""

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import Contract, DepositDeduction, Invoice, Payment
from .services import notify_contract_tenants, record_payment, void_payment

ZERO = Decimal("0")


def money(value) -> str:
    """Định dạng tiền kiểu Việt Nam: 3.040.000."""
    return f"{Decimal(value or 0):,.0f}".replace(",", ".")
OPEN_INVOICE_STATUSES = (Invoice.Status.ISSUED, Invoice.Status.PARTIAL, Invoice.Status.OVERDUE)


@dataclass
class DeductionInput:
    kind: str
    description: str
    amount: Decimal


def _locked(contract: Contract) -> Contract:
    return Contract.objects.select_for_update().select_related("room__building", "representative").get(pk=contract.pk)


@transaction.atomic
def receive_deposit(
    contract: Contract,
    *,
    amount: Decimal,
    received_date: date,
    method: str,
    reference: str = "",
    notes: str = "",
    received_by=None,
) -> Contract:
    contract = _locked(contract)
    if contract.status == Contract.Status.CANCELLED:
        raise ValidationError("Hợp đồng đã hủy, không thể ghi nhận thu cọc.")
    if contract.deposit_status != Contract.DepositStatus.PENDING:
        raise ValidationError("Hợp đồng này đã được ghi nhận thu cọc.")
    if amount is None or amount <= ZERO:
        raise ValidationError("Số tiền cọc phải lớn hơn 0.")
    if received_date > timezone.localdate():
        raise ValidationError("Ngày thu cọc không được ở tương lai.")
    contract.deposit_status = Contract.DepositStatus.HELD
    contract.deposit_received_amount = amount
    contract.deposit_received_date = received_date
    contract.deposit_received_method = method
    contract.deposit_received_reference = reference.strip()
    contract.deposit_received_by = received_by
    contract.deposit_notes = notes.strip()
    contract.save(
        update_fields=(
            "deposit_status", "deposit_received_amount", "deposit_received_date", "deposit_received_method",
            "deposit_received_reference", "deposit_received_by", "deposit_notes", "updated_at",
        )
    )
    notify_contract_tenants(
        contract,
        title=f"Xác nhận đã nhận tiền cọc hợp đồng {contract.code}",
        content=(
            f"Chủ nhà đã nhận {money(amount)} đ tiền cọc cho phòng {contract.room.number} "
            f"ngày {received_date:%d/%m/%Y}. Tiền cọc được quyết toán khi kết thúc hợp đồng."
        ),
        created_by=received_by,
    )
    return contract


@transaction.atomic
def undo_deposit_receipt(contract: Contract) -> Contract:
    contract = _locked(contract)
    if contract.deposit_status != Contract.DepositStatus.HELD:
        raise ValidationError("Chỉ hủy được ghi nhận thu cọc khi tiền cọc đang giữ (chưa quyết toán).")
    contract.deposit_status = Contract.DepositStatus.PENDING
    contract.deposit_received_amount = ZERO
    contract.deposit_received_date = None
    contract.deposit_received_method = ""
    contract.deposit_received_reference = ""
    contract.deposit_received_by = None
    contract.deposit_notes = ""
    contract.save(
        update_fields=(
            "deposit_status", "deposit_received_amount", "deposit_received_date", "deposit_received_method",
            "deposit_received_reference", "deposit_received_by", "deposit_notes", "updated_at",
        )
    )
    return contract


def open_invoices(contract: Contract):
    """Hóa đơn còn nợ có thể cấn trừ vào tiền cọc (đã phát hành, chưa trả đủ)."""
    return [
        inv
        for inv in contract.invoices.filter(status__in=OPEN_INVOICE_STATUSES).order_by("period", "issued_date")
        if inv.balance > ZERO
    ]


def deposit_preview(contract: Contract) -> dict:
    """Số liệu dự kiến: tiền cọc đang giữ, công nợ có thể cấn trừ, số dự kiến hoàn."""
    held = contract.deposit_received_amount if contract.deposit_status == Contract.DepositStatus.HELD else ZERO
    invoices = open_invoices(contract)
    debt = sum((inv.balance for inv in invoices), ZERO)
    drafts = list(contract.invoices.filter(status=Invoice.Status.DRAFT).order_by("period"))
    return {
        "held": held,
        "open_invoices": invoices,
        "draft_invoices": drafts,
        "debt": debt,
        "expected_refund": max(held - debt, ZERO),
        "expected_shortfall": max(debt - held, ZERO),
    }


@transaction.atomic
def settle_deposit(
    contract: Contract,
    *,
    invoice_ids=(),
    deductions: list[DeductionInput] = (),
    forfeit: bool = False,
    settled_date: date,
    refund_method: str = "",
    refund_reference: str = "",
    notes: str = "",
    settled_by=None,
) -> Contract:
    """Quyết toán tiền cọc.

    1. Cấn trừ công nợ các hóa đơn được chọn (tạo giao dịch "Cấn trừ tiền cọc" cho từng hóa đơn,
       tối đa bằng số cọc còn lại).
    2. Ghi các khoản khấu trừ khác (hư hỏng, vệ sinh...). Nếu vượt số cọc còn lại, phần vượt là số
       khách phải trả thêm.
    3. ``forfeit=True``: phần cọc còn lại không hoàn (phạt vi phạm hợp đồng).
    4. Phần còn lại hoàn cho khách.
    """
    contract = _locked(contract)
    if contract.deposit_status != Contract.DepositStatus.HELD:
        raise ValidationError("Chỉ quyết toán được tiền cọc đang giữ.")
    if contract.status not in Contract.DEPOSIT_SETTLEABLE_STATUSES:
        raise ValidationError("Chỉ quyết toán tiền cọc khi hợp đồng đã chấm dứt, hết hạn hoặc đã hủy.")
    if settled_date > timezone.localdate():
        raise ValidationError("Ngày quyết toán không được ở tương lai.")
    if contract.move_out_date and settled_date < contract.move_out_date:
        raise ValidationError(f"Ngày quyết toán không được trước ngày trả phòng ({contract.move_out_date:%d/%m/%Y}).")

    held = contract.deposit_received_amount
    remaining = held
    paid_at = timezone.make_aware(datetime.combine(settled_date, time(12, 0)))
    wanted = {str(pk) for pk in invoice_ids}
    for invoice in open_invoices(contract):
        if str(invoice.pk) not in wanted or remaining <= ZERO:
            continue
        offset = min(invoice.balance, remaining)
        payment = record_payment(
            invoice=invoice,
            amount=offset,
            paid_at=paid_at,
            method=Payment.Method.DEPOSIT,
            received_by=settled_by,
            notes=f"Cấn trừ từ tiền cọc hợp đồng {contract.code}.",
        )
        DepositDeduction.objects.create(
            contract=contract,
            kind=DepositDeduction.Kind.DEBT,
            description=f"Cấn trừ công nợ hóa đơn {invoice.code} (kỳ {invoice.period:%m/%Y})",
            amount=offset,
            invoice=invoice,
            payment=payment,
        )
        remaining -= offset

    for item in deductions:
        if item.amount <= ZERO:
            raise ValidationError("Số tiền khấu trừ phải lớn hơn 0.")
        if item.kind == DepositDeduction.Kind.DEBT:
            raise ValidationError("Loại khấu trừ không hợp lệ.")
        DepositDeduction.objects.create(
            contract=contract, kind=item.kind, description=item.description.strip(), amount=item.amount
        )
        remaining -= item.amount

    if forfeit and remaining > ZERO:
        DepositDeduction.objects.create(
            contract=contract,
            kind=DepositDeduction.Kind.PENALTY,
            description="Không hoàn cọc do vi phạm hợp đồng",
            amount=remaining,
        )
        remaining = ZERO

    refund = max(remaining, ZERO)
    if refund > ZERO and not refund_method:
        raise ValidationError("Chọn phương thức hoàn cọc cho khách.")
    if forfeit:
        status = Contract.DepositStatus.FORFEITED
    elif refund == held:
        status = Contract.DepositStatus.REFUNDED
    elif refund > ZERO:
        status = Contract.DepositStatus.PARTIAL
    else:
        status = Contract.DepositStatus.DEDUCTED

    contract.deposit_status = status
    contract.deposit_settled_date = settled_date
    contract.deposit_refund_amount = refund
    contract.deposit_refund_method = refund_method if refund > ZERO else ""
    contract.deposit_refund_reference = refund_reference.strip() if refund > ZERO else ""
    contract.deposit_settled_by = settled_by
    if notes.strip():
        contract.deposit_notes = f"{contract.deposit_notes}\n[Quyết toán]: {notes.strip()}".strip()
    contract.save(
        update_fields=(
            "deposit_status", "deposit_settled_date", "deposit_refund_amount", "deposit_refund_method",
            "deposit_refund_reference", "deposit_settled_by", "deposit_notes", "updated_at",
        )
    )
    shortfall = -remaining if remaining < ZERO else ZERO
    message = f"Tiền cọc {money(held)} đ của phòng {contract.room.number} đã được quyết toán ngày {settled_date:%d/%m/%Y}. "
    if refund > ZERO:
        message += f"Số tiền hoàn lại cho bạn: {money(refund)} đ."
    elif forfeit:
        message += "Tiền cọc không được hoàn do vi phạm hợp đồng."
    else:
        message += "Tiền cọc đã được cấn trừ hết vào các khoản phải trả."
    if shortfall > ZERO:
        message += f" Bạn còn phải thanh toán thêm {money(shortfall)} đ."
    notify_contract_tenants(contract, title=f"Quyết toán tiền cọc hợp đồng {contract.code}", content=message, created_by=settled_by)
    return contract


@transaction.atomic
def cancel_deposit_settlement(contract: Contract, actor=None) -> Contract:
    """Hủy quyết toán: hủy các giao dịch cấn trừ hóa đơn, xóa khoản khấu trừ, trở về "Đang giữ cọc"."""
    contract = _locked(contract)
    if not contract.deposit_is_settled:
        raise ValidationError("Tiền cọc của hợp đồng này chưa được quyết toán.")
    for deduction in contract.deposit_deductions.select_related("payment"):
        if deduction.payment and not deduction.payment.is_void:
            void_payment(deduction.payment, reason="Hủy quyết toán tiền cọc", actor=actor)
    contract.deposit_deductions.all().delete()
    contract.deposit_status = Contract.DepositStatus.HELD
    contract.deposit_settled_date = None
    contract.deposit_refund_amount = ZERO
    contract.deposit_refund_method = ""
    contract.deposit_refund_reference = ""
    contract.deposit_settled_by = None
    contract.save(
        update_fields=(
            "deposit_status", "deposit_settled_date", "deposit_refund_amount", "deposit_refund_method",
            "deposit_refund_reference", "deposit_settled_by", "updated_at",
        )
    )
    return contract


def settlement_summary(contract: Contract) -> dict:
    """Số liệu quyết toán đã lưu, dùng cho trang hợp đồng, biên bản và cổng khách thuê."""
    deductions = list(contract.deposit_deductions.all())
    debt = sum((d.amount for d in deductions if d.kind == DepositDeduction.Kind.DEBT), ZERO)
    penalty = sum((d.amount for d in deductions if d.kind == DepositDeduction.Kind.PENALTY), ZERO)
    other = sum((d.amount for d in deductions if d.kind not in (DepositDeduction.Kind.DEBT, DepositDeduction.Kind.PENALTY)), ZERO)
    total = debt + penalty + other
    return {
        "deductions": deductions,
        "debt_total": debt,
        "penalty_total": penalty,
        "other_total": other,
        "deduction_total": total,
        "shortfall": max(total - contract.deposit_received_amount, ZERO),
    }


def deposit_totals(contracts) -> dict:
    """Tổng hợp tiền cọc trên một tập hợp đồng (trang Tiền cọc, dashboard)."""
    held_q = Q(deposit_status=Contract.DepositStatus.HELD)
    settled_q = Q(deposit_status__in=Contract.SETTLED_DEPOSIT_STATUSES)
    ended_q = Q(status__in=Contract.DEPOSIT_SETTLEABLE_STATUSES)
    data = contracts.aggregate(
        held_count=Count("pk", filter=held_q),
        held_amount=Sum("deposit_received_amount", filter=held_q),
        awaiting_count=Count("pk", filter=held_q & ended_q),
        awaiting_amount=Sum("deposit_received_amount", filter=held_q & ended_q),
        pending_count=Count("pk", filter=Q(deposit_status=Contract.DepositStatus.PENDING) & ~Q(status=Contract.Status.CANCELLED)),
        pending_amount=Sum(
            "deposit_amount", filter=Q(deposit_status=Contract.DepositStatus.PENDING) & ~Q(status=Contract.Status.CANCELLED)
        ),
        settled_count=Count("pk", filter=settled_q),
        refunded_amount=Sum("deposit_refund_amount", filter=settled_q),
        settled_received=Sum("deposit_received_amount", filter=settled_q),
    )
    for key in ("held_amount", "awaiting_amount", "pending_amount", "refunded_amount", "settled_received"):
        data[key] = data[key] or ZERO
    data["kept_amount"] = max(data["settled_received"] - data["refunded_amount"], ZERO)
    return data
