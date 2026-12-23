"""Ô nhập ngày tháng thống nhất kiểu Việt Nam: dd/mm/yyyy (kèm nút chọn lịch, xem static/js/vn-date.js)."""

from datetime import date, datetime

from django import forms

DATE_FORMATS = ["%d/%m/%Y", "%Y-%m-%d"]
MONTH_FORMATS = ["%m/%Y", "%Y-%m", "%d/%m/%Y", "%Y-%m-%d"]
DATETIME_FORMATS = ["%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]


def _attrs(kind, placeholder, maxlength, extra=None):
    attrs = {
        "class": "form-control vn-date",
        "data-vn-date": kind,
        "placeholder": placeholder,
        "inputmode": "numeric",
        "maxlength": str(maxlength),
        "autocomplete": "off",
    }
    attrs.update(extra or {})
    return attrs


class VNDateInput(forms.DateInput):
    input_type = "text"

    def __init__(self, attrs=None):
        super().__init__(attrs=_attrs("date", "dd/mm/yyyy", 10, attrs), format="%d/%m/%Y")


class VNMonthInput(forms.DateInput):
    input_type = "text"

    def __init__(self, attrs=None):
        super().__init__(attrs=_attrs("month", "mm/yyyy", 7, attrs), format="%m/%Y")


class VNDateTimeInput(forms.DateTimeInput):
    input_type = "text"

    def __init__(self, attrs=None):
        super().__init__(attrs=_attrs("datetime", "dd/mm/yyyy hh:mm", 16, attrs), format="%d/%m/%Y %H:%M")


def localize_date_fields(form):
    """Đổi mọi ô ngày/giờ của form sang kiểu dd/mm/yyyy, vẫn nhận cả yyyy-mm-dd."""
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, (VNDateInput, VNMonthInput, VNDateTimeInput)):
            continue
        extra = {k: v for k, v in widget.attrs.items() if k not in ("type", "class", "placeholder", "maxlength")}
        if isinstance(field, forms.DateTimeField):
            field.widget = VNDateTimeInput(extra)
            field.input_formats = DATETIME_FORMATS
        elif isinstance(field, forms.DateField):
            if widget.attrs.get("type") == "month":
                field.widget = VNMonthInput(extra)
                field.input_formats = MONTH_FORMATS
            else:
                field.widget = VNDateInput(extra)
                field.input_formats = DATE_FORMATS


def parse_vn_date(value):
    """Đọc ngày từ chuỗi dd/mm/yyyy hoặc yyyy-mm-dd (dùng cho tham số lọc, API)."""
    value = (value or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def format_vn_date(value):
    return value.strftime("%d/%m/%Y") if isinstance(value, date) else ""
