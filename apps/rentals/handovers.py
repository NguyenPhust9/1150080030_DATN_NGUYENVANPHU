"""Biên bản bàn giao phòng (nhận phòng / trả phòng): tài sản, chỉ số điện nước, ảnh hiện trạng."""

import json
import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

from .models import MeterReading, RoomHandover

HANDOVER_FOLDER = "ql-phong-cho-thue/handovers/"
MAX_PHOTOS = 12
KIND_SLUGS = {"nhan-phong": RoomHandover.Kind.CHECK_IN, "tra-phong": RoomHandover.Kind.CHECK_OUT}
SLUG_OF = {kind: slug for slug, kind in KIND_SLUGS.items()}
BASE_ITEMS = (
    "Cửa ra vào, ổ khóa",
    "Tường, trần, sàn",
    "Cửa sổ, rèm",
    "Đèn chiếu sáng",
    "Ổ điện, công tắc",
    "Bồn rửa, vòi nước",
    "Nhà vệ sinh",
)
CONDITION_RANK = {"good": 0, "worn": 1, "damaged": 2, "missing": 3}


def latest_meter(contract, meter_type):
    reading = (
        MeterReading.objects.filter(room=contract.room_id, meter_type=meter_type)
        .order_by("-period", "-recorded_at")
        .first()
    )
    return reading.current_value if reading else None


def initial_values(contract, kind):
    """Gợi ý cho biên bản mới: tài sản theo tiện nghi phòng (trả phòng thì lấy theo biên bản nhận phòng)."""
    check_in = contract.handovers.filter(kind=RoomHandover.Kind.CHECK_IN).first()
    from_check_in = kind == RoomHandover.Kind.CHECK_OUT and check_in is not None
    if from_check_in and check_in.items:
        # Trả phòng: bắt đầu từ tình trạng lúc nhận phòng, người lập chỉ sửa chỗ khác đi.
        items = [{"name": item["name"], "condition": item.get("condition", "good"), "note": ""} for item in check_in.items]
    else:
        names = list(BASE_ITEMS) + [a.name for a in contract.room.amenities.all() if a.name not in BASE_ITEMS]
        items = [{"name": name, "condition": "good", "note": ""} for name in names]
    electricity = latest_meter(contract, MeterReading.MeterType.ELECTRICITY)
    water = latest_meter(contract, MeterReading.MeterType.WATER)
    if from_check_in:
        electricity = electricity if electricity is not None else check_in.electricity_reading
        water = water if water is not None else check_in.water_reading
    return {
        "items": items,
        "key_count": check_in.key_count if from_check_in else None,
        "electricity_reading": electricity,
        "water_reading": water,
    }


def _decimal(raw, label):
    raw = (raw or "").strip().replace(",", ".")
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValidationError(f"{label} không hợp lệ.") from None
    if value < 0:
        raise ValidationError(f"{label} không được âm.")
    return value


def parse_items(post):
    names = post.getlist("item_name")
    conditions = post.getlist("item_condition")
    notes = post.getlist("item_note")
    valid = set(RoomHandover.Condition.values)
    items = []
    for index, name in enumerate(names):
        name = name.strip()[:120]
        if not name:
            continue
        condition = conditions[index] if index < len(conditions) else "good"
        items.append({
            "name": name,
            "condition": condition if condition in valid else "good",
            "note": (notes[index] if index < len(notes) else "").strip()[:200],
        })
    return items


def parse_photos(post, existing):
    keep = set(post.getlist("keep_photo"))
    photos = [photo for photo in existing if photo.get("public_id") in keep]
    try:
        new = json.loads(post.get("photo_payload") or "[]")
    except ValueError:
        raise ValidationError("Thông tin ảnh tải lên không hợp lệ.") from None
    if not isinstance(new, list):
        raise ValidationError("Thông tin ảnh tải lên không hợp lệ.")
    for item in new:
        url, public_id = str(item.get("url", "")), str(item.get("public_id", ""))
        if not url.startswith("https://res.cloudinary.com/") or not public_id.startswith(HANDOVER_FOLDER):
            raise ValidationError("Thông tin ảnh tải lên không hợp lệ.")
        photos.append({"url": url[:1000], "public_id": public_id[:255]})
    if len(photos) > MAX_PHOTOS:
        raise ValidationError(f"Tối đa {MAX_PHOTOS} ảnh cho mỗi biên bản.")
    return photos


def apply_post(handover, post, parse_day):
    """Đọc form vào handover (chưa lưu). parse_day: hàm đổi chuỗi dd/mm/yyyy -> date."""
    handover.handover_date = parse_day(post.get("handover_date", ""))
    handover.electricity_reading = _decimal(post.get("electricity_reading"), "Chỉ số điện")
    handover.water_reading = _decimal(post.get("water_reading"), "Chỉ số nước")
    keys = re.sub(r"\D", "", post.get("key_count", ""))
    handover.key_count = int(keys) if keys else None
    handover.items = parse_items(post)
    handover.photos = parse_photos(post, handover.photos or [])
    handover.notes = post.get("notes", "").strip()[:2000]
    if not handover.items:
        raise ValidationError("Cần ít nhất một tài sản trong danh sách bàn giao.")
    return handover


def comparison(check_in, check_out):
    """So sánh trả phòng với nhận phòng: tài sản xấu đi, số điện nước đã dùng."""
    if not check_in or not check_out:
        return None
    before = {item["name"]: item for item in check_in.items}
    rows = []
    for item in check_out.items:
        old = before.get(item["name"])
        old_condition = old["condition"] if old else None
        worse = CONDITION_RANK.get(item["condition"], 0) > CONDITION_RANK.get(old_condition or "good", 0)
        rows.append({
            "name": item["name"],
            "before": RoomHandover.Condition(old_condition).label if old_condition else "—",
            "after": RoomHandover.Condition(item["condition"]).label,
            "note": item.get("note", ""),
            "worse": worse,
        })

    def used(a, b):
        return b - a if a is not None and b is not None and b >= a else None

    return {
        "rows": rows,
        "worse": [row for row in rows if row["worse"]],
        "electricity_used": used(check_in.electricity_reading, check_out.electricity_reading),
        "water_used": used(check_in.water_reading, check_out.water_reading),
    }


def handover_rows(contract):
    """Hai thẻ nhận phòng / trả phòng cho trang chi tiết hợp đồng."""
    existing = {h.kind: h for h in contract.handovers.all()}
    return [
        {"kind": kind, "slug": SLUG_OF[kind], "label": label, "obj": existing.get(kind)}
        for kind, label in RoomHandover.Kind.choices
    ]


def handover_settlement_hint(contract):
    """Tóm tắt biên bản trả phòng để gợi ý khấu trừ cọc."""
    handovers = {h.kind: h for h in contract.handovers.all()}
    check_in, check_out = handovers.get(RoomHandover.Kind.CHECK_IN), handovers.get(RoomHandover.Kind.CHECK_OUT)
    compare = comparison(check_in, check_out)
    if compare:
        flagged = compare["worse"]
    elif check_out:
        flagged = [
            {"name": item["name"], "after": RoomHandover.Condition(item["condition"]).label, "note": item.get("note", "")}
            for item in check_out.problem_items
        ]
    else:
        flagged = []
    return {
        "check_in": check_in,
        "check_out": check_out,
        "compare": compare,
        "flagged": flagged,
        "slug_out": SLUG_OF[RoomHandover.Kind.CHECK_OUT],
    }
