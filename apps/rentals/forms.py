import json
from datetime import date
from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from .models import (
    Building,
    Contract,
    ContractMember,
    ContractService,
    Incident,
    Invoice,
    InvoiceItem,
    MeterReading,
    Payment,
    Room,
    Service,
    Tenant,
)
from .permissions import (
    get_accessible_buildings,
    get_accessible_contracts,
    get_accessible_invoices,
    get_accessible_rooms,
    get_accessible_services,
    get_accessible_tenants,
    get_assignable_staff,
    get_default_owner_for_operator,
    get_owner_ids_for_user,
    is_admin,
    is_owner,
    is_staff_role,
)
from .services import get_previous_meter_reading_value, period_bounds

User = get_user_model()


class StyledModelForm(forms.ModelForm):
    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")


class BuildingForm(StyledModelForm):
    class Meta:
        model = Building
        fields = ("name", "address", "owner", "staff", "description", "cleaning_days", "is_active")

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["staff"].required = False
        self.fields["staff"].queryset = User.objects.filter(role="staff", is_active=True)
        if user is not None:
            if is_admin(user):
                self.fields["owner"].queryset = User.objects.filter(
                    Q(role__in=["owner", "admin"]) | Q(is_superuser=True)
                ).distinct()
                self.fields["staff"].queryset = User.objects.filter(role="staff", is_active=True)
            elif is_owner(user):
                self.fields["owner"].queryset = User.objects.filter(pk=user.pk)
                self.fields["owner"].initial = user.pk
                self.fields["owner"].required = False
                self.fields["staff"].queryset = User.objects.filter(
                    role="staff", is_active=True
                ).filter(Q(managed_owner=user) | Q(assigned_buildings__owner=user)).distinct()
            elif is_staff_role(user):
                owner_ids = get_owner_ids_for_user(user)
                self.fields["owner"].queryset = User.objects.filter(pk__in=owner_ids)
                self.fields["owner"].required = False
                self.fields["staff"].queryset = get_assignable_staff(user).filter(role="staff")

    def clean_owner(self):
        owner = self.cleaned_data.get("owner")
        if self.user is not None:
            if is_owner(self.user):
                return self.user
            if is_staff_role(self.user):
                if self.instance and self.instance.pk and self.instance.owner_id:
                    return self.instance.owner
                default_owner = get_default_owner_for_operator(self.user)
                if owner is None and default_owner is not None:
                    return default_owner
        if owner is None:
            raise forms.ValidationError("Vui lòng chọn chủ sở hữu tòa nhà.")
        return owner


class RoomForm(StyledModelForm):
    class Meta:
        model = Room
        fields = (
            "building",
            "number",
            "floor",
            "area",
            "monthly_rent",
            "deposit_amount",
            "max_occupants",
            "status",
            "amenities",
            "description",
        )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        if user is not None:
            self.fields["building"].queryset = get_accessible_buildings(user)


