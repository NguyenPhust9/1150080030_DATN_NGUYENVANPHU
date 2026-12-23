"""Mã VietQR chuyển khoản trên hóa đơn, popup thanh toán và trang hóa đơn của khách thuê."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.rentals.models import Building, Contract, Invoice, InvoiceItem, Room, Tenant
from apps.rentals.vietqr import _crc16, ascii_text, build_payload, payment_qr

User = get_user_model()
BANK = {"VIETQR_BANK_BIN": "970422", "VIETQR_BANK_NAME": "MB Bank", "VIETQR_ACCOUNT_NO": "0902966704",
        "VIETQR_ACCOUNT_NAME": "NGUYEN VAN PHU"}


class VietQRPayloadTests(SimpleTestCase):
    def test_crc16_ccitt_false(self):
        self.assertEqual(_crc16("123456789"), "29B1")

    def test_payload_structure(self):
        payload = build_payload(bank_bin="970422", account="0902966704", amount=Decimal("3040000"), info="HD20261220001")
        self.assertTrue(payload.startswith("000201010212"))
        self.assertIn("0006970422", payload)
        self.assertIn("01100902966704", payload)
        self.assertIn("0208QRIBFTTA", payload)
        self.assertIn("5303704", payload)
        self.assertIn("54073040000", payload)
        self.assertIn("5802VN", payload)
        self.assertIn("0813HD20261220001", payload)
        self.assertEqual(payload[-8:-4], "6304")
        self.assertEqual(payload[-4:], _crc16(payload[:-4]))

    def test_ascii_text_strips_vietnamese_marks(self):
        self.assertEqual(ascii_text("Tiền phòng tháng 12 – Đặng"), "Tien phong thang 12 Dang")

    @override_settings(VIETQR_ACCOUNT_NO="")
    def test_no_qr_without_account(self):
        self.assertIsNone(payment_qr(Decimal("1000"), "HD1"))


@override_settings(**BANK)
class InvoiceQRTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner_qr", password="Password123!", role="owner")
        self.other = User.objects.create_user(username="owner_qr_other", password="Password123!", role="owner")
        self.tenant_user = User.objects.create_user(username="tenant_qr", password="Password123!", role="tenant")
        self.client.force_login(self.owner)
        building = Building.objects.create(name="Tòa QR", address="9 QR", owner=self.owner)
        room = Room.objects.create(building=building, number="Q1", monthly_rent=Decimal("3000000"))
        tenant = Tenant.objects.create(owner=self.owner, full_name="Khách QR", phone="0912000077", identity_number="Q1",
                                       user=self.tenant_user)
        contract = Contract.objects.create(
            code="HD-QR", room=room, representative=tenant, start_date=timezone.localdate() - timedelta(days=60),
            end_date=timezone.localdate() + timedelta(days=300), monthly_rent=Decimal("3000000"),
            status=Contract.Status.ACTIVE,
        )
        today = timezone.localdate()
        self.invoice = Invoice.objects.create(
            code="HD20261299001", contract=contract, period=today.replace(day=1), issued_date=today,
            due_date=today + timedelta(days=5), status=Invoice.Status.ISSUED,
            subtotal=Decimal("3000000"), total_amount=Decimal("3000000"),
        )
        InvoiceItem.objects.create(invoice=self.invoice, description="Tiền phòng", quantity=1,
                                   unit_price=Decimal("3000000"), amount=Decimal("3000000"))

    def test_sheet_shows_qr_for_unpaid_invoice_only(self):
        sheet = self.client.get(reverse("invoice-sheet", args=[self.invoice.pk]))
        self.assertContains(sheet, "Quét mã để chuyển khoản")
        self.assertContains(sheet, "0902966704")
        self.assertContains(sheet, "data:image/png;base64,")
        self.invoice.paid_amount = self.invoice.total_amount
        self.invoice.status = Invoice.Status.PAID
        self.invoice.save()
        self.assertNotContains(self.client.get(reverse("invoice-sheet", args=[self.invoice.pk])), "Quét mã để chuyển khoản")

    def test_qr_endpoint_returns_png_and_is_scoped(self):
        response = self.client.get(reverse("invoice-qr", args=[self.invoice.pk]), {"amount": "99999999"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertTrue(response.content.startswith(b"\x89PNG"))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("invoice-qr", args=[self.invoice.pk])).status_code, 404)

    def test_list_action_data_and_pay_dialog_have_qr(self):
        response = self.client.get(reverse("invoices"))
        self.assertContains(response, "qrUrl")
        self.assertContains(response, "data-pay-qr")

    def test_tenant_invoice_page_shows_qr(self):
        self.client.force_login(self.tenant_user)
        response = self.client.get(reverse("tenant-invoice-detail", args=[self.invoice.pk]))
        self.assertContains(response, "Quét mã để chuyển khoản")
        self.assertContains(response, "HD20261299001")
