
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured


# ==================================================
# BASE DIRECTORY
# ==================================================

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env", override=False)


# ==================================================
# ENVIRONMENT HELPERS
# ==================================================

def env_bool(name, default=False):
    return os.getenv(
        name, str(default)
    ).strip().lower() in ("true", "1", "yes", "on")


def env_list(name, default=""):
    return [
        value.strip()
        for value in os.getenv(name, default).split(",")
        if value.strip()
    ]


def required_env(name):
    value = os.getenv(name)

    if not value or not value.strip():
        raise ImproperlyConfigured(
            f"Missing required environment variable: {name}"
        )

    return value


# ==================================================
# ENVIRONMENT CONFIGURATION
# ==================================================

ENVIRONMENT = os.getenv(
    "DJANGO_ENV", "local"
).strip().lower()

if ENVIRONMENT not in ("local", "production"):
    raise ImproperlyConfigured(
        "DJANGO_ENV must be local or production."
    )

IS_PRODUCTION = ENVIRONMENT == "production"


# ==================================================
# SECURITY CONFIGURATION
# ==================================================

SECRET_KEY = required_env("DJANGO_SECRET_KEY")

DEBUG = env_bool(
    "DJANGO_DEBUG", not IS_PRODUCTION
)

ALLOWED_HOSTS = env_list(
    "DJANGO_ALLOWED_HOSTS",
    "localhost,127.0.0.1,satiable-marsupial-washbasin.ngrok-free.dev"
)

CORS_ALLOW_ALL_ORIGINS = env_bool(
    "CORS_ALLOW_ALL_ORIGINS",
    not IS_PRODUCTION
)

CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS"
)

# Role names (comma separated, case-insensitive) that may use the read-only
# admin lists/counts in addition to Admin. Everything that changes data stays
# Admin-only.
SUPPORT_ROLE_NAMES = env_list("SUPPORT_ROLE_NAMES", "support")

CSRF_TRUSTED_ORIGINS = env_list(
    "CSRF_TRUSTED_ORIGINS",
    'https://satiable-marsupial-washbasin.ngrok-free.dev'
)


# Production security

if IS_PRODUCTION:

    if DEBUG:
        raise ImproperlyConfigured(
            "DEBUG must be False in production."
        )

    if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
        raise ImproperlyConfigured(
            "Configure valid production ALLOWED_HOSTS."
        )

    if CORS_ALLOW_ALL_ORIGINS:
        raise ImproperlyConfigured(
            "Disable unrestricted CORS in production."
        )

    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True


# Behind a load balancer / reverse proxy (nginx, ALB): trust its headers so
# request.is_secure() and absolute URLs use https and the real host.
if env_bool("BEHIND_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True


# ==================================================
# LOGGING (stdout, so container/LB log collectors pick it up)
# ==================================================

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.getenv("LOG_LEVEL", "INFO"),
    },
}


# ==================================================
# APPLICATION DEFINITION
# ==================================================

INSTALLED_APPS = [
    # Django Applications
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Third Party Applications
    "rest_framework",
    "corsheaders",

    # Project Applications
    "admin_profile",
    "company",
    "product",
    "state",
    "offer",
    "enquiry",
    "accounts",
    "cart",
    "branch",
    "agreement",
    "core",
    "seller",
    "order",
    "Franchicies",
    "payment",
    "contact",
    "shiprocket",
    "olx",
    "real_estate",
    "loan",
    "AI",
    "commission",
    "businessman",
]


# ==================================================
# MIDDLEWARE
# ==================================================

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


# ==================================================
# URL AND WSGI CONFIGURATION
# ==================================================

ROOT_URLCONF = "battery_manegement.urls"

WSGI_APPLICATION = (
    "battery_manegement.wsgi.application"
)


# ==================================================
# TEMPLATES
# ==================================================

TEMPLATES = [
    {
        "BACKEND": (
            "django.template.backends.django.DjangoTemplates"
        ),
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


# ==================================================
# MYSQL DATABASE
# ==================================================

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.getenv("DB_NAME", "mart_db"),
        "HOST": os.getenv("DB_HOST", "localhost"),
        "PORT": os.getenv("DB_PORT", "3306"),
        "USER": os.getenv("DB_USER", "root"),
        "PASSWORD": (
            required_env("DB_PASSWORD")
            if IS_PRODUCTION
            else os.getenv("DB_PASSWORD", "")
        ),
        # Reuse connections between requests (saves a MySQL handshake per
        # request). Keep workers x threads x servers below MySQL max_connections.
        "CONN_MAX_AGE": int(
            os.getenv("DB_CONN_MAX_AGE", "60" if IS_PRODUCTION else "0")
        ),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "connect_timeout": int(os.getenv("DB_CONNECT_TIMEOUT", "10")),
        },
    }
}


