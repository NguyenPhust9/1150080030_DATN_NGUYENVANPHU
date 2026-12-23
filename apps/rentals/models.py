import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class UUIDTimeStampedModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField("ngày tạo", auto_now_add=True)
    updated_at = models.DateTimeField("ngày cập nhật", auto_now=True)

    class Meta:
        abstract = True


class Building(UUIDTimeStampedModel):
    name = models.CharField("tên tòa nhà", max_length=150)
    address = models.TextField("địa chỉ")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="buildings", verbose_name="chủ sở hữu")
    staff = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="assigned_buildings",
        verbose_name="nhân viên phụ trách",
    )
    description = models.TextField("mô tả", blank=True)
    cleaning_days = models.PositiveSmallIntegerField(
        "số ngày dọn phòng",
        default=2,
        help_text="Số ngày để dọn dẹp, trả phòng về như ban đầu sau khi khách trả phòng, trước khi khách mới vào.",
    )
    is_active = models.BooleanField("đang hoạt động", default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "tòa nhà"
        verbose_name_plural = "tòa nhà"

    def __str__(self):
        return self.name


class Amenity(UUIDTimeStampedModel):
    name = models.CharField("tên tiện nghi", max_length=100, unique=True)
    description = models.TextField("mô tả", blank=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "tiện nghi"
        verbose_name_plural = "tiện nghi"

    def __str__(self):
        return self.name


class Room(UUIDTimeStampedModel):
    class Status(models.TextChoices):
        AVAILABLE = "available", "Còn trống"
        RESERVED = "reserved", "Đã đặt"
        OCCUPIED = "occupied", "Đang thuê"
        CLEANING = "cleaning", "Đang dọn dẹp"
        MAINTENANCE = "maintenance", "Bảo trì"
        INACTIVE = "inactive", "Ngừng sử dụng"

    building = models.ForeignKey(Building, on_delete=models.PROTECT, related_name="rooms", verbose_name="tòa nhà")
    number = models.CharField("số/tên phòng", max_length=50)
    floor = models.PositiveSmallIntegerField("tầng", default=1)
    area = models.DecimalField("diện tích (m²)", max_digits=8, decimal_places=2, null=True, blank=True)
    monthly_rent = models.DecimalField("giá thuê/tháng", max_digits=14, decimal_places=2)
    deposit_amount = models.DecimalField("tiền cọc đề xuất", max_digits=14, decimal_places=2, default=0)
    max_occupants = models.PositiveSmallIntegerField("số người tối đa", default=2)
    status = models.CharField("trạng thái", max_length=20, choices=Status.choices, default=Status.AVAILABLE, db_index=True)
    amenities = models.ManyToManyField(Amenity, blank=True, related_name="rooms", verbose_name="tiện nghi")
    short_description = models.CharField(
        "mô tả ngắn", max_length=220, blank=True, db_default="",
        help_text="1–2 câu hiện trên thẻ phòng và đầu trang chi tiết.",
    )
    description = models.TextField("mô tả chi tiết", blank=True)

    class Meta:
        ordering = ("building__name", "floor", "number")
        constraints = [
            models.UniqueConstraint(fields=("building", "number"), name="unique_room_number_per_building"),
            models.CheckConstraint(condition=Q(monthly_rent__gte=0), name="room_rent_non_negative"),
            models.CheckConstraint(condition=Q(deposit_amount__gte=0), name="room_deposit_non_negative"),
        ]
        verbose_name = "phòng"
        verbose_name_plural = "phòng"

    def __str__(self):
        return f"{self.building.name} - Phòng {self.number}"


class RoomMedia(UUIDTimeStampedModel):
    class MediaType(models.TextChoices):
        IMAGE = "image", "Ảnh"
        VIDEO = "video", "Video"

    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="media", verbose_name="phòng")
    media_type = models.CharField("loại", max_length=10, choices=MediaType.choices)
    url = models.URLField("đường dẫn Cloudinary", max_length=1000)
    public_id = models.CharField("Cloudinary public ID", max_length=255)
    format = models.CharField("định dạng", max_length=20, blank=True)
    bytes = models.PositiveBigIntegerField("dung lượng", default=0)
    is_primary = models.BooleanField("ảnh chính", default=False)

    class Meta:
        ordering = ("created_at",)
        verbose_name = "ảnh/video phòng"
        verbose_name_plural = "ảnh/video phòng"


class PriceSuggestion(UUIDTimeStampedModel):
    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="price_suggestions")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    current_price = models.DecimalField(max_digits=14, decimal_places=2)
    suggested_price = models.DecimalField(max_digits=14, decimal_places=2)
    sample_count = models.PositiveIntegerField()
    validation_mae = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    validation_rmse = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    validation_r2 = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)
    features = models.JSONField(default=dict)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "gợi ý giá thuê"
        verbose_name_plural = "gợi ý giá thuê"


class Service(UUIDTimeStampedModel):
    class Unit(models.TextChoices):
        KWH = "kwh", "kWh"
        CUBIC_METER = "m3", "m³"
        PERSON = "person", "Người"
        ROOM = "room", "Phòng"
        FIXED = "fixed", "Cố định"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="services",
        verbose_name="chủ nhà quản lý",
    )
    name = models.CharField("tên dịch vụ", max_length=100)
    unit = models.CharField("đơn vị", max_length=20, choices=Unit.choices)
    unit_price = models.DecimalField("đơn giá", max_digits=14, decimal_places=2)
    is_metered = models.BooleanField("tính theo chỉ số", default=False)
    is_active = models.BooleanField("đang áp dụng", default=True)

    class Meta:
        ordering = ("name",)
        constraints = [models.CheckConstraint(condition=Q(unit_price__gte=0), name="service_price_non_negative")]
        verbose_name = "dịch vụ"
        verbose_name_plural = "dịch vụ"

    def __str__(self):
        return f"{self.name} ({self.get_unit_display()})"