class TenantForm(StyledModelForm):
    identity_front = forms.FileField(label="Mặt trước CCCD", required=False,
                                    widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
    identity_back = forms.FileField(label="Mặt sau CCCD", required=False,
                                   widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
    remove_identity_front = forms.BooleanField(label="Xóa ảnh mặt trước", required=False)
    remove_identity_back = forms.BooleanField(label="Xóa ảnh mặt sau", required=False)

    class Meta:
        model = Tenant
        fields = (
            "full_name",
            "phone",
            "email",
            "date_of_birth",
            "gender",
            "identity_number",
            "identity_issued_date",
            "permanent_address",
            "occupation",
            "emergency_contact",
            "user",
            "is_active",
        )
        widgets = {
            "date_of_birth": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "identity_issued_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "permanent_address": forms.TextInput(attrs={"placeholder": "Nhập quê quán"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["permanent_address"].label = "Quê quán / địa chỉ thường trú"
        for name, placeholder in {"full_name": "Nhập họ tên", "phone": "Nhập số điện thoại",
                                  "email": "Nhập email", "identity_number": "Nhập CCCD",
                                  "occupation": "Nhập nghề nghiệp"}.items():
            self.fields[name].widget.attrs["placeholder"] = placeholder
        self.fields["user"].required = False
        self.fields["user"].label = "Tài khoản khách thuê liên kết"
        linked_filter = Q(tenant_profile__isnull=True)
        if self.instance and self.instance.pk and self.instance.user_id:
            linked_filter |= Q(pk=self.instance.user_id)
        self.fields["user"].queryset = User.objects.filter(role="tenant").filter(linked_filter)

    def clean_identity_number(self):
        return self.cleaned_data.get("identity_number") or None

    def clean(self):
        cleaned = super().clean()
        from .chat_media import prepare_chat_images

        self.prepared_identity_images = {}
        for side in ("front", "back"):
            field = f"identity_{side}"
            image = cleaned.get(field)
            if image:
                if cleaned.get(f"remove_identity_{side}"):
                    self.add_error(field, "Chọn tải ảnh mới hoặc xóa ảnh cũ, không chọn cả hai.")
                    continue
                if image.size > 5 * 1024 * 1024:
                    self.add_error(field, "Mỗi ảnh CCCD tối đa 5 MB.")
                    continue
                try:
                    self.prepared_identity_images[side] = prepare_chat_images([image])[0]
                except forms.ValidationError as exc:
                    self.add_error(field, exc)
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        if obj.owner_id is None and self.user is not None:
            default_owner = get_default_owner_for_operator(self.user)
            if default_owner is not None and not is_admin(self.user):
                obj.owner = default_owner
        if commit:
            obj.save()
            self.save_m2m()
        return obj


class TenantUserLinkForm(forms.ModelForm):
    class Meta:
        model = Tenant
        fields = ("user",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].required = False
        self.fields["user"].label = "Tài khoản tenant"
        self.fields["user"].widget.attrs.setdefault("class", "form-control")
        linked_filter = Q(tenant_profile__isnull=True)
        if self.instance and self.instance.pk and self.instance.user_id:
            linked_filter |= Q(pk=self.instance.user_id)
        self.fields["user"].queryset = User.objects.filter(role="tenant").filter(linked_filter)


DEFAULT_CONTRACT_TERMS = """ĐIỀU KHOẢN HỢP ĐỒNG THUÊ PHÒNG

1. BÊN CHO THUÊ (Chủ nhà):
- Cung cấp phòng ở đầy đủ tiện nghi theo thỏa thuận
- Đảm bảo an ninh, an toàn cho khách thuê
- Bảo trì, sửa chữa các hư hỏng do hao mòn tự nhiên

2. BÊN THUÊ (Khách thuê):
- Thanh toán đúng hạn tiền thuê và các chi phí khác
- Sử dụng phòng đúng mục đích, giữ gìn vệ sinh
- Không được cải tạo, sửa chữa phòng mà không có sự đồng ý
- Báo cáo kịp thời các hư hỏng, sự cố

3. ĐIỀU KHOẢN CHUNG:
- Thời hạn hợp đồng: Từ ngày bắt đầu đến ngày kết thúc
- Tiền cọc: Được hoàn trả khi kết thúc hợp đồng (trừ các khoản phát sinh)
- Thanh toán: Hàng tháng vào ngày quy định
- Điện, nước: Tính theo chỉ số đồng hồ và giá quy định
- Phí dịch vụ: Theo thỏa thuận riêng

4. CHẤM DỨT HỢP ĐỒNG:
- Bên thuê có thể chấm dứt hợp đồng trước thời hạn với thông báo trước 30 ngày
- Bên cho thuê có thể chấm dứt hợp đồng nếu vi phạm nghiêm trọng
- Hoàn trả tiền cọc sau khi kiểm tra tình trạng phòng

5. ĐIỀU KHOẢN KHÁC:
- Hai bên cam kết thực hiện đúng các điều khoản đã thỏa thuận
- Mọi tranh chấp sẽ được giải quyết thông qua thương lượng
- Hợp đồng có hiệu lực kể từ ngày ký"""


DATE_INPUT_FORMATS = ["%d/%m/%Y", "%Y-%m-%d"]


def _vn_date_widget():
    return forms.DateInput(
        format="%d/%m/%Y",
        attrs={"placeholder": "dd/mm/yyyy", "inputmode": "numeric", "maxlength": "10", "autocomplete": "off"},
    )


class ContractForm(StyledModelForm):
    """Form thêm/sửa hợp đồng, bố cục theo form "Tạo hợp đồng mới" của QL_PhongTro."""

    members = forms.ModelMultipleChoiceField(
        label="Khách thuê",
        queryset=Tenant.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    members_submitted = forms.CharField(required=False, widget=forms.HiddenInput)
    services_payload = forms.CharField(required=False, widget=forms.HiddenInput)
    electricity_price = forms.DecimalField(
        label="Giá điện (VNĐ/kWh)", max_digits=14, decimal_places=2, min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"step": "100"}),
    )
    water_price = forms.DecimalField(
        label="Giá nước (VNĐ/m³)", max_digits=14, decimal_places=2, min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"step": "100"}),
    )

    class Meta:
        model = Contract
        fields = (
            "code",
            "room",
            "representative",
            "start_date",
            "end_date",
            "monthly_rent",
            "deposit_amount",
            "billing_day",
            "due_day",
            "status",
            "initial_electricity",
            "initial_water",
            "terms",
            "notes",
        )
        widgets = {
            "start_date": _vn_date_widget(),
            "end_date": _vn_date_widget(),
            "terms": forms.Textarea(attrs={"rows": 12, "class": "form-control contract-terms-input"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["code"].required = False
        self.fields["code"].help_text = "Để trống để hệ thống tự cấp mã (HD001, HD002…)."
        if self.instance._state.adding and not self.initial.get("code"):
            self.initial["code"] = Contract.next_code()
        self.fields["terms"].required = True
        self.fields["terms"].error_messages["required"] = "Điều khoản là bắt buộc."
        if not self.initial.get("terms"):
            self.initial["terms"] = DEFAULT_CONTRACT_TERMS
        self.fields["status"].required = False
        self.fields["status"].choices = [(Contract.Status.DRAFT, "Bản nháp")]
        self.fields["status"].initial = Contract.Status.DRAFT
        for name in ("start_date", "end_date"):
            self.fields[name].input_formats = DATE_INPUT_FORMATS
        if user is not None:
            self.fields["room"].queryset = get_accessible_rooms(user)
            tenants_qs = get_accessible_tenants(user)
            if self.instance and self.instance.pk and self.instance.representative_id:
                tenants_qs = Tenant.objects.filter(
                    Q(pk__in=tenants_qs.values("pk")) | Q(pk=self.instance.representative_id)
                )
            else:
                tenants_qs = tenants_qs.filter(is_active=True)
            self.fields["representative"].queryset = tenants_qs
        self.fields["members"].queryset = self.fields["representative"].queryset.order_by("full_name")
        self.fields["members"].label_from_instance = lambda t: f"{t.full_name} • {t.phone}" if t.phone else t.full_name
        self.fields["representative"].label_from_instance = lambda t: t.full_name
        services_qs = get_accessible_services(user) if user is not None else Service.objects.all()
        self.service_catalog = [
            {"id": str(srv.id), "name": srv.name, "unit": srv.unit, "unit_label": srv.get_unit_display(),
             "price": float(srv.unit_price)}
            for srv in services_qs.filter(is_active=True).exclude(unit__in=METERED_UNITS).order_by("name")
        ]
        self._init_meter_prices(user)
        self.initial_services = []
        if self.instance.pk and not self.instance._state.adding:
            member_ids = [str(pk) for pk in self.instance.members.values_list("tenant_id", flat=True)]
            if self.instance.representative_id:
                member_ids.append(str(self.instance.representative_id))
            self.initial.setdefault("members", member_ids)
            self.initial_services = [
                {"service_id": str(cs.service_id), "unit_price": float(cs.unit_price), "quantity": float(cs.quantity)}
                for cs in self.instance.contract_services.exclude(service__unit__in=METERED_UNITS)
            ]

    METER_PRICE_FIELDS = (
        ("electricity_price", Service.Unit.KWH),
        ("water_price", Service.Unit.CUBIC_METER),
    )

    def _init_meter_prices(self, user):
        """Giá điện/nước mặc định lấy từ danh mục (hoặc giá riêng đã lưu của hợp đồng), vẫn sửa được."""
        from .invoice_builder import contract_meter_price

        owner_id = user.pk if user is not None and is_owner(user) else None
        contract = None if self.instance._state.adding else self.instance
        for name, unit in self.METER_PRICE_FIELDS:
            srv, price, _own = contract_meter_price(contract, unit, owner_id)
            if price is not None:
                self.initial.setdefault(name, int(price) if price == price.to_integral_value() else price)
            elif not srv:
                self.fields[name].required = False

    def _save_meter_prices(self, contract):
        """Giá khác danh mục thì lưu làm giá riêng của hợp đồng; bằng giá danh mục thì theo danh mục."""
        from .invoice_builder import _default_service

        owner_id = contract.room.building.owner_id
        for name, unit in self.METER_PRICE_FIELDS:
            price = self.cleaned_data.get(name)
            if price is None:
                continue
            default = _default_service(owner_id, unit)
            own = contract.contract_services.filter(service__unit=unit)
            if default and price == default.unit_price:
                own.delete()
                continue
            service = (own.first().service if own.exists() else default)
            if service is None:
                continue
            own.exclude(service=service).delete()
            ContractService.objects.update_or_create(
                contract=contract, service=service,
                defaults={"unit_price": price, "quantity": Decimal("1"), "is_active": True},
            )

    def room_options(self):
        """Phòng kèm dữ liệu để form tự điền giá thuê, tiền cọc và phí máy lạnh."""
        from .services import AIR_CONDITIONER_AMENITY

        rooms = (
            self.fields["room"].queryset.select_related("building").prefetch_related("amenities")
            .order_by("building__name", "number")
        )
        selected = str(self["room"].value() or "")
        return [
            {
                "id": str(room.id), "selected": str(room.id) == selected,
                "label": f"{room.number} • {room.building.name}",
                "area": f"{room.area:g}" if room.area else "", "rent": int(room.monthly_rent),
                "deposit": int(room.deposit_amount), "status": room.status, "status_label": room.get_status_display(),
                "has_ac": any(a.name == AIR_CONDITIONER_AMENITY for a in room.amenities.all()),
            }
            for room in rooms
        ]

    def clean_services_payload(self):
        raw = self.cleaned_data.get("services_payload")
        if raw in (None, ""):
            return None
        try:
            items = json.loads(raw)
        except (TypeError, ValueError):
            raise forms.ValidationError("Dữ liệu phí dịch vụ không hợp lệ.") from None
        if not isinstance(items, list) or len(items) > 30:
            raise forms.ValidationError("Dữ liệu phí dịch vụ không hợp lệ.")
        allowed = {item["id"] for item in self.service_catalog}
        services = {str(srv.id): srv for srv in Service.objects.filter(pk__in=allowed)}
        result = {}
        for item in items:
            if not isinstance(item, dict) or str(item.get("service_id")) not in services:
                raise forms.ValidationError("Phí dịch vụ không có trong danh mục.")
            try:
                price = Decimal(str(item.get("unit_price", 0)))
                quantity = Decimal(str(item.get("quantity", 1)))
            except (ArithmeticError, ValueError):
                raise forms.ValidationError("Đơn giá hoặc số lượng dịch vụ không hợp lệ.") from None
            if not price.is_finite() or price < 0 or not quantity.is_finite() or quantity <= 0:
                raise forms.ValidationError("Đơn giá không được âm và số lượng phải lớn hơn 0.")
            result[str(item["service_id"])] = (services[str(item["service_id"])], price, quantity)
        return list(result.values())

    def posted_services(self):
        """Danh sách phí dịch vụ đang hiển thị (giữ lại số đã nhập khi form báo lỗi)."""
        if self.is_bound:
            try:
                items = json.loads(self.data.get("services_payload") or "null")
            except ValueError:
                items = None
            if isinstance(items, list):
                return items
        return self.initial_services

    def clean_code(self):
        code = (self.cleaned_data.get("code") or "").strip().upper()
        return code or Contract.next_code()

    def clean_status(self):
        return Contract.Status.DRAFT

    def _selected_members(self):
        members = list(self.cleaned_data.get("members") or [])
        representative = self.cleaned_data.get("representative")
        if representative and representative not in members:
            members.append(representative)
        return members

    def clean(self):
        if self.instance and self.instance.pk:
            db_status = (
                Contract.objects.filter(pk=self.instance.pk)
                .values_list("status", flat=True)
                .first()
            )
            if db_status and db_status != Contract.Status.DRAFT:
                raise forms.ValidationError(
                    "Chỉ có thể chỉnh sửa hợp đồng khi đang ở trạng thái Bản nháp."
                )
        cleaned = super().clean()
        room, start, end = cleaned.get("room"), cleaned.get("start_date"), cleaned.get("end_date")
        if room and start and end and start <= end:
            probe = Contract(pk=self.instance.pk, room=room, start_date=start, end_date=end)
            message = probe.room_conflict_message()
            if message:
                self.add_error("start_date", message)
        return cleaned

    def _save_m2m(self):
        super()._save_m2m()
        contract = self.instance
        if self.cleaned_data.get("members_submitted"):
            wanted = {t.pk for t in self._selected_members()} - {contract.representative_id}
            contract.members.exclude(tenant_id__in=wanted).delete()
            existing = set(contract.members.values_list("tenant_id", flat=True))
            ContractMember.objects.bulk_create([
                ContractMember(contract=contract, tenant_id=pk, joined_date=contract.start_date)
                for pk in wanted - existing
            ])
        self._save_meter_prices(contract)
        services = self.cleaned_data.get("services_payload")
        if services is not None:
            keep = []
            for service, price, quantity in services:
                ContractService.objects.update_or_create(
                    contract=contract, service=service,
                    defaults={"unit_price": price, "quantity": quantity, "is_active": True},
                )
                keep.append(service.pk)
            contract.contract_services.exclude(service_id__in=keep).exclude(service__unit__in=METERED_UNITS).delete()

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.status = Contract.Status.DRAFT
        if commit:
            obj.save()
            self.save_m2m()
            if obj.representative_id and obj.room_id:
                rep = obj.representative
                if rep.owner_id is None:
                    rep.owner_id = obj.room.building.owner_id
                    rep.save(update_fields=["owner", "updated_at"])
        return obj


class ContractRenewForm(forms.Form):
    new_end_date = forms.DateField(
        label="Ngày kết thúc mới",
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    new_monthly_rent = forms.DecimalField(
        label="Giá thuê mới (để trống nếu giữ nguyên)",
        max_digits=14,
        decimal_places=2,
        required=False,
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "Giữ nguyên giá hiện tại"}),
    )
    notes = forms.CharField(
        label="Ghi chú gia hạn",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Ghi chú thêm..."}),
    )


class ContractTerminateForm(forms.Form):
    move_out_date = forms.DateField(
        label="Ngày trả phòng thực tế",
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    electricity_end = forms.DecimalField(
        label="Chỉ số điện chốt (kWh)",
        max_digits=14,
        decimal_places=2,
        required=False,
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "1", "placeholder": "Để trống nếu chưa chốt"}),
    )
    water_end = forms.DecimalField(
        label="Chỉ số nước chốt (m³)",
        max_digits=14,
        decimal_places=2,
        required=False,
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "1", "placeholder": "Để trống nếu chưa chốt"}),
    )
    settle = forms.BooleanField(
        label="Lập hóa đơn tất toán (tiền phòng tính theo số ngày ở trong tháng trả phòng)",
        required=False,
        initial=True,
    )
    due_date = forms.DateField(
        label="Hạn thanh toán hóa đơn tất toán",
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    reason = forms.CharField(
        label="Lý do / ghi chú",
        required=False,
        max_length=500,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Ví dụ: khách chuyển công tác"}),
    )


class ContractMemberForm(StyledModelForm):
    class Meta:
        model = ContractMember
        fields = ("tenant", "joined_date", "left_date")
        widgets = {
            "joined_date": forms.DateInput(attrs={"type": "date"}),
            "left_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, user=None, contract=None, **kwargs):
        self.contract = contract
        super().__init__(*args, user=user, **kwargs)
        tenants_qs = get_accessible_tenants(user).filter(is_active=True) if user else Tenant.objects.filter(is_active=True)
        if contract is not None:
            existing_member_ids = contract.members.values_list("tenant_id", flat=True)
            tenants_qs = tenants_qs.exclude(pk=contract.representative_id).exclude(pk__in=existing_member_ids)
        self.fields["tenant"].queryset = tenants_qs


class ServiceForm(StyledModelForm):
    class Meta:
        model = Service
        fields = ("name", "unit", "unit_price", "is_metered", "is_active")

    def clean(self):
        cleaned = super().clean()
        unit = cleaned.get("unit")
        if unit in {Service.Unit.KWH, Service.Unit.CUBIC_METER}:
            cleaned["is_metered"] = True
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        if obj.owner_id is None and self.user is not None and not is_admin(self.user):
            obj.owner = get_default_owner_for_operator(self.user)
        if commit:
            obj.save()
        return obj


METERED_UNITS = (Service.Unit.KWH, Service.Unit.CUBIC_METER)


class ContractServiceForm(StyledModelForm):
    unit_price = forms.DecimalField(
        label="Đơn giá áp dụng (để trống sẽ lấy giá mặc định của dịch vụ)",
        max_digits=14,
        decimal_places=2,
        required=False,
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "Theo đơn giá danh mục"}),
    )

    class Meta:
        model = ContractService
        fields = ("service", "unit_price", "quantity", "is_active")

    def __init__(self, *args, user=None, contract=None, **kwargs):
        self.contract = contract
        super().__init__(*args, user=user, **kwargs)
        services_qs = get_accessible_services(user).filter(is_active=True) if user else Service.objects.filter(is_active=True)
        # Điện/nước tính theo chỉ số với đơn giá chung trong danh mục, không gắn riêng từng hợp đồng.
        self.fields["service"].queryset = services_qs.exclude(unit__in=METERED_UNITS)
        self.fields["service"].label_from_instance = (
            lambda s: f"{s.name} ({s.get_unit_display()}) — " + f"{s.unit_price:,.0f}".replace(",", ".") + " đ"
        )
        self.fields["unit_price"].label = "Đơn giá áp dụng"
        self.fields["quantity"].label = "Số lượng"
        self.fields["is_active"].label = "Đang áp dụng"

    def clean_service(self):
        service = self.cleaned_data["service"]
        if service.unit in METERED_UNITS:
            raise forms.ValidationError("Điện, nước tính theo chỉ số đồng hồ với đơn giá chung, không cần gắn vào hợp đồng.")
        return service


