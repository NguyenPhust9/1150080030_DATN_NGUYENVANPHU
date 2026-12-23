"""Khách thuê báo "Tôi đã chuyển khoản" -> ban quản lý xác nhận (tạo phiếu thu) hoặc từ chối."""

import re
from datetime import datetime, time
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import Invoice, Notification, Payment, PaymentClaim
from .reminders import money
from .services import building_managers, notify_contract_tenants, record_payment

CLAIMABLE_STATUSES = (Invoice.Status.ISSUED, Invoice.Status.OVERDUE, Invoice.Status.PARTIAL)
RECEIPT_FOLDER = "ql-phong-cho-thue/receipts/"


def parse_amount(raw):
    """Số tiền VND nguyên: "650.000", "650000" hay "650,000" đều thành 650000."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if not digits or len(digits) > 12:
        raise ValidationError("Số tiền không hợp lệ.")
    return Decimal(digits)


def pending_claim(invoice):
    return invoice.claims.filter(status=PaymentClaim.Status.PENDING).first()


@transaction.atomic
def submit_claim(*, invoice, tenant, user, amount, transferred_on, reference="", note="", receipt_url="", receipt_public_id=""):
    invoice = Invoice.objects.select_for_update().select_related("contract__room__building").get(pk=invoice.pk)
    if invoice.status not in CLAIMABLE_STATUSES or invoice.balance <= 0:
        raise ValidationError("Hóa đơn này không còn khoản cần thanh toán.")
    if pending_claim(invoice):
        raise ValidationError("Bạn đã báo chuyển khoản cho hóa đơn này, vui lòng chờ ban quản lý xác nhận.")
    if amount <= 0:
        raise ValidationError("Số tiền phải lớn hơn 0.")
    if amount > invoice.balance:
        raise ValidationError(f"Số tiền vượt quá số còn nợ ({money(invoice.balance)} đ).")
    if transferred_on > timezone.localdate():
        raise ValidationError("Ngày chuyển khoản không được ở tương lai.")
    if receipt_url and (not receipt_url.startswith("https://res.cloudinary.com/")
                        or not receipt_public_id.startswith(RECEIPT_FOLDER)):
        raise ValidationError("Ảnh biên lai không hợp lệ.")
    claim = PaymentClaim.objects.create(
        invoice=invoice, tenant=tenant, submitted_by=user, amount=amount, transferred_on=transferred_on,
        reference=reference[:100], note=note[:300], receipt_url=receipt_url[:1000],
        receipt_public_id=receipt_public_id[:255],
    )
    building = invoice.contract.room.building
    Notification.objects.bulk_create([
        Notification(
            title=f"Khách báo đã chuyển khoản: {invoice.code}",
            content=(
                f"{tenant.full_name} (phòng {invoice.contract.room.number}) báo đã chuyển {money(amount)} đ "
                f"cho hóa đơn {invoice.code} ngày {transferred_on:%d/%m/%Y}"
                + (f", mã giao dịch {reference}" if reference else "")
                + (", có ảnh biên lai" if receipt_url else "")
                + ". Vui lòng kiểm tra tài khoản và xác nhận."
            ),
            recipient=recipient,
            building=building,
            created_by=user,
        )
        for recipient in building_managers(building, exclude_user_id=user.pk).values()
    ])
    return claim


@transaction.atomic
def approve_claim(claim, *, actor, amount=None):
    claim = PaymentClaim.objects.select_for_update().select_related("invoice").get(pk=claim.pk)
    if claim.status != PaymentClaim.Status.PENDING:
        raise ValidationError("Yêu cầu này đã được xử lý.")
    amount = claim.amount if amount is None else amount
    paid_at = timezone.make_aware(datetime.combine(claim.transferred_on, time(12, 0)))
    notes = "Khách báo chuyển khoản, đã đối chiếu tài khoản" + (f". {claim.note}" if claim.note else "")
    payment = record_payment(
        invoice=claim.invoice, amount=min(amount, claim.invoice.balance), paid_at=paid_at,
        method=Payment.Method.TRANSFER, received_by=actor, reference=claim.reference, notes=notes[:500],
    )
    claim.status = PaymentClaim.Status.APPROVED
    claim.reviewed_by = actor
    claim.reviewed_at = timezone.now()
    claim.payment = payment
    claim.save(update_fields=("status", "reviewed_by", "reviewed_at", "payment", "updated_at"))
    return claim


@transaction.atomic
def reject_claim(claim, *, actor, reason):
    claim = PaymentClaim.objects.select_for_update().select_related("invoice__contract__room").get(pk=claim.pk)
    if claim.status != PaymentClaim.Status.PENDING:
        raise ValidationError("Yêu cầu này đã được xử lý.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Vui lòng nhập lý do từ chối để khách thuê biết.")
    claim.status = PaymentClaim.Status.REJECTED
    claim.reviewed_by = actor
    claim.reviewed_at = timezone.now()
    claim.reject_reason = reason[:300]
    claim.save(update_fields=("status", "reviewed_by", "reviewed_at", "reject_reason", "updated_at"))
    notify_contract_tenants(
        claim.invoice.contract,
        title=f"Chưa xác nhận được chuyển khoản: {claim.invoice.code}",
        content=(
            f"Ban quản lý chưa xác nhận khoản {money(claim.amount)} đ bạn báo đã chuyển cho hóa đơn "
            f"{claim.invoice.code}. Lý do: {claim.reject_reason}. Bạn có thể kiểm tra lại và gửi báo chuyển khoản mới."
        ),
        created_by=actor,
    )
    return claim