class Tenant(UUIDTimeStampedModel):
    class Gender(models.TextChoices):
        MALE = "male", "Nam"
        FEMALE = "female", "Nữ"
        OTHER = "other", "Khác"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name="tenant_profile", null=True, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_tenants",
        verbose_name="chủ nhà quản lý",
    )
    full_name = models.CharField("họ và tên", max_length=150)
    phone = models.CharField("số điện thoại", max_length=20, db_index=True, blank=True)
    email = models.EmailField("email", blank=True)
    date_of_birth = models.DateField("ngày sinh", null=True, blank=True)
    gender = models.CharField("giới tính", max_length=10, choices=Gender.choices, blank=True)
    identity_number = models.CharField("số CCCD/hộ chiếu", max_length=30, unique=True, blank=True, null=True)
    identity_issued_date = models.DateField("ngày cấp", null=True, blank=True)
    permanent_address = models.TextField("địa chỉ thường trú", blank=True)
    occupation = models.CharField("nghề nghiệp", max_length=150, blank=True)
    emergency_contact = models.CharField("liên hệ khẩn cấp", max_length=150, blank=True)
    is_active = models.BooleanField("đang hoạt động", default=True)

    class ResidenceStatus(models.TextChoices):
        NOT_REGISTERED = "not_registered", "Chưa đăng ký"
        PENDING = "pending", "Đã nộp hồ sơ"
        REGISTERED = "registered", "Đã đăng ký"
        ENDED = "ended", "Đã xóa tạm trú"

    # Khai báo tạm trú (Luật Cư trú 2020): người thuê ở từ 30 ngày phải đăng ký tạm trú.
    residence_status = models.CharField(
        "tình trạng tạm trú", max_length=20, choices=ResidenceStatus.choices,
        default=ResidenceStatus.NOT_REGISTERED, db_default=ResidenceStatus.NOT_REGISTERED, db_index=True,
    )
    residence_registered_on = models.DateField("ngày đăng ký tạm trú", null=True, blank=True)
    residence_expires_on = models.DateField("tạm trú đến ngày", null=True, blank=True)
    residence_note = models.TextField("ghi chú tạm trú", blank=True, db_default="")

    class Meta:
        ordering = ("full_name",)
        verbose_name = "khách thuê"
        verbose_name_plural = "khách thuê"

    def __str__(self):
        return self.full_name


class TenantIdentityImage(UUIDTimeStampedModel):
    class Side(models.TextChoices):
        FRONT = "front", "Mặt trước CCCD"
        BACK = "back", "Mặt sau CCCD"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="identity_images")
    side = models.CharField(max_length=5, choices=Side.choices)
    public_id = models.CharField(max_length=255)
    format = models.CharField(max_length=10, default="jpg")

    class Meta:
        constraints = [models.UniqueConstraint(fields=("tenant", "side"), name="unique_tenant_identity_side")]


