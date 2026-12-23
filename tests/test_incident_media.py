"""Báo sự cố: chọn loại sự cố và đính kèm ảnh/video (Cloudinary)."""

import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.rentals.incident_media import INCIDENT_MAX_FILES, parse_incident_media
from apps.rentals.models import Building, Contract, Incident, Room, Tenant

User = get_user_model()
IMG = {"media_type": "image", "url": "https://res.cloudinary.com/demo/image/upload/v1/ql-phong-cho-thue/incidents/a.jpg",
       "public_id": "ql-phong-cho-thue/incidents/a", "format": "jpg", "bytes": 1234}
VID = {"media_type": "video", "url": "https://res.cloudinary.com/demo/video/upload/v1/ql-phong-cho-thue/incidents/b.mp4",
       "public_id": "ql-phong-cho-thue/incidents/b", "format": "mp4", "bytes": 99999}
CLOUD_ENV = {"CLOUDINARY_CLOUD_NAME": "demo", "CLOUDINARY_API_KEY": "key", "CLOUDINARY_API_SECRET": "secret"}


class ParseIncidentMediaTests(SimpleTestCase):
    def test_accepts_images_and_videos(self):
        items = parse_incident_media(json.dumps([IMG, VID]))
        self.assertEqual([item["media_type"] for item in items], ["image", "video"])
        self.assertEqual(items[1]["bytes"], 99999)

    def test_empty_payload(self):
        self.assertEqual(parse_incident_media(""), [])
        self.assertEqual(parse_incident_media("[]"), [])

    def test_rejects_foreign_urls_and_folders(self):
        for bad in (
            {**IMG, "url": "https://evil.example.com/a.jpg"},
            {**IMG, "public_id": "ql-phong-cho-thue/rooms/a"},
            {**IMG, "media_type": "raw"},
        ):
            with self.assertRaises(ValueError):
                parse_incident_media(json.dumps([bad]))
        with self.assertRaises(ValueError):
            parse_incident_media("not json")

    def test_rejects_too_many_files(self):
        with self.assertRaises(ValueError):
            parse_incident_media(json.dumps([IMG] * (INCIDENT_MAX_FILES + 1)))


class TenantIncidentReportTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner_inc", password="Password123!", role="owner")
        self.tenant_user = User.objects.create_user(username="tenant_inc", password="Password123!", role="tenant")
        building = Building.objects.create(name="Tòa Sự Cố", address="1 SC", owner=self.owner)
        self.room = Room.objects.create(building=building, number="S1", monthly_rent=Decimal("3000000"))
        self.tenant = Tenant.objects.create(owner=self.owner, full_name="Khách Sự Cố", phone="0912000088",
                                            identity_number="SC1", user=self.tenant_user)
        Contract.objects.create(
            code="HD-SC", room=self.room, representative=self.tenant, start_date=timezone.localdate() - timedelta(days=30),
            end_date=timezone.localdate() + timedelta(days=300), monthly_rent=Decimal("3000000"),
            status=Contract.Status.ACTIVE,
        )
        self.client.force_login(self.tenant_user)

    def post(self, **extra):
        data = {"room": self.room.pk, "category": "electric_water", "title": "Vòi nước rò rỉ",
                "description": "Rò ở chỗ nối", "priority": "medium", **extra}
        return self.client.post(reverse("tenant-incident-create"), data)

    def test_form_shows_categories_and_upload_zone(self):
        response = self.client.get(reverse("tenant-incident-create"))
        for text in ("Loại sự cố", "Điện nước", "Nội thất", "Vệ sinh", "An ninh", "Khác", "incident-files", "Ảnh / video"):
            self.assertContains(response, text)
        self.assertNotContains(response, 'value="other" checked')

    def test_report_with_media_saves_attachments(self):
        response = self.post(media_payload=json.dumps([IMG, VID]))
        self.assertRedirects(response, reverse("tenant-incidents"))
        incident = Incident.objects.get()
        self.assertEqual(incident.category, Incident.Category.ELECTRIC_WATER)
        self.assertEqual(incident.reported_by, self.tenant)
        self.assertEqual(list(incident.media.values_list("media_type", flat=True)), ["image", "video"])
        page = self.client.get(reverse("tenant-incidents"))
        self.assertContains(page, "Điện nước")
        self.assertContains(page, IMG["url"])

    def test_category_is_required(self):
        response = self.post(category="")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Vui lòng chọn loại sự cố.")
        self.assertFalse(Incident.objects.exists())

    def test_invalid_media_blocks_submit(self):
        response = self.post(media_payload=json.dumps([{**IMG, "url": "https://evil.example.com/x.jpg"}]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "không hợp lệ")
        self.assertFalse(Incident.objects.exists())

    @mock.patch.dict("os.environ", CLOUD_ENV)
    def test_tenant_gets_incident_upload_signature_only(self):
        url = reverse("cloudinary-upload-signature")
        data = self.client.post(url, {"scope": "incidents"}).json()
        self.assertEqual(data["folder"], "ql-phong-cho-thue/incidents")
        self.assertTrue(data["signature"])
        self.assertEqual(self.client.post(url).status_code, 403)

    def test_manager_sees_category_and_gallery(self):
        self.post(media_payload=json.dumps([IMG, VID]))
        incident = Incident.objects.get()
        self.client.force_login(self.owner)
        listing = self.client.get(reverse("incidents"), {"category": "electric_water"})
        self.assertContains(listing, "Vòi nước rò rỉ")
        self.assertContains(listing, "📎 2")
        self.assertNotContains(self.client.get(reverse("incidents"), {"category": "security"}), "Vòi nước rò rỉ")
        detail = self.client.get(reverse("incident-detail", args=[incident.pk]))
        self.assertContains(detail, "Ảnh / video đính kèm (2)")
        self.assertContains(detail, VID["url"])
        self.assertContains(detail, "Điện nước")

    def test_new_incident_notifies_admin_owner_and_staff(self):
        from apps.rentals.models import Notification

        admin = User.objects.create_user(username="admin_inc", password="Password123!", role="admin")
        staff = User.objects.create_user(username="staff_inc", password="Password123!", role="staff")
        self.room.building.staff.add(staff)
        self.post(priority="urgent", media_payload=json.dumps([IMG]))
        notes = Notification.objects.filter(title__contains="Vòi nước rò rỉ")
        self.assertEqual({n.recipient_id for n in notes}, {admin.pk, self.owner.pk, staff.pk})
        note = notes.get(recipient=self.owner)
        self.assertTrue(note.title.startswith("🚨 Sự cố khẩn cấp"))
        self.assertIn("Điện nước", note.content)
        self.assertIn("1 ảnh/video", note.content)
        self.assertFalse(note.is_read)
        self.client.force_login(self.owner)
        listing = self.client.get(reverse("incidents"))
        self.assertContains(listing, "prio badge-status-prio-urgent")
        self.assertContains(listing, "badge-status-inc-open")
