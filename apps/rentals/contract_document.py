"""Nội dung hợp đồng thuê phòng để tải về (.docx) và in.

Bố cục chuyển từ chức năng "Tải hợp đồng" của QL_PhongTro. Cả file Word và
trang in cùng dựng từ danh sách khối do ``build_contract_blocks`` trả về, nên
hai bản luôn giống nhau.
"""

from io import BytesIO

from django.utils import timezone

from .templatetags.vietnamese import vnd

PLACEHOLDER = "...................."


def _money(value):
    return f"{vnd(value)} đ"


def _date(value):
    return value.strftime("%d/%m/%Y") if value else PLACEHOLDER


def _long_date(value):
    return f"ngày {value.day} tháng {value.month} năm {value.year}"


def _or_blank(value):
    return value or PLACEHOLDER


def build_contract_blocks(contract):
    """Trả về danh sách (loại, nội dung) mô tả toàn bộ văn bản hợp đồng."""
    room = contract.room
    building = room.building
    owner = building.owner
    tenant = contract.representative
    today = timezone.localdate()

    owner_name = (f"{owner.last_name} {owner.first_name}".strip() or owner.username) if owner else PLACEHOLDER
    blocks = [
        ("national", "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"),
        ("motto", "Độc lập - Tự do - Hạnh phúc"),
        ("title", "HỢP ĐỒNG THUÊ PHÒNG TRỌ"),
        ("subtitle", f"(Số: {contract.code}/HĐTN)"),
        ("para", f"Hôm nay, {_long_date(today)};"),
        ("para", f"Tại địa chỉ: {building.name} - {building.address}"),
        ("strong", "Chúng tôi gồm:"),
        ("strong", "1. Đại diện bên cho thuê phòng trọ (Bên A):"),
        ("para", f"Ông/bà: {owner_name}"),
        ("para", f"Số điện thoại liên hệ: {_or_blank(getattr(owner, 'phone', ''))}"),
        ("para", f"Email: {_or_blank(getattr(owner, 'email', ''))}"),
        ("strong", "2. Bên thuê phòng trọ (Bên B):"),
        ("para", f"Ông/bà: {tenant.full_name} - Sinh ngày: {_date(tenant.date_of_birth)}"),
        ("para", f"Nơi đăng ký hộ khẩu thường trú: {_or_blank(tenant.permanent_address)}"),
        (
            "para",
            f"Số CMND (CCCD): {_or_blank(tenant.identity_number)} - Cấp ngày: {_date(tenant.identity_issued_date)}",
        ),
        ("para", f"Số điện thoại liên hệ: {_or_blank(tenant.phone)}"),
    ]

    members = [
        m for m in contract.members.select_related("tenant").order_by("joined_date", "created_at")
        if m.tenant_id != tenant.pk and m.left_date is None
    ]
    if members:
        blocks.append(("strong", "Người ở cùng:"))
        for m in members:
            blocks.append(("bullet", f"{m.tenant.full_name} - CCCD: {_or_blank(m.tenant.identity_number)}"))

    area = f", diện tích {vnd(room.area) if room.area == room.area.to_integral() else str(room.area.normalize()).replace('.', ',')} m²" if room.area else ""
    blocks += [
        ("para", "Sau khi bàn bạc kỹ lưỡng, hai bên cùng thống nhất như sau:"),
        (
            "para",
            f"Bên A đồng ý cho bên B thuê 01 phòng ở: Phòng {room.number}, tầng {room.floor}{area} - "
            f"{building.name}, {building.address}",
        ),
        ("para", f"Giá thuê: {_money(contract.monthly_rent)}/tháng"),
        (
            "para",
            f"Hình thức thanh toán: Hàng tháng - lập hóa đơn ngày {contract.billing_day}, "
            f"hạn thanh toán ngày {contract.due_day}",
        ),
    ]

    services = [cs for cs in contract.contract_services.select_related("service") if cs.is_active]
    for cs in services:
        unit = cs.service.get_unit_display()
        per = "" if cs.service.unit == cs.service.Unit.FIXED else f"/{unit}"
        blocks.append(("para", f"{cs.service.name}: {_money(cs.unit_price)}{per}"))

    blocks += [
        ("para", f"Tiền đặt cọc: {_money(contract.deposit_amount)}"),
        (
            "para",
            f"Hợp đồng có giá trị kể từ {_long_date(contract.start_date)} đến {_long_date(contract.end_date)}.",
        ),
        ("heading", "TRÁCH NHIỆM CỦA CÁC BÊN"),
        ("strong", "* Trách nhiệm của bên A:"),
        ("bullet", "Tạo mọi điều kiện thuận lợi để bên B thực hiện theo hợp đồng."),
        ("bullet", "Cung cấp nguồn điện, nước đầy đủ cho bên B sử dụng."),
        ("strong", "* Trách nhiệm của bên B:"),
        ("bullet", "Thanh toán đầy đủ tiền theo đúng thỏa thuận."),
        (
            "bullet",
            "Bảo quản các trang thiết bị và cơ sở vật chất của bên A trang bị cho ban đầu "
            "(làm hỏng phải sửa, mất phải đền).",
        ),
        ("bullet", "Không được tự ý sửa chữa, cải tạo cơ sở vật chất khi chưa được sự đồng ý của bên A."),
        ("bullet", "Luôn có ý thức giữ gìn vệ sinh trong và ngoài khu vực phòng trọ."),
        ("bullet", "Bên B phải chấp hành mọi quy định của pháp luật Nhà nước và quy định của địa phương."),
        (
            "bullet",
            "Nếu bên B cho khách ở qua đêm thì phải báo trước và được sự đồng ý của bên A, đồng thời phải "
            "chịu trách nhiệm về các hành vi vi phạm pháp luật của khách trong thời gian ở lại (nếu có).",
        ),
        ("heading", "TRÁCH NHIỆM CHUNG"),
        ("bullet", "Hai bên phải tạo điều kiện thuận lợi cho nhau để thực hiện hợp đồng."),
        (
            "bullet",
            "Nếu một trong hai bên vi phạm hợp đồng trong thời gian hợp đồng vẫn còn hiệu lực thì bên còn "
            "lại có quyền đơn phương chấm dứt hợp đồng thuê nhà trọ. Ngoài ra, nếu hành vi vi phạm đó gây "
            "tổn thất cho bên bị vi phạm thì bên vi phạm sẽ phải bồi thường mọi thiệt hại đã gây ra.",
        ),
        (
            "bullet",
            "Trong trường hợp muốn chấm dứt hợp đồng trước thời hạn, cần phải báo trước cho bên kia ít nhất "
            "30 ngày và hai bên phải có sự thống nhất với nhau.",
        ),
        ("bullet", "Kết thúc hợp đồng, Bên A phải trả lại đầy đủ tiền đặt cọc cho bên B."),
        ("bullet", "Bên nào vi phạm các điều khoản chung thì phải chịu trách nhiệm trước pháp luật."),
        ("bullet", "Hợp đồng này được lập thành 02 bản và có giá trị pháp lý như nhau, mỗi bên giữ một bản."),
    ]

    if contract.terms.strip():
        blocks.append(("heading", "ĐIỀU KHOẢN BỔ SUNG"))
        blocks.append(("preformatted", contract.terms.strip()))

    blocks += [
        ("signatures", (owner_name, tenant.full_name)),
        (
            "footer",
            f"Ngày tạo: {timezone.localtime(contract.created_at).strftime('%d/%m/%Y')} · "
            f"Trạng thái: {contract.get_status_display()}",
        ),
    ]
    return blocks


