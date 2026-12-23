"""Chuyển phòng cho khách đang ở: thanh lý hợp đồng cũ, lập hợp đồng mới ở phòng mới, chuyển tiền cọc."""

from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Contract, ContractMember, ContractService, Room
from .services import _vnd, activate_contract, notify_contract_tenants, terminate_contract

BLOCKED_ROOM_STATUSES = {Room.Status.MAINTENANCE, Room.Status.INACTIVE}


def occupant_count(contract):
    ids = {contract.representative_id} | set(
        contract.members.filter(left_date__isnull=True).values_list("tenant_id", flat=True)
    )
    return len(ids)


def validate_transfer(contract: Contract, new_room: Room, transfer_date: date, end_date: date):
    if contract.status != Contract.Status.ACTIVE:
        raise ValidationError("Chỉ chuyển phòng cho hợp đồng đang hiệu lực.")
    if new_room.pk == contract.room_id:
        raise ValidationError({"new_room": "Phòng mới phải khác phòng đang ở."})
    if new_room.status in BLOCKED_ROOM_STATUSES or not new_room.building.is_active:
        raise ValidationError({"new_room": f"Phòng {new_room.number} đang {new_room.get_status_display().lower()}, không nhận khách."})
    if transfer_date <= contract.start_date:
        raise ValidationError({"transfer_date": "Ngày chuyển phải sau ngày bắt đầu hợp đồng hiện tại."})
    if transfer_date > contract.end_date:
        raise ValidationError({"transfer_date": f"Hợp đồng hiện tại đã hết hạn ngày {contract.end_date:%d/%m/%Y}."})
    if end_date < transfer_date:
        raise ValidationError({"end_date": "Ngày kết thúc hợp đồng mới phải sau ngày chuyển."})
    people = occupant_count(contract)
    if new_room.max_occupants and people > new_room.max_occupants:
        raise ValidationError({"new_room": f"Phòng {new_room.number} tối đa {new_room.max_occupants} người, hợp đồng đang có {people} người ở."})


