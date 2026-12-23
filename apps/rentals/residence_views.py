"""Khai báo tạm trú: theo dõi người đang ở đã đăng ký tạm trú chưa, sắp hết hạn, đã chuyển đi chưa xóa."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.shortcuts import render as render_page
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .date_widgets import parse_vn_date
from .models import Contract, ContractMember, Tenant
from .permissions import get_accessible_buildings, get_accessible_tenants, require_operator
from .xlsx import Sheet, xlsx_response

SOON_DAYS = 30
Status = Tenant.ResidenceStatus


def current_residents(user, building_id=""):
    """Người đang ở: đại diện + người ở cùng (chưa rời) của các hợp đồng đang hiệu lực. Mỗi người một dòng."""
    contracts = Contract.objects.filter(status=Contract.Status.ACTIVE, room__building__in=get_accessible_buildings(user))
    if building_id:
        contracts = contracts.filter(room__building_id=building_id)
    contracts = contracts.select_related("room__building", "representative")
    rows = {}
    for contract in contracts:
        rows.setdefault(contract.representative_id, {"tenant": contract.representative, "contract": contract,
                                                     "since": contract.start_date, "role": "Đại diện"})
    members = ContractMember.objects.filter(contract__in=contracts, left_date__isnull=True).select_related(
        "tenant", "contract__room__building"
    )
    for member in members:
        rows.setdefault(member.tenant_id, {"tenant": member.tenant, "contract": member.contract,
                                           "since": member.joined_date, "role": "Ở cùng"})
    return list(rows.values())


def annotate(row, today):
    tenant = row["tenant"]
    row["days"] = (today - row["since"]).days if row.get("since") else None
    expires = tenant.residence_expires_on
    row["expired"] = tenant.residence_status == Status.REGISTERED and expires is not None and expires < today
    row["expiring"] = (tenant.residence_status == Status.REGISTERED and expires is not None
                       and today <= expires <= today + timedelta(days=SOON_DAYS))
    row["missing"] = tenant.residence_status in (Status.NOT_REGISTERED, Status.ENDED)
    return row


def moved_out_unclosed(user, living_ids):
    """Đã chuyển đi (không còn hợp đồng hiệu lực) nhưng tạm trú vẫn ghi là đã đăng ký / đang nộp."""
    return (
        get_accessible_tenants(user)
        .filter(residence_status__in=[Status.REGISTERED, Status.PENDING])
        .exclude(pk__in=living_ids)
        .order_by("full_name")
    )


def _collect(request):
    today = timezone.localdate()
    buildings = get_accessible_buildings(request.user).order_by("name")
    building_id = request.GET.get("building", "")
    if building_id and not buildings.filter(pk=building_id).exists():
        building_id = ""
    rows = [annotate(row, today) for row in current_residents(request.user, building_id)]
    rows.sort(key=lambda r: (not r["missing"], not (r["expired"] or r["expiring"]),
                             r["contract"].room.building.name, r["contract"].room.number, r["tenant"].full_name))
    return today, buildings, building_id, rows


@login_required
@require_GET
def residence_list(request):
    require_operator(request.user)
    today, buildings, building_id, rows = _collect(request)
    moved = list(moved_out_unclosed(request.user, [r["tenant"].pk for r in rows]))
    counts = {
        "all": len(rows),
        "missing": sum(r["missing"] for r in rows),
        "expiring": sum(r["expiring"] or r["expired"] for r in rows),
        "registered": sum(r["tenant"].residence_status == Status.REGISTERED for r in rows),
        "moved": len(moved),
    }
    tab = request.GET.get("tab", "")
    if tab == "missing":
        shown = [r for r in rows if r["missing"]]
    elif tab == "expiring":
        shown = [r for r in rows if r["expiring"] or r["expired"]]
    elif tab == "pending":
        shown = [r for r in rows if r["tenant"].residence_status == Status.PENDING]
    elif tab == "moved":
        shown = []
    else:
        tab, shown = "", rows
    return render_page(request, "rentals/residence_list.html", {
        "rows": shown,
        "moved": moved if tab in ("", "moved") else [],
        "tab": tab,
        "counts": counts,
        "buildings": buildings,
        "building_id": building_id,
        "status_choices": Status.choices,
        "today": today,
    })


@login_required
@require_POST
def residence_update(request, tenant_id):
    require_operator(request.user)
    tenant = get_object_or_404(get_accessible_tenants(request.user), pk=tenant_id)
    status = request.POST.get("residence_status", "")
    if status not in Status.values:
        messages.error(request, "Tình trạng tạm trú không hợp lệ.")
    else:
        registered = parse_vn_date(request.POST.get("residence_registered_on"))
        expires = parse_vn_date(request.POST.get("residence_expires_on"))
        if registered and expires and expires < registered:
            messages.error(request, "Ngày hết hạn tạm trú phải sau ngày đăng ký.")
        else:
            if status == Status.REGISTERED and not registered:
                registered = tenant.residence_registered_on or timezone.localdate()
            tenant.residence_status = status
            tenant.residence_registered_on = registered
            tenant.residence_expires_on = expires
            tenant.residence_note = request.POST.get("residence_note", tenant.residence_note).strip()[:1000]
            tenant.save(update_fields=["residence_status", "residence_registered_on", "residence_expires_on",
                                       "residence_note", "updated_at"])
            messages.success(request, f"Đã cập nhật tạm trú của {tenant.full_name}: {tenant.get_residence_status_display()}.")
    back = request.POST.get("next", "")
    return redirect(back if back.startswith("/") and not back.startswith("//") else reverse("residences"))


@login_required
@require_GET
def residence_export(request):
    """Danh sách người đang ở (đủ thông tin để khai báo tạm trú với công an khu vực)."""
    require_operator(request.user)
    today, _, building_id, rows = _collect(request)
    sheet = Sheet("Tạm trú", "DANH SÁCH NGƯỜI ĐANG Ở TRỌ", f"Ngày xuất: {today:%d/%m/%Y} · {len(rows)} người")
    for header, width, kind in (
        ("STT", 6, "number"), ("Họ và tên", 24, "text"), ("Ngày sinh", 12, "date"), ("Giới tính", 9, "text"),
        ("Số CCCD/Hộ chiếu", 17, "text"), ("Ngày cấp", 12, "date"), ("Địa chỉ thường trú", 34, "text"),
        ("Số điện thoại", 13, "text"), ("Nghề nghiệp", 16, "text"), ("Tòa nhà", 20, "text"), ("Phòng", 8, "text"),
        ("Địa chỉ nơi ở", 32, "text"), ("Vai trò", 10, "text"), ("Ở từ ngày", 12, "date"),
        ("Tình trạng tạm trú", 16, "text"), ("Ngày đăng ký", 12, "date"), ("Tạm trú đến", 12, "date"), ("Ghi chú", 24, "text"),
    ):
        sheet.column(header, width, kind)
    for i, row in enumerate(rows, 1):
        t, room = row["tenant"], row["contract"].room
        sheet.add(
            i, t.full_name, t.date_of_birth, t.get_gender_display(), t.identity_number or "", t.identity_issued_date,
            t.permanent_address, t.phone, t.occupation, room.building.name, room.number, room.building.address,
            row["role"], row["since"], t.get_residence_status_display(), t.residence_registered_on,
            t.residence_expires_on, t.residence_note,
        )
    return xlsx_response("tam-tru", [sheet])
