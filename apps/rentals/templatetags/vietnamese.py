from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def unlocalize(value):
    """Use a dot-decimal value in HTML numeric attributes."""
    return "" if value is None else str(value)


@register.filter
def vnd(value):
    """Format a number with Vietnamese thousands separators, without a currency suffix."""
    if value in (None, ""):
        return "0"
    try:
        amount = Decimal(str(value)).quantize(Decimal("1"))
    except (InvalidOperation, TypeError, ValueError):
        return value
    return f"{amount:,.0f}".replace(",", ".")


@register.simple_tag(takes_context=True)
def unread_notifications_count(context):
    request = context.get("request")
    user = getattr(request, "user", None) or context.get("user")
    if user and getattr(user, "is_authenticated", False):
        return user.notifications.filter(is_read=False).count()
    return 0


@register.simple_tag(takes_context=True)
def new_viewings_count(context):
    """Số yêu cầu xem phòng mới chưa xử lý (chỉ cho người quản lý)."""
    request = context.get("request")
    user = getattr(request, "user", None) or context.get("user")
    if not user or not getattr(user, "is_authenticated", False) or getattr(user, "role", "") == "tenant":
        return 0
    from apps.rentals.models import ViewingRequest
    from apps.rentals.permissions import get_accessible_buildings

    try:
        return ViewingRequest.objects.filter(
            status=ViewingRequest.Status.NEW, room__building__in=get_accessible_buildings(user)
        ).count()
    except Exception:  # noqa: BLE001 - menu không được làm hỏng trang
        return 0


@register.simple_tag(takes_context=True)
def pending_claims_count(context):
    """Số lần khách báo chuyển khoản đang chờ xác nhận (chỉ cho người quản lý)."""
    request = context.get("request")
    user = getattr(request, "user", None) or context.get("user")
    if not user or not getattr(user, "is_authenticated", False) or getattr(user, "role", "") == "tenant":
        return 0
    from apps.rentals.models import PaymentClaim
    from apps.rentals.permissions import get_accessible_invoices

    try:
        return PaymentClaim.objects.filter(
            status=PaymentClaim.Status.PENDING, invoice__in=get_accessible_invoices(user)
        ).count()
    except Exception:  # noqa: BLE001 - menu không được làm hỏng trang
        return 0


@register.simple_tag(takes_context=True)
def unread_chat_count(context):
    request = context.get("request")
    user = getattr(request, "user", None) or context.get("user")
    if not user or not getattr(user, "is_authenticated", False):
        return 0

    from apps.rentals.models import ChatMessage
    from apps.rentals.permissions import get_accessible_conversations

    return (
        ChatMessage.objects.filter(
            conversation__in=get_accessible_conversations(user)
        )
        .exclude(sender=user)
        .exclude(read_by=user)
        .distinct()
        .count()
    )


@register.filter(name="has_perm_code")
def has_perm_code_filter(user, perm_code: str) -> bool:
    from apps.rentals.permissions import has_perm_code

    return has_perm_code(user, perm_code)



_DIGITS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")


def _read_block(number, full):
    """Đọc một nhóm 3 chữ số (0-999). ``full``: nhóm không đứng đầu nên phải đọc đủ "không trăm"."""
    hundreds, tens, units = number // 100, number // 10 % 10, number % 10
    words = []
    if full or hundreds:
        words += [_DIGITS[hundreds], "trăm"]
    if tens == 0:
        if units and words:
            words.append("lẻ")
    elif tens == 1:
        words.append("mười")
    else:
        words += [_DIGITS[tens], "mươi"]
    if units:
        if units == 1 and tens > 1:
            words.append("mốt")
        elif units == 5 and tens > 0:
            words.append("lăm")
        elif units == 4 and tens > 1:
            words.append("tư")
        else:
            words.append(_DIGITS[units])
    return words


def _read_number(number):
    if number >= 1_000_000_000:
        head, rest = divmod(number, 1_000_000_000)
        words = _read_number(head) + ["tỷ"]
        return words + (_read_number_tail(rest) if rest else [])
    return _read_number_tail(number, leading=True)


def _read_number_tail(number, leading=False):
    groups = [(number // 1_000_000) % 1000, (number // 1000) % 1000, number % 1000]
    names = ("triệu", "nghìn", "")
    words, started = [], not leading
    for value, name in zip(groups, names, strict=True):
        if value == 0:
            continue
        words += _read_block(value, full=started)
        if name:
            words.append(name)
        started = True
    return words


@register.filter
def vnd_words(value):
    """Số tiền bằng chữ, ví dụ 3.040.000 -> "Ba triệu không trăm bốn mươi nghìn đồng"."""
    try:
        number = int(Decimal(str(value)).quantize(Decimal("1")))
    except (InvalidOperation, TypeError, ValueError):
        return ""
    if number <= 0:
        return "Không đồng"
    text = " ".join(_read_number(number)) + " đồng"
    return text[0].upper() + text[1:]


@register.simple_tag
def vietqr_account():
    """Tài khoản nhận chuyển khoản (ngân hàng, số tài khoản, chủ tài khoản) để hiển thị cạnh mã QR."""
    from apps.rentals.vietqr import account_info

    return account_info()
