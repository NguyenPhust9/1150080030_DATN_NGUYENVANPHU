"""Quản lý tiền cọc: thu cọc, quyết toán (cấn trừ công nợ, khấu trừ, hoàn / không hoàn), hủy quyết toán,
danh sách, dashboard, biên bản và cổng khách thuê."""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.rentals.forms import InvoicePaymentForm, PaymentCreateForm
from apps.rentals.models import (
    Building,
    Contract,
    DepositDeduction,
    Invoice,
    InvoiceItem,
    Notification,
    Payment,
    Room,
    Tenant,
)

User = get_user_model()


def vn(day):
    return day.strftime("%d/%m/%Y")


class DepositTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner_dep", password="Password123!", role="owner")
        self.other = User.objects.create_user(username="owner_dep_other", password="Password123!", role="owner")
        self.tenant_user = User.objects.create_user(username="tenant_dep", password="Password123!", role="tenant")
        self.client.force_login(self.owner)
        building = Building.objects.create(name="Tòa Cọc", address="1 Nguyễn Huệ", owner=self.owner)
        self.room = Room.objects.create(building=building, number="C101", monthly_rent=Decimal("3000000"))
        self.tenant = Tenant.objects.create(
            owner=self.owner, full_name="Khách Cọc", phone="0912000009", identity_number="C1", user=self.tenant_user
        )
        self.today = timezone.localdate()
        self.contract = Contract.objects.create(
            code="HD-COC", room=self.room, representative=self.tenant, start_date=self.today - timedelta(days=200),
            end_date=self.today + timedelta(days=165), monthly_rent=Decimal("3000000"),
            deposit_amount=Decimal("3000000"), status=Contract.Status.ACTIVE,
        )

    # ---------- helpers ----------
    def receive(self, **data):
        payload = {"amount": "3000000", "received_date": vn(self.today - timedelta(days=200)), "method": "transfer",
                   "reference": "FT-COC"}
        payload.update(data)
        return self.client.post(reverse("deposit-receive", args=[self.contract.pk]), payload)

    def hold(self, amount="3000000"):
        self.receive(amount=amount)
        self.contract.refresh_from_db()

    def end_contract(self, status=Contract.Status.TERMINATED):
        self.contract.status = status
        self.contract.move_out_date = self.today - timedelta(days=1)
        self.contract.save()

    def invoice(self, total, status=Invoice.Status.ISSUED, months_back=1):
        period = (self.today.replace(day=1) - timedelta(days=28 * months_back)).replace(day=1)
        invoice = Invoice.objects.create(
            code=f"HD-COC-{months_back}", contract=self.contract, period=period, issued_date=period,
            due_date=period + timedelta(days=5), status=status, subtotal=Decimal(total), total_amount=Decimal(total),
        )
        InvoiceItem.objects.create(invoice=invoice, description="Tiền phòng", quantity=1, unit_price=Decimal(total),
                                   amount=Decimal(total))
        return invoice

    def settle(self, **data):
        payload = {"mode": "refund", "settled_date": vn(self.today), "refund_method": "cash", "notes": ""}
        payload.update(data)
        return self.client.post(reverse("deposit-settle", args=[self.contract.pk]), payload)

    # ---------- thu cọc ----------
    def test_receive_deposit_marks_held_and_notifies_tenant(self):
        response = self.receive()
        self.assertRedirects(response, reverse("contract-detail", args=[self.contract.pk]) + "#tien-coc",
                             fetch_redirect_response=False)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.HELD)
        self.assertEqual(self.contract.deposit_received_amount, Decimal("3000000"))
        self.assertEqual(self.contract.deposit_received_method, "transfer")
        self.assertEqual(self.contract.deposit_received_reference, "FT-COC")
        self.assertEqual(self.contract.deposit_received_by, self.owner)
        self.assertTrue(Notification.objects.filter(recipient=self.tenant_user, title__icontains="tiền cọc").exists())

    def test_receive_twice_and_future_date_rejected(self):
        self.receive(received_date=vn(self.today + timedelta(days=2)))
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.PENDING)
        self.hold()
        self.receive(amount="100")
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_received_amount, Decimal("3000000"))

    def test_partial_receipt_shows_shortfall_and_undo(self):
        self.hold(amount="2000000")
        self.assertEqual(self.contract.deposit_shortfall, Decimal("1000000"))
        self.client.post(reverse("deposit-receive-undo", args=[self.contract.pk]))
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.PENDING)
        self.assertEqual(self.contract.deposit_received_amount, 0)

    def test_other_owner_cannot_touch_deposit(self):
        self.client.force_login(self.other)
        self.assertEqual(self.receive().status_code, 404)
        self.assertEqual(self.client.get(reverse("deposit-settle", args=[self.contract.pk])).status_code, 404)

    # ---------- quyết toán ----------
    def test_cannot_settle_active_contract(self):
        self.hold()
        response = self.client.get(reverse("deposit-settle", args=[self.contract.pk]))
        self.assertEqual(response.status_code, 302)
        self.settle()
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.HELD)

    def test_settle_offsets_debt_deducts_cleaning_and_refunds_rest(self):
        self.hold()
        invoice = self.invoice("500000")
        self.end_contract()
        page = self.client.get(reverse("deposit-settle", args=[self.contract.pk]))
        self.assertContains(page, invoice.code)
        self.assertContains(page, "Vệ sinh phòng")
        response = self.settle(
            invoices=[str(invoice.pk)], deduction_kind=["cleaning"], deduction_description=["Vệ sinh phòng"],
            deduction_amount=["200.000"],
        )
        self.assertRedirects(response, reverse("deposit-document", args=[self.contract.pk]), fetch_redirect_response=False)
        self.contract.refresh_from_db()
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PAID)
        payment = Payment.objects.get(invoice=invoice)
        self.assertEqual(payment.method, Payment.Method.DEPOSIT)
        self.assertEqual(payment.amount, Decimal("500000"))
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.PARTIAL)
        self.assertEqual(self.contract.deposit_refund_amount, Decimal("2300000"))
        self.assertEqual(self.contract.deposit_deductions.count(), 2)
        document = self.client.get(reverse("deposit-document", args=[self.contract.pk]))
        self.assertContains(document, "BIÊN BẢN")
        self.assertContains(document, "2.300.000")
        self.assertContains(document, "Vệ sinh phòng")

    def test_full_refund_when_nothing_to_deduct(self):
        self.hold()
        self.end_contract(Contract.Status.EXPIRED)
        self.settle()
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.REFUNDED)
        self.assertEqual(self.contract.deposit_refund_amount, Decimal("3000000"))

    def test_forfeit_keeps_deposit_as_penalty(self):
        self.hold()
        self.end_contract(Contract.Status.CANCELLED)
        self.settle(mode="forfeit", refund_method="")
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.FORFEITED)
        self.assertEqual(self.contract.deposit_refund_amount, 0)
        penalty = self.contract.deposit_deductions.get()
        self.assertEqual(penalty.kind, DepositDeduction.Kind.PENALTY)
        self.assertEqual(penalty.amount, Decimal("3000000"))

    def test_deductions_over_deposit_leave_shortfall(self):
        self.hold()
        invoice = self.invoice("2500000")
        self.end_contract()
        self.settle(invoices=[str(invoice.pk)], deduction_kind=["damage"], deduction_description=["Vỡ bồn rửa"],
                    deduction_amount=["1000000"], refund_method="")
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.DEDUCTED)
        self.assertEqual(self.contract.deposit_refund_amount, 0)
        document = self.client.get(reverse("deposit-document", args=[self.contract.pk]))
        self.assertContains(document, "Khách trả thêm")
        self.assertContains(document, "500.000")

    def test_debt_offset_is_capped_by_deposit(self):
        self.hold(amount="1000000")
        invoice = self.invoice("1500000")
        self.end_contract()
        self.settle(invoices=[str(invoice.pk)], refund_method="")
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PARTIAL)
        self.assertEqual(invoice.balance, Decimal("500000"))
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.DEDUCTED)

    def test_refund_requires_method(self):
        self.hold()
        self.end_contract()
        response = self.settle(refund_method="")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "phương thức hoàn cọc")
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.HELD)

    def test_invalid_deduction_row_is_reported(self):
        self.hold()
        self.end_contract()
        response = self.settle(deduction_kind=["damage"], deduction_description=[""], deduction_amount=["50000"])
        self.assertContains(response, "nhập nội dung")
        self.assertFalse(DepositDeduction.objects.exists())

    def test_cancel_settlement_restores_invoice_and_deposit(self):
        self.hold()
        invoice = self.invoice("500000")
        self.end_contract()
        self.settle(invoices=[str(invoice.pk)])
        self.client.post(reverse("deposit-settle-cancel", args=[self.contract.pk]))
        self.contract.refresh_from_db()
        invoice.refresh_from_db()
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.HELD)
        self.assertEqual(self.contract.deposit_refund_amount, 0)
        self.assertFalse(self.contract.deposit_deductions.exists())
        self.assertIn(invoice.status, (Invoice.Status.ISSUED, Invoice.Status.OVERDUE))  # hóa đơn kỳ trước đã quá hạn
        self.assertEqual(invoice.paid_amount, 0)
        self.assertTrue(Payment.objects.get(invoice=invoice).is_void)

    def test_terminate_with_held_deposit_goes_to_settlement(self):
        self.hold()
        response = self.client.post(
            reverse("contract-terminate", args=[self.contract.pk]),
            {"move_out_date": vn(self.today), "reason": "Chuyển nơi khác"},
        )
        self.assertRedirects(response, reverse("deposit-settle", args=[self.contract.pk]), fetch_redirect_response=False)

    # ---------- danh sách, dashboard, biên bản, khách thuê ----------
    def test_deposit_list_dashboard_and_filters(self):
        self.hold()
        self.end_contract()
        response = self.client.get(reverse("deposits"))
        self.assertContains(response, "HD-COC")
        self.assertContains(response, "Chờ quyết toán")
        self.assertEqual(response.context["totals"]["held_amount"], Decimal("3000000"))
        self.assertEqual(response.context["totals"]["awaiting_count"], 1)
        filtered = self.client.get(reverse("deposits"), {"status": "refunded"})
        self.assertNotContains(filtered, "HD-COC</a>")
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, "Quản lý tiền cọc")
        self.assertEqual(dashboard.context["deposit_totals"]["awaiting_count"], 1)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reverse("deposits")), "HD-COC")

    def test_contract_detail_shows_deposit_section(self):
        response = self.client.get(reverse("contract-detail", args=[self.contract.pk]))
        self.assertContains(response, "Ghi nhận đã thu cọc")
        self.hold()
        response = self.client.get(reverse("contract-detail", args=[self.contract.pk]))
        self.assertContains(response, "Dự kiến hoàn khi trả phòng")

    def test_tenant_sees_deposit_and_settlement_document(self):
        self.hold()
        self.invoice("400000")
        self.client.force_login(self.tenant_user)
        portal = self.client.get(reverse("tenant-portal"))
        self.assertContains(portal, "Tiền cọc của tôi")
        self.assertEqual(portal.context["deposit_preview"]["expected_refund"], Decimal("2600000"))
        self.client.force_login(self.owner)
        self.end_contract()
        self.settle()
        self.client.force_login(self.tenant_user)
        self.assertContains(self.client.get(reverse("deposit-document", args=[self.contract.pk])), "BIÊN BẢN")
        self.assertContains(self.client.get(reverse("tenant-contracts")), "Biên bản")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("deposit-document", args=[self.contract.pk])).status_code, 404)

    def test_deposit_method_not_selectable_for_manual_payments(self):
        self.assertNotIn("deposit", dict(InvoicePaymentForm().fields["method"].choices))
        self.assertNotIn("deposit", dict(PaymentCreateForm(user=self.owner).fields["method"].choices))
        invoice = self.invoice("500000")
        self.client.post(reverse("invoice-pay", args=[invoice.pk]),
                         {"mode": "full", "amount": "1", "method": "deposit", "paid_date": vn(self.today)})
        self.assertFalse(Payment.objects.filter(invoice=invoice).exists())


