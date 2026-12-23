"""Ảnh/video đính kèm khi khách thuê báo sự cố (tải thẳng lên Cloudinary từ trình duyệt)."""

import json

from .models import IncidentMedia

INCIDENT_MEDIA_FOLDER = "ql-phong-cho-thue/incidents/"
INCIDENT_MAX_FILES = 6
INCIDENT_MAX_IMAGE_MB = 10
INCIDENT_MAX_VIDEO_MB = 100


def parse_incident_media(raw):
    """Kiểm tra JSON do trình duyệt gửi lên, trả về danh sách dict để tạo IncidentMedia."""
    try:
        items = json.loads(raw or "[]")
    except (TypeError, ValueError):
        raise ValueError("Thông tin ảnh/video đính kèm không hợp lệ.") from None
    if not isinstance(items, list):
        raise ValueError("Thông tin ảnh/video đính kèm không hợp lệ.")
    if len(items) > INCIDENT_MAX_FILES:
        raise ValueError(f"Chỉ được đính kèm tối đa {INCIDENT_MAX_FILES} ảnh/video.")
    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Thông tin ảnh/video đính kèm không hợp lệ.")
        media_type = item.get("media_type")
        url = str(item.get("url", ""))
        public_id = str(item.get("public_id", ""))
        if (
            media_type not in IncidentMedia.MediaType.values
            or not url.startswith("https://res.cloudinary.com/")
            or len(url) > 1000
            or not public_id.startswith(INCIDENT_MEDIA_FOLDER)
            or len(public_id) > 255
        ):
            raise ValueError("Thông tin ảnh/video đính kèm không hợp lệ.")
        try:
            size = max(0, int(item.get("bytes", 0)))
        except (TypeError, ValueError):
            size = 0
        cleaned.append({
            "media_type": media_type,
            "url": url,
            "public_id": public_id,
            "format": str(item.get("format", ""))[:20],
            "bytes": size,
        })
    return cleaned
