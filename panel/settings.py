import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("OPTIMUS_PANEL_SECRET") or secrets.token_urlsafe(48)
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]", "192.168.0.11", "ras"]
ROOT_URLCONF = "panel.urls"
INSTALLED_APPS = ["django.contrib.staticfiles"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "panel" / "templates"],
}]
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "panel" / "static"]
LANGUAGE_CODE = "es"
CSRF_FAILURE_VIEW = "panel.views.csrf_failure"
