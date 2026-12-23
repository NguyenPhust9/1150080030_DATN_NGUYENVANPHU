"""Soạn mô tả ngắn + mô tả chi tiết cho phòng từ dữ liệu thật (diện tích, tầng, tiện nghi, giá, vị trí tòa nhà)."""

import hashlib
from decimal import Decimal

# Ghi chú khu vực theo địa chỉ tòa nhà (khớp theo từ khóa trong địa chỉ).
AREA_NOTES = (
    ("Quận 3", "trung tâm Quận 3",
     "Tòa nhà nằm ngay trung tâm Quận 3, chỉ vài phút đi xe sang Quận 1. Xung quanh có nhiều quán ăn, cửa hàng tiện lợi, "
     "ngân hàng và văn phòng, rất tiện cho người đi làm khu trung tâm."),
    ("Bình Thạnh", "khu dân cư yên tĩnh Bình Thạnh",
     "Tòa nhà ở khu dân cư yên tĩnh của Bình Thạnh, đường vào rộng, thuận tiện di chuyển tới các trường đại học trong quận "
     "và sang Quận 1, Phú Nhuận. Gần chợ, siêu thị mini và nhiều quán ăn sinh viên."),
    ("Thủ Đức", "gần Làng Đại học Thủ Đức",
     "Tòa nhà nằm trên đường Linh Trung, gần Làng Đại học và Khu chế xuất Linh Trung, phù hợp sinh viên và người đi làm "
     "khu vực Thủ Đức. Xung quanh có chợ, quán ăn giá bình dân và tuyến xe buýt đi trung tâm."),
    ("Quận 4", "sát Quận 1",
     "Tòa nhà ở Quận 4, chỉ cách Quận 1 một cây cầu nên đi lại trung tâm rất nhanh. Khu vực có nhiều quán ăn đêm, "
     "chợ và siêu thị, thuận tiện cho người làm việc ở Quận 1, Quận 7."),
    ("Gò Vấp", "trục Phan Văn Trị, Gò Vấp",
     "Tòa nhà nằm trên trục đường Phan Văn Trị sầm uất của Gò Vấp, gần siêu thị, trung tâm mua sắm, chợ và rất nhiều "
     "quán ăn. Từ đây dễ dàng đi Bình Thạnh, Phú Nhuận và sân bay Tân Sơn Nhất."),
)

AMENITY_PHRASES = {
    "Máy lạnh": "máy lạnh",
    "Tủ lạnh": "tủ lạnh",
    "Máy giặt chung": "máy giặt dùng chung",
    "Ban công": "ban công thoáng",
    "Gác lửng": "gác lửng rộng",
    "Bếp riêng": "bếp nấu riêng",
    "Thang máy": "thang máy",
    "Bãi xe": "chỗ để xe",
    "Camera an ninh": "camera an ninh",
    "Wi-Fi": "Wi-Fi tốc độ cao",
}
AMENITY_DETAILS = {
    "Máy lạnh": "Máy lạnh giúp phòng luôn mát mẻ cả mùa nắng.",
    "Tủ lạnh": "Có sẵn tủ lạnh để trữ đồ ăn, nước uống.",
    "Máy giặt chung": "Khu máy giặt dùng chung sạch sẽ, có chỗ phơi đồ.",
    "Ban công": "Ban công riêng đón gió và ánh sáng tự nhiên, có thể phơi đồ hoặc trồng ít cây xanh.",
    "Gác lửng": "Gác lửng tách riêng chỗ ngủ, phần sàn bên dưới rộng rãi để làm việc, sinh hoạt.",
    "Bếp riêng": "Bếp nấu riêng trong phòng, thoải mái tự nấu ăn hằng ngày.",
    "Thang máy": "Tòa nhà có thang máy, lên xuống các tầng nhẹ nhàng.",
    "Bãi xe": "Có chỗ để xe trong tòa nhà, gửi xe an toàn.",
    "Camera an ninh": "Camera an ninh lắp ở lối ra vào và hành lang.",
    "Wi-Fi": "Wi-Fi tốc độ cao phủ sóng đến từng phòng, học tập và làm việc online ổn định.",
}
HIGHLIGHT_ORDER = ("Ban công", "Gác lửng", "Bếp riêng", "Máy lạnh", "Thang máy", "Tủ lạnh", "Wi-Fi", "Bãi xe",
                   "Máy giặt chung", "Camera an ninh")


def _vnd(value):
    return f"{Decimal(value or 0):,.0f}".replace(",", ".")


def _pick(room, options):
    """Chọn biến thể câu chữ ổn định theo từng phòng (chạy lại vẫn ra cùng kết quả)."""
    digest = hashlib.md5(f"{room.building_id}-{room.number}".encode()).digest()
    return options[digest[0] % len(options)]


def _area_note(building):
    for key, short, long in AREA_NOTES:
        if key in (building.address or ""):
            return short, long
    return "khu dân cư thuận tiện", (
        f"Tòa nhà tọa lạc tại {building.address}, khu dân cư an ninh, gần chợ, siêu thị và nhiều quán ăn."
        if building.address else "Tòa nhà nằm trong khu dân cư an ninh, gần chợ, siêu thị và nhiều quán ăn."
    )


