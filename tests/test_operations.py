"""Biên bản bàn giao phòng, đặt lịch xem phòng, chi phí & báo cáo thu chi."""

import json
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.rentals.models import (
    Building,
    Contract,
    Expense,
    Invoice,
    Notification,
    Payment,
    Room,
    RoomHandover,
    Tenant,
    ViewingRequest,
)

User = get_user_model()
PHOTO = {"url": "https://res.cloudinary.com/demo/image/upload/v1/ql-phong-cho-thue/handovers/a.jpg",
         "public_id": "ql-phong-cho-thue/handovers/a"}


class OpsSetup(TestCase):
    def setUp(self):
        cache.delete("viewing:127.0.0.1")
        self.admin = User.objects.create_user(username="admin_ops", password="Password123!", role="admin")
        self.owner = User.objects.create_user(username="owner_ops", password="Password123!", role="owner")
        self.other_owner = User.objects.create_user(username="owner2_ops", password="Password123!", role="owner")
        self.tenant_user = User.objects.create_user(username="khach_ops", password="Password123!", role="tenant")
        self.building = Building.objects.create(name="Tòa OPS", address="1 OPS", owner=self.owner)
        self.other_building = Building.objects.create(name="Tòa Khác", address="2 OPS", owner=self.other_owner)
        self.room = Room.objects.create(building=self.building, number="O1", monthly_rent=Decimal("3000000"), max_occupants=2)
        self.free_room = Room.objects.create(building=self.building, number="O2", monthly_rent=Decimal("2500000"), max_occupants=2)
        self.tenant = Tenant.objects.create(owner=self.owner, full_name="Lê Văn Khách", phone="0911000009",
                                            identity_number="OPS1", user=self.tenant_user)
        self.contract = Contract.objects.create(
            code="HD-OPS", room=self.room, representative=self.tenant, start_date=timezone.localdate() - timedelta(days=60),
            end_date=timezone.localdate() + timedelta(days=300), monthly_rent=Decimal("3000000"), status=Contract.Status.ACTIVE,
        )

    def today_vn(self, delta=0):
        return (timezone.localdate() + timedelta(days=delta)).strftime("%d/%m/%Y")


