"""Soạn mô tả ngắn và mô tả chi tiết cho các phòng.

Mặc định chỉ điền phòng chưa có mô tả ngắn, và thay mô tả chi tiết nếu đang trống hoặc quá ngắn
(dưới 120 ký tự, kiểu câu mẫu một dòng). --force: viết lại toàn bộ. --dry-run: chỉ in thử.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.rentals.models import Room
from apps.rentals.room_descriptions import build_descriptions

PLACEHOLDER_LENGTH = 120


class Command(BaseCommand):
    help = "Soạn mô tả ngắn + mô tả chi tiết cho phòng từ diện tích, tầng, tiện nghi, giá và vị trí tòa nhà."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Viết lại cả phòng đã có mô tả.")
        parser.add_argument("--dry-run", action="store_true", help="Chỉ in thử, không lưu.")
        parser.add_argument("--building", help="Chỉ xử lý một tòa nhà (tên chứa chuỗi này).")

    def handle(self, *args, force=False, dry_run=False, building=None, **options):
        rooms = Room.objects.select_related("building").prefetch_related("amenities").order_by("building__name", "number")
        if building:
            rooms = rooms.filter(building__name__icontains=building)
        changed = []
        for room in rooms:
            short, long = build_descriptions(room, {a.name for a in room.amenities.all()})
            fields = []
            if force or not room.short_description.strip():
                room.short_description = short
                fields.append("short_description")
            if force or len(room.description.strip()) < PLACEHOLDER_LENGTH:
                room.description = long
                fields.append("description")
            if fields:
                changed.append((room, fields))
        if dry_run:
            for room, _ in changed[:3]:
                self.stdout.write(f"--- {room.building.name} · {room.number}\n{room.short_description}\n\n{room.description}\n")
            self.stdout.write(f"(thử) sẽ cập nhật {len(changed)}/{rooms.count()} phòng.")
            return
        with transaction.atomic():
            for room, fields in changed:
                room.save(update_fields=[*fields, "updated_at"])
        self.stdout.write(self.style.SUCCESS(f"Đã cập nhật mô tả cho {len(changed)}/{rooms.count()} phòng."))