def _size_word(area):
    if area is None:
        return "gọn gàng"
    if area >= 35:
        return "rất rộng"
    if area >= 28:
        return "rộng rãi"
    if area >= 23:
        return "thoáng"
    return "gọn gàng"


def _who(room):
    people = room.max_occupants or 1
    if people >= 4:
        return "nhóm bạn hoặc gia đình nhỏ"
    if people == 3:
        return "2–3 người ở ghép hoặc gia đình trẻ"
    if people == 2:
        return "sinh viên, người đi làm hoặc cặp đôi"
    return "1 người đi học, đi làm"


def build_descriptions(room, amenity_names):
    """Trả về (mô tả ngắn, mô tả chi tiết)."""
    names = [n for n in HIGHLIGHT_ORDER if n in amenity_names] + sorted(n for n in amenity_names if n not in HIGHLIGHT_ORDER)
    area = Decimal(room.area) if room.area is not None else None
    area_text = f"{area:.0f}m²" if area is not None else ""
    floor_text = "tầng trệt" if room.floor <= 1 else f"tầng {room.floor}"
    area_short, area_long = _area_note(room.building)
    headline = [n for n in names if not (n == "Thang máy" and room.floor <= 1)]
    highlights = [AMENITY_PHRASES.get(n, n.lower()) for n in headline[:3]]

    # ---- Mô tả ngắn (≤ 220 ký tự) ----
    lead = _pick(room, ("Phòng", "Phòng trọ", "Căn phòng"))
    parts = [f"{lead} {area_text} {floor_text}".replace("  ", " ").strip()]
    if highlights:
        parts.append("có " + ", ".join(highlights))
    short = f"{', '.join(parts)}, {area_short}. Phù hợp {_who(room)}."
    if len(short) > 220:
        short = f"{parts[0]}, {area_short}. Phù hợp {_who(room)}."
    short = short[0].upper() + short[1:]

    # ---- Mô tả chi tiết ----
    size = _size_word(area)
    opening = _pick(room, (
        f"Phòng {room.number} {size}{f', diện tích {area_text}' if area_text else ''}, nằm ở {floor_text} của {room.building.name}.",
        f"Phòng {room.number} thuộc {room.building.name}, {floor_text}{f', diện tích {area_text}' if area_text else ''} — không gian {size} và sạch sẽ.",
        f"Giới thiệu phòng {room.number} tại {room.building.name}: {floor_text}{f', {area_text}' if area_text else ''}, không gian {size}, sạch sẽ, sẵn sàng vào ở.",
    ))
    if room.floor <= 1:
        floor_note = "Ra vào, dắt xe rất tiện, phù hợp người hay đi sớm về khuya."
    elif room.floor == 2:
        floor_note = "Phòng trên lầu nên riêng tư, thoáng gió hơn tầng trệt" + (
            ", lại có thang máy." if "Thang máy" in names else ", chỉ một tầng cầu thang."
        )
    elif "Thang máy" in names:
        floor_note = "Tầng cao thoáng gió, ít tiếng ồn từ đường, có thang máy nên lên xuống không vất vả."
    else:
        floor_note = "Tầng cao thoáng gió, yên tĩnh và ít tiếng ồn từ đường."
    space = [opening, floor_note]
    if area is not None and area >= 28:
        space.append("Diện tích rộng đủ kê giường, tủ quần áo, bàn làm việc mà vẫn còn khoảng trống sinh hoạt.")
    elif area is not None:
        space.append("Bố trí gọn gàng, đủ chỗ kê giường, tủ và bàn học nhỏ.")

    paragraphs = [" ".join(space)]
    if names:
        details = [AMENITY_DETAILS.get(n, f"Có {n.lower()}.") for n in names]
        paragraphs.append("Tiện nghi: " + " ".join(details))
    paragraphs.append(f"Vị trí: {area_long}")
    deposit = room.deposit_amount or 0
    paragraphs.append(
        f"Chi phí: tiền thuê {_vnd(room.monthly_rent)} đ/tháng"
        + (f", đặt cọc {_vnd(deposit)} đ" if deposit else "")
        + ". Điện, nước tính theo chỉ số đồng hồ riêng; hóa đơn hằng tháng được gửi trên hệ thống, "
        "thanh toán chuyển khoản bằng mã QR, có biên nhận rõ ràng."
    )
    paragraphs.append(
        f"Phù hợp {_who(room)}, tối đa {room.max_occupants} người ở. Giờ giấc tự do, khu vực an ninh, "
        "chủ nhà hỗ trợ đăng ký tạm trú và xử lý sự cố nhanh qua ứng dụng."
    )
    paragraphs.append(_pick(room, (
        "Liên hệ ngay hoặc đặt lịch xem phòng ở cuối trang để được dẫn xem trực tiếp.",
        "Bấm “Đặt lịch xem phòng” bên dưới, chúng tôi sẽ gọi lại hẹn giờ xem phòng phù hợp với bạn.",
        "Phòng có thể xem bất cứ ngày nào trong tuần, hãy đặt lịch để được hỗ trợ nhanh nhất.",
    )))
    return short, "\n\n".join(paragraphs)