def build_contract_docx(contract):
    """Tạo file Word (.docx) của hợp đồng, trả về bytes."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    doc = Document()
    section = doc.sections[0]
    section.page_height, section.page_width = Cm(29.7), Cm(21)
    section.top_margin = section.bottom_margin = Cm(2)
    section.left_margin, section.right_margin = Cm(3), Cm(2)

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(13)
    normal.element.rPr.rFonts.set(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia", "Times New Roman"
    )

    def add(text, *, bold=False, italic=False, size=None, align=None, after=4):
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold, run.italic = bold, italic
        if size:
            run.font.size = Pt(size)
        if align:
            p.alignment = align
        p.paragraph_format.space_after = Pt(after)
        return p

    center = WD_ALIGN_PARAGRAPH.CENTER
    for kind, content in build_contract_blocks(contract):
        if kind == "national":
            add(content, bold=True, align=center, after=0)
        elif kind == "motto":
            add(content, bold=True, align=center, after=18)
        elif kind == "title":
            add(content, bold=True, size=16, align=center, after=2)
        elif kind == "subtitle":
            add(content, italic=True, align=center, after=14)
        elif kind == "heading":
            add(content, bold=True, after=6).paragraph_format.space_before = Pt(10)
        elif kind == "strong":
            add(content, bold=True).paragraph_format.space_before = Pt(4)
        elif kind == "bullet":
            add(f"- {content}").paragraph_format.left_indent = Cm(0.6)
        elif kind == "preformatted":
            for line in content.splitlines():
                add(line, after=2)
        elif kind == "signatures":
            add("", after=12)
            table = doc.add_table(rows=3, cols=2)
            for col, (label, name) in enumerate(zip(("ĐẠI DIỆN BÊN A", "ĐẠI DIỆN BÊN B"), content, strict=True)):
                cells = [table.cell(r, col) for r in range(3)]
                for cell, text, bold, italic in (
                    (cells[0], label, True, False),
                    (cells[1], "(Ký và ghi rõ họ tên)", False, True),
                    (cells[2], f"\n\n\n{name}", True, False),
                ):
                    p = cell.paragraphs[0]
                    p.alignment = center
                    run = p.add_run(text)
                    run.bold, run.italic = bold, italic
        elif kind == "footer":
            add(content, italic=True, size=10).paragraph_format.space_before = Pt(24)
        else:
            add(content)

    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
