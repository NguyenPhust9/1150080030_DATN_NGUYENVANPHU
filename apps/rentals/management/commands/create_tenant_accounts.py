import unicodedata

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.rentals.models import Tenant


def ascii_slug(text):
    text = (text or "").replace("Đ", "D").replace("đ", "d")
    text = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in text if ch.isascii() and ch.isalnum()).lower()


def username_for(full_name):
    """Bỏ họ, ghép phần tên còn lại: "Trần Lan Anh" -> "lananh"."""
    words = (full_name or "").split()
    return ascii_slug("".join(words[1:] if len(words) > 1 else words)) or "khach"


class Command(BaseCommand):
    help = "Tạo tài khoản đăng nhập cho khách thuê chưa có (tên đăng nhập = tên bỏ họ, không dấu)"

    def add_arguments(self, parser):
        parser.add_argument("--password", default="123456")
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        password_hash = make_password(options["password"])
        taken = {name.lower() for name in User.objects.values_list("username", flat=True)}
        emails = {email.lower() for email in User.objects.exclude(email="").values_list("email", flat=True)}
        created = []
        for tenant in Tenant.objects.filter(user__isnull=True).order_by("created_at"):
            base = username_for(tenant.full_name)
            username, n = base, 2
            while username in taken:
                username, n = f"{base}{n}", n + 1
            taken.add(username)
            email = (tenant.email or "").strip()
            if not email or email.lower() in emails:
                email = f"{username}@example.com"
            emails.add(email.lower())
            words = tenant.full_name.split()
            created.append((tenant, username))
            if options["dry_run"]:
                continue
            user = User.objects.create(
                username=username,
                email=email,
                first_name=" ".join(words[1:]) if len(words) > 1 else tenant.full_name,
                last_name=words[0] if len(words) > 1 else "",
                role=User.Role.TENANT,
                phone=tenant.phone or "",
                password=password_hash,
                must_change_password=False,
                is_active=True,
            )
            Tenant.objects.filter(pk=tenant.pk).update(user=user)
        # Tài khoản khách thuê có sẵn cũng dùng chung mật khẩu demo.
        if not options["dry_run"]:
            User.objects.filter(role=User.Role.TENANT, tenant_profile__isnull=False).update(
                password=password_hash, must_change_password=False
            )
        for tenant, username in created:
            self.stdout.write(f"{username:<20} {tenant.full_name}")
        verb = "Sẽ tạo" if options["dry_run"] else "Đã tạo"
        self.stdout.write(self.style.SUCCESS(f"{verb} {len(created)} tài khoản, mật khẩu: {options['password']}"))
