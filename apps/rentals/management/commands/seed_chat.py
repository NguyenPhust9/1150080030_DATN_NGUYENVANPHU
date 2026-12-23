from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.rentals.models import ChatMessage, Conversation, Tenant

# (người gửi, phút trước thời điểm hiện tại, nội dung). "A" = ban quản lý, "T" = khách thuê.
SCRIPTS = {
    "khachthue": (
        "Hỏi về hóa đơn tháng này",
        [
            ("T", 2 * 24 * 60 + 35, "Chào anh, em là Minh phòng A101. Cho em hỏi hóa đơn tháng này đã có chưa ạ?"),
            ("A", 2 * 24 * 60 + 20, "Chào Minh, hóa đơn tháng này đã phát hành rồi nhé. Em vào mục Hóa đơn để xem chi tiết."),
            ("T", 2 * 24 * 60 + 15, "Dạ em thấy rồi. Em chuyển khoản được không anh?"),
            ("A", 2 * 24 * 60 + 5, "Được em. Trong hóa đơn có mã QR MB Bank, em quét bằng app ngân hàng là số tiền và nội dung tự điền sẵn."),
            ("T", 24 * 60 + 40, "Em chuyển khoản xong rồi ạ, nội dung là mã hóa đơn."),
            ("A", 24 * 60 + 30, "Ban quản lý nhận được rồi, cảm ơn em nhé 👍"),
            ("T", 25, "Dạ cho em hỏi thêm, cuối tuần này em có người thân lên ở cùng 2 hôm có được không ạ?"),
        ],
    ),
    "lananh": (
        "Đăng ký tạm trú",
        [
            ("T", 3 * 24 * 60 + 50, "Chào anh, em cần đăng ký tạm trú để làm hồ sơ ở trường thì cần giấy tờ gì ạ?"),
            ("A", 3 * 24 * 60 + 40, "Chào Lan Anh, em gửi anh bản chụp CCCD hai mặt, anh làm thủ tục tạm trú giúp em nhé."),
            ("T", 3 * 24 * 60 + 30, "Dạ em cập nhật CCCD trong hồ sơ cá nhân rồi ạ."),
            ("A", 3 * 24 * 60 + 10, "Anh nhận được rồi. Khoảng 3 ngày làm việc là có xác nhận tạm trú nhé."),
            ("T", 3 * 24 * 60, "Dạ em cảm ơn anh."),
            ("A", 2 * 24 * 60 + 60, "Đã có xác nhận tạm trú rồi em, chiều nay em ghé văn phòng lấy nhé."),
            ("T", 2 * 24 * 60 + 45, "Dạ em qua lấy liền ạ, cảm ơn anh nhiều ❤️"),
            ("A", 90, "Nhắc em: hạn đóng tiền phòng tháng này là ngày 06, em nhớ thanh toán đúng hạn nhé."),
        ],
    ),
    "quocbao": (
        "Gia hạn hợp đồng",
        [
            ("T", 5 * 24 * 60, "Chào anh, hợp đồng của em sắp hết hạn, em muốn gia hạn thêm 6 tháng được không ạ?"),
            ("A", 5 * 24 * 60 - 30, "Chào Bảo, được em nhé. Giá thuê giữ nguyên, tiền cọc chuyển sang hợp đồng mới."),
            ("T", 5 * 24 * 60 - 45, "Dạ vậy khi nào em qua ký được ạ?"),
            ("A", 4 * 24 * 60, "Thứ Bảy tuần này 9h sáng em qua văn phòng tầng trệt ký nhé."),
            ("T", 4 * 24 * 60 - 20, "Dạ em cảm ơn, thứ Bảy em qua ạ."),
        ],
    ),
    "ngocmai": (
        "Hỏi về tiền cọc",
        [
            ("T", 6 * 60, "Chào ban quản lý, nếu em trả phòng đúng hạn hợp đồng thì tiền cọc được hoàn lại khi nào ạ?"),
            ("A", 5 * 60 + 40, "Chào Mai, khi trả phòng bên anh kiểm tra phòng và chốt điện nước, "
             "sau đó quyết toán và hoàn cọc cho em trong ngày nhé."),
            ("T", 5 * 60 + 30, "Dạ em hiểu rồi, em cảm ơn 😄"),
        ],
    ),
    "thuha": (
        "Đăng ký gửi xe",
        [
            ("T", 2 * 24 * 60 + 200, "Chào anh, em mới mua xe máy, em muốn đăng ký gửi xe thì làm sao ạ?"),
            ("A", 2 * 24 * 60 + 180, "Chào Hà, em gửi anh biển số xe, phí gửi xe 100.000 đ/tháng sẽ cộng vào hóa đơn tháng sau."),
            ("T", 2 * 24 * 60 + 170, "Dạ biển số 59X1-234.56 ạ."),
            ("A", 2 * 24 * 60 + 150, "Anh đăng ký rồi nhé, em xuống bảo vệ nhận thẻ xe."),
        ],
    ),
}


class Command(BaseCommand):
    help = "Tạo vài đoạn chat mẫu giữa ban quản lý và khách thuê (chạy lặp lại không tạo trùng)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--refresh", action="store_true",
            help="Cập nhật lại nội dung các tin nhắn mẫu đã tạo (không xóa, không thêm)",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        active = User.objects.filter(is_active=True).order_by("date_joined")
        admin = active.filter(role=User.Role.ADMIN).first() or active.filter(role=User.Role.OWNER).first()
        if not admin:
            self.stderr.write("Không có tài khoản admin hoặc chủ nhà đang hoạt động.")
            return
        now = timezone.now()
        for username, (subject, lines) in SCRIPTS.items():
            tenant = Tenant.objects.filter(user__username=username, is_active=True).select_related("user", "owner").first()
            if not tenant:
                self.stdout.write(f"- Bỏ qua {username}: không có khách thuê tương ứng")
                continue
            conversation = (
                Conversation.objects.filter(tenant=tenant, participants=admin).order_by("created_at").first()
                or Conversation.objects.create(tenant=tenant, subject=subject)
            )
            existing = list(conversation.chat_messages.order_by("created_at"))
            if existing:
                senders = [admin if who == "A" else tenant.user for who, _, _ in lines]
                if options["refresh"] and [m.sender_id for m in existing] == [u.pk for u in senders]:
                    for message, (_, _, content) in zip(existing, lines, strict=True):
                        if message.content != content:
                            ChatMessage.objects.filter(pk=message.pk).update(content=content)
                    self.stdout.write(f"~ {tenant.full_name}: cập nhật nội dung {len(lines)} tin nhắn")
                else:
                    self.stdout.write(f"- {tenant.full_name}: đã có tin nhắn, giữ nguyên")
                continue
            participants = [admin, tenant.user] + ([tenant.owner] if tenant.owner_id else [])
            conversation.participants.add(*participants)
            last = None
            for index, (who, minutes_ago, content) in enumerate(lines):
                sender = admin if who == "A" else tenant.user
                message = ChatMessage.objects.create(conversation=conversation, sender=sender, content=content)
                sent_at = now - timedelta(minutes=minutes_ago)
                ChatMessage.objects.filter(pk=message.pk).update(created_at=sent_at, updated_at=sent_at)
                # Tin cuối cùng để "chưa đọc" cho người nhận, các tin trước đã đọc.
                if index < len(lines) - 1:
                    message.read_by.add(*[user for user in participants if user != sender])
                last = sent_at
            Conversation.objects.filter(pk=conversation.pk).update(subject=subject, last_message_at=last)
            self.stdout.write(f"+ {tenant.full_name}: {len(lines)} tin nhắn")
