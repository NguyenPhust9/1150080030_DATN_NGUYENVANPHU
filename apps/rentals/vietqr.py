"""Mã VietQR (chuẩn NAPAS / EMVCo) để khách quét bằng app ngân hàng: tự điền tài khoản, số tiền, nội dung.

Tạo ảnh ngay trên máy chủ (thư viện segno) nên hiển thị được cả trong PDF, ảnh chép và file HTML tải về.
"""

import re
import unicodedata
from decimal import Decimal

import segno
from django.conf import settings

NAPAS_GUID = "A000000727"
SERVICE_TO_ACCOUNT = "QRIBFTTA"


def _tlv(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def _crc16(data: str) -> str:
    crc = 0xFFFF
    for byte in data.encode("ascii"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def ascii_text(text: str, limit: int = 50) -> str:
    """Nội dung chuyển khoản: bỏ dấu tiếng Việt, chỉ giữ chữ, số và khoảng trắng."""
    text = unicodedata.normalize("NFD", text or "").replace("đ", "d").replace("Đ", "D")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 ]+", " ", text)).strip()[:limit]


def build_payload(*, bank_bin: str, account: str, amount=None, info: str = "") -> str:
    beneficiary = _tlv("00", bank_bin) + _tlv("01", account)
    merchant = _tlv("00", NAPAS_GUID) + _tlv("01", beneficiary) + _tlv("02", SERVICE_TO_ACCOUNT)
    amount_value = int(Decimal(amount or 0))
    payload = _tlv("00", "01") + _tlv("01", "12" if amount_value > 0 else "11") + _tlv("38", merchant)
    payload += _tlv("53", "704")
    if amount_value > 0:
        payload += _tlv("54", str(amount_value))
    payload += _tlv("58", "VN")
    info = ascii_text(info)
    if info:
        payload += _tlv("62", _tlv("08", info))
    payload += "6304"
    return payload + _crc16(payload)


def account_info():
    account = getattr(settings, "VIETQR_ACCOUNT_NO", "")
    if not account:
        return None
    return {
        "bank_bin": settings.VIETQR_BANK_BIN,
        "bank_name": settings.VIETQR_BANK_NAME,
        "account": account,
        "account_name": settings.VIETQR_ACCOUNT_NAME,
    }



def payment_qr(amount, info: str) -> dict | None:
    """Dữ liệu QR chuyển khoản cho một số tiền; None nếu chưa cấu hình tài khoản nhận."""
    bank = account_info()
    if bank is None or not amount or Decimal(amount) <= 0:
        return None
    payload = build_payload(bank_bin=bank["bank_bin"], account=bank["account"], amount=amount, info=info)
    qr = segno.make(payload, error="m", micro=False)
    return {**bank, "amount": Decimal(amount), "info": ascii_text(info), "payload": payload,
            "image": qr.png_data_uri(scale=6, border=2)}