class HandoverTests(OpsSetup):
    def post_handover(self, slug, items, **extra):
        data = {
            "handover_date": self.today_vn(), "electricity_reading": "120,5", "water_reading": "30", "key_count": "2",
            "item_name": [i[0] for i in items], "item_condition": [i[1] for i in items], "item_note": [i[2] for i in items],
            "photo_payload": json.dumps(extra.pop("photos", [])), "notes": "",
        }
        data.update(extra)
        return self.client.post(reverse("handover-edit", args=[self.contract.pk, slug]), data)

    def test_new_form_prefills_base_items(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("handover-edit", args=[self.contract.pk, "nhan-phong"]))
        self.assertContains(response, "Cửa ra vào, ổ khóa")
        self.assertContains(response, self.contract.start_date.strftime("%d/%m/%Y"))

    def test_check_in_then_check_out_comparison(self):
        self.client.force_login(self.owner)
        response = self.post_handover("nhan-phong", [("Máy lạnh", "good", ""), ("Giường", "worn", "cũ")], photos=[PHOTO])
        self.assertRedirects(response, reverse("handover-document", args=[self.contract.pk, "nhan-phong"]))
        check_in = RoomHandover.objects.get(contract=self.contract, kind="check_in")
        self.assertEqual(check_in.electricity_reading, Decimal("120.5"))
        self.assertEqual(check_in.key_count, 2)
        self.assertEqual(len(check_in.photos), 1)
        # Biên bản trả phòng mới lấy danh sách tài sản theo biên bản nhận phòng.
        form = self.client.get(reverse("handover-edit", args=[self.contract.pk, "tra-phong"]))
        self.assertContains(form, "Máy lạnh")
        self.assertContains(form, "Biên bản nhận phòng ngày")
        self.post_handover("tra-phong", [("Máy lạnh", "damaged", "gãy cánh"), ("Giường", "worn", "")], electricity_reading="300")
        doc = self.client.get(reverse("handover-document", args=[self.contract.pk, "tra-phong"]))
        self.assertContains(doc, "Khi nhận phòng")
        self.assertContains(doc, "Có 1 tài sản xuống cấp")
        self.assertContains(doc, "Đã dùng 179,50 kWh")

    def test_rejects_foreign_photo_and_empty_items(self):
        self.client.force_login(self.owner)
        bad = dict(PHOTO, public_id="ql-phong-cho-thue/rooms/x")
        response = self.post_handover("nhan-phong", [("Tủ", "good", "")], photos=[bad])
        self.assertContains(response, "Thông tin ảnh tải lên không hợp lệ")
        response = self.post_handover("nhan-phong", [("", "good", "")])
        self.assertContains(response, "Cần ít nhất một tài sản")
        self.assertFalse(RoomHandover.objects.exists())

    def test_permissions_and_tenant_view(self):
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get(reverse("handover-edit", args=[self.contract.pk, "nhan-phong"])).status_code, 404)
        self.client.force_login(self.owner)
        self.post_handover("nhan-phong", [("Tủ", "good", "")])
        self.client.force_login(self.tenant_user)
        self.assertEqual(self.client.get(reverse("handover-edit", args=[self.contract.pk, "nhan-phong"])).status_code, 403)
        doc = self.client.get(reverse("handover-document", args=[self.contract.pk, "nhan-phong"]))
        self.assertContains(doc, "Hợp đồng của tôi")
        self.assertContains(self.client.get(reverse("tenant-contracts")), "Biên bản nhận phòng")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("handover-edit", args=[self.contract.pk, "sai-loai"])).status_code, 404)

    def test_contract_detail_section_and_delete(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("contract-detail", args=[self.contract.pk])), "Lập biên bản")
        self.post_handover("nhan-phong", [("Tủ", "good", "")])
        self.client.post(reverse("handover-delete", args=[self.contract.pk, "nhan-phong"]))
        self.assertFalse(RoomHandover.objects.exists())

    def test_upload_signature_accepts_handover_scope_for_operators_only(self):
        self.client.force_login(self.tenant_user)
        self.assertEqual(self.client.post(reverse("cloudinary-upload-signature"), {"scope": "handovers"}).status_code, 403)


