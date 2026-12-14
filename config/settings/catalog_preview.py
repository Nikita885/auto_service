"""Private rehearsal UI. Expose only through an SSH loopback forward."""
import secrets

from django.core.exceptions import ImproperlyConfigured

from config.settings.base import *  # noqa: F403
from config.settings.base import ASSISTANT, BOOKING, DATABASES, GARAGE, ONEC, OTP, SMS, VERIFICAHUB

if DATABASES["default"]["NAME"] != "autoservice_onec_test_20261127":
    raise ImproperlyConfigured("Catalog preview requires the isolated rehearsal database")

DEBUG = False
SECRET_KEY = secrets.token_urlsafe(50)
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:18081", "http://localhost:18081"]
SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SESSION_COOKIE_NAME = "catalog_preview_session"
CSRF_COOKIE_NAME = "catalog_preview_csrf"
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
BOOKING = {**BOOKING, "FLAT_SERVICES": True}
GARAGE = {**GARAGE, "ONEC_MODELS_ONLY": True}
SMS = {**SMS, "PROVIDER": "console", "API_KEY": "", "ENABLED_KINDS": []}
OTP = {**OTP, "MODE": "smsru", "CALL_PROVIDER": "console", "DEBUG_EXPOSE_CODE": False}
VERIFICAHUB = {**VERIFICAHUB, "API_KEY": "", "API_SECRET": ""}
ASSISTANT = {**ASSISTANT, "PROVIDER": "off", "YANDEX_API_KEY": ""}
ONEC = {**ONEC, "DIRECT_URL": "", "DIRECT_TOKEN": "", "DIRECT_USERNAME": "",
        "DIRECT_PASSWORD": "", "API_KEY": ""}
