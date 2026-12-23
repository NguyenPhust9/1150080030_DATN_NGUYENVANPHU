"""Form tạo hợp đồng (bố cục QL_PhongTro): khách thuê, phí dịch vụ, ngày dd/mm/yyyy, chỉ số ban đầu."""

import json
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.rentals.models import Building, Contract, MeterReading, Room, Service, Tenant
from apps.rentals.services import activate_contract, create_monthly_invoice, find_previous_meter_reading

User = get_user_model()


class ContractCreateFormTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner_cform", password="Password123!", role="owner")
        self.client.force_login(self.owner)
        building = Building.objects.create(name="Tòa Form", address="2 Lê Lợi", owner=self.owner)
        self.room = Room.objects.create(building=building, number="F101", monthly_rent=Decimal("3000000"))
        self.rep = Tenant.objects.create(owner=self.owner, full_name="Đại diện", phone="0911000001", identity_number="F1")
        self.mate = Tenant.objects.create(owner=self.owner, full_name="Bạn cùng phòng", phone="0911000002", identity_number="F2")
        self.elec = Service.objects.create(name="Điện", unit=Service.Unit.KWH, unit_price=Decimal("4000"), is_metered=True)
        self.wifi = Service.objects.create(name="Internet", unit=Service.Unit.ROOM, unit_price=Decimal("100000"))

    def post_data(self, **extra):
        data = {
            "code": "", "room": str(self.room.pk), "representative": str(self.rep.pk),
            "members": [str(self.rep.pk), str(self.mate.pk)], "members_submitted": "1",
            "start_date": "01/02/2027", "end_date": "31/07/2027",
            "monthly_rent": "3000000", "deposit_amount": "3000000", "billing_day": "1", "due_day": "5",
            "status": "draft", "initial_electricity": "1200", "initial_water": "35",
            "electricity_price": "4000", "water_price": "20000",
            "terms": "Điều khoản thử", "notes": "",
            "services_payload": json.dumps([{"service_id": str(self.wifi.pk), "unit_price": "120000", "quantity": "1"}]),
        }
        data.update(extra)
        return data

    def test_page_renders_new_layout(self):
        response = self.client.get(reverse("contract-create"))
        self.assertContains(response, "Thông tin hợp đồng")
        self.assertContains(response, 'id="tenant-list"')
        self.assertContains(response, "Internet")
        self.assertNotContains(response, '<option value="%s">Điện</option>' % self.elec.pk)

    def test_create_saves_members_services_and_initial_meters(self):
        response = self.client.post(reverse("contract-create"), self.post_data())
        self.assertEqual(response.status_code, 302)
        contract = Contract.objects.get(room=self.room)
        self.assertEqual(contract.status, Contract.Status.DRAFT)
        self.assertEqual(contract.start_date, date(2027, 2, 1))
        self.assertEqual(contract.end_date, date(2027, 7, 31))
        self.assertEqual(contract.initial_electricity, Decimal("1200"))
        self.assertEqual(list(contract.members.values_list("tenant_id", flat=True)), [self.mate.pk])
        service = contract.contract_services.get(service=self.wifi)
        self.assertEqual(service.unit_price, Decimal("120000"))

    def test_rejects_metered_service_in_payload(self):
        payload = json.dumps([{"service_id": str(self.elec.pk), "unit_price": "4000", "quantity": "1"}])
        response = self.client.post(reverse("contract-create"), self.post_data(services_payload=payload))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "không có trong danh mục")
        self.assertFalse(Contract.objects.exists())

    def test_first_invoice_starts_from_initial_reading(self):
        self.client.post(reverse("contract-create"), self.post_data())
        contract = Contract.objects.get(room=self.room)
        activate_contract(contract)
        previous = find_previous_meter_reading(self.room, MeterReading.MeterType.ELECTRICITY, date(2027, 2, 1), contract)
        self.assertEqual(previous.current_value, Decimal("1200"))
        MeterReading.objects.create(
            room=self.room, contract=contract, meter_type=MeterReading.MeterType.ELECTRICITY,
            period=date(2027, 2, 1), previous_value=Decimal("1200"), current_value=Decimal("1260"),
            recorded_by=self.owner,
        )
        invoice = create_monthly_invoice(contract, date(2027, 2, 1), due_date=date(2027, 2, 5), created_by=self.owner)
        self.assertEqual(invoice.items.get(service=self.elec).quantity, Decimal("60"))

    def test_page_prefills_catalog_meter_price(self):
        response = self.client.get(reverse("contract-create"))
        self.assertContains(response, 'name="electricity_price" value="4000"')

    def test_custom_meter_price_is_saved_and_billed(self):
        self.client.post(reverse("contract-create"), self.post_data(electricity_price="3500"))
        contract = Contract.objects.get(room=self.room)
        self.assertEqual(contract.contract_services.get(service=self.elec).unit_price, Decimal("3500"))
        activate_contract(contract)
        MeterReading.objects.create(
            room=self.room, contract=contract, meter_type=MeterReading.MeterType.ELECTRICITY,
            period=date(2027, 2, 1), previous_value=Decimal("1200"), current_value=Decimal("1210"),
            recorded_by=self.owner,
        )
        invoice = create_monthly_invoice(contract, date(2027, 2, 1), due_date=date(2027, 2, 5), created_by=self.owner)
        self.assertEqual(invoice.items.get(service=self.elec).amount, Decimal("35000"))

    def test_catalog_price_keeps_no_override(self):
        self.client.post(reverse("contract-create"), self.post_data())
        contract = Contract.objects.get(room=self.room)
        self.assertFalse(contract.contract_services.filter(service=self.elec).exists())


class VietnameseDateFormatTests(TestCase):
    def test_date_fields_render_and_parse_dd_mm_yyyy(self):
        from apps.rentals.forms import ContractRenewForm, InvoiceCreateForm

        form = ContractRenewForm(initial={"new_end_date": date(2027, 3, 5)})
        self.assertIn('value="05/03/2027"', str(form["new_end_date"]))
        self.assertIn('data-vn-date="date"', str(form["new_end_date"]))
        bound = ContractRenewForm(data={"new_end_date": "05/03/2027"})
        self.assertTrue(bound.is_valid(), bound.errors)
        self.assertEqual(bound.cleaned_data["new_end_date"], date(2027, 3, 5))
        iso = ContractRenewForm(data={"new_end_date": "2027-03-05"})
        self.assertTrue(iso.is_valid())
        self.assertIn('data-vn-date="month"', str(InvoiceCreateForm()["period"]))

    def test_template_date_filter_default_is_dd_mm_yyyy(self):
        from django.template import Context, Template

        out = Template("{{ d }}|{{ d|date }}").render(Context({"d": date(2027, 3, 5)}))
        self.assertEqual(out, "05/03/2027|05/03/2027")