class Contract(UUIDTimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Bản nháp"
        ACTIVE = "active", "Đang hiệu lực"
        EXPIRED = "expired", "Hết hạn"
        TERMINATED = "terminated", "Đã chấm dứt"
        CANCELLED = "cancelled", "Đã hủy"

    code = models.CharField("mã hợp đồng", max_length=40, unique=True)
    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="contracts", verbose_name="phòng")
    representative = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="represented_contracts", verbose_name="người đại diện")
    start_date = models.DateField("ngày bắt đầu", db_index=True)
    end_date = models.DateField("ngày kết thúc", db_index=True)
    monthly_rent = models.DecimalField("giá thuê/tháng", max_digits=14, decimal_places=2)
    deposit_amount = models.DecimalField("tiền cọc", max_digits=14, decimal_places=2, default=0)
    billing_day = models.PositiveSmallIntegerField("ngày lập hóa đơn", default=1)
    due_day = models.PositiveSmallIntegerField("hạn thanh toán", default=5)
    status = models.CharField("trạng thái", max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    move_out_date = models.DateField("ngày trả phòng thực tế", null=True, blank=True)
    initial_electricity = models.DecimalField(
        "chỉ số điện ban đầu", max_digits=14, decimal_places=2, null=True, blank=True,
        help_text="Chỉ số đồng hồ điện khi khách nhận phòng.",
    )
    initial_water = models.DecimalField(
        "chỉ số nước ban đầu", max_digits=14, decimal_places=2, null=True, blank=True,
        help_text="Chỉ số đồng hồ nước khi khách nhận phòng.",
    )
    terms = models.TextField("điều khoản hợp đồng", blank=True)
    notes = models.TextField("ghi chú", blank=True)
    transferred_from = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="transferred_to",
        verbose_name="chuyển từ hợp đồng",
    )

    class DepositStatus(models.TextChoices):
        PENDING = "pending", "Chưa thu cọc"
        HELD = "held", "Đang giữ cọc"
        REFUNDED = "refunded", "Đã hoàn đủ"
        PARTIAL = "partial", "Hoàn một phần"
        DEDUCTED = "deducted", "Đã cấn trừ hết"
        FORFEITED = "forfeited", "Không hoàn cọc"
        TRANSFERRED = "transferred", "Chuyển sang HĐ mới"

    class DepositMethod(models.TextChoices):
        CASH = "cash", "Tiền mặt"
        TRANSFER = "transfer", "Chuyển khoản"
        EWALLET = "ewallet", "Ví điện tử"
        OTHER = "other", "Khác"

    # Tiền cọc: thu khi ký hợp đồng, quyết toán (hoàn / khấu trừ / không hoàn) khi kết thúc.
    deposit_status = models.CharField(
        "trạng thái tiền cọc", max_length=20, choices=DepositStatus.choices, default=DepositStatus.PENDING,
        db_default=DepositStatus.PENDING, db_index=True,
    )
    deposit_received_amount = models.DecimalField("tiền cọc đã thu", max_digits=14, decimal_places=2, default=0, db_default=0)
    deposit_received_date = models.DateField("ngày thu cọc", null=True, blank=True)
    deposit_received_method = models.CharField("phương thức thu cọc", max_length=20, choices=DepositMethod.choices, blank=True, db_default="")
    deposit_received_reference = models.CharField("mã giao dịch thu cọc", max_length=100, blank=True, db_default="")
    deposit_received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="người thu cọc"
    )
    deposit_settled_date = models.DateField("ngày quyết toán cọc", null=True, blank=True)
    deposit_refund_amount = models.DecimalField("tiền cọc hoàn trả", max_digits=14, decimal_places=2, default=0, db_default=0)
    deposit_refund_method = models.CharField("phương thức hoàn cọc", max_length=20, choices=DepositMethod.choices, blank=True, db_default="")
    deposit_refund_reference = models.CharField("mã giao dịch hoàn cọc", max_length=100, blank=True, db_default="")
    deposit_notes = models.TextField("ghi chú tiền cọc", blank=True, db_default="")
    deposit_settled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="người quyết toán cọc"
    )

    SETTLED_DEPOSIT_STATUSES = ("refunded", "partial", "deducted", "forfeited")
    DEPOSIT_SETTLEABLE_STATUSES = ("terminated", "expired", "cancelled")

    @property
    def deposit_is_settled(self):
        return self.deposit_status in self.SETTLED_DEPOSIT_STATUSES

    @property
    def deposit_awaiting_settlement(self):
        """Đang giữ cọc nhưng hợp đồng đã kết thúc: cần quyết toán."""
        return self.deposit_status == self.DepositStatus.HELD and self.status in self.DEPOSIT_SETTLEABLE_STATUSES

    @property
    def deposit_shortfall(self):
        """Số cọc còn thiếu so với thỏa thuận (khi đã thu nhưng thu ít hơn)."""
        if self.deposit_status == self.DepositStatus.PENDING:
            return Decimal("0")
        return max(self.deposit_amount - self.deposit_received_amount, Decimal("0"))

    class Meta:
        ordering = ("-start_date",)
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")), name="contract_dates_valid"),
            models.CheckConstraint(condition=Q(monthly_rent__gte=0), name="contract_rent_non_negative"),
            models.CheckConstraint(condition=Q(deposit_amount__gte=0), name="contract_deposit_non_negative"),
            models.CheckConstraint(condition=Q(deposit_received_amount__gte=0), name="contract_deposit_received_non_negative"),
            models.CheckConstraint(condition=Q(deposit_refund_amount__gte=0), name="contract_deposit_refund_non_negative"),
            models.CheckConstraint(condition=Q(billing_day__gte=1, billing_day__lte=28), name="billing_day_valid"),
            models.CheckConstraint(condition=Q(due_day__gte=1, due_day__lte=28), name="due_day_valid"),
        ]
        verbose_name = "hợp đồng"
        verbose_name_plural = "hợp đồng"

    def clean(self):
        super().clean()
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValidationError({"end_date": "Ngày kết thúc phải sau ngày bắt đầu."})
        if self.room_id and self.start_date and self.end_date and self.status == self.Status.ACTIVE:
            message = self.room_conflict_message()
            if message:
                raise ValidationError({"room": message})

    @property
    def effective_end_date(self):
        """Ngày khách thực sự rời phòng: ngày trả phòng nếu đã trả sớm, ngược lại là ngày kết thúc."""
        return self.move_out_date or self.end_date

    def occupied_days(self, period_start, period_end):
        """Số ngày hợp đồng chiếm phòng trong khoảng [period_start, period_end]."""
        start = max(self.start_date, period_start)
        end = min(self.effective_end_date, period_end)
        return max((end - start).days + 1, 0)

    def room_conflict_message(self):
        """Kiểm tra trùng lịch với hợp đồng khác của phòng, có tính cả số ngày dọn phòng.

        Khách trả phòng ngày D thì phòng được dọn từ D đến D + số ngày dọn; khách mới vào
        sớm nhất ngày D + số ngày dọn + 1.
        """
        from datetime import timedelta

        cleaning = timedelta(days=self.room.building.cleaning_days)
        my_end = self.effective_end_date
        others = (
            Contract.objects.filter(room_id=self.room_id)
            .filter(
                Q(status=self.Status.ACTIVE)
                | Q(status__in=(self.Status.TERMINATED, self.Status.EXPIRED), move_out_date__isnull=False)
            )
            .exclude(pk=self.pk)
            .filter(start_date__lte=my_end + cleaning)
            .order_by("start_date")
        )
        for other in others:
            other_end = other.effective_end_date
            if other_end + cleaning < self.start_date:
                continue
            if other.start_date <= self.start_date:
                earliest = other_end + cleaning + timedelta(days=1)
                days = cleaning.days
                return (
                    f"Phòng còn hợp đồng {other.code} đến {other_end:%d/%m/%Y}"
                    + (f" và cần {days} ngày dọn phòng" if days else "")
                    + f". Ngày bắt đầu sớm nhất là {earliest:%d/%m/%Y}."
                )
            return (
                f"Phòng đã có hợp đồng {other.code} bắt đầu từ {other.start_date:%d/%m/%Y}. "
                f"Hợp đồng này phải kết thúc trước {other.start_date - cleaning:%d/%m/%Y}"
                + (f" để còn {cleaning.days} ngày dọn phòng." if cleaning.days else ".")
            )
        return ""

    @classmethod
    def next_code(cls):
        """Mã ngắn kế tiếp dạng HD001, HD002… (tối thiểu 3 chữ số)."""
        numbers = [
            int(code[2:])
            for code in cls.objects.filter(code__regex=r"^HD[0-9]+$").values_list("code", flat=True)
        ]
        return f"HD{max(numbers, default=0) + 1:03d}"

    def __str__(self):
        return self.code


class ContractMember(UUIDTimeStampedModel):
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="members", verbose_name="hợp đồng")
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="contract_memberships", verbose_name="khách thuê")
    joined_date = models.DateField("ngày vào ở")
    left_date = models.DateField("ngày rời đi", null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("contract", "tenant"), name="unique_tenant_per_contract")]
        verbose_name = "thành viên hợp đồng"
        verbose_name_plural = "thành viên hợp đồng"

    def __str__(self):
        return f"{self.tenant} - {self.contract}"


