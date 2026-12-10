"""
Development settings for Copper Craft.
"""
import os

from .base import *  # noqa: F401, F403

DEBUG = True

if not SECRET_KEY:
    SECRET_KEY = "django-insecure-copper-craft-dev-only-change-in-env"

ALLOWED_HOSTS = list(
    dict.fromkeys(["127.0.0.1", "localhost", *get_env_list("DJANGO_ALLOWED_HOSTS")])
)

EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
