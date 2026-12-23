"""Mô tả ngắn / mô tả chi tiết của phòng."""

from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.urls import reverse

from apps.rentals.models import Amenity, Room
from apps.rentals.room_descriptions import build_descriptions
from tests.test_operations import OpsSetup


class RoomDescriptionTests(OpsSetup):
    def setUp(self):
        super().setUp()
        self.building.address = "118 Nguyễn Thị Minh Khai, Quận 3, TP.HCM"
        self.building.save()
        self.free_room.area = Decimal("30")
        self.free_room.floor = 3
        self.free_room.deposit_amount = Decimal("2500000")
        self.free_room.save()
        self.free_room.amenities.add(Amenity.objects.create(name="Ban công"), Amenity.objects.create(name="Thang máy"))

    def test_build_uses_room_data(self):
        short, long = build_descriptions(self.free_room, {"Ban công", "Thang máy"})
        self.assertLessEqual(len(short), 220)
        self.assertIn("30m² tầng 3", short)
        self.assertIn("ban công", short)
        self.assertIn("trung tâm Quận 3", short)
        self.assertIn("tiền thuê 2.500.000 đ/tháng, đặt cọc 2.500.000 đ", long)
        self.assertIn("có thang máy", long)
        self.assertEqual(build_descriptions(self.free_room, {"Ban công", "Thang máy"}), (short, long))  # ổn định

    def test_command_fills_placeholders_and_keeps_real_text(self):
        Room.objects.filter(pk=self.free_room.pk).update(description="Phòng sạch đẹp.")
        Room.objects.filter(pk=self.room.pk).update(short_description="Mô tả riêng của chủ nhà", description="x" * 200)
        call_command("generate_room_descriptions", stdout=StringIO())
        self.free_room.refresh_from_db()
        self.room.refresh_from_db()
        self.assertTrue(self.free_room.short_description.startswith(("Phòng", "Căn")))
        self.assertIn("Vị trí:", self.free_room.description)
        self.assertEqual(self.room.short_description, "Mô tả riêng của chủ nhà")
        self.assertEqual(self.room.description, "x" * 200)
        call_command("generate_room_descriptions", "--force", stdout=StringIO())
        self.room.refresh_from_db()
        self.assertIn("Vị trí:", self.room.description)

    def test_public_pages_show_both(self):
        call_command("generate_room_descriptions", stdout=StringIO())
        self.free_room.refresh_from_db()
        detail = self.client.get(reverse("public-room-detail", args=[self.free_room.pk]))
        self.assertContains(detail, 'class="detail-lead"')
        self.assertContains(detail, "Mô tả chi tiết")
        self.assertContains(detail, "<p>Vị trí:")
        self.assertContains(self.client.get(reverse("public-rooms")), 'class="room-summary"')

    def test_room_form_saves_short_description(self):
        self.client.force_login(self.owner)
        form = self.client.get(reverse("room-update", args=[self.free_room.pk]))
        self.assertContains(form, 'name="short_description"')
