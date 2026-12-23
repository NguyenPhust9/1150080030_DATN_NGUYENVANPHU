"""Form "Tạo hóa đơn mới" kiểu QL_PhongTro: dữ liệu gợi ý và tạo hóa đơn theo dòng tiền."""

import json
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.rentals.models import ContractService, Invoice, MeterReading, Payment
from tests import test_billing_and_payments as billing


class InvoiceCreateFormTests(TestCase):
    setUp = billing.BillingAndPaymentTests.setUp

    def _attach_services(self):
        for srv, price in (
            (self.srv_elec, "3500"), (self.srv_water, "18000"), (self.srv_trash, "50000"), (self.srv_parking, "150000"),
        ):
            ContractService.objects.create(contract=self.contract1, service=srv, unit_price=Decimal(price))
        MeterReading.objects.create(
            room=self.room1, meter_type=MeterReading.MeterType.ELECTRICITY, period=date(2026, 3, 1),
            previous_value=Decimal("50"), current_value=Decimal("100"), recorded_by=self.owner1,
        )

    def _post(self, lines, **extra):
        data = {
            "contract": str(self.contract1.id),
            "period": "2026-04",
            "due_date": (date.today() + timedelta(days=10)).isoformat(),
            "discount": "0",
            "paid_amount": "0",
            "payment_method": Payment.Method.CASH,
            "status": Invoice.Status.DRAFT,
            "notes": "",
            "lines_payload": json.dumps(lines),
        }
        data.update(extra)
        return self.client.post(reverse("invoice-create"), data)

    def test_page_renders_tabs(self):
        self.client.force_login(self.owner1)
        res = self.client.get(reverse("invoice-create") + f"?contract={self.contract1.id}")
        self.assertEqual(res.status_code, 200)
        for label in ("Thông tin", "Điện &amp; Nước", "Dịch vụ", "Tổng kết", "HD-B1-101 • Phòng 101"):
            self.assertContains(res, label)
        self.assertNotContains(res, "HD-B2-201")  # hợp đồng của chủ nhà khác

    def test_contract_data_suggests_previous_meter_and_occupants(self):
        self._attach_services()
        self.client.force_login(self.owner1)
        res = self.client.get(reverse("invoice-contract-data"), {"contract": self.contract1.id, "period": "2026-04-01"})
        data = res.json()
        self.assertEqual(data["contract"]["monthly_rent"], 3000000)
        self.assertEqual(data["contract"]["occupants"], 2)
        elec = next(x for x in data["lines"] if x["unit"] == "kwh")
        self.assertEqual((elec["start"], elec["end"]), (100, None))
        self.assertIn("03/2026", elec["source"])
        trash = next(x for x in data["lines"] if x["unit"] == "person")
        self.assertEqual(trash["quantity"], 2)
        # Hợp đồng của chủ nhà khác không xem được
        other = self.client.get(reverse("invoice-contract-data"), {"contract": self.contract2.id})
        self.assertEqual(other.status_code, 404)

    def test_create_invoice_from_lines_saves_meter_extras_manual_amount_and_payment(self):
        self._attach_services()
        self.client.force_login(self.owner1)
        res = self._post(
            [
                {"kind": "rent", "unit_price": 3000000},
                {"kind": "meter", "service_id": str(self.srv_elec.id), "start": 100, "end": 180, "unit_price": 3500},
                {"kind": "meter", "service_id": str(self.srv_water.id), "start": 0, "end": None, "unit_price": 18000},
                {"kind": "service", "service_id": str(self.srv_trash.id), "quantity": 3, "unit_price": 50000},
                {"kind": "service", "service_id": str(self.srv_parking.id), "quantity": 1, "unit_price": 150000,
                 "manual": True, "amount": 100000},
                {"kind": "extra", "description": "Sửa vòi nước", "unit_price": 70000},
            ],
            code="hdtest01",
            discount="20000",
            paid_amount="1000000",
            status=Invoice.Status.ISSUED,
        )
        self.assertEqual(res.status_code, 302, res.content.decode()[:500])
        invoice = Invoice.objects.get(contract=self.contract1, period=date(2026, 4, 1))
        self.assertEqual(invoice.code, "HDTEST01")
        # 3.000.000 + 80*3.500 + 3*50.000 + 100.000 (sửa tay) + 70.000 = 3.600.000
        self.assertEqual(invoice.subtotal, Decimal("3600000"))
        self.assertEqual(invoice.total_amount, Decimal("3580000"))
        self.assertEqual(invoice.paid_amount, Decimal("1000000"))
        self.assertEqual(invoice.status, Invoice.Status.PARTIAL)
        self.assertEqual(invoice.items.count(), 5)  # nước chưa nhập chỉ số -> bỏ qua
        self.assertTrue(invoice.items.filter(description__contains="(100 -> 180 kWh)").exists())
        reading = MeterReading.objects.get(room=self.room1, meter_type="electricity", period=date(2026, 4, 1))
        self.assertEqual((reading.previous_value, reading.current_value), (Decimal("100"), Decimal("180")))

    def test_rejects_invalid_input(self):
        self._attach_services()
        self.client.force_login(self.owner1)
        rent = {"kind": "rent", "unit_price": 3000000}
        cases = [
            [rent, {"kind": "meter", "service_id": str(self.srv_elec.id), "start": 100, "end": 90, "unit_price": 3500}],
            [rent, {"kind": "service", "service_id": str(self.srv_wifi.id), "quantity": 1, "unit_price": 1}],
            [rent, {"kind": "extra", "description": "Âm", "unit_price": -5}],
        ]
        for lines in cases:
            res = self._post(lines)
            self.assertEqual(res.status_code, 200)
        res = self._post([rent], paid_amount="500000")  # bản nháp không ghi nhận thanh toán
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Invoice.objects.filter(contract=self.contract1).exists())
        self.assertFalse(MeterReading.objects.filter(period=date(2026, 4, 1)).exists())

        self.assertEqual(self._post([rent]).status_code, 302)
        self.assertEqual(self._post([rent]).status_code, 200)  # trùng kỳ
        self.assertEqual(Invoice.objects.filter(contract=self.contract1).count(), 1)


