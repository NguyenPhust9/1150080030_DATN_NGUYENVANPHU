"""Tạo hóa đơn theo từng dòng tiền, chuyển từ form "Tạo hóa đơn mới" của QL_PhongTro.

Form gồm 4 phần: Thông tin, Điện & Nước, Dịch vụ, Tổng kết. Trình duyệt tự tính
tiền và cho phép sửa tay "thành tiền". Module này cung cấp dữ liệu gợi ý cho form
(``invoice_form_data``) và kiểm tra rồi lưu hóa đơn (``create_invoice_from_lines``).
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Contract, Invoice, InvoiceItem, MeterReading, Payment, Service
from .services import (
    _get_contract_occupant_count,
    find_meter_reading,
    find_previous_meter_reading,
    notify_contract_tenants,
    prorated_rent,
    recalculate_invoice,
    record_contract_meter_reading,
    record_payment,
)

METER_TYPES = {
    Service.Unit.KWH: MeterReading.MeterType.ELECTRICITY,
    Service.Unit.CUBIC_METER: MeterReading.MeterType.WATER,
}
METER_LABELS = {
    MeterReading.MeterType.ELECTRICITY: ("Tiền điện", "kWh"),
    MeterReading.MeterType.WATER: ("Tiền nước", "m³"),
}
MAX_LINES = 50


def _num(value):
    return float(value) if value is not None else 0.0


def _default_service(owner_id, unit):
    return (
        Service.objects.filter(unit=unit, is_active=True)
        .filter(Q(owner_id=owner_id) | Q(owner__isnull=True))
        .order_by("-owner_id", "name")
        .first()
    )


METER_UNITS = (Service.Unit.KWH, Service.Unit.CUBIC_METER)


def contract_meter_price(contract, unit, owner_id=None):
    """Giá điện/nước áp cho hợp đồng: giá riêng của hợp đồng nếu có, không thì giá trong danh mục.

    Trả về (dịch vụ, đơn giá, là_giá_riêng).
    """
    if contract is not None and contract.pk and not contract._state.adding:
        own = (
            contract.contract_services.filter(is_active=True, service__unit=unit)
            .select_related("service").order_by("created_at").first()
        )
        if own:
            return own.service, own.unit_price, True
        owner_id = contract.room.building.owner_id
    srv = _default_service(owner_id, unit)
    return srv, (srv.unit_price if srv else None), False


def contract_meter_prices(contract):
    """Dòng hiển thị giá điện, nước của một hợp đồng."""
    rows = []
    for unit in METER_UNITS:
        srv, price, own = contract_meter_price(contract, unit)
        if srv:
            rows.append({"name": srv.name, "unit_price": price, "unit_display": srv.get_unit_display(), "own": own})
    return rows


def _billable_services(contract):
    """Dịch vụ của hợp đồng; nếu thiếu điện/nước thì lấy dịch vụ mặc định của chủ nhà."""
    services = []
    units = set()
    for cs in (
        contract.contract_services.filter(is_active=True, service__is_active=True)
        .select_related("service")
        .order_by("created_at")
    ):
        services.append((cs.service, cs.unit_price, cs.quantity))
        units.add(cs.service.unit)
    owner_id = contract.room.building.owner_id
    for unit in (Service.Unit.KWH, Service.Unit.CUBIC_METER):
        if unit not in units:
            srv = _default_service(owner_id, unit)
            if srv:
                services.append((srv, srv.unit_price, Decimal("1")))
    return services


def suggested_due_date(contract, period):
    day = min(max(contract.due_day, 1), 28)
    return period.replace(day=day)


def invoice_form_data(contract, period):
    """Dữ liệu gợi ý khi chọn hợp đồng: tiền phòng, chỉ số điện nước, dịch vụ."""
    room = contract.room
    occupants = _get_contract_occupant_count(contract, period)
    existing = (
        Invoice.objects.filter(contract=contract, period=period)
        .exclude(status=Invoice.Status.CANCELLED)
        .first()
    )
    lines = []
    for srv, unit_price, quantity in _billable_services(contract):
        line = {
            "service_id": str(srv.id),
            "name": srv.name,
            "unit": srv.unit,
            "unit_label": srv.get_unit_display(),
            "unit_price": _num(unit_price),
        }
        meter_type = METER_TYPES.get(srv.unit)
        if meter_type:
            reading = find_meter_reading(contract, meter_type, period)
            if reading:
                start, end = reading.previous_value, reading.current_value
                source = f"Đã ghi chỉ số kỳ {period:%m/%Y}"
            else:
                previous = find_previous_meter_reading(room, meter_type, period, contract)
                start = previous.current_value if previous else Decimal("0")
                end = None
                if previous is None:
                    source = "Chưa có chỉ số kỳ trước"
                elif getattr(previous, "is_initial", False):
                    source = "Từ chỉ số ban đầu khi nhận phòng"
                elif previous.period == period and previous.contract_id:
                    source = f"Từ chỉ số chốt khi trả phòng của hợp đồng {previous.contract.code}"
                else:
                    source = f"Từ chỉ số kỳ {previous.period:%m/%Y}"
            line.update(
                kind="meter",
                meter_type=meter_type,
                start=_num(start),
                end=_num(end) if end is not None else None,
                source=source,
            )
        elif srv.unit == Service.Unit.PERSON:
            line.update(kind="service", quantity=occupants if quantity == Decimal("1") else _num(quantity))
        else:
            line.update(kind="service", quantity=_num(quantity))
        lines.append(line)

    try:
        rent_amount, rent_description = prorated_rent(contract, period)
        rent_note = rent_description.partition("(")[2].rstrip(")")
    except ValidationError as exc:
        rent_amount, rent_note = contract.monthly_rent, ""
        out_of_term = exc.messages[0]
    else:
        out_of_term = ""
    return {
        "contract": {
            "id": str(contract.id),
            "code": contract.code,
            "room": f"Phòng {room.number}",
            "building": room.building.name,
            "tenant": contract.representative.full_name,
            "monthly_rent": _num(contract.monthly_rent),
            "occupants": occupants,
        },
        "rent": _num(rent_amount),
        "rent_note": rent_note,
        "out_of_term": out_of_term,
        "period": period.isoformat(),
        "due_date": suggested_due_date(contract, period).isoformat(),
        "existing_invoice": existing.code if existing else None,
        "lines": lines,
    }


def _decimal(value, label):
    try:
        number = Decimal(str(value if value not in (None, "") else 0))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"{label} không hợp lệ.") from None
    if not number.is_finite() or number < 0:
        raise ValidationError(f"{label} không được âm.")
    if number >= Decimal("1e12"):
        raise ValidationError(f"{label} quá lớn.")
    return number.quantize(Decimal("0.01"))


def _default_invoice_code(contract, period):
    return Invoice.next_code()


@transaction.atomic
def create_invoice_from_lines(
    *,
    contract: Contract,
    period: date,
    due_date: date,
    lines: list,
    code: str = "",
    discount: Decimal = Decimal("0"),
    paid_amount: Decimal = Decimal("0"),
    payment_method: str = Payment.Method.CASH,
    status: str = Invoice.Status.DRAFT,
    notes: str = "",
    created_by=None,
) -> Invoice:
    if period.day != 1:
        raise ValidationError("Kỳ hóa đơn phải là ngày đầu tiên của tháng.")
    contract = (
        Contract.objects.select_for_update()
        .select_related("room__building", "representative")
        .get(pk=contract.pk)
    )
    if contract.status != Contract.Status.ACTIVE:
        raise ValidationError("Chỉ có thể lập hóa đơn cho hợp đồng đang hiệu lực.")
    if Invoice.objects.filter(contract=contract, period=period).exclude(status=Invoice.Status.CANCELLED).exists():
        raise ValidationError(f"Hợp đồng {contract.code} đã có hóa đơn cho kỳ {period:%m/%Y}.")
    if not isinstance(lines, list) or not lines:
        raise ValidationError("Hóa đơn cần ít nhất một khoản tiền.")
    if len(lines) > MAX_LINES:
        raise ValidationError("Hóa đơn có quá nhiều khoản tiền.")
    if paid_amount > 0 and status == Invoice.Status.DRAFT:
        raise ValidationError("Hóa đơn bản nháp chưa ghi nhận thanh toán được. Hãy chọn \"Phát hành ngay\".")

    code = (code or "").strip().upper()
    if code and Invoice.objects.filter(code=code).exists():
        # Mã điền sẵn bị người khác dùng trước (2 người cùng tạo): cấp mã kế tiếp.
        if re.fullmatch(r"HD[0-9]{11,}", code):
            code = Invoice.next_code()
        else:
            raise ValidationError(f"Mã hóa đơn {code} đã tồn tại.")
    allowed = {str(srv.id): srv for srv, _, _ in _billable_services(contract)}
    month = f"{period:%m/%Y}"
    _, rent_description = prorated_rent(contract, period)

    items, meters = [], []
    for raw in lines:
        if not isinstance(raw, dict):
            raise ValidationError("Dữ liệu khoản tiền không hợp lệ.")
        kind = raw.get("kind")
        unit_price = _decimal(raw.get("unit_price"), "Đơn giá")
        manual = bool(raw.get("manual"))
        service = None
        if kind == "rent":
            description, quantity = rent_description, Decimal("1")
        elif kind == "meter":
            service = allowed.get(str(raw.get("service_id")))
            meter_type = METER_TYPES.get(service.unit) if service else None
            if not meter_type:
                raise ValidationError("Dịch vụ điện/nước không thuộc hợp đồng này.")
            if raw.get("end") in (None, ""):
                continue
            start = _decimal(raw.get("start"), "Chỉ số đầu")
            end = _decimal(raw.get("end"), "Chỉ số cuối")
            label, unit = METER_LABELS[meter_type]
            if end < start:
                raise ValidationError(f"{label}: chỉ số cuối kỳ phải lớn hơn hoặc bằng chỉ số đầu kỳ.")
            meters.append((meter_type, start, end))
            quantity = end - start
            description = f"{label} tháng {month} ({start.normalize():f} -> {end.normalize():f} {unit})"
        elif kind == "service":
            service = allowed.get(str(raw.get("service_id")))
            if not service or service.unit in METER_TYPES:
                raise ValidationError("Dịch vụ không thuộc hợp đồng này.")
            quantity = _decimal(raw.get("quantity"), f"Số lượng {service.name}")
            suffix = f" ({quantity.normalize():f} người)" if service.unit == Service.Unit.PERSON else ""
            description = f"{service.name} tháng {month}{suffix}"
        elif kind == "extra":
            description = str(raw.get("description") or "").strip()[:255]
            if not description:
                raise ValidationError("Phí dịch vụ thêm cần có tên.")
            quantity, manual = Decimal("1"), False
        else:
            raise ValidationError("Loại khoản tiền không hợp lệ.")

        amount = _decimal(raw.get("amount"), "Thành tiền") if manual else (quantity * unit_price).quantize(Decimal("0.01"))
        if amount == 0 and kind != "rent":
            continue
        items.append(InvoiceItem(
            service=service, description=description, quantity=quantity, unit_price=unit_price, amount=amount,
        ))

    if not items:
        raise ValidationError("Hóa đơn cần ít nhất một khoản tiền.")
    for meter_type, start, end in meters:
        record_contract_meter_reading(
            contract, meter_type, period, end, previous_value=start, recorded_by=created_by
        )

    invoice = Invoice.objects.create(
        code=code or _default_invoice_code(contract, period),
        contract=contract,
        period=period,
        issued_date=timezone.localdate(),
        due_date=due_date,
        discount=discount,
        status=status,
        notes=notes,
    )
    for item in items:
        item.invoice = invoice
    InvoiceItem.objects.bulk_create(items)
    invoice = recalculate_invoice(invoice)
    if discount > invoice.subtotal:
        raise ValidationError("Giảm trừ không được lớn hơn tổng tiền.")

    if invoice.status in {Invoice.Status.ISSUED, Invoice.Status.OVERDUE}:
        notify_contract_tenants(
            contract,
            title=f"Hóa đơn mới {invoice.code} kỳ {month}",
            content=(
                f"Hóa đơn {invoice.code} cho phòng {contract.room.number} kỳ {month} "
                f"đã được phát hành với tổng số tiền {invoice.total_amount:,.0f} đ. "
                f"Hạn thanh toán: {invoice.due_date:%d/%m/%Y}."
            ),
            created_by=created_by,
        )
    if paid_amount > 0:
        record_payment(
            invoice=invoice,
            amount=paid_amount,
            paid_at=timezone.now(),
            method=payment_method,
            received_by=created_by,
            notes="Ghi nhận khi tạo hóa đơn",
        )
        invoice.refresh_from_db()
    return invoice
