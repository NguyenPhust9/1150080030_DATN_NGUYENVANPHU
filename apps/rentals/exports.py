"""Xuất Excel: hóa đơn (theo bộ lọc đang xem), công nợ, báo cáo thu chi cả năm."""

from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.http import require_GET

from .expense_views import _year, profit_report
from .list_metrics import building_filter_value, financial_period_filters
from .models import Expense, Invoice, Payment
from .permissions import get_accessible_buildings, get_accessible_invoices, require_operator
from .reminders import mark_overdue_invoices
from .xlsx import Sheet, xlsx_response

ZERO = Decimal("0")
OPEN_STATUSES = (Invoice.Status.ISSUED, Invoice.Status.PARTIAL, Invoice.Status.OVERDUE)


def filtered_invoices(request):
    """Cùng bộ lọc với trang danh sách hóa đơn: q, status, building, year, month."""
    accessible = get_accessible_invoices(request.user)
    mark_overdue_invoices(accessible)
    invoices = accessible
    q = request.GET.get("q", "").strip()
    if q:
        invoices = invoices.filter(
            Q(code__icontains=q) | Q(contract__code__icontains=q)
            | Q(contract__representative__full_name__icontains=q) | Q(contract__room__number__icontains=q)
        )
    status = request.GET.get("status", "").strip()
    if status in Invoice.Status.values:
        invoices = invoices.filter(status=status)
    building_id = building_filter_value(request.GET.get("building", "").strip())
    if building_id:
        invoices = invoices.filter(contract__room__building_id=building_id)
    invoices, period = financial_period_filters(invoices, accessible, request.GET, "period")
    return invoices.select_related("contract__room__building", "contract__representative"), period


def _scope_text(request, period):
    parts = []
    if period["selected_month"] and period["selected_year"]:
        parts.append(f"Kỳ {int(period['selected_month']):02d}/{period['selected_year']}")
    elif period["selected_year"]:
        parts.append(f"Năm {period['selected_year']}")
    status = request.GET.get("status", "")
    if status in Invoice.Status.values:
        parts.append(Invoice.Status(status).label)
    if request.GET.get("q"):
        parts.append(f"Tìm “{request.GET['q'].strip()}”")
    parts.append(f"Xuất lúc {timezone.localtime():%H:%M %d/%m/%Y}")
    return " · ".join(parts)


@login_required
@require_GET
def invoice_export(request):
    require_operator(request.user)
    invoices, period = filtered_invoices(request)
    invoices = invoices.order_by("-period", "contract__room__building__name", "contract__room__number")
    sheet = Sheet("Hóa đơn", "DANH SÁCH HÓA ĐƠN", _scope_text(request, period))
    for header, width, kind in (
        ("Mã hóa đơn", 16, "text"), ("Kỳ", 9, "text"), ("Tòa nhà", 20, "text"), ("Phòng", 8, "text"),
        ("Khách thuê", 22, "text"), ("Hợp đồng", 10, "text"), ("Ngày lập", 12, "date"), ("Hạn thanh toán", 12, "date"),
        ("Tạm tính", 13, "money"), ("Giảm trừ", 11, "money"), ("Tổng tiền", 13, "money"),
        ("Đã thu", 13, "money"), ("Còn nợ", 13, "money"), ("Trạng thái", 15, "text"),
    ):
        sheet.column(header, width, kind)
    totals = [ZERO, ZERO, ZERO]
    for inv in invoices:
        counted = inv.status != Invoice.Status.CANCELLED
        balance = max(inv.total_amount - inv.paid_amount, ZERO) if counted else ZERO
        if counted:
            totals[0] += inv.total_amount
            totals[1] += inv.paid_amount
            totals[2] += balance
        sheet.add(
            inv.code, f"{inv.period:%m/%Y}", inv.contract.room.building.name, inv.contract.room.number,
            inv.contract.representative.full_name, inv.contract.code, inv.issued_date, inv.due_date,
            inv.subtotal, inv.discount, inv.total_amount, inv.paid_amount, balance, inv.get_status_display(),
        )
    sheet.total("Tổng (không tính hóa đơn đã hủy)", **{"10": totals[0], "11": totals[1], "12": totals[2]})
    return xlsx_response("hoa-don", [sheet])


