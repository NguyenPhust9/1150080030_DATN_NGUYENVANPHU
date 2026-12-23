"""Quên mật khẩu: hệ thống chưa gửi email, nên yêu cầu được chuyển thành thông báo cho quản trị viên
(và chủ nhà quản lý khách thuê đó). Quản trị viên đặt lại mật khẩu trong trang Quản lý tài khoản."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.rentals.models import Notification

REQUEST_TITLE = "Yêu cầu đặt lại mật khẩu"
MAX_REQUESTS_PER_HOUR = 5


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (forwarded.split(",")[0] or request.META.get("REMOTE_ADDR", "")).strip()


def _find_user(identifier):
    User = get_user_model()
    identifier = identifier.strip()
    if not identifier:
        return None
    matches = User.objects.filter(
        Q(username__iexact=identifier) | Q(email__iexact=identifier) | Q(phone=identifier),
        is_active=True,
    )[:2]
    return matches[0] if len(matches) == 1 else None


def _recipients(user):
    User = get_user_model()
    people = {admin.pk: admin for admin in User.objects.filter(role=User.Role.ADMIN, is_active=True)}
    tenant = getattr(user, "tenant_profile", None)
    if tenant is not None and tenant.owner_id and tenant.owner.is_active:
        people[tenant.owner_id] = tenant.owner
    people.pop(user.pk, None)
    return people.values()


def send_password_request(user, contact="", note=""):
    """Tạo thông báo cho người có quyền đặt lại mật khẩu. Bỏ qua nếu vừa gửi trong 30 phút."""
    title = f"{REQUEST_TITLE}: {user.username}"
    if Notification.objects.filter(title=title, created_at__gte=timezone.now() - timedelta(minutes=30)).exists():
        return []
    name = user.get_full_name() or user.username
    parts = [f"{name} ({user.get_role_display()}) quên mật khẩu và nhờ đặt lại."]
    if contact:
        parts.append(f"Liên hệ: {contact}.")
    if note:
        parts.append(f"Ghi chú: {note}.")
    parts.append(f"Vào Quản trị → Quản lý tài khoản → {user.username} → Đặt lại mật khẩu.")
    content = " ".join(parts)
    return Notification.objects.bulk_create([
        Notification(title=title[:200], content=content, recipient=recipient, created_by=user)
        for recipient in _recipients(user)
    ])


@require_http_methods(["GET", "POST"])
def password_forgot(request):
    if request.user.is_authenticated:
        return redirect("password-change")
    if request.method == "POST":
        identifier = request.POST.get("identifier", "")[:150]
        contact = request.POST.get("contact", "").strip()[:100]
        note = request.POST.get("note", "").strip()[:300]
        if not identifier.strip():
            return render(request, "registration/password_forgot.html", {
                "error": "Vui lòng nhập tên đăng nhập, email hoặc số điện thoại.",
                "identifier": identifier, "contact": contact, "note": note,
            })
        key = f"pw-forgot:{_client_ip(request)}"
        attempts = cache.get(key, 0)
        if attempts < MAX_REQUESTS_PER_HOUR:
            cache.set(key, attempts + 1, 3600)
            user = _find_user(identifier)
            if user is not None:
                send_password_request(user, contact=contact, note=note)
        # Luôn trả cùng một thông báo để không lộ tài khoản nào tồn tại.
        return render(request, "registration/password_forgot.html", {"sent": True})
    return render(request, "registration/password_forgot.html", {})
