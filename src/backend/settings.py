import logging, os
import logging.config
import colorlog
from datetime import timedelta
from django.utils.log import DEFAULT_LOGGING
from pathlib import Path
from decouple import Config, RepositoryEnv, AutoConfig, Csv
from django.utils.translation import gettext_lazy as _
from neomodel import get_config as get_neomodel_config
from backend.redis_connection import redis_kwargs, redis_url

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(BASE_DIR)
config = AutoConfig(search_path = CONFIG_DIR)

# We do not set the SITE_ID so that the http request's host name is used to
# determine which organization's data to return
#SITE_ID =

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = config('SECRET_KEY')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = config('DEBUG', cast=bool, default=False)

DJANGO_LOG_LEVEL = config('DJANGO_LOG_LEVEL', default='DEBUG')
DJANGO_LOG_DIR = str(config('DJANGO_LOG_DIR', default=str(BASE_DIR / 'logs')))
os.makedirs(DJANGO_LOG_DIR, exist_ok=True)
CELERY_LOG_DIR = str(config('CELERY_LOG_DIR', default=str(BASE_DIR / 'logs')))
os.makedirs(CELERY_LOG_DIR, exist_ok=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": os.path.join(DJANGO_LOG_DIR, "django.log"),
            "maxBytes": 10 * 1024 * 1024,  # 10 MB
            "backupCount": 5,
            "formatter": "verbose",
            "level": DJANGO_LOG_LEVEL,
        },
        "celery_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": os.path.join(CELERY_LOG_DIR, "celery.log"),
            "maxBytes": 10 * 1024 * 1024,  # 10 MB
            "backupCount": 5,
            "formatter": "verbose",
            "level": "DEBUG",
        },
    },
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {funcName} {process:d} {thread:d} {message}",
            "style": "{",
        },
        "simple": {
            "format": "{levelname} {asctime} {module} {funcName} {message}",
            "style": "{",
        },
    },
    "loggers": {
        "celery": {
            "handlers": ["console", "celery_file"],
            "level": "DEBUG",
            "propagate": False,
        },
        "celery.task": {
            "handlers": ["console", "celery_file"],
            "level": "DEBUG",
            "propagate": False,
        },
        "django.security.DisallowedHost": {
            "handlers": ["file"],
            "propagate": False,
        },
    },
    "root": {
        "handlers": ["console", "file"],
        "level": DJANGO_LOG_LEVEL,
    },
}

ADMIN = config('ADMIN', cast=Csv(post_process=tuple))  # type: ignore[arg-type]
ADMINS = [ADMIN]
MANAGERS = ADMINS

ALLOWED_HOSTS = config('ALLOWED_HOSTS', cast=Csv())

# Application definition

INSTALLED_APPS = [
    # to use the admin integration, modeltranslation must be put before
    # django.contrib.admin
    'modeltranslation',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sites',
    'django.contrib.postgres',
    'rest_framework',
    'rest_framework.authtoken',
    'easy_thumbnails',
    'addressbook',
    'taggit',
    'taggit_labels',
    'crispy_forms',
    'crispy_bootstrap5',
    'simple_history',
    # local apps
    'backend',
    'accounts',
    'facility',
    'mesh',
    'workforce',
    'staff',
    'directory',
    'access',
    'opengraph',
    'nlp',
    'heatwave',
    'auditor',
    'mailer',
    'messaging',
]

if DEBUG:
    try:
        import django_extensions
        INSTALLED_APPS += ['django_extensions']
    except ImportError:
        logger.info("django_extensions not installed, skipping")
    try:
        import corsheaders
        INSTALLED_APPS += ['corsheaders']
    except ImportError:
        logger.info("corsheaders not installed, skipping")

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'django.contrib.sites.middleware.CurrentSiteMiddleware',
]

CORS_ALLOWED_ORIGINS = config('CORS_ALLOWED_ORIGINS', cast=Csv())
CORS_ALLOW_ALL_ORIGINS = config('CORS_ALLOW_ALL_ORIGINS', cast=bool, default=False)

ROOT_URLCONF = config('ROOT_URLCONF')

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.media',
            ],
        },
    },
]

WSGI_APPLICATION = 'backend.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'HOST': config('POSTGRES_HOST', default='database_development'),
        'NAME': config('POSTGRES_DB', default='postgres'),
        'USER': config('POSTGRES_USER', default='postgres'),
        'PASSWORD': config('POSTGRES_PASSWORD', default=''),
        #'PORT': config('DATABASE_PORT', cast=int, default=5432),
        # Reused across requests, tested before reuse and replaced if Postgres
        # closed it. FastAPI needs api/db_connections.py for either to apply.
        'CONN_MAX_AGE': 300,
        'CONN_HEALTH_CHECKS': True,
    }
}

# Password validation
# https://docs.djangoproject.com/en/4.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
# https://docs.djangoproject.com/en/4.0/topics/i18n/