# ==================================================
# PASSWORD VALIDATION
# ==================================================

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "MinimumLengthValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "CommonPasswordValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "NumericPasswordValidator"
        ),
    },
]


# ==================================================
# INTERNATIONALIZATION
# ==================================================

LANGUAGE_CODE = "en-us"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True


# ==================================================
# STATIC AND MEDIA FILES
# ==================================================

STATIC_URL = "static/"

# Target of `manage.py collectstatic` (serve it from nginx / a CDN).
STATIC_ROOT = os.path.join(BASE_DIR, "staticfiles")

MEDIA_URL = "/media/"

MEDIA_ROOT = os.path.join(BASE_DIR, "media")


# ==================================================
# DEFAULT PRIMARY KEY
# ==================================================

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ==================================================
# CUSTOM USER MODEL
# ==================================================

AUTH_USER_MODEL = "accounts.User"


# ==================================================
# EMAIL CONFIGURATION
# ==================================================

EMAIL_BACKEND = (
    "django.core.mail.backends.smtp.EmailBackend"
)

EMAIL_HOST = os.getenv(
    "EMAIL_HOST", "smtp.gmail.com"
)

EMAIL_PORT = int(
    os.getenv("EMAIL_PORT", "587")
)

EMAIL_USE_TLS = env_bool(
    "EMAIL_USE_TLS", True
)

EMAIL_USE_SSL = env_bool(
    "EMAIL_USE_SSL", False
)

EMAIL_HOST_USER = os.getenv(
    "EMAIL_HOST_USER", ""
)

EMAIL_HOST_PASSWORD = os.getenv(
    "EMAIL_HOST_PASSWORD", ""
)

DEFAULT_FROM_EMAIL = (
    f"QNX Mart B2B <{EMAIL_HOST_USER}>"
)

SERVER_EMAIL = DEFAULT_FROM_EMAIL

EMAIL_TIMEOUT = int(
    os.getenv("EMAIL_TIMEOUT", "30")
)


# ==================================================
# GOOGLE MAPS CONFIGURATION
# ==================================================

GOOGLE_MAPS_API_KEY = os.getenv(
    "GOOGLE_MAPS_API_KEY", ""
)


# ==================================================
# FIELD ENCRYPTION
# ==================================================

FIELD_ENCRYPTION_KEY = os.getenv(
    "FIELD_ENCRYPTION_KEY", ""
)


# ==================================================
# AWS S3 CONFIGURATION
# ==================================================

AWS_ACCESS_KEY_ID = os.getenv(
    "AWS_ACCESS_KEY_ID"
)

AWS_SECRET_ACCESS_KEY = os.getenv(
    "AWS_SECRET_ACCESS_KEY"
)

AWS_STORAGE_BUCKET_NAME = os.getenv(
    "AWS_STORAGE_BUCKET_NAME"
)

AWS_S3_REGION_NAME = os.getenv(
    "AWS_S3_REGION_NAME"
)

AWS_S3_CUSTOM_DOMAIN = (
    f"{AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com"
    if AWS_STORAGE_BUCKET_NAME
    else None
)


# ==================================================
# OPENAI CONFIGURATION
# ==================================================

OPENAI_API_KEY = os.getenv(
    "OPENAI_API_KEY"
)


# ==================================================
# DJANGO REST FRAMEWORK
# ==================================================

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
}


# ==================================================
# JWT CONFIGURATION
# ==================================================

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(
        minutes=int(
            os.getenv("JWT_ACCESS_TOKEN_MINUTES", "1440")
        )
    ),

    "REFRESH_TOKEN_LIFETIME": timedelta(
        days=int(
            os.getenv("JWT_REFRESH_TOKEN_DAYS", "7")
        )
    ),

    "AUTH_HEADER_TYPES": ("Bearer",),
}


# ==================================================
# RAZORPAY CONFIGURATION
# ==================================================

RAZORPAY_KEY_ID = os.getenv(
    "RAZORPAY_KEY_ID", ""
)

RAZORPAY_KEY_SECRET = os.getenv(
    "RAZORPAY_KEY_SECRET", ""
)

# Secret configured for the webhook in the Razorpay dashboard. The webhook
# endpoint refuses all requests (503) while this is empty.
RAZORPAY_WEBHOOK_SECRET = os.getenv(
    "RAZORPAY_WEBHOOK_SECRET", ""
)

COMPANY_REGISTRATION_AMOUNT = int(
    os.getenv("COMPANY_REGISTRATION_AMOUNT", "100")
)


# ==================================================
# SHIPROCKET CONFIGURATION
# ==================================================

SHIPROCKET_EMAIL = os.getenv(
    "SHIPROCKET_EMAIL", ""
)

SHIPROCKET_PASSWORD = os.getenv(
    "SHIPROCKET_PASSWORD", ""
)

SHIPROCKET_BASE_URL = os.getenv(
    "SHIPROCKET_BASE_URL",
    "https://apiv2.shiprocket.in/v1/external"
)

