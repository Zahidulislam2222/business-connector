"""Django settings. Changeable values live in connector/settings.py; this file only hands them to Django."""

from pathlib import Path
from urllib.parse import unquote, urlsplit

from connector.settings import Settings

VALUES = Settings()  # type: ignore[call-arg]  # required values come from the environment
BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = False
SECRET_KEY = VALUES.secret_key.get_secret_value()
ALLOWED_HOSTS = [urlsplit(VALUES.public_url).hostname or ""]
CSRF_TRUSTED_ORIGINS = [VALUES.public_url]
ROOT_URLCONF = "server.urls"
USE_TZ = True
TIME_ZONE = "UTC"
USE_I18N = False
APPEND_SLASH = False
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "connector",
    "paperwork",
    "intake",
    "api",
]

MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "server.forms.FormCheck",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]

_db = urlsplit(VALUES.database_url.get_secret_value())
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": _db.hostname or "",
        "PORT": _db.port or 5432,
        "NAME": _db.path.lstrip("/"),
        "USER": unquote(_db.username or ""),
        "PASSWORD": unquote(_db.password or ""),
        "CONN_HEALTH_CHECKS": True,  # a connection that died, such as after a database restart, is replaced
        "OPTIONS": {
            "pool": {"min_size": 1, "max_size": VALUES.database_connections, "timeout": 5},
            "options": "-c statement_timeout=15000 -c lock_timeout=10000",
        },
    }
}

AUTH_USER_MODEL = "connector.User"
AUTHENTICATION_BACKENDS = ["connector.accounts.OwnerBackend"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": VALUES.min_password},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
LOGIN_URL = "/signin"

SESSION_ENGINE = "connector.sessions"
SESSION_COOKIE_NAME = "__Host-session" if VALUES.secure else "session"
SESSION_COOKIE_AGE = VALUES.session_idle_minutes * 60
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = VALUES.secure
SESSION_COOKIE_HTTPONLY = CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_NAME = "__Host-csrf" if VALUES.secure else "csrf"
CSRF_FAILURE_VIEW = "connector.views.form_refused"
DATA_UPLOAD_MAX_MEMORY_SIZE = max(VALUES.max_body_bytes, VALUES.api_body_bytes)  # server/guard.py is stricter
DATA_UPLOAD_MAX_NUMBER_FIELDS = 20

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": ["django.template.context_processors.request", "connector.views.shared_values"]
        },
    }
]
LOGGING_CONFIG = None  # set up once in server/run.py
