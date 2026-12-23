from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.rentals.models import Building, Contract, Room, RoomMedia, Tenant


class RoomWalkthroughTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.owner = User.objects.create_user(username="tour-owner", role="owner")
        cls.other_owner = User.objects.create_user(username="tour-other-owner", role="owner")
        cls.admin = User.objects.create_user(username="tour-admin", role="admin")
        cls.staff = User.objects.create_user(username="tour-staff", role="staff")
        cls.unassigned_staff = User.objects.create_user(username="tour-unassigned", role="staff")
        cls.tenant_user = User.objects.create_user(username="tour-tenant", role="tenant")
        cls.unlinked_tenant = User.objects.create_user(username="tour-unlinked", role="tenant")
        cls.building = Building.objects.create(name="Tòa nhà An Tâm", address="Test", owner=cls.owner)
        cls.building.staff.add(cls.staff)
        cls.room = Room.objects.create(building=cls.building, number="A101", monthly_rent=3000000)
        cls.adjacent_room = Room.objects.create(building=cls.building, number="A102", monthly_rent=3500000)
        cls.third_room = Room.objects.create(building=cls.building, number="A103", monthly_rent=3600000)
        cls.fourth_room = Room.objects.create(building=cls.building, number="A104", monthly_rent=3700000)
        cls.fifth_room = Room.objects.create(building=cls.building, number="A105", monthly_rent=3800000)
        cls.other_room = Room.objects.create(building=cls.building, number="A201", floor=2, area="22.50", monthly_rent=3000000)
        other_building = Building.objects.create(name="Other", address="Test", owner=cls.other_owner)
        cls.private_room = Room.objects.create(building=other_building, number="A101", monthly_rent=3000000)
        cls.image = RoomMedia.objects.create(
            room=cls.room, media_type="image", public_id="tour-image",
            url="https://res.cloudinary.com/example/image/upload/tour.jpg",
        )
        cls.video = RoomMedia.objects.create(
            room=cls.room, media_type="video", public_id="tour-video",
            url="https://res.cloudinary.com/example/video/upload/tour.mp4",
        )
        cls.adjacent_image = RoomMedia.objects.create(
            room=cls.adjacent_room, media_type="image", public_id="adjacent-image",
            url="https://res.cloudinary.com/example/image/upload/a102.jpg",
        )
        cls.adjacent_video = RoomMedia.objects.create(
            room=cls.adjacent_room, media_type="video", public_id="adjacent-video",
            url="https://res.cloudinary.com/example/video/upload/a102.mp4",
        )
        cls.third_image = RoomMedia.objects.create(
            room=cls.third_room, media_type="image", public_id="third-image",
            url="https://res.cloudinary.com/example/image/upload/a103.jpg",
        )
        cls.third_video = RoomMedia.objects.create(
            room=cls.third_room, media_type="video", public_id="third-video",
            url="https://res.cloudinary.com/example/video/upload/a103.mp4",
        )
        cls.fourth_image = RoomMedia.objects.create(
            room=cls.fourth_room, media_type="image", public_id="fourth-image",
            url="https://res.cloudinary.com/example/image/upload/a104.jpg",
        )
        cls.fourth_video = RoomMedia.objects.create(
            room=cls.fourth_room, media_type="video", public_id="fourth-video",
            url="https://res.cloudinary.com/example/video/upload/a104.mp4",
        )
        cls.fifth_image = RoomMedia.objects.create(
            room=cls.fifth_room, media_type="image", public_id="fifth-image",
            url="https://res.cloudinary.com/example/image/upload/a105.jpg",
        )
        cls.fifth_video = RoomMedia.objects.create(
            room=cls.fifth_room, media_type="video", public_id="fifth-video",
            url="https://res.cloudinary.com/example/video/upload/a105.mp4",
        )
        cls.private_image = RoomMedia.objects.create(
            room=cls.private_room, media_type="image", public_id="private-image",
            url="https://res.cloudinary.com/example/image/upload/private.jpg",
        )
        tenant = Tenant.objects.create(user=cls.tenant_user, owner=cls.owner, full_name="Tour tenant")
        Contract.objects.create(
            code="TOUR-001", room=cls.room, representative=tenant,
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
            monthly_rent=3000000, status=Contract.Status.ACTIVE,
        )
        cls.url = reverse("room-walkthrough", args=[cls.room.id])

    def assertTourConfig(self, response, entry_number, room_numbers):
        config = response.context["tour_config"]
        self.assertEqual(config["entryRoom"], entry_number)
        self.assertEqual(config["rooms"], room_numbers)
        entry_room = response.context["room"]
        self.assertEqual(config["entryFloor"], entry_room.floor)
        self.assertEqual(config["buildingName"], entry_room.building.name)
        rooms = list(Room.objects.filter(
            building=entry_room.building, number__in=room_numbers,
        ).order_by("floor", "number"))
        self.assertEqual(config["floors"], sorted({room.floor for room in rooms}))
        self.assertEqual(config["roomDetails"], [{
            "number": room.number,
            "floor": room.floor,
            "status": room.status,
            "statusLabel": room.get_status_display(),
            "area": float(room.area) if room.area is not None else None,
            "profile": room.number if room.number in ("A101", "A102", "A103", "A104", "A105") else "generic",
            "hasMedia": room.media.exists(),
        } for room in rooms])

    def test_anonymous_user_is_sent_to_login(self):
        for room in (self.room, self.adjacent_room, self.third_room, self.fourth_room, self.fifth_room):
            with self.subTest(room=room.number):
                url = reverse("room-walkthrough", args=[room.id])
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn("next=" + url, response.url)

    def test_public_detail_opens_current_room_in_3d(self):
        detail_url = reverse("public-room-detail", args=[self.room.id])
        tour_url = reverse("public-room-walkthrough", args=[self.room.id])
        detail = self.client.get(detail_url)
        self.assertContains(detail, f'href="{tour_url}"')

        tour = self.client.get(tour_url)
        self.assertEqual(tour.status_code, 200)
        self.assertEqual(tour.context["room"], self.room)
        self.assertEqual(tour.context["tour_config"]["entryRoom"], self.room.number)
        self.assertEqual(tour.context["return_url"], detail_url)

    def test_public_3d_tour_shows_whole_building_without_private_media(self):
        self.adjacent_room.status = Room.Status.OCCUPIED
        self.adjacent_room.save(update_fields=["status"])
        tour_url = reverse("public-room-walkthrough", args=[self.room.id])
        response = self.client.get(tour_url)
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.adjacent_room.number, response.context["tour_config"]["rooms"])
        self.assertIn(self.other_room.number, response.context["tour_config"]["rooms"])
        self.assertEqual(len(response.context["tour_config"]["rooms"]), 6)
        self.assertNotContains(response, self.adjacent_image.url)
        self.assertNotContains(response, self.adjacent_video.url)
        self.assertNotContains(response, self.private_image.url)
        self.assertEqual(
            self.client.get(reverse("public-room-walkthrough", args=[self.adjacent_room.id])).status_code,
            404,
        )

    def test_owner_sees_only_room_media_and_edit_return_link(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "rentals/room_walkthrough.html")
        self.assertEqual(response.context["room"], self.room)
        self.assertEqual(response.context["room_images"], [self.image])
        self.assertEqual(response.context["room_videos"], [self.video])
        self.assertTourConfig(response, 'A101', ['A101', 'A102', 'A103', 'A104', 'A105', 'A201'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A101", "images": [self.image], "videos": [self.video]},
            {"number": "A102", "images": [self.adjacent_image], "videos": [self.adjacent_video]},
            {"number": "A103", "images": [self.third_image], "videos": [self.third_video]},
            {"number": "A104", "images": [self.fourth_image], "videos": [self.fourth_video]},
            {"number": "A105", "images": [self.fifth_image], "videos": [self.fifth_video]},
            {"number": "A201", "images": [], "videos": []},
        ])
        self.assertEqual(response.context["return_url"], reverse("room-update", args=[self.room.id]))
        self.assertNotContains(response, self.private_image.url)

    def test_other_owner_cannot_open_walkthrough(self):
        self.client.force_login(self.other_owner)
        for room in (self.room, self.adjacent_room, self.third_room, self.fourth_room, self.fifth_room):
            with self.subTest(room=room.number):
                self.assertEqual(self.client.get(reverse("room-walkthrough", args=[room.id])).status_code, 404)

    def test_a102_entry_uses_its_own_media_and_keeps_a101_accessible(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("room-walkthrough", args=[self.adjacent_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["room"], self.adjacent_room)
        self.assertEqual(response.context["room_images"], [self.adjacent_image])
        self.assertEqual(response.context["room_videos"], [self.adjacent_video])
        self.assertTourConfig(response, 'A102', ['A101', 'A102', 'A103', 'A104', 'A105', 'A201'])
        self.assertEqual(response.context["return_url"], reverse("room-update", args=[self.adjacent_room.id]))

    def test_a103_entry_uses_its_media_and_same_building_siblings(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("room-walkthrough", args=[self.third_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["room"], self.third_room)
        self.assertEqual(response.context["room_images"], [self.third_image])
        self.assertEqual(response.context["room_videos"], [self.third_video])
        self.assertTourConfig(response, 'A103', ['A101', 'A102', 'A103', 'A104', 'A105', 'A201'])
        self.assertEqual(response.context["return_url"], reverse("room-update", args=[self.third_room.id]))
        self.assertContains(response, self.third_image.url)
        self.assertContains(response, self.third_video.url)
        self.assertNotContains(response, self.private_image.url)

    def test_a103_tour_ignores_same_room_number_in_another_accessible_building(self):
        private_third = Room.objects.create(
            building=self.private_room.building, number="A103", monthly_rent=3000000,
        )
        private_media = RoomMedia.objects.create(
            room=private_third, media_type="image", public_id="private-a103",
            url="https://res.cloudinary.com/example/image/upload/private-a103.jpg",
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("room-walkthrough", args=[private_third.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, 'A103', ['A101', 'A103'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A101", "images": [self.private_image], "videos": []},
            {"number": "A103", "images": [private_media], "videos": []},
        ])
        for media in (self.image, self.adjacent_image, self.third_image, self.third_video, self.fourth_image, self.fourth_video, self.fifth_image, self.fifth_video):
            self.assertNotContains(response, media.url)

    def test_a104_entry_uses_its_own_media_and_same_building_siblings(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("room-walkthrough", args=[self.fourth_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["room"], self.fourth_room)
        self.assertEqual(response.context["room_images"], [self.fourth_image])
        self.assertEqual(response.context["room_videos"], [self.fourth_video])
        self.assertTourConfig(response, 'A104', ['A101', 'A102', 'A103', 'A104', 'A105', 'A201'])
        self.assertEqual(response.context["return_url"], reverse("room-update", args=[self.fourth_room.id]))
        self.assertContains(response, self.fourth_image.url)
        self.assertContains(response, self.fourth_video.url)
        self.assertNotContains(response, self.private_image.url)

    def test_a104_tour_does_not_cross_building_boundary_for_admin(self):
        private_fourth = Room.objects.create(
            building=self.private_room.building, number="A104", monthly_rent=3000000,
        )
        private_media = RoomMedia.objects.create(
            room=private_fourth, media_type="video", public_id="private-a104",
            url="https://res.cloudinary.com/example/video/upload/private-a104.mp4",
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("room-walkthrough", args=[private_fourth.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, 'A104', ['A101', 'A104'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A101", "images": [self.private_image], "videos": []},
            {"number": "A104", "images": [], "videos": [private_media]},
        ])
        for media in (self.image, self.adjacent_image, self.third_image, self.third_video, self.fourth_image, self.fourth_video, self.fifth_image, self.fifth_video):
            self.assertNotContains(response, media.url)

    def test_a105_entry_uses_its_own_media_and_same_building_siblings(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("room-walkthrough", args=[self.fifth_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["room"], self.fifth_room)
        self.assertEqual(response.context["room_images"], [self.fifth_image])
        self.assertEqual(response.context["room_videos"], [self.fifth_video])
        self.assertTourConfig(response, 'A105', ['A101', 'A102', 'A103', 'A104', 'A105', 'A201'])
        self.assertEqual(response.context["return_url"], reverse("room-update", args=[self.fifth_room.id]))
        self.assertContains(response, self.fifth_image.url)
        self.assertContains(response, self.fifth_video.url)
        self.assertNotContains(response, self.private_image.url)

    def test_a105_tour_does_not_cross_building_boundary_for_admin(self):
        private_fifth = Room.objects.create(
            building=self.private_room.building, number="A105", monthly_rent=3000000,
        )
        private_media = RoomMedia.objects.create(
            room=private_fifth, media_type="video", public_id="private-a105",
            url="https://res.cloudinary.com/example/video/upload/private-a105.mp4",
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("room-walkthrough", args=[private_fifth.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, 'A105', ['A101', 'A105'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A101", "images": [self.private_image], "videos": []},
            {"number": "A105", "images": [], "videos": [private_media]},
        ])
        for room in (self.room, self.adjacent_room, self.third_room, self.fourth_room, self.fifth_room):
            for media in room.media.all():
                self.assertNotContains(response, media.url)

    def test_admin_shared_tour_does_not_include_other_buildings(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("room-walkthrough", args=[self.private_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, 'A101', ['A101'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A101", "images": [self.private_image], "videos": []},
        ])
        self.assertNotContains(response, self.image.url)
        self.assertNotContains(response, self.adjacent_image.url)
        self.assertNotContains(response, self.third_image.url)
        self.assertNotContains(response, self.fourth_image.url)
        self.assertNotContains(response, self.fourth_video.url)
        self.assertNotContains(response, self.fifth_image.url)
        self.assertNotContains(response, self.fifth_video.url)

    def test_assigned_staff_and_admin_can_open_walkthrough(self):
        for user in (self.staff, self.admin):
            self.client.force_login(user)
            for room in (self.room, self.third_room, self.fourth_room, self.fifth_room):
                with self.subTest(role=user.role, room=room.number):
                    response = self.client.get(reverse("room-walkthrough", args=[room.id]))
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["tour_config"]["rooms"], ["A101", "A102", "A103", "A104", "A105", "A201"])

    def test_unassigned_staff_and_unlinked_tenant_cannot_open_walkthrough(self):
        for user in (self.unassigned_staff, self.unlinked_tenant):
            self.client.force_login(user)
            for room in (self.room, self.fifth_room):
                with self.subTest(role=user.role, room=room.number):
                    self.assertEqual(self.client.get(reverse("room-walkthrough", args=[room.id])).status_code, 404)

    def test_tenant_can_only_open_their_room_and_returns_to_tenant_portal(self):
        self.client.force_login(self.tenant_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["return_url"], reverse("tenant-rooms"))
        self.assertTourConfig(response, 'A101', ['A101'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A101", "images": [self.image], "videos": [self.video]},
        ])
        self.assertNotContains(response, self.adjacent_image.url)
        self.assertNotContains(response, self.adjacent_video.url)
        self.assertNotContains(response, self.third_image.url)
        self.assertNotContains(response, self.third_video.url)
        self.assertNotContains(response, self.fourth_image.url)
        self.assertNotContains(response, self.fourth_video.url)
        adjacent_url = reverse("room-walkthrough", args=[self.adjacent_room.id])
        self.assertEqual(self.client.get(adjacent_url).status_code, 404)
        self.assertEqual(self.client.get(reverse("room-walkthrough", args=[self.third_room.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("room-walkthrough", args=[self.fourth_room.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("room-walkthrough", args=[self.fifth_room.id])).status_code, 404)
        private_url = reverse("room-walkthrough", args=[self.private_room.id])
        self.assertEqual(self.client.get(private_url).status_code, 404)

    def test_tenant_of_a102_does_not_receive_a101_media_or_layout(self):
        Contract.objects.filter(representative__user=self.tenant_user).update(room=self.adjacent_room)
        self.client.force_login(self.tenant_user)
        response = self.client.get(reverse("room-walkthrough", args=[self.adjacent_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, 'A102', ['A102'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A102", "images": [self.adjacent_image], "videos": [self.adjacent_video]},
        ])
        self.assertNotContains(response, self.image.url)
        self.assertNotContains(response, self.video.url)
        self.assertNotContains(response, self.third_image.url)
        self.assertNotContains(response, self.third_video.url)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_a103_tenant_has_no_access_to_sibling_layouts_or_media(self):
        Contract.objects.filter(representative__user=self.tenant_user).update(room=self.third_room)
        self.client.force_login(self.tenant_user)
        response = self.client.get(reverse("room-walkthrough", args=[self.third_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, 'A103', ['A103'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A103", "images": [self.third_image], "videos": [self.third_video]},
        ])
        self.assertEqual(response.context["return_url"], reverse("tenant-rooms"))
        for media in (self.image, self.video, self.adjacent_image, self.adjacent_video, self.fourth_image, self.fourth_video, self.fifth_image, self.fifth_video, self.private_image):
            self.assertNotContains(response, media.url)
        for room in (self.room, self.adjacent_room, self.fourth_room, self.fifth_room, self.private_room):
            self.assertEqual(self.client.get(reverse("room-walkthrough", args=[room.id])).status_code, 404)

    def test_room_without_reference_media_uses_generic_profile(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("room-walkthrough", args=[self.other_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, "A201", ["A101", "A102", "A103", "A104", "A105", "A201"])
        self.assertEqual(response.context["room_images"], [])
        self.assertEqual(response.context["room_videos"], [])
        self.assertEqual(response.context["tour_config"]["roomDetails"][-1], {
            "number": "A201", "floor": 2, "status": "available", "statusLabel": "Còn trống",
            "area": 22.5, "profile": "generic", "hasMedia": False,
        })

    def test_a104_tenant_only_receives_their_room_and_media(self):
        Contract.objects.filter(representative__user=self.tenant_user).update(room=self.fourth_room)
        self.client.force_login(self.tenant_user)
        response = self.client.get(reverse("room-walkthrough", args=[self.fourth_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, 'A104', ['A104'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A104", "images": [self.fourth_image], "videos": [self.fourth_video]},
        ])
        self.assertEqual(response.context["return_url"], reverse("tenant-rooms"))
        for media in (self.image, self.video, self.adjacent_image, self.adjacent_video, self.third_image, self.third_video, self.private_image):
            self.assertNotContains(response, media.url)
        for room in (self.room, self.adjacent_room, self.third_room, self.private_room):
            self.assertEqual(self.client.get(reverse("room-walkthrough", args=[room.id])).status_code, 404)

    def test_walkthrough_still_loads_when_no_media_has_been_uploaded(self):
        self.client.force_login(self.owner)
        self.room.media.all().delete()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["room_images"], [])
        self.assertEqual(response.context["room_videos"], [])
        self.assertEqual(response.context["tour_rooms"][0], {"number": "A101", "images": [], "videos": []})

    def test_a105_tenant_only_receives_their_room_and_media(self):
        Contract.objects.filter(representative__user=self.tenant_user).update(room=self.fifth_room)
        self.client.force_login(self.tenant_user)
        response = self.client.get(reverse("room-walkthrough", args=[self.fifth_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, 'A105', ['A105'])
        self.assertEqual(response.context["tour_rooms"], [
            {"number": "A105", "images": [self.fifth_image], "videos": [self.fifth_video]},
        ])
        self.assertEqual(response.context["return_url"], reverse("tenant-rooms"))
        for room in (self.room, self.adjacent_room, self.third_room, self.fourth_room, self.private_room):
            for media in room.media.all():
                self.assertNotContains(response, media.url)
            self.assertEqual(self.client.get(reverse("room-walkthrough", args=[room.id])).status_code, 404)

    def test_a105_walkthrough_still_loads_without_media(self):
        self.fifth_room.media.all().delete()
        self.client.force_login(self.owner)
        response = self.client.get(reverse("room-walkthrough", args=[self.fifth_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["room_images"], [])
        self.assertEqual(response.context["room_videos"], [])
        self.assertEqual(response.context["tour_rooms"][4], {"number": "A105", "images": [], "videos": []})

    def test_room_list_and_editor_link_to_every_accessible_room(self):
        self.client.force_login(self.owner)
        list_response = self.client.get(reverse("rooms"))
        self.assertContains(list_response, self.url)
        adjacent_url = reverse("room-walkthrough", args=[self.adjacent_room.id])
        self.assertContains(list_response, adjacent_url)
        third_url = reverse("room-walkthrough", args=[self.third_room.id])
        self.assertContains(list_response, third_url)
        fourth_url = reverse("room-walkthrough", args=[self.fourth_room.id])
        self.assertContains(list_response, fourth_url)
        fifth_url = reverse("room-walkthrough", args=[self.fifth_room.id])
        self.assertContains(list_response, fifth_url)
        self.assertContains(list_response, reverse("room-walkthrough", args=[self.other_room.id]))
        self.assertNotContains(list_response, reverse("room-walkthrough", args=[self.private_room.id]))
        edit_response = self.client.get(reverse("room-update", args=[self.room.id]))
        self.assertContains(edit_response, self.url)
        adjacent_edit = self.client.get(reverse("room-update", args=[self.adjacent_room.id]))
        self.assertContains(adjacent_edit, adjacent_url)
        third_edit = self.client.get(reverse("room-update", args=[self.third_room.id]))
        self.assertContains(third_edit, third_url)
        fourth_edit = self.client.get(reverse("room-update", args=[self.fourth_room.id]))
        self.assertContains(fourth_edit, fourth_url)
        fifth_edit = self.client.get(reverse("room-update", args=[self.fifth_room.id]))
        self.assertContains(fifth_edit, fifth_url)
        other_edit = self.client.get(reverse("room-update", args=[self.other_room.id]))
        self.assertContains(other_edit, reverse("room-walkthrough", args=[self.other_room.id]))

    def test_walkthrough_does_not_accept_post_requests(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_all_existing_floors_and_statuses_are_used_without_inventing_rooms(self):
        # The stored floor wins over a number that looks like another floor.
        rooms = [self.room, self.adjacent_room, self.third_room, self.fourth_room, self.fifth_room]
        statuses = [value for value in Room.Status.values if value != Room.Status.CLEANING]
        for room, status in zip(rooms, statuses, strict=True):
            Room.objects.filter(pk=room.pk).update(status=status)
        Room.objects.filter(pk=self.other_room.pk).update(number="Suite-9", floor=3)
        ground_room = Room.objects.create(
            building=self.building, number="A999", floor=0, monthly_rent=3000000,
        )
        self.client.force_login(self.owner)
        response = self.client.get(reverse("room-walkthrough", args=[ground_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, "A999", ["A999", "A101", "A102", "A103", "A104", "A105", "Suite-9"])
        config = response.context["tour_config"]
        self.assertEqual(config["floors"], [0, 1, 3])
        self.assertEqual(config["entryFloor"], 0)
        self.assertEqual([item["status"] for item in config["roomDetails"][1:6]], statuses)
        self.assertEqual(config["roomDetails"][0]["profile"], "generic")

    def test_generic_room_keeps_its_own_new_media(self):
        image = RoomMedia.objects.create(
            room=self.other_room, media_type="image", public_id="generic-room-image",
            url="https://res.cloudinary.com/example/image/upload/a201.jpg",
        )
        video = RoomMedia.objects.create(
            room=self.other_room, media_type="video", public_id="generic-room-video",
            url="https://res.cloudinary.com/example/video/upload/a201.mp4",
        )
        self.client.force_login(self.owner)
        response = self.client.get(reverse("room-walkthrough", args=[self.other_room.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["room_images"], [image])
        self.assertEqual(response.context["room_videos"], [video])
        detail = response.context["tour_config"]["roomDetails"][-1]
        self.assertTrue(detail["hasMedia"])
        self.assertEqual(detail["profile"], "generic")
        self.assertContains(response, image.url)
        self.assertContains(response, video.url)
        self.assertNotContains(response, self.private_image.url)

    def test_generic_room_permissions_match_detailed_rooms(self):
        url = reverse("room-walkthrough", args=[self.other_room.id])
        self.assertEqual(self.client.get(url).status_code, 302)
        for user in (self.owner, self.staff, self.admin):
            self.client.force_login(user)
            with self.subTest(role=user.role, access=True):
                self.assertEqual(self.client.get(url).status_code, 200)
        for user in (self.other_owner, self.unassigned_staff, self.unlinked_tenant, self.tenant_user):
            self.client.force_login(user)
            with self.subTest(username=user.username, access=False):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_generic_tenant_gets_only_their_room_floor_and_entry_button(self):
        Contract.objects.filter(representative__user=self.tenant_user).update(room=self.other_room)
        self.client.force_login(self.tenant_user)
        url = reverse("room-walkthrough", args=[self.other_room.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTourConfig(response, "A201", ["A201"])
        self.assertEqual(response.context["tour_config"]["floors"], [2])
        self.assertEqual(response.context["return_url"], reverse("tenant-rooms"))
        self.assertEqual(response.context["tour_rooms"], [{"number": "A201", "images": [], "videos": []}])
        for room in (self.room, self.adjacent_room, self.third_room, self.fourth_room, self.fifth_room, self.private_room):
            self.assertEqual(self.client.get(reverse("room-walkthrough", args=[room.id])).status_code, 404)
            for media in room.media.all():
                self.assertNotContains(response, media.url)
        portal = self.client.get(reverse("tenant-rooms"))
        self.assertContains(portal, url)
        self.assertNotContains(portal, self.url)

    def test_opening_tours_never_creates_removes_or_updates_rooms_and_media(self):
        self.client.force_login(self.admin)
        before_rooms = list(Room.objects.order_by("id").values())
        before_media = list(RoomMedia.objects.order_by("id").values())
        for room in Room.objects.all():
            with self.subTest(room=room.number, building=room.building_id):
                response = self.client.get(reverse("room-walkthrough", args=[room.id]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.context["tour_config"]["rooms"]), room.building.rooms.count())
        self.assertEqual(list(Room.objects.order_by("id").values()), before_rooms)
        self.assertEqual(list(RoomMedia.objects.order_by("id").values()), before_media)