class MeterReadingForm(StyledModelForm):
    previous_value = forms.DecimalField(
        label="Chỉ số đầu (để trống sẽ tự lấy chỉ số cuối kỳ trước)",
        max_digits=14,
        decimal_places=2,
        required=False,
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "Tự động lấy từ kỳ trước"}),
    )

    class Meta:
        model = MeterReading
        fields = ("room", "contract", "meter_type", "period", "previous_value", "current_value")
        widgets = {"period": forms.DateInput(attrs={"type": "date"})}
        help_texts = {"contract": "Để trống để hệ thống tự chọn. Chỉ cần chọn khi trong tháng phòng có 2 khách (đổi khách giữa tháng)."}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        contracts = Contract.objects.exclude(status__in=(Contract.Status.DRAFT, Contract.Status.CANCELLED))
        if user is not None:
            self.fields["room"].queryset = get_accessible_rooms(user)
            contracts = get_accessible_contracts(user).filter(pk__in=contracts.values("pk"))
        self.fields["contract"].queryset = contracts.select_related("room", "representative").order_by("code")
        self.fields["contract"].required = False
        self.fields["contract"].label_from_instance = (
            lambda c: f"{c.code} • Phòng {c.room.number} — {c.representative.full_name}"
        )

    def clean(self):
        cleaned = super().clean()
        room = cleaned.get("room")
        contract = cleaned.get("contract")
        meter_type = cleaned.get("meter_type")
        period = cleaned.get("period")
        prev_val = cleaned.get("previous_value")
        curr_val = cleaned.get("current_value")

        if room and period:
            if contract and contract.room_id != room.pk:
                self.add_error("contract", "Hợp đồng không thuộc phòng đã chọn.")
                return cleaned
            if not contract:
                period_start, period_end = period_bounds(period)
                candidates = [
                    c for c in room.contracts.exclude(status__in=(Contract.Status.DRAFT, Contract.Status.CANCELLED))
                    if c.start_date <= period_end and c.effective_end_date >= period_start
                ]
                if len(candidates) > 1:
                    codes = ", ".join(c.code for c in candidates)
                    self.add_error("contract", f"Tháng này phòng có {len(candidates)} hợp đồng ({codes}). Hãy chọn hợp đồng.")
                    return cleaned
                contract = candidates[0] if candidates else None
                cleaned["contract"] = contract
                self.instance.contract = contract

        if room and meter_type and period:
            if contract:
                dup_qs = MeterReading.objects.filter(contract=contract, meter_type=meter_type, period=period)
            else:
                dup_qs = MeterReading.objects.filter(room=room, contract__isnull=True, meter_type=meter_type, period=period)
            if self.instance and self.instance.pk:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise forms.ValidationError("Đã tồn tại bản ghi chỉ số cho phòng, loại đồng hồ và kỳ này.")

            if prev_val is None:
                prev_val = get_previous_meter_reading_value(room, meter_type, period, contract)
                cleaned["previous_value"] = prev_val
                self.instance.previous_value = prev_val

        if prev_val is not None and curr_val is not None:
            if curr_val < prev_val:
                self.add_error("current_value", "Chỉ số cuối không được nhỏ hơn chỉ số đầu.")

        return cleaned


