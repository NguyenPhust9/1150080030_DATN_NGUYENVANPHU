"""Thao tác hóa đơn chuyển từ QL_PhongTro: thanh toán toàn phần / một phần, chỉnh sửa,
link chia sẻ, tải HTML, phiếu cho PDF."""

import json
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.rentals.invoice_views import share_token
from apps.rentals.models import Building, Contract, Invoice, InvoiceItem, Payment, Room, Tenant

User = get_user_model()


class InvoiceActionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner_inv_act", password="Password123!", role="owner")
        self.other = User.objects.create_user(username="owner_inv_other", password="Password123!", role="owner")
        self.client.force_login(self.owner)
        building = Building.objects.create(name="Tòa Hóa Đơn", address="5 Lê Lợi", owner=self.owner)
        room = Room.objects.create(building=building, number="H101", monthly_rent=Decimal("3000000"))
        tenant = Tenant.objects.create(owner=self.owner, full_name="Khách Hóa Đơn", phone="0912000001", identity_number="H1")
        contract = Contract.objects.create(
            code="HD-INV", room=room, representative=tenant, start_date=date(2026, 1, 1),
            end_date=date(2027, 12, 31), monthly_rent=Decimal("3000000"), status=Contract.Status.ACTIVE,
        )
        today = timezone.localdate()
        self.invoice = Invoice.objects.create(
            code="HD20261201001", contract=contract, period=today.replace(day=1), issued_date=today,
            due_date=today + timedelta(days=5), status=Invoice.Status.ISSUED,
            subtotal=Decimal("3200000"), total_amount=Decimal("3200000"),
        )
        self.rent = InvoiceItem.objects.create(
            invoice=self.invoice, description="Tiền phòng", quantity=1,
            unit_price=Decimal("3000000"), amount=Decimal("3000000"),
        )
        InvoiceItem.objects.create(
            invoice=self.invoice, description="Internet", quantity=1,
            unit_price=Decimal("200000"), amount=Decimal("200000"),
        )

    def pay(self, **data):
        payload = {"mode": "full", "amount": "1", "method": "cash", "paid_date": timezone.localdate().strftime("%d/%m/%Y"),
                   "next": reverse("invoices")}
        payload.update(data)
        return self.client.post(reverse("invoice-pay", args=[self.invoice.pk]), payload)

    def test_partial_then_full_payment(self):
        response = self.pay(mode="partial", amount="1200000", method="transfer", bank="Vietcombank", reference="FT123")
        self.assertRedirects(response, reverse("invoices"), fetch_redirect_response=False)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, Invoice.Status.PARTIAL)
        self.assertEqual(self.invoice.paid_amount, Decimal("1200000"))
        payment = Payment.objects.get(invoice=self.invoice)
        self.assertEqual(payment.reference, "FT123")
        self.assertIn("Vietcombank", payment.notes)

        self.pay(mode="full", amount="5")  # toàn phần: bỏ qua số nhập, lấy đúng số còn nợ
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, Invoice.Status.PAID)
        self.assertEqual(self.invoice.paid_amount, Decimal("3200000"))

    def test_partial_payment_must_be_less_than_balance(self):
        self.pay(mode="partial", amount="3200000")
        self.assertFalse(Payment.objects.exists())

    def test_ewallet_method_is_accepted(self):
        self.pay(method="ewallet")
        self.assertEqual(Payment.objects.get().method, Payment.Method.EWALLET)

    def test_edit_issued_invoice_items_and_block_paid_invoice(self):
        items = [
            {"id": str(self.rent.pk), "description": "Tiền phòng tháng này", "quantity": 1, "unit_price": 2800000},
            {"description": "Phí gửi xe", "quantity": 2, "unit_price": 50000},
        ]
        response = self.client.post(reverse("invoice-update", args=[self.invoice.pk]), {
            "due_date": "20/12/2026", "discount": "100000", "notes": "Điều chỉnh",
            "items_payload": json.dumps(items),
        })
        self.assertEqual(response.status_code, 302)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.items.count(), 2)  # Internet đã bị xóa
        self.assertEqual(self.invoice.total_amount, Decimal("2800000"))  # 2.800.000 + 100.000 - 100.000
        self.assertEqual(self.invoice.due_date, date(2026, 12, 20))

        self.pay()
        response = self.client.get(reverse("invoice-update", args=[self.invoice.pk]))
        self.assertRedirects(response, reverse("invoice-detail", args=[self.invoice.pk]), fetch_redirect_response=False)

    def test_edit_cannot_drop_total_below_paid(self):
        self.pay(mode="partial", amount="3000000")
        items = [{"id": str(self.rent.pk), "description": "Tiền phòng", "quantity": 1, "unit_price": 1000000}]
        response = self.client.post(reverse("invoice-update", args=[self.invoice.pk]), {
            "due_date": "20/12/2026", "discount": "0", "items_payload": json.dumps(items),
        })
        self.assertContains(response, "nhỏ hơn số đã thu")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.total_amount, Decimal("3200000"))
        self.assertEqual(self.invoice.items.count(), 2)

    def test_html_download_and_sheet(self):
        response = self.client.get(reverse("invoice-download-html", args=[self.invoice.pk]))
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="hoa-don-HD20261201001.html"')
        self.assertContains(response, "Tiền thuê phòng tháng")
        self.assertContains(response, "Ba triệu hai trăm nghìn đồng")
        self.assertContains(response, "3.200.000 đ")
        sheet = self.client.get(reverse("invoice-sheet", args=[self.invoice.pk]))
        self.assertContains(sheet, "Khách Hóa Đơn")
        self.assertNotContains(sheet, "<html")

    def test_share_link_works_without_login_and_rejects_bad_token(self):
        self.client.logout()
        url = reverse("invoice-share", args=[share_token(self.invoice)])
        self.assertContains(self.client.get(url), "HD20261201001")
        self.assertEqual(self.client.get(reverse("invoice-share", args=["sai-token"])).status_code, 404)

    def test_other_owner_cannot_use_actions(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("invoice-sheet", args=[self.invoice.pk])).status_code, 404)
        self.assertEqual(self.pay().status_code, 404)

    def test_list_rows_have_actions(self):
        response = self.client.get(reverse("invoices"))
        self.assertContains(response, 'data-invoice-action="pay"')
        self.assertContains(response, 'data-invoice-action="copy-image"')
        self.assertNotContains(response, "Sao chép link")
        self.assertContains(response, reverse("invoice-download-html", args=[self.invoice.pk]))


class AmountInWordsTests(TestCase):
    def test_vietnamese_reading_rules(self):
        from apps.rentals.templatetags.vietnamese import vnd_words

        self.assertEqual(vnd_words(3040000), "Ba triệu không trăm bốn mươi nghìn đồng")
        self.assertEqual(vnd_words(105000), "Một trăm lẻ năm nghìn đồng")
        self.assertEqual(vnd_words(21000), "Hai mươi mốt nghìn đồng")
        self.assertEqual(vnd_words(15015), "Mười lăm nghìn không trăm mười lăm đồng")
        self.assertEqual(vnd_words(254000), "Hai trăm năm mươi tư nghìn đồng")
        self.assertEqual(vnd_words(2000000000), "Hai tỷ đồng")
