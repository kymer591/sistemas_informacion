from pathlib import Path
import os
from django.core.exceptions import ImproperlyConfigured
from decouple import config as env_config

BASE_DIR = Path(__file__).resolve().parent.parent

# ── Seguridad ─────────────────────────────────────────────────────
DEBUG = os.environ.get('DEBUG', 'True').lower() in ('1', 'true', 'yes', 'on')

SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured('Define SECRET_KEY en el entorno de producción.')
    SECRET_KEY = 'django-insecure-solo-desarrollo-local-no-usar-en-produccion'

ALLOWED_HOSTS = [
    host.strip() for host in os.environ.get('ALLOWED_HOSTS', '').split(',')
    if host.strip()
]
RENDER_HOST = os.environ.get('RENDER_EXTERNAL_HOSTNAME')
if RENDER_HOST:
    ALLOWED_HOSTS.append(RENDER_HOST)
if not DEBUG and not ALLOWED_HOSTS:
    raise ImproperlyConfigured('Define ALLOWED_HOSTS o RENDER_EXTERNAL_HOSTNAME en producción.')
if DEBUG and not ALLOWED_HOSTS:
    ALLOWED_HOSTS = ['localhost', '127.0.0.1']

try:
    PG_DUMP_TIMEOUT_SECONDS = int(os.environ.get('PG_DUMP_TIMEOUT_SECONDS', '1800'))
except (TypeError, ValueError):
    PG_DUMP_TIMEOUT_SECONDS = 1800

CSRF_TRUSTED_ORIGINS = [
    origin.strip() for origin in os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',')
    if origin.strip()
]
if RENDER_HOST:
    CSRF_TRUSTED_ORIGINS.append(f'https://{RENDER_HOST}')


AUTH_USER_MODEL = 'core.Usuario'

# ── Apps ──────────────────────────────────────────────────────────
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Third party
    'crispy_forms',
    'crispy_bootstrap5',
    # Local
    'core',
    'catalogos',
    'personal',
    'reportes.apps.ReportesConfig',
    'autoregistro',
    'documentos',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',          # ← archivos estáticos en producción
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'core.middleware.CheckActiveUserMiddleware',
]

ROOT_URLCONF = 'gestion_policial.urls'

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
            ],
        },
    },
]

WSGI_APPLICATION = 'gestion_policial.wsgi.application'

# ── Base de datos ─────────────────────────────────────────────────
DATABASE_URL = os.environ.get('DATABASE_URL') or env_config('DATABASE_URL', default=None)

if not DEBUG and not DATABASE_URL:
    raise ImproperlyConfigured('Define DATABASE_URL en el entorno de producción.')

if DATABASE_URL:
    import dj_database_url
    DATABASES = {
        'default': {
            **dj_database_url.parse(
                DATABASE_URL,
                conn_max_age=600,
                conn_health_checks=True,
                ssl_require=not DEBUG,
            ),
        }
    }

else:
    # Local: PostgreSQL local
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': 'Gestion_Policial',
            'USER': 'postgres',
            'PASSWORD': os.environ.get('LOCAL_DB_PASSWORD', '12345'),
            'HOST': 'localhost',
            'PORT': '5432',
        }
    }

# ── Validación de contraseñas ─────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ── Internacionalización ──────────────────────────────────────────
LANGUAGE_CODE = 'es'
TIME_ZONE = 'America/La_Paz'
USE_I18N = True
USE_L10N = True
USE_TZ = True

# ── Archivos estáticos ────────────────────────────────────────────
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# ── Otros ─────────────────────────────────────────────────────────
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_REDIRECT_URL  = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'

CRISPY_ALLOWED_TEMPLATE_PACKS = 'bootstrap5'
CRISPY_TEMPLATE_PACK = 'bootstrap5'

# ── Documentos oficiales (memorándums con QR) ─────────────────────
# URL pública del sistema, SIN barra final. Es la que queda grabada en el QR impreso.
# En producción debe ser la dirección real (ej. https://sistema.onrender.com).
SITE_URL = os.environ.get('SITE_URL', '')
DOCUMENTOS_FORMATO = 'carta'             # Una copia por hoja tamaño carta
DOCUMENTOS_CIUDAD = 'Potosí'             # se usa si la Unidad no tiene ciudad
DOCUMENTOS_SECCION = 'Secc. Stria. Gral.'
DOCUMENTOS_LEMA = 'DISCIPLINA, VALOR Y VOCACIÓN DE SERVICIO'
# Clave para firmar (HMAC) cada documento. Si no se define se usa SECRET_KEY.
# Si esta clave cambia, los documentos ya emitidos dejan de verificar.
DOCUMENTOS_SELLO_KEY = os.environ.get('DOCUMENTOS_SELLO_KEY', '')

# En producción se asume HTTPS detrás de un proxy que reenvía X-Forwarded-Proto.
SECURE_SSL_REDIRECT = not DEBUG
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', '3600' if not DEBUG else '0'))
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https') if not DEBUG else None
SECURE_REFERRER_POLICY = 'same-origin'
