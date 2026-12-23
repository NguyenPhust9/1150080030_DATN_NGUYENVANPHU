"""Chuyển phòng, xuất Excel, khai báo tạm trú."""

import io
import zipfile
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.rentals.models import (
    Contract,
    ContractMember,
    ContractService,
    Expense,
    Invoice,
    Notification,
    Room,
    Service,
    Tenant,
)
from apps.rentals.xlsx import Sheet, build_workbook
from tests.test_operations import OpsSetup


def sheet_texts(response):
    """Đọc toàn bộ nội dung các sheet trong file xlsx trả về."""
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        names = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/"))
        return [z.read(n).decode("utf-8") for n in names], z.read("xl/workbook.xml").decode("utf-8")


class XlsxWriterTests(OpsSetup):
    def test_workbook_is_valid_zip_with_styles_dates_and_escaping(self):
        sheet = Sheet("Thử / nghiệm", "Tiêu đề", "Phụ đề")
        sheet.column("Tên").column("Ngày", kind="date").column("Tiền", kind="money")
        sheet.add("A & <B>", timezone.localdate(), Decimal("1500000"))
        sheet.total("Tổng", **{"2": Decimal("1500000")})
        data = build_workbook([sheet, Sheet("Thử / nghiệm")])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIn("xl/styles.xml", z.namelist())
            xml = z.read("xl/worksheets/sheet1.xml").decode()
            workbook = z.read("xl/workbook.xml").decode()
        self.assertIn("A &amp; &lt;B&gt;", xml)
        self.assertIn("<v>1500000</v>", xml)
        self.assertIn('state="frozen"', xml)
        self.assertIn('name="Thử   nghiệm"', workbook)
        self.assertIn('name="Thử   nghiệm (2)"', workbook)