class ContractService(UUIDTimeStampedModel):
    contract = models.ForeignKey(
        Contract,
        on_delete=models.CASCADE,
        related_name="contract_services",
        verbose_name="hợp đồng",
    )
    service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        related_name="contract_services",
        verbose_name="dịch vụ",
    )
    unit_price = models.DecimalField("đơn giá áp dụng", max_digits=14, decimal_places=2)
    quantity = models.DecimalField("số lượng mặc định", max_digits=14, decimal_places=2, default=1)
    is_active = models.BooleanField("đang áp dụng", default=True)

    class Meta:
        ordering = ("service__name",)
        constraints = [
            models.UniqueConstraint(fields=("contract", "service"), name="unique_service_per_contract"),
            models.CheckConstraint(condition=Q(unit_price__gte=0), name="contract_service_price_non_negative"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="contract_service_quantity_positive"),
        ]
        verbose_name = "dịch vụ hợp đồng"
        verbose_name_plural = "dịch vụ hợp đồng"

    def __str__(self):
        return f"{self.contract.code} - {self.service.name}"


class MeterReading(UUIDTimeStampedModel):
    class MeterType(models.TextChoices):
        ELECTRICITY = "electricity", "Điện"
        WATER = "water", "Nước"

    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="meter_readings", verbose_name="phòng")
    contract = models.ForeignKey(
        Contract,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="meter_readings",
        verbose_name="hợp đồng",
        help_text="Trong tháng đổi khách, mỗi hợp đồng có chỉ số riêng.",
    )
    meter_type = models.CharField("loại đồng hồ", max_length=20, choices=MeterType.choices)
    period = models.DateField("kỳ ghi chỉ số", help_text="Dùng ngày đầu tiên của tháng")
    previous_value = models.DecimalField("chỉ số đầu", max_digits=14, decimal_places=2)
    current_value = models.DecimalField("chỉ số cuối", max_digits=14, decimal_places=2)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="recorded_meter_readings")
    recorded_at = models.DateTimeField("thời gian ghi", auto_now_add=True)

    class Meta:
        ordering = ("-period", "room")
        constraints = [
            models.UniqueConstraint(
                fields=("room", "meter_type", "period"),
                condition=Q(contract__isnull=True),
                name="unique_meter_reading_per_period",
            ),
            models.UniqueConstraint(
                fields=("contract", "meter_type", "period"),
                condition=Q(contract__isnull=False),
                name="unique_contract_meter_reading_per_period",
            ),
            models.CheckConstraint(condition=Q(previous_value__gte=0), name="meter_previous_non_negative"),
            models.CheckConstraint(condition=Q(current_value__gte=models.F("previous_value")), name="meter_current_gte_previous"),
        ]
        verbose_name = "chỉ số điện nước"
        verbose_name_plural = "chỉ số điện nước"

    @property
    def consumption(self):
        return self.current_value - self.previous_value

    def __str__(self):
        return f"{self.room} - {self.get_meter_type_display()} - {self.period:%m/%Y}"


class Invoice(UUIDTimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Bản nháp"
        ISSUED = "issued", "Đã phát hành"
        PARTIAL = "partial", "Thanh toán một phần"
        PAID = "paid", "Đã thanh toán"
        OVERDUE = "overdue", "Quá hạn"
        CANCELLED = "cancelled", "Đã hủy"

    code = models.CharField("mã hóa đơn", max_length=40, unique=True)
    contract = models.ForeignKey(Contract, on_delete=models.PROTECT, related_name="invoices", verbose_name="hợp đồng")
    period = models.DateField("kỳ hóa đơn", help_text="Dùng ngày đầu tiên của tháng", db_index=True)
    issued_date = models.DateField("ngày phát hành")
    due_date = models.DateField("hạn thanh toán", db_index=True)
    subtotal = models.DecimalField("tiền trước điều chỉnh", max_digits=14, decimal_places=2, default=0)
    discount = models.DecimalField("giảm trừ", max_digits=14, decimal_places=2, default=0)
    total_amount = models.DecimalField("tổng tiền", max_digits=14, decimal_places=2, default=0)
    paid_amount = models.DecimalField("đã thanh toán", max_digits=14, decimal_places=2, default=0)
    status = models.CharField("trạng thái", max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    notes = models.TextField("ghi chú", blank=True)

    class Meta:
        ordering = ("-period", "-issued_date")
        constraints = [
            models.UniqueConstraint(fields=("contract", "period"), condition=~Q(status="cancelled"), name="unique_active_invoice_period"),
            models.CheckConstraint(condition=Q(subtotal__gte=0), name="invoice_subtotal_non_negative"),
            models.CheckConstraint(condition=Q(discount__gte=0), name="invoice_discount_non_negative"),
            models.CheckConstraint(condition=Q(total_amount__gte=0), name="invoice_total_non_negative"),
            models.CheckConstraint(condition=Q(paid_amount__gte=0), name="invoice_paid_non_negative"),
        ]
        verbose_name = "hóa đơn"
        verbose_name_plural = "hóa đơn"

    @property
    def balance(self):
        return max(self.total_amount - self.paid_amount, Decimal("0"))

    @classmethod
    def next_code(cls, day=None):
        """Mã hóa đơn kế tiếp: HD + ngày tạo (YYYYMMDD) + số thứ tự trong ngày, ví dụ HD20261223001."""
        day = day or timezone.localdate()
        prefix = f"HD{day:%Y%m%d}"
        numbers = [
            int(code[len(prefix):])
            for code in cls.objects.filter(code__regex=rf"^{prefix}[0-9]{{3,}}$").values_list("code", flat=True)
        ]
        return f"{prefix}{max(numbers, default=0) + 1:03d}"

    def __str__(self):
        return self.code


class InvoiceItem(UUIDTimeStampedModel):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items", verbose_name="hóa đơn")
    service = models.ForeignKey(Service, on_delete=models.PROTECT, null=True, blank=True, related_name="invoice_items")
    description = models.CharField("nội dung", max_length=255)
    quantity = models.DecimalField("số lượng", max_digits=14, decimal_places=2, default=1)
    unit_price = models.DecimalField("đơn giá", max_digits=14, decimal_places=2)
    amount = models.DecimalField("thành tiền", max_digits=14, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=0), name="invoice_item_quantity_non_negative"),
            models.CheckConstraint(condition=Q(unit_price__gte=0), name="invoice_item_price_non_negative"),
            models.CheckConstraint(condition=Q(amount__gte=0), name="invoice_item_amount_non_negative"),
        ]
        verbose_name = "chi tiết hóa đơn"
        verbose_name_plural = "chi tiết hóa đơn"

    def save(self, *args, **kwargs):
        self.amount = self.quantity * self.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return self.description