class ViewingRequestTests(OpsSetup):
    def payload(self, **extra):
        data = {"full_name": "Phạm Thị Xem", "phone": "0987 654 321", "preferred_date": self.today_vn(2),
                "time_slot": "evening", "message": "Có chỗ để xe không?"}
        data.update(extra)
        return data

    def test_public_form_shown_and_submission_notifies_managers(self):
        detail = self.client.get(reverse("public-room-detail", args=[self.free_room.pk]))
        self.assertContains(detail, "Đặt lịch xem phòng")
        url = reverse("public-viewing-request", args=[self.free_room.pk])
        response = self.client.post(url, self.payload(), HTTP_X_REQUESTED_WITH="fetch")
        self.assertTrue(response.json()["ok"])
        viewing = ViewingRequest.objects.get()
        self.assertEqual(viewing.phone, "0987654321")
        self.assertEqual(viewing.status, ViewingRequest.Status.NEW)
        recipients = set(Notification.objects.filter(title__startswith="Lịch xem phòng mới").values_list("recipient_id", flat=True))
        self.assertEqual(recipients, {self.admin.pk, self.owner.pk})
        # Gửi lại trong 24h: cập nhật yêu cầu cũ, không tạo thêm.
        self.client.post(url, self.payload(time_slot="morning"), HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(ViewingRequest.objects.count(), 1)
        self.assertEqual(ViewingRequest.objects.get().time_slot, "morning")
        # Chọn giờ cụ thể: lưu giờ 24h, hiển thị cho người quản lý.
        self.client.post(url, self.payload(time_slot="custom", preferred_time="09:30"), HTTP_X_REQUESTED_WITH="fetch")
        viewing = ViewingRequest.objects.get()
        self.assertEqual(f"{viewing.preferred_time:%H:%M}", "09:30")
        self.assertEqual(viewing.when_display, "lúc 09:30")
        self.assertContains(detail, 'value="custom"')
        self.assertNotContains(detail, 'name="occupants"')

    def test_validation_honeypot_and_occupied_room(self):
        url = reverse("public-viewing-request", args=[self.free_room.pk])
        bad = self.client.post(url, self.payload(phone="123"), HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(bad.status_code, 400)
        past = self.client.post(url, self.payload(preferred_date=self.today_vn(-1)), HTTP_X_REQUESTED_WITH="fetch")
        self.assertIn("quá khứ", past.json()["message"])
        no_time = self.client.post(url, self.payload(time_slot="custom"), HTTP_X_REQUESTED_WITH="fetch")
        self.assertIn("chọn giờ", no_time.json()["message"])
        odd_time = self.client.post(url, self.payload(time_slot="custom", preferred_time="23:00"), HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(odd_time.status_code, 400)
        bot = self.client.post(url, self.payload(website="spam.example"), HTTP_X_REQUESTED_WITH="fetch")
        self.assertTrue(bot.json()["ok"])
        self.assertFalse(ViewingRequest.objects.exists())
        no_js = self.client.post(url, self.payload())
        self.assertRedirects(no_js, reverse("public-room-detail", args=[self.free_room.pk]) + "?datlich=ok#dat-lich", fetch_redirect_response=False)
        Room.objects.filter(pk=self.room.pk).update(status=Room.Status.OCCUPIED)
        occupied = self.client.post(reverse("public-viewing-request", args=[self.room.pk]), self.payload())
        self.assertEqual(occupied.status_code, 404)

    def test_rate_limit(self):
        url = reverse("public-viewing-request", args=[self.free_room.pk])
        for i in range(5):
            self.client.post(url, self.payload(phone=f"098765432{i}"), HTTP_X_REQUESTED_WITH="fetch")
        blocked = self.client.post(url, self.payload(phone="0912345678"), HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(ViewingRequest.objects.count(), 5)

    def test_manager_list_update_and_scope(self):
        viewing = ViewingRequest.objects.create(room=self.free_room, full_name="Khách A", phone="0900000001",
                                                preferred_date=timezone.localdate())
        self.client.force_login(self.owner)
        page = self.client.get(reverse("viewing-requests"))
        self.assertContains(page, "Khách A")
        self.assertContains(page, 'class="nav-count">1<')
        self.client.post(reverse("viewing-request-update", args=[viewing.pk]), {"status": "scheduled", "manager_note": "Hẹn 9h"})
        viewing.refresh_from_db()
        self.assertEqual((viewing.status, viewing.manager_note, viewing.handled_by), ("scheduled", "Hẹn 9h", self.owner))
        self.assertContains(self.client.get(reverse("viewing-requests") + "?status=scheduled"), "Khách A")
        self.assertNotContains(self.client.get(reverse("viewing-requests") + "?status=new"), "Khách A")
        self.client.force_login(self.other_owner)
        self.assertNotContains(self.client.get(reverse("viewing-requests")), "Khách A")
        self.assertEqual(self.client.post(reverse("viewing-request-update", args=[viewing.pk]), {"status": "new"}).status_code, 404)


class ExpenseTests(OpsSetup):
    def test_create_update_delete_and_scope(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("expense-create"), {
            "building": self.building.pk, "room": self.room.pk, "category": "repair", "amount": "350.000",
            "spent_on": self.today_vn(), "description": "Thay vòi nước", "payee": "Thợ Hùng",
        })
        self.assertRedirects(response, reverse("expenses"))
        expense = Expense.objects.get()
        self.assertEqual((expense.amount, expense.created_by), (Decimal("350000"), self.owner))
        listing = self.client.get(reverse("expenses"))
        self.assertContains(listing, "Thay vòi nước")
        self.assertContains(listing, "350.000 đ")
        self.client.post(reverse("expense-update", args=[expense.pk]), {
            "building": self.building.pk, "room": "", "category": "utility", "amount": "400000",
            "spent_on": self.today_vn(), "description": "Điện khu chung", "payee": "",
        }, follow=True)
        expense.refresh_from_db()
        self.assertEqual((expense.category, expense.amount, expense.room), ("utility", Decimal("400000"), None))
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get(reverse("expense-update", args=[expense.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("expenses")), "Điện khu chung")
        self.client.force_login(self.owner)
        self.client.post(reverse("expense-delete", args=[expense.pk]))
        self.assertFalse(Expense.objects.exists())

    def test_form_rejects_bad_amount_foreign_building_and_mismatched_room(self):
        self.client.force_login(self.owner)
        other_room = Room.objects.create(building=self.other_building, number="X1", monthly_rent=Decimal("1"))
        base = {"category": "other", "spent_on": self.today_vn(), "description": "Test", "payee": ""}
        self.assertContains(self.client.post(reverse("expense-create"), {**base, "building": self.building.pk, "amount": "0"}), "Số tiền phải lớn hơn 0")
        self.assertContains(self.client.post(reverse("expense-create"), {**base, "building": self.other_building.pk, "amount": "1000"}), "Lựa chọn")
        self.assertContains(self.client.post(reverse("expense-create"), {**base, "building": self.building.pk, "room": other_room.pk, "amount": "1000"}), "Lựa chọn")
        self.assertFalse(Expense.objects.exists())

    def test_finance_report_monthly_profit(self):
        today = timezone.localdate()
        invoice = Invoice.objects.create(
            code="HD-OPS-1", contract=self.contract, period=today.replace(day=1), issued_date=today, due_date=today,
            status=Invoice.Status.PAID, subtotal=Decimal("3000000"), total_amount=Decimal("3000000"),
        )
        paid_at = timezone.make_aware(datetime.combine(today, time(12)))
        Payment.objects.create(invoice=invoice, amount=Decimal("3000000"), paid_at=paid_at, method="cash", received_by=self.owner)
        Payment.objects.create(invoice=invoice, amount=Decimal("999"), paid_at=paid_at, method="cash", received_by=self.owner, is_void=True)
        Expense.objects.create(building=self.building, category="repair", amount=Decimal("500000"), spent_on=today, description="Sửa")
        Expense.objects.create(building=self.other_building, category="tax", amount=Decimal("700000"), spent_on=today, description="Thuế")
        self.client.force_login(self.owner)
        response = self.client.get(reverse("finance-report") + f"?year={today.year}")
        self.assertEqual(response.context["revenue_total"], Decimal("3000000"))
        self.assertEqual(response.context["expense_total"], Decimal("500000"))
        self.assertEqual(response.context["profit_total"], Decimal("2500000"))
        month = response.context["months"][today.month - 1]
        self.assertEqual((month["revenue"], month["expense"], month["revenue_pct"]), (Decimal("3000000"), Decimal("500000"), Decimal("100.0")))
        self.assertContains(response, "2.500.000")
        self.client.force_login(self.admin)
        admin_report = self.client.get(reverse("finance-report") + f"?year={today.year}&building={self.other_building.pk}")
        self.assertEqual(admin_report.context["profit_total"], Decimal("-700000"))
        self.assertContains(admin_report, "-700.000")

    def test_settle_page_shows_handover_hint(self):
        self.contract.status = Contract.Status.TERMINATED
        self.contract.deposit_status = Contract.DepositStatus.HELD
        self.contract.deposit_received_amount = Decimal("3000000")
        self.contract.deposit_received_date = timezone.localdate() - timedelta(days=60)
        self.contract.save()
        RoomHandover.objects.create(contract=self.contract, kind="check_in", handover_date=timezone.localdate(),
                                    items=[{"name": "Tủ lạnh", "condition": "good", "note": ""}])
        RoomHandover.objects.create(contract=self.contract, kind="check_out", handover_date=timezone.localdate(),
                                    items=[{"name": "Tủ lạnh", "condition": "missing", "note": "mất"}])
        self.client.force_login(self.owner)
        response = self.client.get(reverse("deposit-settle", args=[self.contract.pk]))
        self.assertContains(response, "1</b> tài sản hư hỏng / thiếu")
        self.assertContains(response, "Tủ lạnh")
