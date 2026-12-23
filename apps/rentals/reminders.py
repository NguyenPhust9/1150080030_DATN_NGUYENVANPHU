"""Nhắc khách thuê thanh toán hóa đơn còn nợ, và tự chuyển hóa đơn quá hạn sang trạng thái "Quá hạn"."""

from datetime import timedelta
from decimal import Decimal

from django.db.models import F
from django.utils import timezone

from .models import Invoice, Notification
from .services import notify_contract_tenants

REMINDABLE_STATUSES = (Invoice.Status.ISSUED, Invoice.Status.OVERDUE, Invoice.Status.PARTIAL)
REMINDER_PREFIX = "Nhắc thanh toán hóa đơn"
REMINDER_COOLDOWN = timedelta(hours=12)


def money(value):
    return f"{Decimal(value or 0):,.0f}".replace(",", ".")


def mark_overdue_invoices(queryset=None):
    """Hóa đơn đã phát hành, chưa trả đồng nào và đã qua hạn -> "Quá hạn" (giống recalculate_invoice)."""
    scope = Invoice.objects.all() if queryset is None else Invoice.objects.filter(pk__in=queryset.values("pk"))
    return scope.filter(
        status=Invoice.Status.ISSUED, due_date__lt=timezone.localdate(), paid_amount__lt=F("total_amount")
    ).update(status=Invoice.Status.OVERDUE, updated_at=timezone.now())


def remindable(queryset):
    return queryset.filter(status__in=REMINDABLE_STATUSES, paid_amount__lt=F("total_amount"))


def recently_reminded(invoice):
    return Notification.objects.filter(
        title__startswith=f"{REMINDER_PREFIX} {invoice.code}",
        created_at__gte=timezone.now() - REMINDER_COOLDOWN,
    ).exists()


def remind_invoice(invoice, created_by=None):
    """Gửi thông báo nhắc cho khách thuê của hợp đồng. Trả về số thông báo đã tạo."""
    if invoice.status not in REMINDABLE_STATUSES or invoice.balance <= 0:
        return 0
    today = timezone.localdate()
    days_late = (today - invoice.due_date).days if invoice.due_date else 0
    if days_late > 0:
        when = f"đã quá hạn {days_late} ngày (hạn {invoice.due_date:%d/%m/%Y})"
    elif days_late == 0:
        when = "đến hạn hôm nay"
    else:
        when = f"hạn thanh toán {invoice.due_date:%d/%m/%Y}"
    content = (
        f"Hóa đơn {invoice.code} kỳ {invoice.period:%m/%Y} còn {money(invoice.balance)} đ chưa thanh toán, {when}. "
        "Bạn có thể quét mã QR trong hóa đơn để chuyển khoản, sau đó bấm \"Tôi đã chuyển khoản\" để ban quản lý xác nhận."
    )
    title = f"{REMINDER_PREFIX} {invoice.code}" + (" (quá hạn)" if days_late > 0 else "")
    return len(notify_contract_tenants(invoice.contract, title, content, created_by=created_by))


def remind_overdue(queryset, created_by=None):
    """Nhắc tất cả hóa đơn quá hạn còn nợ (bỏ qua hóa đơn vừa nhắc trong 12 giờ).
    Trả về (số hóa đơn đã nhắc, số hóa đơn bỏ qua vì vừa nhắc)."""
    mark_overdue_invoices(queryset)
    invoices = remindable(queryset).filter(due_date__lt=timezone.localdate()).select_related(
        "contract__room__building", "contract__representative"
    )
    sent = skipped = 0
    for invoice in invoices:
        if recently_reminded(invoice):
            skipped += 1
            continue
        if remind_invoice(invoice, created_by=created_by):
            sent += 1
    return sent, skipped