class Payment(UUIDTimeStampedModel):
    class Method(models.TextChoices):
        CASH = "cash", "Tiền mặt"
        TRANSFER = "transfer", "Chuyển khoản"
        EWALLET = "ewallet", "Ví điện tử"
        OTHER = "other", "Khác"
        DEPOSIT = "deposit", "Cấn trừ tiền cọc"

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments", verbose_name="hóa đơn")
    amount = models.DecimalField("số tiền", max_digits=14, decimal_places=2)
    paid_at = models.DateTimeField("thời gian thanh toán")
    method = models.CharField("phương thức", max_length=20, choices=Method.choices)
    reference = models.CharField("mã tham chiếu", max_length=100, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="received_payments")
    notes = models.TextField("ghi chú", blank=True)
    is_void = models.BooleanField("đã hủy", default=False)

    class Meta:
        ordering = ("-paid_at",)
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive")]
        verbose_name = "thanh toán"
        verbose_name_plural = "thanh toán"

    def __str__(self):
        return f"{self.invoice.code} - {self.amount}"


# Phương thức người dùng tự chọn khi ghi nhận thanh toán ("Cấn trừ tiền cọc" chỉ do quyết toán cọc tạo ra).
MANUAL_PAYMENT_METHODS = [choice for choice in Payment.Method.choices if choice[0] != Payment.Method.DEPOSIT]


class PaymentClaim(UUIDTimeStampedModel):
    """Khách thuê báo "đã chuyển khoản" cho một hóa đơn; chủ nhà/nhân viên xác nhận hoặc từ chối."""

    class Status(models.TextChoices):
        PENDING = "pending", "Chờ xác nhận"
        APPROVED = "approved", "Đã xác nhận"
        REJECTED = "rejected", "Từ chối"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="claims", verbose_name="hóa đơn")
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="payment_claims", verbose_name="khách thuê")
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="người gửi"
    )
    amount = models.DecimalField("số tiền", max_digits=14, decimal_places=2)
    transferred_on = models.DateField("ngày chuyển")
    reference = models.CharField("mã giao dịch", max_length=100, blank=True)
    note = models.CharField("ghi chú", max_length=300, blank=True)
    receipt_url = models.URLField("ảnh biên lai", max_length=1000, blank=True)
    receipt_public_id = models.CharField(max_length=255, blank=True)
    status = models.CharField("trạng thái", max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="người duyệt"
    )
    reviewed_at = models.DateTimeField("thời điểm duyệt", null=True, blank=True)
    reject_reason = models.CharField("lý do từ chối", max_length=300, blank=True)
    payment = models.OneToOneField(
        Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name="claim", verbose_name="phiếu thu"
    )

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "báo chuyển khoản"
        verbose_name_plural = "báo chuyển khoản"

    def __str__(self):
        return f"{self.invoice.code} - {self.amount}"


class DepositDeduction(UUIDTimeStampedModel):
    """Một khoản trừ vào tiền cọc khi quyết toán: công nợ hóa đơn, hư hỏng, vệ sinh, phạt..."""

    class Kind(models.TextChoices):
        DEBT = "debt", "Cấn trừ công nợ hóa đơn"
        DAMAGE = "damage", "Hư hỏng / mất tài sản"
        CLEANING = "cleaning", "Vệ sinh phòng"
        UTILITY = "utility", "Điện nước / dịch vụ phát sinh"
        PENALTY = "penalty", "Phạt vi phạm hợp đồng"
        OTHER = "other", "Khác"

    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="deposit_deductions", verbose_name="hợp đồng")
    kind = models.CharField("loại khấu trừ", max_length=20, choices=Kind.choices, default=Kind.OTHER)
    description = models.CharField("nội dung", max_length=255)
    amount = models.DecimalField("số tiền", max_digits=14, decimal_places=2)
    invoice = models.ForeignKey(
        Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name="deposit_deductions", verbose_name="hóa đơn"
    )
    payment = models.OneToOneField(
        Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name="deposit_deduction", verbose_name="giao dịch cấn trừ"
    )

    class Meta:
        ordering = ("created_at",)
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="deposit_deduction_amount_positive")]
        verbose_name = "khấu trừ tiền cọc"
        verbose_name_plural = "khấu trừ tiền cọc"

    def __str__(self):
        return f"{self.contract.code} - {self.description}"


