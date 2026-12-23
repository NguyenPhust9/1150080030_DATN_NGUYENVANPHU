"""Nhắc nợ hóa đơn và xác nhận chuyển khoản do khách thuê báo."""

from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from .models import Invoice, PaymentClaim
from .payment_claims import approve_claim, parse_amount, reject_claim, submit_claim
from .permissions import get_accessible_invoices, get_tenant_profile, require_operator
from .reminders import money, recently_reminded, remind_invoice, remind_overdue


def _back(request, fallback, *args):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect(target)
    return redirect(fallback, *args)


def _parse_day(raw):
    raw = (raw or "").strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValidationError("Ngày chuyển khoản không hợp lệ (dd/mm/yyyy).")


def _error_text(exc):
    return " ".join(exc.messages) if hasattr(exc, "messages") else str(exc)


@login_required
@require_POST
def invoice_remind(request, invoice_id):
    require_operator(request.user)
    invoice = get_object_or_404(
        get_accessible_invoices(request.user).select_related("contract__room__building", "contract__representative"),
        pk=invoice_id,
    )
    if recently_reminded(invoice) and not request.POST.get("force"):
        messages.info(request, f"Hóa đơn {invoice.code} vừa được nhắc trong 12 giờ qua, chưa gửi lại.")
    elif sent := remind_invoice(invoice, created_by=request.user):
        messages.success(request, f"Đã gửi nhắc thanh toán hóa đơn {invoice.code} cho {sent} khách thuê.")
    elif invoice.balance <= 0 or invoice.status not in (Invoice.Status.ISSUED, Invoice.Status.OVERDUE, Invoice.Status.PARTIAL):
        messages.info(request, f"Hóa đơn {invoice.code} không còn khoản cần thanh toán.")
    else:
        messages.warning(request, "Khách thuê của hợp đồng này chưa có tài khoản đăng nhập nên chưa nhận được thông báo.")
    return _back(request, "invoice-detail", invoice.pk)


@login_required
@require_POST
def invoice_remind_overdue(request):
    require_operator(request.user)
    sent, skipped = remind_overdue(get_accessible_invoices(request.user), created_by=request.user)
    if sent:
        text = f"Đã gửi nhắc nợ cho {sent} hóa đơn quá hạn."
        messages.success(request, text + (f" Bỏ qua {skipped} hóa đơn vừa nhắc trong 12 giờ." if skipped else ""))
    elif skipped:
        messages.info(request, f"{skipped} hóa đơn quá hạn đều vừa được nhắc trong 12 giờ qua.")
    else:
        messages.info(request, "Không có hóa đơn quá hạn nào cần nhắc.")
    return redirect("invoices")


@login_required
@require_POST
def tenant_claim_create(request, invoice_id):
    tenant = get_tenant_profile(request.user)
    from .views import _tenant_contracts  # tránh import vòng

    invoice = get_object_or_404(
        Invoice.objects.select_related("contract__room__building"), pk=invoice_id, contract__in=_tenant_contracts(tenant)
    )
    try:
        amount = parse_amount(request.POST.get("amount"))
        transferred_on = _parse_day(request.POST.get("transferred_on", ""))
        submit_claim(
            invoice=invoice, tenant=tenant, user=request.user, amount=amount, transferred_on=transferred_on,
            reference=request.POST.get("reference", "").strip(), note=request.POST.get("note", "").strip(),
            receipt_url=request.POST.get("receipt_url", "").strip(),
            receipt_public_id=request.POST.get("receipt_public_id", "").strip(),
        )
    except ValidationError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, f"Đã gửi báo chuyển khoản {money(amount)} đ. Ban quản lý sẽ xác nhận sau khi kiểm tra tài khoản.")
    return redirect("tenant-invoice-detail", invoice_id=invoice.pk)


def accessible_claims(user):
    return PaymentClaim.objects.filter(invoice__in=get_accessible_invoices(user)).select_related(
        "invoice__contract__room__building", "tenant", "reviewed_by", "payment"
    )


@login_required
@require_GET
def claim_list(request):
    require_operator(request.user)
    status = request.GET.get("status", PaymentClaim.Status.PENDING)
    claims = accessible_claims(request.user)
    if status in PaymentClaim.Status.values:
        claims = claims.filter(status=status)
    else:
        status = ""
    page = Paginator(claims, 20).get_page(request.GET.get("page"))
    return render(request, "rentals/claim_list.html", {
        "page_obj": page, "objects": page.object_list, "status": status, "status_choices": PaymentClaim.Status.choices,
        "pending_count": accessible_claims(request.user).filter(status=PaymentClaim.Status.PENDING).count(),
    })


@login_required
@require_POST
def claim_approve(request, claim_id):
    require_operator(request.user)
    claim = get_object_or_404(accessible_claims(request.user), pk=claim_id)
    try:
        amount = parse_amount(request.POST["amount"]) if request.POST.get("amount") else None
        approve_claim(claim, actor=request.user, amount=amount)
    except ValidationError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, f"Đã xác nhận chuyển khoản và ghi nhận thanh toán cho hóa đơn {claim.invoice.code}.")
    return _back(request, "payment-claims")


@login_required
@require_POST
def claim_reject(request, claim_id):
    require_operator(request.user)
    claim = get_object_or_404(accessible_claims(request.user), pk=claim_id)
    try:
        reject_claim(claim, actor=request.user, reason=request.POST.get("reason", ""))
    except ValidationError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, f"Đã từ chối báo chuyển khoản của hóa đơn {claim.invoice.code} và báo lại cho khách thuê.")
    return _back(request, "payment-claims")