LANGUAGE_CODE = 'fr'

LANGUAGES = [
    ('fr', _('French')),
    ('en', _('English')),
]

TIME_ZONE = config('TIME_ZONE', default='Europe/Paris')

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/4.0/howto/static-files/

STATIC_URL = config('STATIC_URL')
STATIC_ROOT = config('STATIC_ROOT')

MEDIA_ROOT = config('MEDIA_ROOT')

MEDIA_URL = '/media/'

# Default primary key field type
# https://docs.djangoproject.com/en/4.0/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# REST FRAMEWORK
REST_FRAMEWORK = {
    'EXCEPTION_HANDLER': 'accounts.exceptions.core_exception_handler',
    'NON_FIELD_ERRORS_KEY': 'error',
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework.authentication.SessionAuthentication',
        'rest_framework.authentication.BasicAuthentication',
    ),
}

# DEFAULT USER MODEL
AUTH_USER_MODEL = 'accounts.User'

CRISPY_FAIL_SILENTLY = not DEBUG
CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"

CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', cast=Csv())

THUMBNAIL_ALIASES = {
    'addressbook.Contact.profile_image': {
        'avatar_sm': {'size': (256, 256), 'crop': 'smart'},
        'avatar_lg': {'size': (512, 512), 'crop': 'smart'},
    },
    'accounts.UserPicture.image': {
        'avatar_sm': {'size': (256, 256), 'crop': 'smart'},
        'avatar_lg': {'size': (512, 512), 'crop': 'smart'},
    },
    'facility.Organization.logo': {
        'avatar_sm': {'size': (256, 256), 'crop': 'smart'},
        'avatar_lg': {'size': (512, 512), 'crop': 'smart'},
    },
    # Photographs of a place are wide, not square: a building is recognized by
    # its facade or its entrance, and a 1:1 crop throws away exactly that.
    'facility.PlaceImage.image': {
        'place_sm': {'size': (640, 360), 'crop': 'smart'},
        'place_lg': {'size': (1280, 720), 'crop': 'smart'},
    },
    # A gallery tile: the whole picture, shrunk to fit, never cropped -- a
    # banner cropped to a square would be unrecognizable.
    'mailer.EmailImage.image': {
        'email_thumb': {'size': (320, 320), 'crop': False},
    },
}

AVATAR_FILE_STORAGE = config('AVATAR_FILE_STORAGE', default="")

# Kept apart from AVATAR_FILE_STORAGE: these are photographs of buildings, not
# of people, and mixing them makes the media directory unreadable.
PLACE_IMAGE_FILE_STORAGE = config('PLACE_IMAGE_FILE_STORAGE', default="place_images")

# Pictures organizations link from their HTML emails; see mailer.gallery.
EMAIL_IMAGE_FILE_STORAGE = config('EMAIL_IMAGE_FILE_STORAGE', default="email_images")
EMAIL_IMAGE_MAX_BYTES = 5 * 1024 * 1024

# Celery
CELERY_BROKER_URL = config('CELERY_BROKER_URL', default='amqp://guest:guest@rabbitmq:5672//')

# Redis
REDIS_HOST = config('REDIS_HOST', cast=str, default='redis_development')
REDIS_PORT = config('REDIS_PORT', cast=str, default='6379')
REDIS_DATABASE_ID = config('REDIS_DATABASE_ID', cast=str, default='0')
REDIS_PASSWORD = config('REDIS_PASSWORD', cast=str, default='')
REDIS_URL = redis_url(REDIS_HOST, REDIS_PORT, REDIS_DATABASE_ID, REDIS_PASSWORD)
REDIS_KWARGS = redis_kwargs(REDIS_HOST, REDIS_PORT, REDIS_DATABASE_ID, REDIS_PASSWORD)
CELERY_RESULT_BACKEND = config('CELERY_RESULT_BACKEND', default=REDIS_URL)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }
}

# ALTCHA proof of work (api/altcha.py). An empty secret makes the challenge and
# verify endpoints raise instead of letting every visitor through.
ALTCHA_HMAC_SECRET = config('ALTCHA_HMAC_SECRET', default='')
ALTCHA_COST = config('ALTCHA_COST', cast=int, default=5000)
ALTCHA_TTL_SECONDS = config('ALTCHA_TTL_SECONDS', cast=int, default=600)

# Email: Django's own mail (error reports to ADMINS) goes through Mailgun,
# configured after the MAILGUN_* settings below. No SMTP.

# neo4j
NEO4J_URI = config('NEO4J_URI', default="neo4j://localhost:7687")
NEO4J_DATABASE = config('NEO4J_DATABASE')
NEO4J_USERNAME = config('NEO4J_USERNAME', default="neo4j")
NEO4J_PASSWORD = config('NEO4J_PASSWORD', default="neo4j")
NEO4J_AUTH = (NEO4J_USERNAME, NEO4J_PASSWORD)
NEO4J_7687_EXTERNAL_PORT= config('{NEO4J_7687_EXTERNAL_PORT}', default='7687')
neo4j_log = logging.getLogger("neo4j")
neo4j_log.setLevel(logging.ERROR)

