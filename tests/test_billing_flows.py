"""Quên mật khẩu, nhắc nợ hóa đơn, khách báo đã chuyển khoản."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.rentals.models import Building, Contract, Invoice, InvoiceItem, Notification, PaymentClaim, Room, Tenant
from apps.rentals.reminders import mark_overdue_invoices

User = get_user_model()


class BillingSetup(TestCase):
    def setUp(self):
        cache.delete("pw-forgot:127.0.0.1")
        self.admin = User.objects.create_user(username="admin_bf", password="Password123!", role="admin")
        self.owner = User.objects.create_user(username="owner_bf", password="Password123!", role="owner")
        self.tenant_user = User.objects.create_user(username="lananh_bf", password="Password123!", role="tenant",
                                                    email="lananh@example.com", phone="0911000001")
        building = Building.objects.create(name="Tòa BF", address="1 BF", owner=self.owner)
        self.room = Room.objects.create(building=building, number="B1", monthly_rent=Decimal("3000000"))
        self.tenant = Tenant.objects.create(owner=self.owner, full_name="Trần Lan Anh", phone="0911000001",
                                            identity_number="BF1", user=self.tenant_user)
        self.contract = Contract.objects.create(
            code="HD-BF", room=self.room, representative=self.tenant, start_date=timezone.localdate() - timedelta(days=90),
            end_date=timezone.localdate() + timedelta(days=270), monthly_rent=Decimal("3000000"),
            status=Contract.Status.ACTIVE,
        )
        self.invoice = self.make_invoice("HD20261201991", due_in=-5)

    def make_invoice(self, code, due_in, status=Invoice.Status.ISSUED, months_back=0):
        today = timezone.localdate()
        period = today.replace(day=1)
        for _ in range(months_back):
            period = (period - timedelta(days=1)).replace(day=1)
        invoice = Invoice.objects.create(
            code=code, contract=self.contract, period=period, issued_date=today - timedelta(days=10),
            due_date=today + timedelta(days=due_in), status=status,
            subtotal=Decimal("3000000"), total_amount=Decimal("3000000"),
        )
        InvoiceItem.objects.create(invoice=invoice, description="Tiền phòng", quantity=1,
                                   unit_price=Decimal("3000000"), amount=Decimal("3000000"))
        return invoice


class ForgotPasswordTests(BillingSetup):
    def test_login_links_to_forgot_page(self):
        self.assertContains(self.client.get(reverse("login")), reverse("password-forgot"))

    def test_request_notifies_admin_and_owner_without_revealing_accounts(self):
        url = reverse("password-forgot")
        response = self.client.post(url, {"identifier": "LANANH_BF", "contact": "0911000001", "note": "Phòng B1"})
        self.assertContains(response, "Đã gửi yêu cầu")
        notes = Notification.objects.filter(title="Yêu cầu đặt lại mật khẩu: lananh_bf")
        self.assertEqual({n.recipient_id for n in notes}, {self.admin.pk, self.owner.pk})
        self.assertIn("0911000001", notes.first().content)
        # Gửi lại ngay: không tạo thêm. Tài khoản không tồn tại: cùng thông báo, không tạo gì.
        self.client.post(url, {"identifier": "lananh@example.com"})
        self.assertEqual(notes.count(), 2)
        unknown = self.client.post(url, {"identifier": "khong-ton-tai"})
        self.assertContains(unknown, "Đã gửi yêu cầu")
        self.assertEqual(Notification.objects.count(), 2)

    def test_empty_identifier_shows_error(self):
        self.assertContains(self.client.post(reverse("password-forgot"), {"identifier": " "}), "Vui lòng nhập")


class ReminderTests(BillingSetup):
    def test_mark_overdue_only_unpaid_past_due(self):
        future = self.make_invoice("HD20261201992", due_in=3, months_back=1)
        self.assertEqual(mark_overdue_invoices(), 1)
        self.invoice.refresh_from_db()
        future.refresh_from_db()
        self.assertEqual(self.invoice.status, Invoice.Status.OVERDUE)
        self.assertEqual(future.status, Invoice.Status.ISSUED)

    def test_single_reminder_and_cooldown(self):
        self.client.force_login(self.owner)
        url = reverse("invoice-remind", args=[self.invoice.pk])
        self.client.post(url)
        notes = Notification.objects.filter(recipient=self.tenant_user, title__startswith="Nhắc thanh toán")
        self.assertEqual(notes.count(), 1)
        self.assertIn("3.000.000 đ", notes.first().content)
        self.assertIn("quá hạn 5 ngày", notes.first().content)
        self.client.post(url)
        self.assertEqual(notes.count(), 1)
        self.client.post(url, {"force": "1"})
        self.assertEqual(notes.count(), 2)

    def test_bulk_overdue_reminder(self):
        self.make_invoice("HD20261201993", due_in=4, months_back=1)
        self.client.force_login(self.owner)
        response = self.client.post(reverse("invoice-remind-overdue"), follow=True)
        self.assertContains(response, "Đã gửi nhắc nợ cho 1 hóa đơn quá hạn")
        self.assertEqual(Notification.objects.filter(recipient=self.tenant_user).count(), 1)

    def test_invoice_list_marks_overdue_and_shows_actions(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("invoices"))
        self.assertContains(page, "Nhắc nợ quá hạn")
        self.assertContains(page, reverse("invoice-remind", args=[self.invoice.pk]))
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, Invoice.Status.OVERDUE)

    def test_tenant_cannot_remind(self):
        self.client.force_login(self.tenant_user)
        self.assertEqual(self.client.post(reverse("invoice-remind", args=[self.invoice.pk])).status_code, 403)


class PaymentClaimTests(BillingSetup):
    def submit(self, **extra):
        data = {"amount": "3.000.000", "transferred_on": timezone.localdate().isoformat(), "reference": "FT123", **extra}
        return self.client.post(reverse("tenant-claim-create", args=[self.invoice.pk]), data, follow=True)

    def test_tenant_page_has_button(self):
        self.client.force_login(self.tenant_user)
        page = self.client.get(reverse("tenant-invoice-detail", args=[self.invoice.pk]))
        self.assertContains(page, "Tôi đã chuyển khoản")
        self.assertContains(page, reverse("tenant-claim-create", args=[self.invoice.pk]))

    def test_submit_then_approve_records_payment(self):
        self.client.force_login(self.tenant_user)
        page = self.submit()
        self.assertContains(page, "Đang chờ ban quản lý xác nhận")
        claim = PaymentClaim.objects.get()
        self.assertEqual(claim.amount, Decimal("3000000"))
        self.assertTrue(Notification.objects.filter(recipient=self.owner, title__startswith="Khách báo đã chuyển khoản").exists())
        # Gửi lần 2 khi đang chờ: bị chặn.
        self.assertContains(self.submit(), "vui lòng chờ ban quản lý xác nhận")
        self.assertEqual(PaymentClaim.objects.count(), 1)

        self.client.force_login(self.owner)
        listing = self.client.get(reverse("payment-claims"))
        self.assertContains(listing, "HD20261201991")
        self.assertContains(listing, "Đã nhận tiền")
        self.assertContains(self.client.get(reverse("invoices")), "Chờ xác nhận CK")
        self.client.post(reverse("payment-claim-approve", args=[claim.pk]))
        claim.refresh_from_db()
        self.invoice.refresh_from_db()
        self.assertEqual(claim.status, PaymentClaim.Status.APPROVED)
        self.assertEqual(claim.payment.method, "transfer")
        self.assertEqual(claim.payment.reference, "FT123")
        self.assertEqual(self.invoice.status, Invoice.Status.PAID)
        self.assertTrue(Notification.objects.filter(recipient=self.tenant_user, title__startswith="Xác nhận thanh toán").exists())

    def test_reject_notifies_tenant_and_allows_resubmit(self):
        self.client.force_login(self.tenant_user)
        self.submit(amount="1000000")
        claim = PaymentClaim.objects.get()
        self.client.force_login(self.owner)
        self.client.post(reverse("payment-claim-reject", args=[claim.pk]), {"reason": "Chưa thấy tiền"})
        claim.refresh_from_db()
        self.assertEqual(claim.status, PaymentClaim.Status.REJECTED)
        note = Notification.objects.get(recipient=self.tenant_user, title__startswith="Chưa xác nhận được")
        self.assertIn("Chưa thấy tiền", note.content)
        self.client.force_login(self.tenant_user)
        self.submit(amount="1000000")
        self.assertEqual(PaymentClaim.objects.filter(status=PaymentClaim.Status.PENDING).count(), 1)

    def test_validation(self):
        self.client.force_login(self.tenant_user)
        self.assertContains(self.submit(amount="9.000.000"), "vượt quá số còn nợ")
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertContains(self.submit(transferred_on=tomorrow), "tương lai")
        self.assertContains(self.submit(receipt_url="https://evil.example.com/a.png", receipt_public_id="x"), "không hợp lệ")
        self.assertFalse(PaymentClaim.objects.exists())

    def test_other_users_cannot_act(self):
        self.client.force_login(self.tenant_user)
        self.submit()
        claim = PaymentClaim.objects.get()
        stranger = User.objects.create_user(username="owner_other_bf", password="Password123!", role="owner")
        self.client.force_login(stranger)
        self.assertEqual(self.client.post(reverse("payment-claim-approve", args=[claim.pk])).status_code, 404)
        self.client.force_login(self.tenant_user)
        self.assertEqual(self.client.post(reverse("payment-claim-approve", args=[claim.pk])).status_code, 403)
