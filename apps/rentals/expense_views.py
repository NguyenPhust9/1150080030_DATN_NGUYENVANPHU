"""Quản lý chi phí vận hành và báo cáo thu chi (lợi nhuận) theo tháng, theo tòa nhà."""

from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.db.models.functions import ExtractMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .date_widgets import DATE_FORMATS, VNDateInput, parse_vn_date
from .models import Expense, Payment, Room
from .payment_claims import parse_amount
from .permissions import get_accessible_buildings, require_operator

ZERO = Decimal("0")


class ExpenseForm(forms.ModelForm):
    amount = forms.CharField(label="Số tiền (đ)", widget=forms.TextInput(attrs={"inputmode": "numeric", "data-money": "1", "placeholder": "VD: 350.000"}))
    spent_on = forms.DateField(label="Ngày chi", input_formats=DATE_FORMATS, widget=VNDateInput())

    class Meta:
        model = Expense
        fields = ["building", "room", "category", "amount", "spent_on", "description", "payee"]
        widgets = {
            "description": forms.TextInput(attrs={"placeholder": "VD: Thay bóng đèn hành lang tầng 2"}),
            "payee": forms.TextInput(attrs={"placeholder": "VD: Điện máy Hòa Phát"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        buildings = get_accessible_buildings(user).order_by("name")
        self.fields["building"].queryset = buildings
        self.fields["building"].empty_label = "Chọn tòa nhà"
        self.fields["room"].queryset = Room.objects.filter(building__in=buildings).select_related("building").order_by("building__name", "number")
        self.fields["room"].empty_label = "Chi phí chung của tòa nhà"
        self.fields["room"].label_from_instance = lambda room: f"{room.building.name} · Phòng {room.number}"
        if not self.instance._state.adding:
            self.initial["amount"] = f"{self.instance.amount:,.0f}".replace(",", ".")
        elif not self.is_bound:
            self.initial.setdefault("spent_on", timezone.localdate())
            if buildings.count() == 1:
                self.initial["building"] = buildings.first().pk

    def clean_amount(self):
        value = parse_amount(self.cleaned_data.get("amount"))
        if not value or value <= 0:
            raise forms.ValidationError("Số tiền phải lớn hơn 0.")
        return value

    def clean(self):
        data = super().clean()
        room, building = data.get("room"), data.get("building")
        if room and building and room.building_id != building.pk:
            self.add_error("room", "Phòng không thuộc tòa nhà đã chọn.")
        return data


def accessible_expenses(user):
    return Expense.objects.filter(building__in=get_accessible_buildings(user))


def _year(raw, default):
    try:
        year = int(raw)
    except (TypeError, ValueError):
        return default
    return year if 2000 <= year <= 2100 else default


@login_required
@require_GET
def expense_list(request):
    require_operator(request.user)
    buildings = get_accessible_buildings(request.user).order_by("name")
    objects = accessible_expenses(request.user)
    building_id = request.GET.get("building", "")
    if building_id and buildings.filter(pk=building_id).exists():
        objects = objects.filter(building_id=building_id)
    else:
        building_id = ""
    category = request.GET.get("category", "")
    if category in Expense.Category.values:
        objects = objects.filter(category=category)
    else:
        category = ""
    date_from, date_to = parse_vn_date(request.GET.get("from")), parse_vn_date(request.GET.get("to"))
    if date_from:
        objects = objects.filter(spent_on__gte=date_from)
    if date_to:
        objects = objects.filter(spent_on__lte=date_to)
    q = request.GET.get("q", "").strip()
    if q:
        objects = objects.filter(Q(description__icontains=q) | Q(payee__icontains=q) | Q(room__number__icontains=q))
    total = objects.aggregate(total=Sum("amount"))["total"] or ZERO
    by_category = [
        {"label": Expense.Category(row["category"]).label, "code": row["category"], "total": row["total"]}
        for row in objects.values("category").annotate(total=Sum("amount")).order_by("-total")
    ]
    page = Paginator(objects.select_related("building", "room", "created_by").order_by("-spent_on", "-created_at"), 20).get_page(request.GET.get("page"))
    return render(request, "rentals/expense_list.html", {
        "page_obj": page,
        "objects": page.object_list,
        "total": total,
        "by_category": by_category,
        "buildings": buildings,
        "building_id": building_id,
        "category": category,
        "category_choices": Expense.Category.choices,
        "date_from": request.GET.get("from", "") if date_from else "",
        "date_to": request.GET.get("to", "") if date_to else "",
        "q": q,
    })


def _save_expense(request, instance=None):
    form = ExpenseForm(request.POST or None, instance=instance, user=request.user)
    if request.method == "POST" and form.is_valid():
        expense = form.save(commit=False)
        if instance is None:
            expense.created_by = request.user
        expense.save()
        verb = "Đã cập nhật" if instance else "Đã ghi"
        messages.success(request, f"{verb} khoản chi {expense.description}: {expense.amount:,.0f} đ.".replace(",", "."))
        return redirect("expenses")
    return render(request, "rentals/expense_form.html", {"form": form, "expense": instance})


@login_required
@require_http_methods(["GET", "POST"])
def expense_create(request):
    require_operator(request.user)
    return _save_expense(request)


@login_required
@require_http_methods(["GET", "POST"])
def expense_update(request, expense_id):
    require_operator(request.user)
    return _save_expense(request, get_object_or_404(accessible_expenses(request.user), pk=expense_id))


@login_required
@require_POST
def expense_delete(request, expense_id):
    require_operator(request.user)
    expense = get_object_or_404(accessible_expenses(request.user), pk=expense_id)
    expense.delete()
    messages.success(request, f"Đã xóa khoản chi {expense.description}.")
    return redirect("expenses")


def profit_report(user, year, building=None):
    """Doanh thu (tiền thực thu) - chi phí theo 12 tháng của năm."""
    buildings = get_accessible_buildings(user)
    if building is not None:
        buildings = buildings.filter(pk=building.pk)
    payments = Payment.objects.filter(is_void=False, paid_at__year=year, invoice__contract__room__building__in=buildings)
    expenses = Expense.objects.filter(spent_on__year=year, building__in=buildings)
    revenue_by_month = dict(payments.annotate(m=ExtractMonth("paid_at")).values("m").annotate(t=Sum("amount")).values_list("m", "t"))
    expense_by_month = dict(expenses.annotate(m=ExtractMonth("spent_on")).values("m").annotate(t=Sum("amount")).values_list("m", "t"))
    months = []
    for month in range(1, 13):
        revenue, cost = revenue_by_month.get(month) or ZERO, expense_by_month.get(month) or ZERO
        months.append({"month": month, "revenue": revenue, "expense": cost, "profit": revenue - cost})
    peak = max([max(m["revenue"], m["expense"]) for m in months] + [ZERO]) or Decimal("1")
    for m in months:
        m["revenue_pct"] = round(m["revenue"] / peak * 100, 1)
        m["expense_pct"] = round(m["expense"] / peak * 100, 1)
    revenue_total = sum((m["revenue"] for m in months), ZERO)
    expense_total = sum((m["expense"] for m in months), ZERO)
    categories = [
        {"label": Expense.Category(row["category"]).label, "code": row["category"], "total": row["t"],
         "pct": round(row["t"] / expense_total * 100, 1) if expense_total else 0}
        for row in expenses.values("category").annotate(t=Sum("amount")).order_by("-t")
    ]
    revenue_by_building = dict(payments.values("invoice__contract__room__building").annotate(t=Sum("amount")).values_list("invoice__contract__room__building", "t"))
    expense_by_building = dict(expenses.values("building").annotate(t=Sum("amount")).values_list("building", "t"))
    per_building = []
    for b in buildings.order_by("name"):
        revenue, cost = revenue_by_building.get(b.pk) or ZERO, expense_by_building.get(b.pk) or ZERO
        if revenue or cost:
            per_building.append({"building": b, "revenue": revenue, "expense": cost, "profit": revenue - cost})
    return {
        "months": months,
        "revenue_total": revenue_total,
        "expense_total": expense_total,
        "profit_total": revenue_total - expense_total,
        "margin": round((revenue_total - expense_total) / revenue_total * 100, 1) if revenue_total else None,
        "categories": categories,
        "per_building": per_building,
    }


@login_required
@require_GET
def finance_report(request):
    require_operator(request.user)
    today = timezone.localdate()
    year = _year(request.GET.get("year"), today.year)
    buildings = get_accessible_buildings(request.user).order_by("name")
    building = None
    building_id = request.GET.get("building", "")
    if building_id:
        building = buildings.filter(pk=building_id).first()
        if building is None:
            building_id = ""
    report = profit_report(request.user, year, building)
    return render(request, "rentals/finance_report.html", {
        **report,
        "year": year,
        "years": list(range(today.year + 1, today.year - 5, -1)),
        "buildings": buildings,
        "building": building,
        "building_id": building_id,
        "current_month": today.month if year == today.year else None,
    })