class InvoiceCodeTests(TestCase):
    setUp = billing.BillingAndPaymentTests.setUp

    def test_form_prefills_next_short_code_and_creation_uses_it(self):
        from django.utils import timezone

        from apps.rentals.services import create_monthly_invoice

        prefix = f"HD{timezone.localdate():%Y%m%d}"
        self.client.force_login(self.owner1)
        response = self.client.get(reverse("invoice-create"))
        self.assertContains(response, f'value="{prefix}001"')
        first = create_monthly_invoice(self.contract1, date(2026, 4, 1), date(2026, 4, 10))
        self.assertEqual(first.code, f"{prefix}001")
        response = self.client.get(reverse("invoice-create"))
        self.assertContains(response, f'value="{prefix}002"')
        self.assertEqual(Invoice.next_code(date(2027, 1, 5)), "HD20270105001")


class ContractServiceMeterTests(TestCase):
    setUp = billing.BillingAndPaymentTests.setUp

    def test_metered_services_are_not_attachable_and_prices_are_shown(self):
        self.client.force_login(self.owner1)
        page = self.client.get(reverse("contract-detail", args=[self.contract1.id]))
        options = list(page.context["service_form"].fields["service"].queryset)
        self.assertNotIn(self.srv_elec, options)
        self.assertNotIn(self.srv_water, options)
        self.assertIn(self.srv_trash, options)
        self.assertContains(page, "tính theo chỉ số đồng hồ")

        self.client.post(
            reverse("contract-service-add", args=[self.contract1.id]),
            {"service": str(self.srv_elec.id), "unit_price": "3000", "quantity": "1", "is_active": "on"},
        )
        self.assertFalse(ContractService.objects.filter(contract=self.contract1, service=self.srv_elec).exists())
