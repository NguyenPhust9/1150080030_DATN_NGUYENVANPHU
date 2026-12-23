"""Đặt lịch xem phòng từ trang công khai và danh sách khách hẹn xem cho người quản lý."""

import re
from datetime import time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.services import get_client_ip

from .date_widgets import parse_vn_date
from .models import Notification, Room, ViewingRequest
from .permissions import get_accessible_buildings, require_operator
from .services import building_managers

RATE_LIMIT = 5  # số lần đặt lịch / giờ / IP
MAX_DAYS_AHEAD = 60
PHONE_RE = re.compile(r"^(0|\+?84)\d{8,10}$")
# Giờ cụ thể khách được chọn: 07:00 → 21:00, mỗi 30 phút.
CUSTOM_TIMES = [time(hour, minute) for hour in range(7, 22) for minute in (0, 30) if (hour, minute) <= (21, 0)]


def normalize_phone(raw):
    phone = re.sub(r"[\s.\-()]", "", raw or "")
    if not PHONE_RE.match(phone):
        raise ValidationError("Số điện thoại không hợp lệ.")
    return "0" + phone[3:] if phone.startswith("+84") else ("0" + phone[2:] if phone.startswith("84") else phone)


def build_request(room, post, ip=None):
    """Kiểm tra dữ liệu form, trả về ViewingRequest (chưa lưu)."""
    full_name = " ".join((post.get("full_name") or "").split())[:120]
    if len(full_name) < 2:
        raise ValidationError("Vui lòng nhập họ tên.")
    phone = normalize_phone(post.get("phone"))
    email = (post.get("email") or "").strip()[:254]
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ValidationError("Email không hợp lệ.")
    day = parse_vn_date(post.get("preferred_date"))
    today = timezone.localdate()
    if day is None:
        raise ValidationError("Vui lòng chọn ngày muốn xem phòng (dd/mm/yyyy).")
    if day < today:
        raise ValidationError("Ngày xem phòng không được ở quá khứ.")
    if day > today + timedelta(days=MAX_DAYS_AHEAD):
        raise ValidationError(f"Chỉ đặt lịch trong vòng {MAX_DAYS_AHEAD} ngày tới.")
    slot = post.get("time_slot") or ViewingRequest.TimeSlot.MORNING
    if slot not in ViewingRequest.TimeSlot.values:
        raise ValidationError("Khung giờ không hợp lệ.")
    preferred_time = None
    if slot == ViewingRequest.TimeSlot.CUSTOM:
        raw = (post.get("preferred_time") or "").strip()
        preferred_time = next((t for t in CUSTOM_TIMES if f"{t:%H:%M}" == raw), None)
        if preferred_time is None:
            raise ValidationError("Vui lòng chọn giờ muốn xem phòng (từ 07:00 đến 21:00).")
    return ViewingRequest(
        room=room, full_name=full_name, phone=phone, email=email, preferred_date=day, time_slot=slot,
        preferred_time=preferred_time, message=(post.get("message") or "").strip()[:1000], ip_address=ip,
    )


def notify_viewing_request(viewing):
    building = viewing.room.building
    content = (
        f"{viewing.full_name} ({viewing.phone}) muốn xem phòng {viewing.room.number} - {building.name} "
        f"ngày {viewing.preferred_date:%d/%m/%Y}, {viewing.when_display.lower()}."
        + (f" Lời nhắn: {viewing.message[:200]}" if viewing.message else "")
    )
    Notification.objects.bulk_create([
        Notification(
            title=f"Lịch xem phòng mới: phòng {viewing.room.number} - {building.name}"[:200],
            content=content, recipient=user, building=building,
        )
        for user in building_managers(building).values()
    ])


def _public_reply(request, room, ok, text, status=200):
    if request.headers.get("x-requested-with") == "fetch":
        return JsonResponse({"ok": ok, "message": text}, status=status)
    url = reverse("public-room-detail", args=[room.pk])
    return redirect(f"{url}?datlich={'ok' if ok else 'loi'}#dat-lich")


