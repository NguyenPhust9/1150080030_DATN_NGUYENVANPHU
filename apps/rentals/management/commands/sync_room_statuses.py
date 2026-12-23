"""Cập nhật trạng thái phòng theo hợp đồng: Đang thuê, Đang dọn dẹp, Đã đặt, Còn trống.

Trang Sơ đồ phòng và trang chủ đã tự đồng bộ mỗi ngày một lần; lệnh này dùng khi muốn
chạy theo lịch (Task Scheduler/cron) hoặc kiểm tra cho một ngày cụ thể.
"""

from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.rentals.services import sync_room_statuses


class Command(BaseCommand):
    help = "Đồng bộ trạng thái phòng theo hợp đồng và số ngày dọn phòng."

    def add_arguments(self, parser):
        parser.add_argument("--date", help="Ngày tính trạng thái (YYYY-MM-DD), mặc định hôm nay")

    def handle(self, *args, **options):
        today = None
        if options.get("date"):
            try:
                today = date.fromisoformat(options["date"])
            except ValueError as exc:
                raise CommandError("Ngày không hợp lệ, cần dạng YYYY-MM-DD.") from exc
        changed = sync_room_statuses(today=today)
        self.stdout.write(self.style.SUCCESS(f"Đã cập nhật trạng thái {changed} phòng."))