#neomodel
get_neomodel_config().database_url = f"bolt://{NEO4J_USERNAME}:{NEO4J_PASSWORD}@neo4j:{NEO4J_7687_EXTERNAL_PORT}"

#heatwave
PUBLIC_API_METEOFRANCE = config('PUBLIC_API_METEOFRANCE')
PUBLIC_API_METEOFRANCE_TTL = config('PUBLIC_API_METEOFRANCE_TTL', cast=int, default=600)

LOGIN_URL = '/admin/login/'

# FAST API JWT
JWT_SECRET_KEY=config('JWT_SECRET_KEY')
ACCESS_TOKEN_EXPIRE_MINUTES=config('ACCESS_TOKEN_EXPIRE_MINUTES', cast=int, default=30)
OIDC_GOOGLE_CLIENT_ID=config('OIDC_GOOGLE_CLIENT_ID')

# mailer
from mailer.endpoints import build_api_url as build_mailgun_api_url

# The default Mailgun identity. An organization with an active
# mailer.MailgunAccount row sends under its own instead -- see
# mailer.config.get_sender.
# Rows one invitation spreadsheet may hold, for an organization that has not
# set its own (Organization.batch_invitation_max_rows).
BATCH_INVITATION_MAX_ROWS = config('BATCH_INVITATION_MAX_ROWS', default=1000, cast=int)

MAILGUN_DOMAIN = config('MAILGUN_DOMAIN', default="mail.medica.im")
MAILGUN_REGION = config('MAILGUN_REGION', default="eu")
MAILGUN_API_URL = build_mailgun_api_url(MAILGUN_DOMAIN, region=MAILGUN_REGION)
MAILGUN_SENDING_KEY = config('MAILGUN_SENDING_KEY')
MAILGUN_SENDING_KEY_ID = config('MAILGUN_SENDING_KEY_ID')
MAILGUN_FROM_EMAIL = config('MAILGUN_FROM_EMAIL', default="noreply@mail.medica.im")
MAILGUN_FROM_NAME = config('MAILGUN_FROM_NAME', default="")
# Mailgun's HTTP webhook signing key for the .env account: delivery events
# (POST /api/v2/mail/events/mailgun) signed with anything else are refused.
MAILGUN_WEBHOOK_SIGNING_KEY = config('MAILGUN_WEBHOOK_SIGNING_KEY', default="")
# An account API key (Mailgun > API Security), used only by
# manage.py register_mail_webhooks: a domain sending key cannot manage
# webhooks. Blank: the sending key is tried.
MAILGUN_API_KEY = config('MAILGUN_API_KEY', default="")
# Where replies go when the organization has not set reply_to_email.
MAIL_DEFAULT_REPLY_TO = config('MAIL_DEFAULT_REPLY_TO', default=f"noreply@{MAILGUN_DOMAIN}")
MAILGUN_FROM_ADDRESS = (
    f"{MAILGUN_FROM_NAME} <{MAILGUN_FROM_EMAIL}>"
    if MAILGUN_FROM_NAME
    else MAILGUN_FROM_EMAIL
)

# Django's own mail -- the error reports AdminEmailHandler sends to ADMINS
# when DEBUG is off -- through django-anymail's Mailgun backend, from the same
# domain, key and address as the app's mail. Overridable, e.g. with
# django.core.mail.backends.console.EmailBackend on a machine that must not
# send. See tests/test_django_mail_through_mailgun.py.
EMAIL_BACKEND = config('EMAIL_BACKEND', default='anymail.backends.mailgun.EmailBackend')
DEFAULT_FROM_EMAIL = MAILGUN_FROM_ADDRESS
SERVER_EMAIL = MAILGUN_FROM_ADDRESS
# NEVER leave this unset. Error reports are sent synchronously, inside the
# failing request. On 13 Sep 2026 a mail connection with no timeout hung until
# gunicorn killed the worker; the respawned worker took the next request and
# hung again, and six workers trapped that way took every staging site down --
# an erroring endpoint became a total outage because the error REPORTING hung.
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)
ANYMAIL = {
    "MAILGUN_API_KEY": MAILGUN_SENDING_KEY,
    "MAILGUN_SENDER_DOMAIN": MAILGUN_DOMAIN,
    # Everything before /<domain>/messages: the region's API root.
    "MAILGUN_API_URL": MAILGUN_API_URL.rsplit(f"/{MAILGUN_DOMAIN}/", 1)[0],
    "REQUESTS_TIMEOUT": EMAIL_TIMEOUT,
}