class Incident(UUIDTimeStampedModel):
    class Priority(models.TextChoices):
        LOW = "low", "Thấp"
        MEDIUM = "medium", "Trung bình"
        HIGH = "high", "Cao"
        URGENT = "urgent", "Khẩn cấp"

    class Status(models.TextChoices):
        OPEN = "open", "Mới"
        IN_PROGRESS = "in_progress", "Đang xử lý"
        RESOLVED = "resolved", "Đã xử lý"
        CLOSED = "closed", "Đã đóng"

    class Category(models.TextChoices):
        ELECTRIC_WATER = "electric_water", "Điện nước"
        FURNITURE = "furniture", "Nội thất"
        HYGIENE = "hygiene", "Vệ sinh"
        SECURITY = "security", "An ninh"
        OTHER = "other", "Khác"

    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="incidents", verbose_name="phòng")
    reported_by = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="reported_incidents", verbose_name="người báo")
    category = models.CharField(
        "loại sự cố", max_length=20, choices=Category.choices, default=Category.OTHER, db_default=Category.OTHER, db_index=True
    )
    title = models.CharField("tiêu đề", max_length=200)
    description = models.TextField("mô tả")
    priority = models.CharField("mức ưu tiên", max_length=20, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField("trạng thái", max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_incidents")
    resolution_notes = models.TextField("ghi chú xử lý", blank=True)
    resolved_at = models.DateTimeField("thời gian xử lý xong", null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "sự cố"
        verbose_name_plural = "sự cố"

    def __str__(self):
        return self.title


class IncidentMedia(UUIDTimeStampedModel):
    MediaType = RoomMedia.MediaType

    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name="media", verbose_name="sự cố")
    media_type = models.CharField("loại", max_length=10, choices=MediaType.choices)
    url = models.URLField("đường dẫn Cloudinary", max_length=1000)
    public_id = models.CharField("Cloudinary public ID", max_length=255)
    format = models.CharField("định dạng", max_length=20, blank=True)
    bytes = models.PositiveBigIntegerField("dung lượng", default=0)

    class Meta:
        ordering = ("created_at",)
        verbose_name = "ảnh/video sự cố"
        verbose_name_plural = "ảnh/video sự cố"


class Notification(UUIDTimeStampedModel):
    title = models.CharField("tiêu đề", max_length=200)
    content = models.TextField("nội dung")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications", verbose_name="người nhận")
    building = models.ForeignKey(
        Building,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
        verbose_name="tòa nhà",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_notifications",
        verbose_name="người gửi",
    )
    is_read = models.BooleanField("đã đọc", default=False, db_index=True)
    read_at = models.DateTimeField("thời gian đọc", null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "thông báo"
        verbose_name_plural = "thông báo"

    def __str__(self):
        return self.title


class Conversation(UUIDTimeStampedModel):
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.PROTECT,
        related_name="conversations",
        verbose_name="khách thuê",
    )
    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="rental_conversations",
        verbose_name="người tham gia",
    )
    subject = models.CharField("chủ đề", max_length=200, default="Trao đổi với ban quản lý")
    last_message_at = models.DateTimeField("tin nhắn gần nhất", null=True, blank=True, db_index=True)
    is_closed = models.BooleanField("đã đóng", default=False)

    class Meta:
        ordering = ("-last_message_at", "-created_at")
        verbose_name = "cuộc trò chuyện"
        verbose_name_plural = "cuộc trò chuyện"

    def __str__(self):
        return f"{self.tenant.full_name} - {self.subject}"


class ChatMessage(UUIDTimeStampedModel):
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="chat_messages",
        verbose_name="cuộc trò chuyện",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="sent_chat_messages",
        verbose_name="người gửi",
    )
    content = models.TextField("nội dung", max_length=4000, blank=True)
    read_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="read_chat_messages",
        verbose_name="đã đọc bởi",
    )

    class Meta:
        ordering = ("created_at",)
        indexes = [models.Index(fields=("conversation", "created_at"), name="chat_conv_created_idx")]
        verbose_name = "tin nhắn"
        verbose_name_plural = "tin nhắn"

    def __str__(self):
        return f"{self.sender} - {self.created_at:%d/%m/%Y %H:%M}"


class MessageReaction(UUIDTimeStampedModel):
    EMOJIS = ("👍", "❤️", "😂", "😮", "😢", "😡")
    message = models.ForeignKey(ChatMessage, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="message_reactions")
    emoji = models.CharField(max_length=8, choices=[(emoji, emoji) for emoji in EMOJIS])

    class Meta:
        constraints = [models.UniqueConstraint(fields=("message", "user"), name="unique_message_user_reaction")]


class ChatPresence(models.Model):
    connection = models.CharField(max_length=100, primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_connections")
    last_seen = models.DateTimeField(default=timezone.now, db_index=True)
    disconnected_at = models.DateTimeField(null=True, blank=True)


class ChatImage(UUIDTimeStampedModel):
    message = models.ForeignKey(ChatMessage, on_delete=models.CASCADE, related_name="images")
    public_id = models.CharField(max_length=255)
    format = models.CharField(max_length=10, default="jpg")
    original_name = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=30, default="image/jpeg")

    class Meta:
        ordering = ("created_at", "id")


class IndoorMap(UUIDTimeStampedModel):
    building = models.ForeignKey(Building, on_delete=models.CASCADE, related_name="indoor_maps")
    floor = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=120, default="Sơ đồ tầng")
    width = models.PositiveSmallIntegerField(default=1000)
    height = models.PositiveSmallIntegerField(default=600)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("building", "floor"), name="unique_indoor_map_floor")]
        ordering = ("building__name", "floor")

    def __str__(self):
        return f"{self.building} - Tầng {self.floor}"


class MapNode(UUIDTimeStampedModel):
    class Kind(models.TextChoices):
        ROOM = "room", "Phòng"
        CORRIDOR = "corridor", "Hành lang"
        EXIT = "exit", "Lối thoát"
        STAIRS = "stairs", "Cầu thang"
        DEVICE = "device", "Thiết bị PCCC"

    indoor_map = models.ForeignKey(IndoorMap, on_delete=models.CASCADE, related_name="nodes")
    label = models.CharField(max_length=100)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.CORRIDOR)
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name="map_nodes")
    x = models.PositiveSmallIntegerField()
    y = models.PositiveSmallIntegerField()
    is_blocked = models.BooleanField(default=False)

    def clean(self):
        super().clean()
        if self.room_id and self.indoor_map_id and (
            self.room.building_id != self.indoor_map.building_id or self.room.floor != self.indoor_map.floor
        ):
            raise ValidationError("Phòng phải thuộc đúng tòa nhà và tầng của sơ đồ.")
        if self.indoor_map_id and (self.x > self.indoor_map.width or self.y > self.indoor_map.height):
            raise ValidationError("Tọa độ phải nằm trong kích thước sơ đồ.")

    def __str__(self):
        return self.label


