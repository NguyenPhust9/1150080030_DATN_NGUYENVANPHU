"""Thao tác hóa đơn chuyển từ QL_PhongTro: xem nhanh, thanh toán toàn phần/một phần, chỉnh sửa,
sao chép link, xuất PDF và tải HTML."""

import io
import json
from decimal import Decimal, InvalidOperation

import segno
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .forms import InvoiceEditForm, InvoicePaymentForm
from .models import Invoice, MeterReading
from .permissions import get_accessible_invoices, require_operator
from .services import EDITABLE_INVOICE_STATUSES, find_meter_reading, record_payment, update_invoice
from .vietqr import payment_qr

SHARE_SALT = "rentals.invoice-share"
PAYABLE_STATUSES = (Invoice.Status.ISSUED, Invoice.Status.OVERDUE, Invoice.Status.PARTIAL)


def share_token(invoice):
    return signing.dumps(str(invoice.pk), salt=SHARE_SALT, compress=True)


def share_url(request, invoice):
    return request.build_absolute_uri(reverse("invoice-share", args=[share_token(invoice)]))


def attach_actions(request, invoice):
    """Gắn dữ liệu cho các nút thao tác (xem, thanh toán, link, PDF, HTML) của một hóa đơn."""
    invoice.status_view = invoice_status(invoice)
    invoice.can_pay = invoice.status in PAYABLE_STATUSES and invoice.balance > 0
    invoice.can_edit = invoice.status in EDITABLE_INVOICE_STATUSES
    invoice.action_data = json.dumps({
        "code": invoice.code,
        "period": f"{invoice.period:%m/%Y}",
        "total": float(invoice.total_amount),
        "paid": float(invoice.paid_amount),
        "balance": float(invoice.balance),
        "sheetUrl": reverse("invoice-sheet", args=[invoice.pk]),
        "htmlUrl": reverse("invoice-download-html", args=[invoice.pk]),
        "detailUrl": reverse("invoice-detail", args=[invoice.pk]),
        "payUrl": reverse("invoice-pay", args=[invoice.pk]),
        "qrUrl": reverse("invoice-qr", args=[invoice.pk]),
        "shareUrl": share_url(request, invoice),
    })
    return invoice


def _invoice_queryset(qs):
    return qs.select_related(
        "contract__room__building__owner", "contract__representative"
    ).prefetch_related("items__service", "payments")


def _operator_invoice(request, invoice_id):
    require_operator(request.user)
    return get_object_or_404(_invoice_queryset(get_accessible_invoices(request.user)), pk=invoice_id)


def _meter(contract, meter_type, period):
    reading = find_meter_reading(contract, meter_type, period)
    if reading is None:
        return None
    return {"start": reading.previous_value, "end": reading.current_value, "usage": reading.consumption}


def invoice_status(invoice):
    """Nhãn trạng thái hiển thị: thêm "Quá hạn" cho hóa đơn còn nợ đã quá hạn."""
    overdue = (
        invoice.status in PAYABLE_STATUSES and invoice.balance > 0 and invoice.due_date < timezone.localdate()
    )
    return {"code": "overdue" if overdue and invoice.status != Invoice.Status.PARTIAL else invoice.status,
            "label": invoice.get_status_display(), "overdue": overdue}


def transfer_qr(invoice, amount=None):
    """QR chuyển khoản cho số còn nợ (hoặc số tiền chỉ định) của hóa đơn đã phát hành."""
    if invoice.status not in PAYABLE_STATUSES or invoice.balance <= 0:
        return None
    return payment_qr(amount or invoice.balance, invoice.code)


@login_required
@require_GET
def invoice_qr(request, invoice_id):
    """Ảnh QR cho popup thanh toán: số tiền theo ô nhập (không vượt số còn nợ)."""
    invoice = _operator_invoice(request, invoice_id)
    try:
        amount = Decimal(request.GET.get("amount") or invoice.balance)
    except (InvalidOperation, ValueError):
        amount = invoice.balance
    amount = min(max(amount, Decimal("0")), invoice.balance)
    qr = transfer_qr(invoice, amount)
    if qr is None:
        raise Http404
    payload = segno.make(qr["payload"], error="m", micro=False)
    buffer = io.BytesIO()
    payload.save(buffer, kind="png", scale=6, border=2)
    response = HttpResponse(buffer.getvalue(), content_type="image/png")
    response["Cache-Control"] = "private, max-age=300"
    return response


