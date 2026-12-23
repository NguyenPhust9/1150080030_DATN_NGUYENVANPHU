"""Tạo dịch vụ "Phí máy lạnh" và gắn vào hợp đồng của các phòng có máy lạnh."""

from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.rentals.models import Contract, Service
from apps.rentals.services import (
    AIR_CONDITIONER_AMENITY,
    AIR_CONDITIONER_FEE_SERVICE,
    attach_air_conditioner_fee,
)


class Command(BaseCommand):
    help = "Tạo/cập nhật dịch vụ 'Phí máy lạnh' (đơn vị Phòng) và gắn vào hợp đồng đang hiệu lực của phòng có máy lạnh."

    def add_arguments(self, parser):
        parser.add_argument("--price", required=True, help="Đơn giá mỗi tháng, ví dụ 200000")
        parser.add_argument("--dry-run", action="store_true", help="Chỉ đếm, không ghi vào database")

    def handle(self, *args, **options):
        try:
            price = Decimal(str(options["price"]))
        except InvalidOperation as exc:
            raise CommandError("Đơn giá không hợp lệ.") from exc
        if price < 0:
            raise CommandError("Đơn giá không được âm.")

        contracts = (
            Contract.objects.filter(
                status__in=(Contract.Status.ACTIVE, Contract.Status.DRAFT),
                room__amenities__name=AIR_CONDITIONER_AMENITY,
            )
            .select_related("room__building")
            .distinct()
        )
        if options["dry_run"]:
            self.stdout.write(f"Sẽ gắn phí cho tối đa {contracts.count()} hợp đồng (giá {price:,.0f} đ).")
            return

        with transaction.atomic():
            service, created = Service.objects.update_or_create(
                name=AIR_CONDITIONER_FEE_SERVICE,
                owner=None,
                defaults={"unit": Service.Unit.ROOM, "unit_price": price, "is_metered": False, "is_active": True},
            )
            attached = 0
            for contract in contracts:
                before = contract.contract_services.filter(service=service).exists()
                if attach_air_conditioner_fee(contract) and not before:
                    attached += 1
        action = "Đã tạo" if created else "Đã cập nhật"
        self.stdout.write(self.style.SUCCESS(
            f"{action} dịch vụ '{service.name}' {price:,.0f} đ/phòng/tháng; gắn mới cho {attached} hợp đồng."
        ))
