"""Phí máy lạnh: chỉ phòng có tiện nghi "Máy lạnh" mới bị tính."""

from datetime import date
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.rentals.models import Amenity, Contract, Invoice, Service
from apps.rentals.services import activate_contract, create_monthly_invoice
from tests import test_billing_and_payments as billing


class AirConditionerFeeTests(TestCase):
    setUp = billing.BillingAndPaymentTests.setUp

    def _ac_service(self):
        return Service.objects.get(name="Phí máy lạnh", owner__isnull=True)

    def test_command_attaches_fee_only_to_air_conditioned_rooms(self):
        ac = Amenity.objects.create(name="Máy lạnh")
        self.room1.amenities.add(ac)
        out = StringIO()
        call_command("apply_air_conditioner_fee", price="200000", stdout=out)
        service = self._ac_service()
        self.assertEqual(service.unit, Service.Unit.ROOM)
        self.assertEqual(service.unit_price, Decimal("200000"))
        self.assertTrue(self.contract1.contract_services.filter(service=service).exists())
        self.assertFalse(self.contract1_b.contract_services.filter(service=service).exists())

        invoice = create_monthly_invoice(self.contract1, date(2026, 4, 1), date(2026, 4, 10))
        fee_items = invoice.items.filter(service=service)
        self.assertEqual(fee_items.count(), 1)
        self.assertEqual(fee_items.get().amount, Decimal("200000"))
        other = create_monthly_invoice(self.contract1_b, date(2026, 4, 1), date(2026, 4, 10))
        self.assertFalse(other.items.filter(service=service).exists())
        self.assertNotEqual(invoice.status, Invoice.Status.CANCELLED)

        # Chạy lại không gắn trùng và không ghi đè giá đã chỉnh trên hợp đồng.
        self.contract1.contract_services.filter(service=service).update(unit_price=Decimal("150000"))
        call_command("apply_air_conditioner_fee", price="200000", stdout=StringIO())
        self.assertEqual(self.contract1.contract_services.filter(service=service).count(), 1)
        self.assertEqual(self.contract1.contract_services.get(service=service).unit_price, Decimal("150000"))

    def test_activating_contract_in_air_conditioned_room_adds_fee(self):
        call_command("apply_air_conditioner_fee", price="200000", stdout=StringIO())
        service = self._ac_service()
        self.room1.amenities.add(Amenity.objects.create(name="Máy lạnh"))
        self.contract1.status = Contract.Status.TERMINATED
        self.contract1.save(update_fields=("status",))
        draft = Contract.objects.create(
            code="HD-AC-NEW", room=self.room1, representative=self.tenant1,
            start_date=date(2027, 1, 1), end_date=date(2027, 12, 31),
            monthly_rent=Decimal("3000000"), deposit_amount=Decimal("3000000"),
        )
        activate_contract(draft)
        cs = draft.contract_services.get(service=service)
        self.assertEqual(cs.unit_price, Decimal("200000"))