class InvoiceCreateForm(forms.Form):
    code = forms.CharField(
        label="Mã hóa đơn",
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Để trống để tự sinh"}),
    )
    contract = forms.ModelChoiceField(
        label="Hợp đồng",
        queryset=Contract.objects.none(),
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    period = forms.DateField(
        label="Kỳ hóa đơn (tháng)",
        initial=lambda: date.today().replace(day=1),
        input_formats=["%Y-%m", "%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m", attrs={"class": "form-control", "type": "month"}),
    )
    due_date = forms.DateField(
        label="Hạn thanh toán",
        initial=lambda: date.today().replace(day=10),
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    surcharge = forms.DecimalField(
        label="Phụ thu",
        max_digits=14,
        decimal_places=2,
        required=False,
        initial=Decimal("0"),
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    surcharge_description = forms.CharField(
        label="Nội dung phụ thu",
        max_length=255,
        required=False,
        initial="Phụ thu",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    discount = forms.DecimalField(
        label="Giảm trừ",
        max_digits=14,
        decimal_places=2,
        required=False,
        initial=Decimal("0"),
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    status = forms.ChoiceField(
        label="Trạng thái khi tạo",
        choices=[
            (Invoice.Status.DRAFT, "Bản nháp (kiểm tra trước khi phát hành)"),
            (Invoice.Status.ISSUED, "Phát hành ngay"),
        ],
        initial=Invoice.Status.DRAFT,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    notes = forms.CharField(
        label="Ghi chú",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )

    paid_amount = forms.DecimalField(
        label="Đã thanh toán",
        max_digits=14,
        decimal_places=2,
        required=False,
        initial=Decimal("0"),
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    payment_method = forms.ChoiceField(
        label="Hình thức thanh toán",
        choices=Payment.Method.choices,
        required=False,
        initial=Payment.Method.CASH,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    lines_payload = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound and not self.initial.get("code"):
            self.initial["code"] = Invoice.next_code()
        if user is not None:
            self.fields["contract"].queryset = (
                get_accessible_contracts(user)
                .filter(status=Contract.Status.ACTIVE)
                .select_related("room__building", "representative")
                .order_by("code")
            )
            self.fields["contract"].label_from_instance = (
                lambda c: f"{c.code} • Phòng {c.room.number} • {c.room.building.name} — {c.representative.full_name}"
            )

    def clean_period(self):
        period = self.cleaned_data["period"]
        return period.replace(day=1)

    def clean_lines_payload(self):
        raw = (self.cleaned_data.get("lines_payload") or "").strip()
        if not raw:
            return None
        try:
            lines = json.loads(raw)
        except json.JSONDecodeError:
            raise forms.ValidationError("Dữ liệu khoản tiền không hợp lệ.") from None
        if not isinstance(lines, list):
            raise forms.ValidationError("Dữ liệu khoản tiền không hợp lệ.")
        return lines


class InvoiceBulkCreateForm(forms.Form):
    building = forms.ModelChoiceField(
        label="Tòa nhà (để trống để lập cho tất cả tòa nhà thuộc phạm vi)",
        queryset=Building.objects.none(),
        required=False,
        empty_label="Tất cả tòa nhà trong phạm vi",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    period = forms.DateField(
        label="Kỳ hóa đơn (ngày 01 của tháng)",
        initial=lambda: date.today().replace(day=1),
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    due_date = forms.DateField(
        label="Hạn thanh toán",
        initial=lambda: date.today().replace(day=10),
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    status = forms.ChoiceField(
        label="Trạng thái hóa đơn",
        choices=[
            (Invoice.Status.DRAFT, "Bản nháp"),
            (Invoice.Status.ISSUED, "Phát hành ngay"),
        ],
        initial=Invoice.Status.DRAFT,
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields["building"].queryset = get_accessible_buildings(user).filter(is_active=True)


class InvoiceDraftUpdateForm(StyledModelForm):
    class Meta:
        model = Invoice
        fields = ("due_date", "discount", "notes")
        widgets = {
            "due_date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def clean(self):
        if self.instance and self.instance.pk:
            db_status = Invoice.objects.filter(pk=self.instance.pk).values_list("status", flat=True).first()
            if db_status and db_status != Invoice.Status.DRAFT:
                raise forms.ValidationError("Chỉ có thể chỉnh sửa hóa đơn khi đang ở trạng thái Bản nháp.")
        return super().clean()


class InvoiceItemForm(StyledModelForm):
    class Meta:
        model = InvoiceItem
        fields = ("service", "description", "quantity", "unit_price")

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["service"].required = False
        if user is not None:
            self.fields["service"].queryset = get_accessible_services(user).filter(is_active=True)


class InvoiceCancelForm(forms.Form):
    reason = forms.CharField(
        label="Lý do hủy hóa đơn",
        required=True,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Nhập lý do hủy..."}),
    )


class PaymentCreateForm(StyledModelForm):
    class Meta:
        model = Payment
        fields = ("invoice", "amount", "paid_at", "method", "reference", "notes")
        widgets = {
            "paid_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, initial_invoice=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["paid_at"].initial = timezone.now().strftime("%Y-%m-%dT%H:%M")
        if user is not None:
            qs = (
                get_accessible_invoices(user)
                .exclude(status__in=[Invoice.Status.DRAFT, Invoice.Status.CANCELLED, Invoice.Status.PAID])
                .select_related("contract__room__building")
            )
            if initial_invoice is not None:
                qs = Invoice.objects.filter(Q(pk__in=qs.values("pk")) | Q(pk=initial_invoice.pk))
                self.fields["invoice"].initial = initial_invoice.pk
                self.fields["amount"].initial = initial_invoice.balance
            self.fields["invoice"].queryset = qs


class IncidentManageForm(StyledModelForm):
    class Meta:
        model = Incident
        fields = ("priority", "status", "assigned_to", "resolution_notes")
        widgets = {
            "resolution_notes": forms.Textarea(attrs={"rows": 3, "placeholder": "Ghi chú quá trình xử lý..."}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["assigned_to"].required = False
        self.fields["assigned_to"].label = "Người xử lý"
        building = self.instance.room.building if (self.instance and self.instance.pk and self.instance.room_id) else None
        if user is not None:
            self.fields["assigned_to"].queryset = get_assignable_staff(user, building=building)


class NotificationCreateForm(forms.Form):
    TARGET_CHOICES = [
        ("tenant", "Một khách thuê"),
        ("room", "Tất cả khách của một phòng"),
        ("building", "Tất cả khách của một tòa nhà"),
    ]

    target_type = forms.ChoiceField(
        label="Đối tượng nhận",
        choices=TARGET_CHOICES,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    tenant = forms.ModelChoiceField(
        label="Khách thuê (nếu gửi cho 1 khách thuê)",
        queryset=Tenant.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    room = forms.ModelChoiceField(
        label="Phòng (nếu gửi cho khách của 1 phòng)",
        queryset=Room.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    building = forms.ModelChoiceField(
        label="Tòa nhà (nếu gửi cho khách của 1 tòa nhà)",
        queryset=Building.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    title = forms.CharField(
        label="Tiêu đề thông báo",
        max_length=200,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    content = forms.CharField(
        label="Nội dung thông báo",
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 4}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields["tenant"].queryset = get_accessible_tenants(user).filter(is_active=True)
            self.fields["room"].queryset = get_accessible_rooms(user).select_related("building")
            self.fields["building"].queryset = get_accessible_buildings(user).filter(is_active=True)


class TenantIncidentForm(StyledModelForm):
    class Meta:
        model = Incident
        fields = ("room", "title", "description", "priority")
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        if tenant:
            self.fields["room"].queryset = Room.objects.filter(
                Q(contracts__representative=tenant) | Q(contracts__members__tenant=tenant),
                contracts__status=Contract.Status.ACTIVE,
            ).distinct()

    def clean_room(self):
        room = self.cleaned_data["room"]
        if self.tenant and not Contract.objects.filter(
            Q(representative=self.tenant) | Q(members__tenant=self.tenant),
            room=room,
            status=Contract.Status.ACTIVE,
        ).exists():
            raise forms.ValidationError("Bạn không có hợp đồng hiệu lực tại phòng này.")
        return room
