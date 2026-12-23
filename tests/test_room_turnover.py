"""Đổi khách giữa tháng: trả phòng, dọn phòng, tiền phòng theo ngày, chỉ số điện nước theo hợp đồng."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.rentals.forms import ContractForm, MeterReadingForm
from apps.rentals.invoice_builder import invoice_form_data
from apps.rentals.models import Building, Contract, Invoice, MeterReading, Payment, Room, Service, Tenant
from apps.rentals.services import (
    activate_contract,
    create_monthly_invoice,
    record_payment,
    sync_room_statuses,
    terminate_contract,
)

User = get_user_model()
JAN = date(2027, 1, 1)


class RoomTurnoverTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner_turnover", password="Password123!", role="owner")
        self.building = Building.objects.create(name="Tòa Turnover", address="1 Lê Lợi", owner=self.owner)
        self.room = Room.objects.create(
            building=self.building, number="T101", monthly_rent=Decimal("3100000"), status=Room.Status.OCCUPIED
        )
        self.old_tenant = Tenant.objects.create(owner=self.owner, full_name="Khách cũ", phone="0900000001", identity_number="T1")
        self.new_tenant = Tenant.objects.create(owner=self.owner, full_name="Khách mới", phone="0900000002", identity_number="T2")
        self.elec = Service.objects.create(name="Điện", unit=Service.Unit.KWH, unit_price=Decimal("4000"), is_metered=True)
        self.old = Contract.objects.create(
            code="HD-OLD", room=self.room, representative=self.old_tenant,
            start_date=date(2026, 6, 1), end_date=date(2027, 5, 31),
            monthly_rent=Decimal("3100000"), status=Contract.Status.ACTIVE,
        )
        MeterReading.objects.create(
            room=self.room, contract=self.old, meter_type=MeterReading.MeterType.ELECTRICITY,
            period=date(2026, 12, 1), previous_value=Decimal("900"), current_value=Decimal("1000"),
            recorded_by=self.owner,
        )

    def new_contract(self, start, **extra):
        return Contract.objects.create(
            code=extra.pop("code", "HD-NEW"), room=self.room, representative=self.new_tenant,
            start_date=start, end_date=date(2027, 12, 31), monthly_rent=Decimal("3100000"), **extra,
        )

    def move_out_on_15th(self):
        return terminate_contract(
            self.old, move_out_date=date(2027, 1, 15), electricity_end=Decimal("1050"),
            settle=True, created_by=self.owner,
        )

    def test_settlement_invoice_prorates_rent_and_uses_final_reading(self):
        self.move_out_on_15th()
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Contract.Status.TERMINATED)
        self.assertEqual(self.old.move_out_date, date(2027, 1, 15))
        invoice = self.old.invoices.get(period=JAN)
        rent = invoice.items.get(service__isnull=True)
        self.assertEqual(rent.amount, Decimal("1500000"))  # 3.100.000 × 15/31
        self.assertIn("15/31 ngày", rent.description)
        electricity = invoice.items.get(service=self.elec)
        self.assertEqual(electricity.quantity, Decimal("50"))  # 1000 -> 1050
        self.assertIn("trả phòng ngày 15/01/2027", invoice.notes)

    def test_next_tenant_must_wait_for_cleaning_days(self):
        self.move_out_on_15th()
        too_early = self.new_contract(date(2027, 1, 16))
        with self.assertRaises(ValidationError) as ctx:
            activate_contract(too_early)
        self.assertIn("2 ngày dọn phòng", str(ctx.exception))
        self.assertIn("18/01/2027", str(ctx.exception))

        Contract.objects.filter(pk=too_early.pk).update(start_date=date(2027, 1, 18))
        activate_contract(too_early)
        too_early.refresh_from_db()
        self.assertEqual(too_early.status, Contract.Status.ACTIVE)

        # Tòa nhà không cần dọn phòng thì khách mới vào ngay hôm sau.
        self.building.cleaning_days = 0
        self.building.save(update_fields=("cleaning_days",))
        Contract.objects.filter(pk=too_early.pk).update(start_date=date(2027, 1, 16))
        too_early.refresh_from_db()
        self.assertEqual(too_early.room_conflict_message(), "")

    def test_draft_form_warns_about_cleaning_days(self):
        self.move_out_on_15th()
        form = ContractForm(
            data={
                "code": "", "room": str(self.room.id), "representative": str(self.new_tenant.id),
                "start_date": "2027-01-17", "end_date": "2027-12-31", "monthly_rent": "3100000",
                "deposit_amount": "0", "billing_day": "1", "due_day": "5", "terms": "Điều khoản",
            },
            user=self.owner,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("Ngày bắt đầu sớm nhất là 18/01/2027", str(form.errors["start_date"]))

    def test_new_tenant_first_invoice_prorated_and_meter_continues(self):
        self.move_out_on_15th()
        new = self.new_contract(date(2027, 1, 18), status=Contract.Status.ACTIVE)
        data = invoice_form_data(new, JAN)
        self.assertEqual(data["rent"], 1400000.0)  # 3.100.000 × 14/31
        self.assertIn("14/31 ngày", data["rent_note"])
        meter = next(line for line in data["lines"] if line.get("kind") == "meter" and line["unit"] == Service.Unit.KWH)
        self.assertEqual(meter["start"], 1050.0)
        self.assertIn("HD-OLD", meter["source"])

        MeterReading.objects.create(
            room=self.room, contract=new, meter_type=MeterReading.MeterType.ELECTRICITY, period=JAN,
            previous_value=Decimal("1050"), current_value=Decimal("1080"), recorded_by=self.owner,
        )
        invoice = create_monthly_invoice(new, JAN, date(2027, 1, 25))
        self.assertEqual(invoice.items.get(service=self.elec).quantity, Decimal("30"))
        self.assertEqual(invoice.items.get(service__isnull=True).amount, Decimal("1400000"))
        # Hai hợp đồng có chỉ số riêng trong cùng tháng của cùng phòng.
        self.assertEqual(MeterReading.objects.filter(room=self.room, period=JAN).count(), 2)

    def test_room_status_follows_move_out_cleaning_and_booking(self):
        self.building.cleaning_days = 1
        self.building.save(update_fields=("cleaning_days",))
        with patch("django.utils.timezone.localdate", return_value=date(2027, 1, 10)):
            terminate_contract(self.old, move_out_date=date(2027, 1, 15))
            self.new_contract(date(2027, 1, 20), status=Contract.Status.ACTIVE)
            sync_room_statuses()
        expected = {
            date(2027, 1, 14): Room.Status.OCCUPIED,  # khách cũ còn ở
            date(2027, 1, 15): Room.Status.CLEANING,  # ngày trả phòng
            date(2027, 1, 16): Room.Status.CLEANING,  # 1 ngày dọn
            date(2027, 1, 17): Room.Status.RESERVED,  # đã có khách đặt từ 20/01
            date(2027, 1, 20): Room.Status.OCCUPIED,
        }
        for day, status in expected.items():
            sync_room_statuses(today=day)
            self.room.refresh_from_db()
            self.assertEqual(self.room.status, status, day)

    def test_room_map_shows_cleaning_note(self):
        with patch("django.utils.timezone.localdate", return_value=date(2027, 1, 16)):
            terminate_contract(self.old, move_out_date=date(2027, 1, 15))
            self.client.force_login(self.owner)
            response = self.client.get(reverse("room-map"))
        self.assertContains(response, "Đang dọn dẹp")
        self.assertContains(response, "Trống từ 18/01")

    def test_unpaid_invoice_of_move_out_month_is_replaced_by_settlement(self):
        full_month = create_monthly_invoice(self.old, JAN, date(2027, 1, 5))
        self.move_out_on_15th()
        full_month.refresh_from_db()
        self.assertEqual(full_month.status, Invoice.Status.CANCELLED)
        settlement = self.old.invoices.exclude(status=Invoice.Status.CANCELLED).get(period=JAN)
        self.assertEqual(settlement.items.get(service__isnull=True).amount, Decimal("1500000"))
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Contract.Status.TERMINATED)

    def test_paid_invoice_of_move_out_month_is_kept_and_contract_still_terminates(self):
        paid = create_monthly_invoice(self.old, JAN, date(2027, 1, 5))
        record_payment(invoice=paid, amount=paid.total_amount, paid_at=timezone.now(), method=Payment.Method.CASH, received_by=self.owner)
        contract = self.move_out_on_15th()
        self.assertEqual(contract.status, Contract.Status.TERMINATED)
        self.assertEqual(self.old.invoices.exclude(status=Invoice.Status.CANCELLED).count(), 1)
        self.assertTrue(any("không lập hóa đơn tất toán" in n for n in contract.settlement_notices))

    def test_terminate_view_and_meter_form_with_two_contracts(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("contract-terminate", args=[self.old.id]),
            {"move_out_date": "2027-01-15", "electricity_end": "1050", "settle": "on"},
        )
        self.assertEqual(response.status_code, 302)
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, Contract.Status.TERMINATED)
        self.assertTrue(self.old.invoices.filter(period=JAN).exists())

        self.new_contract(date(2027, 1, 18), status=Contract.Status.ACTIVE)
        form = MeterReadingForm(
            data={"room": str(self.room.id), "meter_type": "water", "period": "2027-01-01", "current_value": "10"},
            user=self.owner,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("2 hợp đồng", str(form.errors["contract"]))