class RoomTransferTests(OpsSetup):
    def setUp(self):
        super().setUp()
        self.free_room.max_occupants = 3
        self.free_room.deposit_amount = Decimal("3000000")
        self.free_room.save()
        self.contract.deposit_amount = Decimal("2500000")
        self.contract.deposit_status = Contract.DepositStatus.HELD
        self.contract.deposit_received_amount = Decimal("2500000")
        self.contract.deposit_received_date = self.contract.start_date
        self.contract.save()
        self.roommate = Tenant.objects.create(owner=self.owner, full_name="Bạn Cùng Phòng", phone="0911000010", identity_number="OPS2")
        ContractMember.objects.create(contract=self.contract, tenant=self.roommate, joined_date=self.contract.start_date)
        wifi = Service.objects.create(owner=self.owner, name="Wi-Fi", unit=Service.Unit.ROOM, unit_price=Decimal("100000"))
        ContractService.objects.create(contract=self.contract, service=wifi, unit_price=Decimal("80000"))
        self.transfer_date = timezone.localdate() + timedelta(days=1)

    def post(self, **extra):
        data = {
            "new_room": self.free_room.pk, "transfer_date": self.transfer_date.strftime("%d/%m/%Y"),
            "end_date": self.contract.end_date.strftime("%d/%m/%Y"), "monthly_rent": "2.600.000",
            "deposit_amount": "", "electricity_end": "350", "water_end": "", "electricity_start": "10",
            "water_start": "", "settle": "", "reason": "Muốn phòng rộng hơn",
        }
        data.update(extra)
        return self.client.post(reverse("contract-transfer", args=[self.contract.pk]), data)

    def test_transfer_moves_people_services_and_deposit(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("contract-transfer", args=[self.contract.pk]))
        self.assertContains(page, "Phòng O2")
        self.assertNotContains(page, "· Phòng O1 ·")
        response = self.post()
        new = Contract.objects.get(transferred_from=self.contract)
        self.assertRedirects(response, reverse("contract-detail", args=[new.pk]), fetch_redirect_response=False)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.status, Contract.Status.TERMINATED)
        self.assertEqual(self.contract.move_out_date, self.transfer_date - timedelta(days=1))
        self.assertEqual(self.contract.deposit_status, Contract.DepositStatus.TRANSFERRED)
        self.assertEqual(new.status, Contract.Status.ACTIVE)
        self.assertEqual((new.room, new.start_date, new.monthly_rent), (self.free_room, self.transfer_date, Decimal("2600000")))
        self.assertEqual(new.deposit_amount, Decimal("3000000"))  # để trống: lấy theo phòng mới
        self.assertEqual((new.deposit_status, new.deposit_received_amount), (Contract.DepositStatus.HELD, Decimal("2500000")))
        self.assertEqual(new.initial_electricity, Decimal("10"))
        self.assertTrue(new.members.filter(tenant=self.roommate, left_date__isnull=True).exists())
        self.assertFalse(self.contract.members.filter(left_date__isnull=True).exists())
        self.assertEqual(new.contract_services.get(service__name="Wi-Fi").unit_price, Decimal("80000"))
        self.assertTrue(Notification.objects.filter(recipient=self.tenant_user, title__startswith="Chuyển phòng").exists())
        detail = self.client.get(reverse("contract-detail", args=[new.pk]))
        self.assertContains(detail, "Chuyển từ phòng O1")
        self.assertContains(detail, "500.000 đ")  # thông báo khách cần đóng thêm cọc (trong messages)
        old_detail = self.client.get(reverse("contract-detail", args=[self.contract.pk]))
        self.assertContains(old_detail, "Chuyển sang HĐ mới")

    def test_validation_keeps_old_contract_untouched(self):
        self.client.force_login(self.owner)
        self.free_room.max_occupants = 1
        self.free_room.save()
        self.assertContains(self.post(), "tối đa 1 người")
        self.free_room.max_occupants = 3
        self.free_room.save()
        self.assertContains(self.post(transfer_date=self.contract.start_date.strftime("%d/%m/%Y")), "Ngày chuyển phải sau")
        # Phòng mới đang có hợp đồng khác: báo trùng lịch, hợp đồng cũ không bị thanh lý.
        other_tenant = Tenant.objects.create(owner=self.owner, full_name="Người Khác", phone="0911000011", identity_number="OPS3")
        Contract.objects.create(code="HD-OTHER", room=self.free_room, representative=other_tenant,
                                start_date=timezone.localdate(), end_date=timezone.localdate() + timedelta(days=200),
                                monthly_rent=Decimal("1"), status=Contract.Status.ACTIVE)
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.status, Contract.Status.ACTIVE)
        self.assertFalse(Contract.objects.filter(transferred_from=self.contract).exists())

    def test_permissions(self):
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get(reverse("contract-transfer", args=[self.contract.pk])).status_code, 404)
        self.client.force_login(self.tenant_user)
        self.assertEqual(self.client.get(reverse("contract-transfer", args=[self.contract.pk])).status_code, 403)