@transaction.atomic
def transfer_room(
    contract: Contract,
    new_room: Room,
    transfer_date: date,
    *,
    monthly_rent: Decimal,
    deposit_amount: Decimal,
    end_date: date | None = None,
    electricity_end=None,
    water_end=None,
    electricity_start=None,
    water_start=None,
    settle: bool = True,
    reason: str = "",
    actor=None,
):
    """Trả về (hợp đồng cũ, hợp đồng mới, danh sách ghi chú)."""
    contract = Contract.objects.select_for_update().select_related("room__building", "representative").get(pk=contract.pk)
    new_room = Room.objects.select_for_update().select_related("building").get(pk=new_room.pk)
    end_date = end_date or contract.end_date
    validate_transfer(contract, new_room, transfer_date, end_date)
    if monthly_rent is None or monthly_rent < 0 or deposit_amount is None or deposit_amount < 0:
        raise ValidationError("Giá thuê và tiền cọc không được âm.")
    old_room = contract.room
    move_out = transfer_date - timedelta(days=1)

    new = Contract(
        code=Contract.next_code(),
        room=new_room,
        representative=contract.representative,
        start_date=transfer_date,
        end_date=end_date,
        monthly_rent=monthly_rent,
        deposit_amount=deposit_amount,
        billing_day=contract.billing_day,
        due_day=contract.due_day,
        terms=contract.terms,
        initial_electricity=electricity_start,
        initial_water=water_start,
        transferred_from=contract,
        notes=f"Chuyển từ phòng {old_room.number} - {old_room.building.name} (hợp đồng {contract.code}) ngày {transfer_date:%d/%m/%Y}."
        + (f" Lý do: {reason}" if reason else ""),
        status=Contract.Status.DRAFT,
    )
    # Kiểm tra trùng lịch phòng mới trước khi đụng tới hợp đồng cũ.
    new.status = Contract.Status.ACTIVE
    new.full_clean(exclude=["code"])
    new.status = Contract.Status.DRAFT

    terminated = terminate_contract(
        contract,
        reason=f"Chuyển sang phòng {new_room.number} - {new_room.building.name} (hợp đồng {new.code})."
        + (f" {reason}" if reason else ""),
        move_out_date=move_out,
        electricity_end=electricity_end,
        water_end=water_end,
        settle=settle,
        due_date=transfer_date + timedelta(days=5) if settle else None,
        created_by=actor,
    )
    notices = list(getattr(terminated, "settlement_notices", []))

    new.save()
    new = activate_contract(new)

    # Người ở cùng chuyển theo.
    for member in contract.members.filter(left_date__isnull=True):
        ContractMember.objects.create(contract=new, tenant=member.tenant, joined_date=transfer_date)
    contract.members.filter(left_date__isnull=True).update(left_date=move_out)

    # Dịch vụ đang dùng chuyển theo (giữ đơn giá đã thỏa thuận).
    existing = set(new.contract_services.values_list("service_id", flat=True))
    ContractService.objects.bulk_create([
        ContractService(contract=new, service=item.service, unit_price=item.unit_price, quantity=item.quantity)
        for item in contract.contract_services.filter(is_active=True).select_related("service")
        if item.service_id not in existing
    ])

    # Tiền cọc đang giữ chuyển sang hợp đồng mới.
    terminated.refresh_from_db()
    if terminated.deposit_status == Contract.DepositStatus.HELD:
        held = terminated.deposit_received_amount
        new.deposit_status = Contract.DepositStatus.HELD
        new.deposit_received_amount = held
        new.deposit_received_date = terminated.deposit_received_date
        new.deposit_received_method = terminated.deposit_received_method
        new.deposit_received_reference = terminated.deposit_received_reference
        new.deposit_received_by = terminated.deposit_received_by
        new.deposit_notes = f"Chuyển {_vnd(held)} đ tiền cọc từ hợp đồng {terminated.code}."
        new.save(update_fields=(
            "deposit_status", "deposit_received_amount", "deposit_received_date", "deposit_received_method",
            "deposit_received_reference", "deposit_received_by", "deposit_notes", "updated_at",
        ))
        terminated.deposit_status = Contract.DepositStatus.TRANSFERRED
        terminated.deposit_settled_date = transfer_date
        terminated.deposit_settled_by = actor
        terminated.deposit_refund_amount = Decimal("0")
        terminated.deposit_notes = f"{terminated.deposit_notes}\nChuyển sang hợp đồng {new.code} (phòng {new_room.number}).".strip()
        terminated.save(update_fields=(
            "deposit_status", "deposit_settled_date", "deposit_settled_by", "deposit_refund_amount", "deposit_notes", "updated_at",
        ))
        if deposit_amount > held:
            notices.append(f"Tiền cọc phòng mới {_vnd(deposit_amount)} đ, đã chuyển {_vnd(held)} đ: khách cần đóng thêm {_vnd(deposit_amount - held)} đ.")
        elif deposit_amount < held:
            notices.append(f"Tiền cọc phòng mới {_vnd(deposit_amount)} đ, đang giữ {_vnd(held)} đ: thừa {_vnd(held - deposit_amount)} đ, hoàn lại khi thanh lý hoặc trừ vào hóa đơn.")
        else:
            notices.append(f"Đã chuyển {_vnd(held)} đ tiền cọc sang hợp đồng {new.code}.")

    notify_contract_tenants(
        new,
        title=f"Chuyển phòng: phòng {old_room.number} → phòng {new_room.number}",
        content=(
            f"Bạn được chuyển từ phòng {old_room.number} sang phòng {new_room.number} - {new_room.building.name} "
            f"từ ngày {transfer_date:%d/%m/%Y}. Hợp đồng mới {new.code}, giá thuê {_vnd(monthly_rent)} đ/tháng."
        ),
        created_by=actor,
    )
    return terminated, new, notices