SHIPROCKET_WEBHOOK_TOKEN = os.getenv(
    "SHIPROCKET_WEBHOOK_TOKEN", ""
)

# When True, a PREPAID order creates its Shiprocket order automatically as
# soon as payment is confirmed (verify-payment or the Razorpay webhook).
# AWB assignment and COD confirmation stay admin steps.
SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT = os.getenv(
    "SHIPROCKET_AUTO_CREATE_AFTER_PAYMENT", "False"
).lower() in ("1", "true", "yes")

# Unpaid PREPAID checkouts older than this are cancelled (stock released) by
# `manage.py expire_unpaid_checkouts`.
SHIPROCKET_UNPAID_CHECKOUT_EXPIRY_MINUTES = int(
    os.getenv("SHIPROCKET_UNPAID_CHECKOUT_EXPIRY_MINUTES", "60")
)

# When the quoted courier fails at AWB assignment, a replacement surface
# courier may cost at most this many rupees more than the shipping charge
# the buyer paid. 0 = never dearer than the buyer-paid charge.
SHIPROCKET_AWB_FALLBACK_MAX_EXTRA_CHARGE = Decimal(
    os.getenv("SHIPROCKET_AWB_FALLBACK_MAX_EXTRA_CHARGE", "0")
)


# ==================================================
# REDIS CACHE CONFIGURATION
# ==================================================

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",

        "LOCATION": os.getenv(
            "REDIS_URL",
            "redis://127.0.0.1:6379/1"
        ),

        "OPTIONS": {
            "CLIENT_CLASS": (
                "django_redis.client.DefaultClient"
            ),

            "CONNECTION_POOL_KWARGS": {
                "protocol": 2,
                "max_connections": int(
                    os.getenv("REDIS_MAX_CONNECTIONS", "100")
                ),
            },

            # Fail fast instead of hanging every request if Redis is slow.
            "SOCKET_CONNECT_TIMEOUT": float(
                os.getenv("REDIS_CONNECT_TIMEOUT", "2")
            ),
            "SOCKET_TIMEOUT": float(
                os.getenv("REDIS_SOCKET_TIMEOUT", "2")
            ),

            # Off by default. When True a Redis outage no longer raises on
            # every cache call (cache misses instead); cache-based locks and
            # throttles then fail open, so enable it only knowingly.
            "IGNORE_EXCEPTIONS": env_bool("REDIS_IGNORE_EXCEPTIONS", False),
        },
    }
}


# ==================================================
# SESSION CONFIGURATION
# ==================================================

SESSION_ENGINE = (
    "django.contrib.sessions.backends.cache"
)

SESSION_CACHE_ALIAS = "default"


# ==================================================
# FIREBASE CONFIGURATION
# ==================================================

FIREBASE_CREDENTIALS = (
    BASE_DIR / os.getenv(
        "FIREBASE_CREDENTIALS_PATH",
        "battery_manegement/firebase/"
        "firebase-service-account.json"
    )
)


# ==================================================
# WATI WHATSAPP CONFIGURATION
# ==================================================

WATI_API_URL = os.getenv(
    "WATI_API_URL", ""
)

WATI_ACCESS_TOKEN = os.getenv(
    "WATI_ACCESS_TOKEN", ""
)


# ==================================================
# QNX MART COMPANY CONFIGURATION
# ==================================================

QNX_MART_GST_NUMBER = os.getenv(
    "QNX_MART_GST_NUMBER", ""
)

QNX_MART_BUSINESS_CARD_PATH = (
    BASE_DIR
    / "battery_manegement"
    / "static"
    / "images"
    / "qnx_mart_business_card.png"
)


# ==================================================
# GEMINI AI CONFIGURATION
# ==================================================

GEMINI_API_KEY = os.getenv(
    "GEMINI_API_KEY"
)

GEMINI_IMAGE_MODEL = os.getenv(
    "GEMINI_IMAGE_MODEL"
)


# ==================================================
# CLOUDFLARE AI CONFIGURATION
# ==================================================

AI_IMAGE_PROVIDER = os.getenv(
    "AI_IMAGE_PROVIDER", "gemini"
).strip()

CLOUDFLARE_ACCOUNT_ID = os.getenv(
    "CLOUDFLARE_ACCOUNT_ID", ""
).strip()

CLOUDFLARE_API_TOKEN = os.getenv(
    "CLOUDFLARE_API_TOKEN", ""
).strip()

CLOUDFLARE_IMAGE_MODEL = os.getenv(
    "CLOUDFLARE_IMAGE_MODEL",
    "@cf/black-forest-labs/flux-2-klein-4b"
).strip()

AI_IMAGE_USE_PRESIGNED_URLS = env_bool(
    "AI_IMAGE_USE_PRESIGNED_URLS", False
)
