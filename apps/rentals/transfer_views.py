"""Trang chuyển phòng cho hợp đồng đang hiệu lực."""

from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .date_widgets import DATE_FORMATS, VNDateInput
from .handovers import latest_meter
from .models import Contract, MeterReading, Room
from .payment_claims import parse_amount
from .permissions import get_accessible_buildings, get_accessible_contracts, require_operator
from .transfers import BLOCKED_ROOM_STATUSES, occupant_count, transfer_room

METER_ATTRS = {"inputmode": "decimal", "placeholder": "Để trống nếu chưa chốt"}


class RoomTransferForm(forms.Form):
    new_room = forms.ModelChoiceField(label="Phòng chuyển đến", queryset=Room.objects.none(), empty_label="Chọn phòng")
    transfer_date = forms.DateField(label="Ngày chuyển (vào ở phòng mới)", input_formats=DATE_FORMATS, widget=VNDateInput())
    end_date = forms.DateField(label="Hợp đồng mới đến ngày", input_formats=DATE_FORMATS, widget=VNDateInput())
    monthly_rent = forms.CharField(label="Giá thuê phòng mới (đ/tháng)", required=False, widget=forms.TextInput(attrs={"inputmode": "numeric", "data-money": "1"}))
    deposit_amount = forms.CharField(label="Tiền cọc phòng mới (đ)", required=False, widget=forms.TextInput(attrs={"inputmode": "numeric", "data-money": "1"}))
    electricity_end = forms.DecimalField(label="Điện phòng cũ – chốt", required=False, min_value=0, widget=forms.TextInput(attrs=METER_ATTRS))
    water_end = forms.DecimalField(label="Nước phòng cũ – chốt", required=False, min_value=0, widget=forms.TextInput(attrs=METER_ATTRS))
    electricity_start = forms.DecimalField(label="Điện phòng mới – ban đầu", required=False, min_value=0, widget=forms.TextInput(attrs=METER_ATTRS))
    water_start = forms.DecimalField(label="Nước phòng mới – ban đầu", required=False, min_value=0, widget=forms.TextInput(attrs=METER_ATTRS))
    settle = forms.BooleanField(label="Lập hóa đơn tất toán phòng cũ (tiền phòng tính theo số ngày ở)", required=False, initial=True)
    reason = forms.CharField(label="Lý do chuyển", required=False, max_length=500,
                             widget=forms.TextInput(attrs={"placeholder": "VD: khách muốn phòng rộng hơn"}))

    def __init__(self, *args, contract=None, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        rooms = (
            Room.objects.filter(building__in=get_accessible_buildings(user), building__is_active=True)
            .exclude(pk=contract.room_id).exclude(status__in=[*BLOCKED_ROOM_STATUSES, Room.Status.OCCUPIED])
            .select_related("building").order_by("building__name", "number")
        )
        self.fields["new_room"].queryset = rooms
        self.fields["new_room"].label_from_instance = (
            lambda r: f"{r.building.name} · Phòng {r.number} · {r.get_status_display()} · {r.monthly_rent:,.0f} đ".replace(",", ".")
        )
        for name in ("monthly_rent", "deposit_amount"):
            self.fields[name].widget.attrs["placeholder"] = "Theo giá phòng mới"
        if not self.is_bound:
            self.initial.update({
                "transfer_date": timezone.localdate() + timedelta(days=1),
                "end_date": contract.end_date,
                "electricity_end": latest_meter(contract, MeterReading.MeterType.ELECTRICITY),
                "water_end": latest_meter(contract, MeterReading.MeterType.WATER),
            })

    def _money(self, name):
        raw = self.cleaned_data.get(name)
        if not raw:
            room = self.cleaned_data.get("new_room")
            return room.monthly_rent if room and name == "monthly_rent" else (room.deposit_amount if room else None)
        try:
            return parse_amount(raw)
        except ValidationError:
            raise forms.ValidationError("Số tiền không hợp lệ.") from None

    def clean(self):
        data = super().clean()
        if data.get("new_room"):
            data["monthly_rent"] = self._money("monthly_rent")
            data["deposit_amount"] = self._money("deposit_amount")
        return data


def _error_text(exc):
    if hasattr(exc, "message_dict"):
        return " ".join(msg for msgs in exc.message_dict.values() for msg in msgs)
    return " ".join(exc.messages)


@login_required
@require_http_methods(["GET", "POST"])
def contract_transfer(request, contract_id):
    require_operator(request.user)
    contract = get_object_or_404(
        get_accessible_contracts(request.user).select_related("room__building", "representative"), pk=contract_id
    )
    if contract.status != Contract.Status.ACTIVE:
        messages.error(request, "Chỉ chuyển phòng cho hợp đồng đang hiệu lực.")
        return redirect("contract-detail", contract_id=contract.pk)
    form = RoomTransferForm(request.POST or None, contract=contract, user=request.user)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            old, new, notices = transfer_room(
                contract, data["new_room"], data["transfer_date"],
                monthly_rent=data["monthly_rent"], deposit_amount=data["deposit_amount"], end_date=data["end_date"],
                electricity_end=data["electricity_end"], water_end=data["water_end"],
                electricity_start=data["electricity_start"], water_start=data["water_start"],
                settle=data["settle"], reason=data["reason"].strip(), actor=request.user,
            )
        except ValidationError as exc:
            form.add_error(None, _error_text(exc))
        else:
            messages.success(
                request,
                f"Đã chuyển {old.representative.full_name} từ phòng {old.room.number} sang phòng {new.room.number}. "
                f"Hợp đồng mới {new.code} có hiệu lực từ {new.start_date:%d/%m/%Y}.",
            )
            for notice in notices:
                messages.info(request, notice)
            return redirect("contract-detail", contract_id=new.pk)
    rooms = [
        {"id": str(r.pk), "rent": f"{r.monthly_rent:.0f}", "deposit": f"{r.deposit_amount or Decimal(0):.0f}", "max": r.max_occupants or 0}
        for r in form.fields["new_room"].queryset
    ]
    return render(request, "rentals/contract_transfer.html", {
        "contract": contract,
        "form": form,
        "rooms": rooms,
        "people": occupant_count(contract),
        "deposit_held": contract.deposit_status == Contract.DepositStatus.HELD,
    })
