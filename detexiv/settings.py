"""Django settings.

Values that differ between machines come from environment variables. For development,
they can be written in a .env file. See .env.example.
"""

from pathlib import Path

from django.utils.csp import CSP
from environs import ValidationError, env, validate

from detexiv.sources.arxiv_categories import CATEGORIES

BASE_DIR = Path(__file__).resolve().parent.parent

env.read_env(BASE_DIR / ".env", recurse=False)

VERSION = env.str("DETEXIV_VERSION", "dev")

# Security

SECRET_KEY = env.str("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", [])

# On a server, Caddy receives the requests over HTTPS and passes them on. It also
# redirects to HTTPS and sends Strict-Transport-Security, so Django need not warn about
# those two.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SILENCED_SYSTEM_CHECKS = ["security.W004", "security.W008"]
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

# Browsers refuse anything from other domains and any script inside a page.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

# Application

INSTALLED_APPS = [
    "detexiv.accounts",
    "detexiv.evaluation",
    "detexiv.papers",
    "detexiv.web",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.humanize",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.postgres",
    "django.contrib.staticfiles",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "detexiv.urls"
WSGI_APPLICATION = "detexiv.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "detexiv.web.context.categories",
            ],
        },
    },
]

# Style sheets and other static files. The development server finds them by itself. On a
# server, WhiteNoise serves copies whose names contain a hash of the content, so that
# browsers can keep them for good.

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

if not DEBUG:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    STORAGES = {
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        }
    }

# The arXiv categories that this site has


def find_category(text):
    for category in CATEGORIES:
        if category.lower() == text.strip().lower():
            return category
    raise ValidationError(f'"{text}" is not a category of arXiv.')


ARXIV_CATEGORIES = env.list(
    "ARXIV_CATEGORIES",
    ["cs.IR", "cs.CL"],
    subcast=find_category,
    validate=validate.Length(min=1, error="Choose at least one category."),
)
ARXIV_CATEGORIES = [*dict.fromkeys(ARXIV_CATEGORIES)]  # without repetitions

# PostgreSQL and OpenSearch

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "detexiv",
        "USER": "detexiv",
        "PASSWORD": env.str("POSTGRES_PASSWORD"),
        "HOST": env.str("POSTGRES_HOST", "127.0.0.1"),
        "OPTIONS": {"connect_timeout": 5},
    }
}

OPENSEARCH_URL = env.str("OPENSEARCH_URL", "http://127.0.0.1:9200")
SEARCH_INDEX = "papers"

# The model for search by meaning. The image contains it. Everywhere else, the first use
# downloads it.
MODEL_FOLDER = BASE_DIR / ".cache" / "mdbr-leaf-ir"

# The address of the translation model, which only runs with this profile of Compose
TRANSLATOR_URL = (
    "http://translator:8080" if "translator" in env.list("COMPOSE_PROFILES", []) else ""
)

# User accounts, only used for the admin site

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in [
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    ]
]

# Logging. By default, Django only writes to the console in debug mode.

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO"},
        "detexiv": {"handlers": ["console"], "level": "INFO"},
    },
}

# Language and time

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