class MapEdge(UUIDTimeStampedModel):
    indoor_map = models.ForeignKey(IndoorMap, on_delete=models.CASCADE, related_name="edges")
    start = models.ForeignKey(MapNode, on_delete=models.CASCADE, related_name="outgoing_edges")
    end = models.ForeignKey(MapNode, on_delete=models.CASCADE, related_name="incoming_edges")
    is_blocked = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("indoor_map", "start", "end"), name="unique_map_edge")]

    def clean(self):
        super().clean()
        if self.start_id and self.end_id and self.start_id == self.end_id:
            raise ValidationError("Một lối đi cần hai điểm khác nhau.")
        if self.indoor_map_id and (
            (self.start_id and self.start.indoor_map_id != self.indoor_map_id)
            or (self.end_id and self.end.indoor_map_id != self.indoor_map_id)
        ):
            raise ValidationError("Hai điểm phải thuộc cùng sơ đồ.")

    def __str__(self):
        return f"{self.start} ↔ {self.end}"


class MapZone(UUIDTimeStampedModel):
    class Kind(models.TextChoices):
        ROOM = "room", "Phòng"
        CORRIDOR = "corridor", "Hành lang"
        STAIRS = "stairs", "Cầu thang"
        EXIT = "exit", "Lối thoát"
        OTHER = "other", "Khu vực khác"

    indoor_map = models.ForeignKey(IndoorMap, on_delete=models.CASCADE, related_name="zones")
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.OTHER)
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name="map_zones")
    x = models.PositiveSmallIntegerField()
    y = models.PositiveSmallIntegerField()
    width = models.PositiveSmallIntegerField()
    height = models.PositiveSmallIntegerField()

    def clean(self):
        super().clean()
        if self.indoor_map_id and (
            self.width == 0 or self.height == 0
            or self.x + self.width > self.indoor_map.width
            or self.y + self.height > self.indoor_map.height
        ):
            raise ValidationError("Vùng phải nằm trong kích thước sơ đồ và có chiều rộng/cao lớn hơn 0.")
        if self.room_id and self.indoor_map_id and (
            self.room.building_id != self.indoor_map.building_id or self.room.floor != self.indoor_map.floor
        ):
            raise ValidationError("Phòng phải thuộc đúng tòa nhà và tầng của sơ đồ.")

    def __str__(self):
        return self.name


class ExitPoint(UUIDTimeStampedModel):
    indoor_map = models.ForeignKey(IndoorMap, on_delete=models.CASCADE, related_name="exit_points")
    node = models.OneToOneField(MapNode, on_delete=models.CASCADE, related_name="exit_point")
    name = models.CharField(max_length=100)

    def clean(self):
        super().clean()
        if self.node_id and self.indoor_map_id and self.node.indoor_map_id != self.indoor_map_id:
            raise ValidationError("Lối thoát phải thuộc cùng sơ đồ.")
        if self.node_id and self.node.kind != MapNode.Kind.EXIT:
            raise ValidationError("Điểm được chọn phải có loại lối thoát.")

    def __str__(self):
        return self.name


class SafetyDevice(UUIDTimeStampedModel):
    class Kind(models.TextChoices):
        EXTINGUISHER = "extinguisher", "Bình chữa cháy"
        ALARM = "alarm", "Chuông báo cháy"
        HOSE = "hose", "Vòi chữa cháy"
        LIGHT = "light", "Đèn thoát hiểm"

    indoor_map = models.ForeignKey(IndoorMap, on_delete=models.CASCADE, related_name="safety_devices")
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    x = models.PositiveSmallIntegerField()
    y = models.PositiveSmallIntegerField()

    def clean(self):
        super().clean()
        if self.indoor_map_id and (self.x > self.indoor_map.width or self.y > self.indoor_map.height):
            raise ValidationError("Thiết bị phải nằm trong kích thước sơ đồ.")

    def __str__(self):
        return self.name


class Camera(UUIDTimeStampedModel):
    indoor_map = models.ForeignKey(IndoorMap, on_delete=models.CASCADE, related_name="cameras")
    zone = models.ForeignKey(MapZone, on_delete=models.SET_NULL, null=True, blank=True, related_name="cameras")
    name = models.CharField(max_length=100)
    source = models.CharField(max_length=250, blank=True, help_text="Ví dụ: webcam 0 hoặc RTSP URL; không lưu mật khẩu trong URL.")
    is_active = models.BooleanField(default=True)

    def clean(self):
        super().clean()
        if self.zone_id and self.indoor_map_id and self.zone.indoor_map_id != self.indoor_map_id:
            raise ValidationError("Vùng giám sát phải thuộc cùng sơ đồ với camera.")

    def __str__(self):
        return self.name


class HazardZone(UUIDTimeStampedModel):
    indoor_map = models.ForeignKey(IndoorMap, on_delete=models.CASCADE, related_name="hazards")
    zone = models.ForeignKey(MapZone, on_delete=models.PROTECT, related_name="hazards")
    camera = models.ForeignKey(Camera, on_delete=models.SET_NULL, null=True, blank=True, related_name="hazards")
    is_active = models.BooleanField(default=True)
    is_simulation = models.BooleanField(default=False)
    note = models.CharField(max_length=250, blank=True)

    def clean(self):
        super().clean()
        if self.zone_id and self.indoor_map_id and self.zone.indoor_map_id != self.indoor_map_id:
            raise ValidationError("Vùng nguy hiểm phải thuộc cùng sơ đồ.")
        if self.camera_id and self.indoor_map_id and self.camera.indoor_map_id != self.indoor_map_id:
            raise ValidationError("Camera phải thuộc cùng sơ đồ.")

    def __str__(self):
        return f"{self.zone} - {'đang nguy hiểm' if self.is_active else 'đã xử lý'}"


class AlertEvent(UUIDTimeStampedModel):
    class Status(models.TextChoices):
        NEW = "new", "Mới"
        ACKNOWLEDGED = "acknowledged", "Đã xác nhận"
        RESOLVED = "resolved", "Đã xử lý"

    camera = models.ForeignKey(Camera, on_delete=models.PROTECT, related_name="alerts")
    hazard = models.ForeignKey(HazardZone, on_delete=models.SET_NULL, null=True, blank=True, related_name="alerts")
    label = models.CharField(max_length=30)
    confidence = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    image_url = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NEW)

    def clean(self):
        super().clean()
        if self.hazard_id and self.camera_id and self.hazard.indoor_map_id != self.camera.indoor_map_id:
            raise ValidationError("Cảnh báo và vùng nguy hiểm phải cùng sơ đồ.")

    def __str__(self):
        return f"{self.camera} - {self.label} - {self.created_at:%d/%m/%Y %H:%M}"