@login_required
@require_GET
def debt_export(request):
    """Công nợ: hóa đơn còn nợ, kèm số ngày quá hạn; sheet 2 tổng hợp theo khách."""
    require_operator(request.user)
    today = timezone.localdate()
    invoices, period = filtered_invoices(request)
    invoices = [
        inv for inv in invoices.filter(status__in=OPEN_STATUSES).order_by("due_date", "code")
        if inv.total_amount > inv.paid_amount
    ]
    detail = Sheet("Chi tiết công nợ", "CÔNG NỢ KHÁCH THUÊ", _scope_text(request, period))
    for header, width, kind in (
        ("Khách thuê", 22, "text"), ("Điện thoại", 13, "text"), ("Tòa nhà", 20, "text"), ("Phòng", 8, "text"),
        ("Mã hóa đơn", 16, "text"), ("Kỳ", 9, "text"), ("Hạn thanh toán", 12, "date"), ("Số ngày quá hạn", 10, "number"),
        ("Tổng tiền", 13, "money"), ("Đã thu", 13, "money"), ("Còn nợ", 13, "money"), ("Trạng thái", 15, "text"),
    ):
        detail.column(header, width, kind)
    by_tenant = {}
    total = ZERO
    for inv in invoices:
        balance = inv.total_amount - inv.paid_amount
        overdue = max((today - inv.due_date).days, 0)
        tenant = inv.contract.representative
        total += balance
        detail.add(
            tenant.full_name, tenant.phone, inv.contract.room.building.name, inv.contract.room.number, inv.code,
            f"{inv.period:%m/%Y}", inv.due_date, overdue or "", inv.total_amount, inv.paid_amount, balance,
            inv.get_status_display(),
        )
        row = by_tenant.setdefault((tenant.pk, inv.contract.room_id), {
            "name": tenant.full_name, "phone": tenant.phone, "building": inv.contract.room.building.name,
            "room": inv.contract.room.number, "count": 0, "debt": ZERO, "oldest": inv.due_date, "max_overdue": 0,
        })
        row["count"] += 1
        row["debt"] += balance
        row["oldest"] = min(row["oldest"], inv.due_date)
        row["max_overdue"] = max(row["max_overdue"], overdue)
    detail.total("Tổng công nợ", **{"10": total})

    summary = Sheet("Theo khách", "TỔNG HỢP CÔNG NỢ THEO KHÁCH", f"{len(by_tenant)} khách · Xuất lúc {timezone.localtime():%H:%M %d/%m/%Y}")
    for header, width, kind in (
        ("Khách thuê", 24, "text"), ("Điện thoại", 13, "text"), ("Tòa nhà", 20, "text"), ("Phòng", 8, "text"),
        ("Số hóa đơn nợ", 10, "number"), ("Hạn sớm nhất", 12, "date"), ("Quá hạn lâu nhất (ngày)", 12, "number"),
        ("Tổng còn nợ", 15, "money"),
    ):
        summary.column(header, width, kind)
    for row in sorted(by_tenant.values(), key=lambda r: -r["debt"]):
        summary.add(row["name"], row["phone"], row["building"], row["room"], row["count"], row["oldest"],
                    row["max_overdue"] or "", row["debt"])
    summary.total("Tổng", **{"7": total})
    return xlsx_response("cong-no", [summary, detail])


@login_required
@require_GET
def finance_export(request):
    """Báo cáo thu chi cả năm: tổng hợp theo tháng, theo tòa nhà, chi tiết khoản thu và khoản chi."""
    require_operator(request.user)
    year = _year(request.GET.get("year"), timezone.localdate().year)
    buildings = get_accessible_buildings(request.user)
    building = None
    building_id = building_filter_value(request.GET.get("building", ""))
    if building_id:
        building = buildings.filter(pk=building_id).first()
    if building is not None:
        buildings = buildings.filter(pk=building.pk)
    report = profit_report(request.user, year, building)
    scope = f"Năm {year} · {building.name if building else 'Tất cả tòa nhà'} · Xuất lúc {timezone.localtime():%H:%M %d/%m/%Y}"

    months = Sheet("Theo tháng", f"BÁO CÁO THU CHI NĂM {year}", scope)
    months.column("Tháng", 12).column("Thu", 16, "money").column("Chi", 16, "money").column("Lợi nhuận", 16, "money")
    for m in report["months"]:
        months.add(f"Tháng {m['month']:02d}/{year}", m["revenue"], m["expense"], m["profit"])
    months.total("Cả năm", **{"1": report["revenue_total"], "2": report["expense_total"], "3": report["profit_total"]})

    per_building = Sheet("Theo tòa nhà", f"THU CHI THEO TÒA NHÀ NĂM {year}", scope)
    per_building.column("Tòa nhà", 26).column("Thu", 16, "money").column("Chi", 16, "money").column("Lợi nhuận", 16, "money")
    for row in report["per_building"]:
        per_building.add(row["building"].name, row["revenue"], row["expense"], row["profit"])
    per_building.total("Tổng", **{"1": report["revenue_total"], "2": report["expense_total"], "3": report["profit_total"]})

    income = Sheet("Khoản thu", f"CHI TIẾT KHOẢN THU NĂM {year}", scope)
    for header, width, kind in (
        ("Ngày thu", 12, "date"), ("Hóa đơn", 16, "text"), ("Kỳ", 9, "text"), ("Tòa nhà", 20, "text"), ("Phòng", 8, "text"),
        ("Khách thuê", 22, "text"), ("Phương thức", 15, "text"), ("Mã tham chiếu", 16, "text"), ("Số tiền", 14, "money"),
    ):
        income.column(header, width, kind)
    payments = (
        Payment.objects.filter(is_void=False, paid_at__year=year, invoice__contract__room__building__in=buildings)
        .select_related("invoice__contract__room__building", "invoice__contract__representative").order_by("paid_at")
    )
    for p in payments:
        c = p.invoice.contract
        income.add(p.paid_at, p.invoice.code, f"{p.invoice.period:%m/%Y}", c.room.building.name, c.room.number,
                   c.representative.full_name, p.get_method_display(), p.reference, p.amount)
    income.total("Tổng thu", **{"8": report["revenue_total"]})

    spending = Sheet("Khoản chi", f"CHI TIẾT KHOẢN CHI NĂM {year}", scope)
    for header, width, kind in (
        ("Ngày chi", 12, "date"), ("Nội dung", 32, "text"), ("Loại", 18, "text"), ("Tòa nhà", 20, "text"),
        ("Phòng", 8, "text"), ("Chi cho", 20, "text"), ("Số tiền", 14, "money"),
    ):
        spending.column(header, width, kind)
    expenses = Expense.objects.filter(spent_on__year=year, building__in=buildings).select_related("building", "room").order_by("spent_on")
    for e in expenses:
        spending.add(e.spent_on, e.description, e.get_category_display(), e.building.name,
                     e.room.number if e.room else "", e.payee, e.amount)
    spending.total("Tổng chi", **{"6": report["expense_total"]})
    return xlsx_response(f"thu-chi-{year}", [months, per_building, income, spending])
