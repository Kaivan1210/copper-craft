"""
Production settings for Copper Craft (Render.com & WSGI deployments).
Requires DJANGO_SECRET_KEY and host settings via environment variables.
"""
import os

from .base import *  # noqa: F401, F403

DEBUG = False

SECRET_KEY = require_env("DJANGO_SECRET_KEY")

RENDER_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
ALLOWED_HOSTS = get_env_list("DJANGO_ALLOWED_HOSTS")
if RENDER_HOSTNAME and RENDER_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_HOSTNAME)
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must be set in production.")

CSRF_TRUSTED_ORIGINS = get_env_list("CSRF_TRUSTED_ORIGINS")
if RENDER_HOSTNAME:
    render_origin = f"https://{RENDER_HOSTNAME}"
    if render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(render_origin)

# Static file compression in production (tolerant of dynamic category fallback paths)
STORAGES["staticfiles"] = {
    "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
}

# Security headers & HTTPS enforcement
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = get_env_bool("SECURE_SSL_REDIRECT", True)
SESSION_COOKIE_SECURE = get_env_bool("SESSION_COOKIE_SECURE", True)
CSRF_COOKIE_SECURE = get_env_bool("CSRF_COOKIE_SECURE", True)
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"

# Production Error Logging (never logs secrets, passwords, or raw tokens)
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOGGING["handlers"]["file"] = {
    "class": "logging.handlers.RotatingFileHandler",
    "filename": str(LOG_DIR / "copper_craft.log"),
    "maxBytes": 5 * 1024 * 1024,
    "backupCount": 5,
    "formatter": "standard",
}
LOGGING["root"]["handlers"] = ["console", "file"]
LOGGING["root"]["level"] = "WARNING"
LOGGING["loggers"] = {
    "django.security": {
        "handlers": ["console", "file"],
        "level": "WARNING",
        "propagate": False,
    },
    "apps": {
        "handlers": ["console", "file"],
        "level": "INFO",
        "propagate": False,
    },
}

# Production Email (defaults cleanly to console until SMTP host is configured)
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_HOST
    else "django.core.mail.backends.console.EmailBackend",
)
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = get_env_bool("EMAIL_USE_TLS", True)
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