class RoomHandover(UUIDTimeStampedModel):
    """Biên bản bàn giao phòng khi khách nhận phòng / trả phòng."""

    class Kind(models.TextChoices):
        CHECK_IN = "check_in", "Nhận phòng"
        CHECK_OUT = "check_out", "Trả phòng"

    class Condition(models.TextChoices):
        GOOD = "good", "Tốt"
        WORN = "worn", "Hao mòn bình thường"
        DAMAGED = "damaged", "Hư hỏng"
        MISSING = "missing", "Mất / thiếu"

    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="handovers", verbose_name="hợp đồng")
    kind = models.CharField("loại", max_length=20, choices=Kind.choices)
    handover_date = models.DateField("ngày bàn giao")
    electricity_reading = models.DecimalField("chỉ số điện", max_digits=14, decimal_places=2, null=True, blank=True)
    water_reading = models.DecimalField("chỉ số nước", max_digits=14, decimal_places=2, null=True, blank=True)
    key_count = models.PositiveSmallIntegerField("số chìa khóa / thẻ", null=True, blank=True)
    items = models.JSONField("tài sản trong phòng", default=list, blank=True)
    photos = models.JSONField("ảnh hiện trạng", default=list, blank=True)
    notes = models.TextField("ghi chú", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="người lập"
    )

    class Meta:
        ordering = ("contract", "kind")
        constraints = [models.UniqueConstraint(fields=("contract", "kind"), name="unique_handover_per_contract_kind")]
        verbose_name = "biên bản bàn giao"
        verbose_name_plural = "biên bản bàn giao"

    def __str__(self):
        return f"{self.contract.code} - {self.get_kind_display()}"

    @property
    def problem_items(self):
        bad = {self.Condition.DAMAGED, self.Condition.MISSING}
        return [item for item in self.items if item.get("condition") in bad]

    @property
    def kind_slug(self):
        return "nhan-phong" if self.kind == self.Kind.CHECK_IN else "tra-phong"

    @property
    def labeled_items(self):
        labels = dict(self.Condition.choices)
        return [{**item, "label": labels.get(item.get("condition"), "")} for item in self.items]


class ViewingRequest(UUIDTimeStampedModel):
    """Khách vãng lai đặt lịch xem phòng từ trang công khai."""

    class Status(models.TextChoices):
        NEW = "new", "Mới"
        CONTACTED = "contacted", "Đã liên hệ"
        SCHEDULED = "scheduled", "Đã hẹn xem"
        VIEWED = "viewed", "Đã xem phòng"
        RENTED = "rented", "Đã thuê"
        CANCELLED = "cancelled", "Không thuê / hủy"

    class TimeSlot(models.TextChoices):
        MORNING = "morning", "Buổi sáng (8h–11h)"
        AFTERNOON = "afternoon", "Buổi chiều (13h–17h)"
        EVENING = "evening", "Buổi tối (18h–20h)"
        CUSTOM = "custom", "Giờ cụ thể"

    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="viewing_requests", verbose_name="phòng")
    full_name = models.CharField("họ tên", max_length=120)
    phone = models.CharField("số điện thoại", max_length=20)
    email = models.EmailField("email", blank=True)
    preferred_date = models.DateField("ngày muốn xem")
    time_slot = models.CharField("khung giờ", max_length=20, choices=TimeSlot.choices, default=TimeSlot.MORNING)
    preferred_time = models.TimeField("giờ cụ thể", null=True, blank=True)
    occupants = models.PositiveSmallIntegerField("số người ở", default=1)
    message = models.TextField("lời nhắn", blank=True)
    status = models.CharField("trạng thái", max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    manager_note = models.TextField("ghi chú nội bộ", blank=True)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="người xử lý"
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "lịch xem phòng"
        verbose_name_plural = "lịch xem phòng"

    @property
    def when_display(self):
        """Khung giờ khách chọn, hoặc giờ cụ thể dạng 24h (VD: lúc 09:30)."""
        if self.time_slot == self.TimeSlot.CUSTOM and self.preferred_time:
            return f"lúc {self.preferred_time:%H:%M}"
        return self.get_time_slot_display()

    def __str__(self):
        return f"{self.full_name} - {self.room}"


class Expense(UUIDTimeStampedModel):
    """Khoản chi vận hành của tòa nhà (để tính lãi/lỗ)."""

    class Category(models.TextChoices):
        REPAIR = "repair", "Sửa chữa, bảo trì"
        UTILITY = "utility", "Điện nước tổng"
        INTERNET = "internet", "Internet, truyền hình"
        CLEANING = "cleaning", "Vệ sinh, rác"
        SALARY = "salary", "Lương nhân viên"
        PURCHASE = "purchase", "Mua sắm thiết bị"
        TAX = "tax", "Thuế, phí"
        OTHER = "other", "Khác"

    building = models.ForeignKey(Building, on_delete=models.PROTECT, related_name="expenses", verbose_name="tòa nhà")
    room = models.ForeignKey(
        Room, on_delete=models.SET_NULL, null=True, blank=True, related_name="expenses", verbose_name="phòng (nếu có)"
    )
    category = models.CharField("loại chi phí", max_length=20, choices=Category.choices, default=Category.OTHER, db_index=True)
    amount = models.DecimalField("số tiền", max_digits=14, decimal_places=2)
    spent_on = models.DateField("ngày chi", db_index=True)
    description = models.CharField("nội dung", max_length=255)
    payee = models.CharField("chi cho (người/đơn vị)", max_length=150, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="người ghi"
    )

    class Meta:
        ordering = ("-spent_on", "-created_at")
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="expense_amount_positive")]
        verbose_name = "chi phí"
        verbose_name_plural = "chi phí"

    def __str__(self):
        return f"{self.description} - {self.amount}"
