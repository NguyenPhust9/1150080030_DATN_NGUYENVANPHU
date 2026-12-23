from django.db import migrations
from django.db.models import F

BACKFILL_NOTE = "Ghi nhận tự động: hợp đồng có từ trước khi có chức năng quản lý tiền cọc, coi như đã thu cọc ngày bắt đầu."


def backfill(apps, schema_editor):
    """Hợp đồng đang/đã có hiệu lực thì khách đã vào ở nên đã đóng cọc: ghi nhận là đang giữ cọc."""
    Contract = apps.get_model("rentals", "Contract")
    Contract.objects.filter(
        status__in=("active", "expired", "terminated"), deposit_amount__gt=0, deposit_status="pending"
    ).update(
        deposit_status="held",
        deposit_received_amount=F("deposit_amount"),
        deposit_received_date=F("start_date"),
        deposit_received_method="cash",
        deposit_notes=BACKFILL_NOTE,
    )


def unbackfill(apps, schema_editor):
    Contract = apps.get_model("rentals", "Contract")
    Contract.objects.filter(deposit_status="held", deposit_notes=BACKFILL_NOTE).update(
        deposit_status="pending",
        deposit_received_amount=0,
        deposit_received_date=None,
        deposit_received_method="",
        deposit_notes="",
    )


class Migration(migrations.Migration):
    dependencies = [("rentals", "0017_contract_deposit")]

    operations = [migrations.RunPython(backfill, unbackfill)]