class DepositBackfillMigrationTests(TestCase):
    def test_backfill_marks_running_contracts_as_held(self):
        from importlib import import_module

        from django.apps import apps as django_apps

        backfill = import_module("apps.rentals.migrations.0018_backfill_contract_deposits").backfill
        owner = User.objects.create_user(username="owner_bf", password="Password123!", role="owner")
        building = Building.objects.create(name="Tòa BF", address="2 BF", owner=owner)
        room = Room.objects.create(building=building, number="B1", monthly_rent=Decimal("1000000"))
        tenant = Tenant.objects.create(owner=owner, full_name="BF", phone="0900000001", identity_number="BF1")
        active = Contract.objects.create(
            code="HD-BF1", room=room, representative=tenant, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
            monthly_rent=Decimal("1000000"), deposit_amount=Decimal("1000000"), status=Contract.Status.ACTIVE,
        )
        draft = Contract.objects.create(
            code="HD-BF2", room=room, representative=tenant, start_date=date(2027, 1, 1), end_date=date(2027, 12, 31),
            monthly_rent=Decimal("1000000"), deposit_amount=Decimal("1000000"), status=Contract.Status.DRAFT,
        )
        backfill(django_apps, None)
        active.refresh_from_db()
        draft.refresh_from_db()
        self.assertEqual(active.deposit_status, Contract.DepositStatus.HELD)
        self.assertEqual(active.deposit_received_amount, Decimal("1000000"))
        self.assertEqual(active.deposit_received_date, date(2026, 1, 1))
        self.assertEqual(draft.deposit_status, Contract.DepositStatus.PENDING)