@require_POST
def public_viewing_request(request, room_id):
    room = get_object_or_404(
        Room.objects.select_related("building__owner"), pk=room_id,
        status=Room.Status.AVAILABLE, building__is_active=True,
    )
    success = "Đã gửi yêu cầu đặt lịch. Chúng tôi sẽ gọi lại để xác nhận giờ xem phòng."
    if request.POST.get("website"):  # bẫy bot: ô ẩn mà người thật không điền
        return _public_reply(request, room, True, success)
    ip = get_client_ip(request)
    key = f"viewing:{ip or 'unknown'}"
    if cache.get(key, 0) >= RATE_LIMIT:
        return _public_reply(request, room, False, "Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau hoặc gọi trực tiếp cho chúng tôi.", 429)
    try:
        viewing = build_request(room, request.POST, ip)
    except ValidationError as exc:
        return _public_reply(request, room, False, " ".join(exc.messages), 400)
    cache.set(key, cache.get(key, 0) + 1, 3600)
    duplicate = ViewingRequest.objects.filter(
        room=room, phone=viewing.phone, status=ViewingRequest.Status.NEW,
        created_at__gte=timezone.now() - timedelta(hours=24),
    ).first()
    if duplicate:
        duplicate.preferred_date, duplicate.time_slot = viewing.preferred_date, viewing.time_slot
        duplicate.preferred_time, duplicate.message = viewing.preferred_time, viewing.message or duplicate.message
        duplicate.save(update_fields=["preferred_date", "time_slot", "preferred_time", "message", "updated_at"])
        return _public_reply(request, room, True, "Đã cập nhật yêu cầu đặt lịch trước đó của bạn. Chúng tôi sẽ sớm liên hệ.")
    viewing.save()
    notify_viewing_request(viewing)
    return _public_reply(request, room, True, success)


def accessible_viewings(user):
    return ViewingRequest.objects.filter(room__building__in=get_accessible_buildings(user))


@login_required
@require_GET
def viewing_list(request):
    require_operator(request.user)
    base = accessible_viewings(request.user)
    buildings = get_accessible_buildings(request.user).order_by("name")
    building_id = request.GET.get("building", "")
    if building_id and buildings.filter(pk=building_id).exists():
        base = base.filter(room__building_id=building_id)
    else:
        building_id = ""
    q = request.GET.get("q", "").strip()
    if q:
        base = base.filter(Q(full_name__icontains=q) | Q(phone__icontains=q) | Q(room__number__icontains=q))
    counts = dict(base.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    status = request.GET.get("status", "")
    objects = base
    if status == "open":
        objects = objects.filter(status__in=[ViewingRequest.Status.NEW, ViewingRequest.Status.CONTACTED, ViewingRequest.Status.SCHEDULED])
    elif status in ViewingRequest.Status.values:
        objects = objects.filter(status=status)
    else:
        status = ""
    objects = objects.select_related("room__building", "handled_by").order_by("-created_at", "-id")
    page = Paginator(objects, 20).get_page(request.GET.get("page"))
    tabs = [("", "Tất cả", sum(counts.values())), ("open", "Đang xử lý", sum(counts.get(s, 0) for s in ("new", "contacted", "scheduled")))]
    tabs += [(value, label, counts.get(value, 0)) for value, label in ViewingRequest.Status.choices]
    return render(request, "rentals/viewing_list.html", {
        "page_obj": page,
        "objects": page.object_list,
        "tabs": tabs,
        "status": status,
        "q": q,
        "buildings": buildings,
        "building_id": building_id,
        "status_choices": ViewingRequest.Status.choices,
        "today": timezone.localdate(),
    })


@login_required
@require_POST
def viewing_update(request, viewing_id):
    require_operator(request.user)
    viewing = get_object_or_404(accessible_viewings(request.user).select_related("room"), pk=viewing_id)
    status = request.POST.get("status", viewing.status)
    if status not in ViewingRequest.Status.values:
        messages.error(request, "Trạng thái không hợp lệ.")
    else:
        viewing.status = status
        viewing.manager_note = request.POST.get("manager_note", viewing.manager_note).strip()[:2000]
        viewing.handled_by = request.user
        viewing.save(update_fields=["status", "manager_note", "handled_by", "updated_at"])
        messages.success(request, f"Đã cập nhật lịch xem phòng của {viewing.full_name}: {viewing.get_status_display()}.")
    back = request.POST.get("next", "")
    return redirect(back if back.startswith("/") and not back.startswith("//") else reverse("viewing-requests"))
