import os
import json
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

from apps.rentals.embedded_templates import TEMPLATES as EMBEDDED_TEMPLATES

BASE_DIR = Path(__file__).resolve().parent.parent

# Local development reads .env; real environment variables always take priority.
local_env_file = BASE_DIR / ".env"
if local_env_file.is_file():
    for line in local_env_file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name and value.strip():
            os.environ.setdefault(name, value.strip().strip('"').strip("'"))


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def env_int(name: str, default: int = 0) -> int:
    value = env(name).strip()
    return int(value) if value else default


SECRET_KEY = env("DJANGO_SECRET_KEY", "unsafe-development-key-change-me")
DEBUG = env("DJANGO_DEBUG", "true").lower() == "true"
VERCEL_URL = env("VERCEL_URL")
allowed_hosts_value = env("DJANGO_ALLOWED_HOSTS").strip() or "localhost,127.0.0.1,.vercel.app"
ALLOWED_HOSTS = [host.strip() for host in allowed_hosts_value.split(",") if host.strip()]
if VERCEL_URL and VERCEL_URL not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(VERCEL_URL)

CSRF_TRUSTED_ORIGINS = [f"https://{VERCEL_URL}"] if VERCEL_URL else []

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "cloudinary",
    "apps.accounts",
    "apps.rentals",
    "apps.fire_detection",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.accounts.middleware.AccountSecurityMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "apps" / "rentals" / "templates"],
        "APP_DIRS": False,
        "OPTIONS": {
            "builtins": ["apps.rentals.templatetags.vietnamese"],
            "loaders": [
                "django.template.loaders.filesystem.Loader",
                ("django.template.loaders.locmem.Loader", EMBEDDED_TEMPLATES),
                "django.template.loaders.app_directories.Loader",
            ],
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    }
}
WEBRTC_ICE_SERVERS = json.loads(env("WEBRTC_ICE_SERVERS", "[]"))

database_url = env("DATABASE_URL").strip()

if database_url:
    parsed_database_url = urlparse(database_url)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed_database_url.path.lstrip("/")),
            "USER": unquote(parsed_database_url.username or ""),
            "PASSWORD": unquote(parsed_database_url.password or ""),
            "HOST": parsed_database_url.hostname or "",
            "PORT": parsed_database_url.port or 5432,
            # Daphne serves ASGI requests: persistent per-thread connections
            # can exhaust a small Supabase session pool during status polling.
            "CONN_MAX_AGE": 0,
            "OPTIONS": dict(parse_qsl(parsed_database_url.query)),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB", "ql_phong_cho_thue"),
            "USER": env("POSTGRES_USER", "postgres"),
            "PASSWORD": env("POSTGRES_PASSWORD", "postgres"),
            "HOST": env("POSTGRES_HOST", "127.0.0.1"),
            "PORT": env("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 0,
            "OPTIONS": {},
        }
    }

# Bound connection attempts without overriding an explicit DATABASE_URL option.
# Background workers must also close their own connections after each task.
DATABASES["default"]["OPTIONS"].setdefault("connect_timeout", 5)

development_database_name = str(DATABASES["default"]["NAME"])
test_database_name = env("POSTGRES_TEST_DB", f"test_{development_database_name}").strip()
if not test_database_name:
    raise ImproperlyConfigured("POSTGRES_TEST_DB không được để trống.")
if test_database_name == development_database_name:
    raise ImproperlyConfigured("POSTGRES_TEST_DB phải khác database phát triển.")
DATABASES["default"]["TEST"] = {"NAME": test_database_name}

# Để trống để thuận tiện thử nghiệm / demo mật khẩu đơn giản (ví dụ: 123456)
AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "vi"
TIME_ZONE = "Asia/Ho_Chi_Minh"
FORMAT_MODULE_PATH = ["config.formats"]

# Tài khoản nhận chuyển khoản: in mã VietQR trên hóa đơn và popup thanh toán.
VIETQR_BANK_BIN = env("VIETQR_BANK_BIN", "970422")  # MB Bank
VIETQR_BANK_NAME = env("VIETQR_BANK_NAME", "MB Bank")
VIETQR_ACCOUNT_NO = env("VIETQR_ACCOUNT_NO", "0902966704")
VIETQR_ACCOUNT_NAME = env("VIETQR_ACCOUNT_NAME", "NGUYEN VAN PHU")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [
    BASE_DIR / "static",
    BASE_DIR / "node_modules" / "lucide" / "dist" / "umd",
]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedStaticFilesStorage"
        )
    },
}
AVATAR_USE_CLOUDINARY = bool(env("CLOUDINARY_URL") or env("CLOUDINARY_CLOUD_NAME") or env("VERCEL"))
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = env("DJANGO_SECURE_SSL_REDIRECT", "false").lower() == "true"
SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS")
SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
SECURE_HSTS_PRELOAD = SECURE_HSTS_SECONDS > 0
X_FRAME_OPTIONS = "DENY"