class ExportTests(OpsSetup):
    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        self.paid = Invoice.objects.create(code="HD-EXP-1", contract=self.contract, period=today.replace(day=1) - timedelta(days=40),
                                           issued_date=today, due_date=today - timedelta(days=10), status=Invoice.Status.PAID,
                                           total_amount=Decimal("3000000"), paid_amount=Decimal("3000000"))
        self.open = Invoice.objects.create(code="HD-EXP-2", contract=self.contract, period=today.replace(day=1),
                                           issued_date=today, due_date=today - timedelta(days=3), status=Invoice.Status.ISSUED,
                                           total_amount=Decimal("3200000"), paid_amount=Decimal("1000000"))

    def test_invoice_export_respects_filters_and_scope(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("invoice-export"))
        self.assertEqual(response["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertIn("hoa-don-", response["Content-Disposition"])
        sheets, _ = sheet_texts(response)
        self.assertIn("HD-EXP-1", sheets[0])
        self.assertIn("HD-EXP-2", sheets[0])
        self.assertIn("<v>2200000.00</v>", sheets[0])  # còn nợ
        filtered, _ = sheet_texts(self.client.get(reverse("invoice-export") + "?status=paid"))
        self.assertNotIn("HD-EXP-2", filtered[0])
        self.client.force_login(self.other_owner)
        other, _ = sheet_texts(self.client.get(reverse("invoice-export")))
        self.assertNotIn("HD-EXP-1", other[0])
        self.assertContains(self.client.get(reverse("invoices")), "Xuất công nợ")

    def test_debt_export_only_open_invoices_with_overdue_days(self):
        self.client.force_login(self.owner)
        sheets, workbook = sheet_texts(self.client.get(reverse("debt-export")))
        self.assertIn('name="Theo khách"', workbook)
        summary, detail = sheets
        self.assertIn("HD-EXP-2", detail)
        self.assertNotIn("HD-EXP-1", detail)
        self.assertIn("<v>3</v>", detail)  # quá hạn 3 ngày
        self.assertIn("Lê Văn Khách", summary)

    def test_finance_export_has_four_sheets(self):
        Expense.objects.create(building=self.building, category="repair", amount=Decimal("200000"),
                               spent_on=timezone.localdate(), description="Sửa cửa")
        self.client.force_login(self.owner)
        sheets, workbook = sheet_texts(self.client.get(reverse("finance-export") + f"?year={timezone.localdate().year}"))
        self.assertEqual(len(sheets), 4)
        for name in ("Theo tháng", "Theo tòa nhà", "Khoản thu", "Khoản chi"):
            self.assertIn(f'name="{name}"', workbook)
        self.assertIn("Sửa cửa", sheets[3])
        self.assertContains(self.client.get(reverse("finance-report")), reverse("finance-export"))


class ResidenceTests(OpsSetup):
    def setUp(self):
        super().setUp()
        self.roommate = Tenant.objects.create(owner=self.owner, full_name="Bạn Ở Cùng", phone="0911000012", identity_number="079200000001")
        ContractMember.objects.create(contract=self.contract, tenant=self.roommate, joined_date=self.contract.start_date)
        self.gone = Tenant.objects.create(owner=self.owner, full_name="Khách Đã Đi", phone="0911000013", identity_number="OPS4",
                                          residence_status=Tenant.ResidenceStatus.REGISTERED)

    def test_list_flags_and_update(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("residences"))
        self.assertContains(page, "Lê Văn Khách")
        self.assertContains(page, "Bạn Ở Cùng")
        self.assertContains(page, "cần khai báo")  # đã ở 60 ngày, chưa đăng ký
        self.assertEqual(page.context["counts"]["missing"], 2)
        self.assertContains(page, "Khách Đã Đi")  # đã chuyển đi nhưng còn đăng ký
        self.client.post(reverse("residence-update", args=[self.tenant.pk]), {
            "residence_status": "registered", "residence_registered_on": self.today_vn(-30),
            "residence_expires_on": self.today_vn(10), "residence_note": "CA phường 5",
        })
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.residence_status, "registered")
        self.assertEqual(self.tenant.residence_note, "CA phường 5")
        expiring = self.client.get(reverse("residences") + "?tab=expiring")
        self.assertContains(expiring, "Hết hạn")
        bad = self.client.post(reverse("residence-update", args=[self.tenant.pk]), {
            "residence_status": "registered", "residence_registered_on": self.today_vn(), "residence_expires_on": self.today_vn(-5),
        }, follow=True)
        self.assertContains(bad, "phải sau ngày đăng ký")
        self.client.post(reverse("residence-update", args=[self.gone.pk]), {"residence_status": "ended"})
        self.gone.refresh_from_db()
        self.assertEqual(self.gone.residence_status, "ended")
        self.assertContains(self.client.get(reverse("tenant-detail", args=[self.tenant.pk])), "Đã đăng ký")

    def test_export_and_scope(self):
        self.client.force_login(self.owner)
        sheets, _ = sheet_texts(self.client.get(reverse("residence-export")))
        self.assertIn("079200000001", sheets[0])
        self.assertIn("Ở cùng", sheets[0])
        self.client.force_login(self.other_owner)
        self.assertNotContains(self.client.get(reverse("residences")), "Lê Văn Khách")
        self.assertEqual(self.client.post(reverse("residence-update", args=[self.tenant.pk]), {"residence_status": "registered"}).status_code, 404)
        self.client.force_login(self.tenant_user)
        self.assertEqual(self.client.get(reverse("residences")).status_code, 403)
        self.assertEqual(Room.objects.count(), 2)