def sheet_context(invoice):
    contract = invoice.contract
    owner = contract.room.building.owner
    return {
        "invoice": invoice,
        "contract": contract,
        "room": contract.room,
        "owner_name": (f"{owner.last_name} {owner.first_name}".strip() or owner.username) if owner else "",
        "owner_phone": getattr(owner, "phone", "") if owner else "",
        "items": list(invoice.items.all()),
        "payments": [p for p in invoice.payments.all() if not p.is_void],
        "electricity": _meter(contract, MeterReading.MeterType.ELECTRICITY, invoice.period),
        "water": _meter(contract, MeterReading.MeterType.WATER, invoice.period),
        "status": invoice_status(invoice),
        "printed_at": timezone.localtime(),
        "transfer_qr": transfer_qr(invoice),
    }


def _html_document(invoice, request):
    html = render_to_string("rentals/invoice_document.html", sheet_context(invoice), request=request)
    response = HttpResponse(html, content_type="text/html; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="hoa-don-{invoice.code}.html"'
    return response


@login_required
@require_GET
def invoice_sheet(request, invoice_id):
    """Phiếu hóa đơn (đoạn HTML) cho popup xem nhanh và xuất PDF."""
    invoice = _operator_invoice(request, invoice_id)
    return render(request, "includes/invoice_sheet.html", sheet_context(invoice))


@login_required
@require_GET
def invoice_download_html(request, invoice_id):
    return _html_document(_operator_invoice(request, invoice_id), request)


def _shared_invoice(token):
    try:
        pk = signing.loads(token, salt=SHARE_SALT)
    except signing.BadSignature:
        raise Http404("Link hóa đơn không hợp lệ.") from None
    invoice = _invoice_queryset(Invoice.objects.exclude(status=Invoice.Status.CANCELLED)).filter(pk=pk).first()
    if invoice is None:
        raise Http404("Hóa đơn không còn tồn tại.")
    return invoice


@require_GET
def invoice_share(request, token):
    """Trang xem hóa đơn qua link chia sẻ (không cần đăng nhập)."""
    invoice = _shared_invoice(token)
    context = sheet_context(invoice) | {"token": token}
    return render(request, "rentals/invoice_share.html", context)


@require_GET
def invoice_share_html(request, token):
    return _html_document(_shared_invoice(token), request)


def _redirect_back(request, invoice):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect("invoice-detail", invoice_id=invoice.id)


@login_required
@require_POST
def invoice_pay(request, invoice_id):
    invoice = _operator_invoice(request, invoice_id)
    form = InvoicePaymentForm(request.POST, invoice=invoice)
    if form.is_valid():
        try:
            payment = record_payment(invoice=invoice, received_by=request.user, **form.payment_kwargs())
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            invoice.refresh_from_db()
            kind = "toàn phần" if invoice.balance <= 0 else "một phần"
            messages.success(
                request,
                f"Đã ghi nhận thanh toán {kind} {payment.amount:,.0f} đ cho hóa đơn {invoice.code}."
                .replace(",", ".")
                + (f" Còn nợ {invoice.balance:,.0f} đ.".replace(",", ".") if invoice.balance > 0 else ""),
            )
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return _redirect_back(request, invoice)


def _current_items(invoice):
    return [
        {"id": str(i.pk), "description": i.description, "quantity": i.quantity,
         "unit_price": i.unit_price, "service": i.service}
        for i in invoice.items.all()
    ]


@login_required
@require_http_methods(["GET", "POST"])
def invoice_edit(request, invoice_id):
    invoice = _operator_invoice(request, invoice_id)
    if invoice.status not in EDITABLE_INVOICE_STATUSES:
        messages.error(request, "Chỉ sửa được hóa đơn chưa thanh toán đủ và chưa bị hủy.")
        return redirect("invoice-detail", invoice_id=invoice.id)
    form = InvoiceEditForm(request.POST or None, invoice=invoice, user=request.user)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            update_invoice(
                invoice, due_date=data["due_date"], discount=data["discount"],
                notes=data["notes"],
                items=data["items_payload"] if data["items_payload"] is not None else _current_items(invoice),
            )
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        else:
            messages.success(request, f"Đã cập nhật hóa đơn {invoice.code}.")
            return redirect("invoice-detail", invoice_id=invoice.id)
    return render(request, "rentals/invoice_edit.html", {
        "invoice": invoice,
        "form": form,
        "items": form.initial_items(),
        "service_catalog": form.service_catalog,
    })
