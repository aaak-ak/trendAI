import os
from pathlib import Path
from dotenv import load_dotenv
import dj_database_url
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

from config.db_guard import check_database_safety

BASE_DIR = Path(__file__).resolve().parent.parent

# Завантаження .env
load_dotenv(dotenv_path=BASE_DIR / ".env")

# Безпека
DEBUG = os.getenv("DJANGO_DEBUG", "False").lower() == "true"

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        # Тільки для локальної розробки
        SECRET_KEY = "unsafe-dev-only-secret-key"
    else:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is not 'true'."
        )

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

    SECURE_SSL_REDIRECT = True

    SECURE_HSTS_SECONDS = 3600
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = False

ALLOWED_HOSTS = [host.strip() for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",") if host]

# AliExpress API
ALIEXPRESS_APP_KEY = os.getenv("ALIEXPRESS_APP_KEY")
ALIEXPRESS_APP_SECRET = os.getenv("ALIEXPRESS_APP_SECRET")
# Публічний Tracking ID з AliExpress Portals (не секрет), напр. trendai_telegram
ALIEXPRESS_TRACKING_ID = os.getenv("ALIEXPRESS_TRACKING_ID")
# Окремий Tracking ID для трафіку з TikTok (звіти AliExpress по каналах)
ALIEXPRESS_TIKTOK_TRACKING_ID = os.getenv(
    "ALIEXPRESS_TIKTOK_TRACKING_ID", "trendai_tiktok"
)
# Tracking ID для переходів із сайту без платформи (вітрина, короткі
# посилання www.trendaideals.com/253 з підписів Reels). Порожній — такі
# кліки йдуть на ALIEXPRESS_TRACKING_ID і в звітах рахуються як Telegram.
ALIEXPRESS_SITE_TRACKING_ID = os.getenv("ALIEXPRESS_SITE_TRACKING_ID", "").strip()

# Bio-сторінки для посилання в профілі: /<платформа>/ (напр. /instagram/).
# Кожна платформа — свій Tracking ID, щоб у звітах AliExpress було видно,
# звідки замовлення. TikTok бере посилання з Product.tiktok_link.
BIO_PLATFORMS = {
    "tiktok": {"name": "TikTok"},
    "instagram": {
        "name": "Instagram",
        "tracking_id": os.getenv(
            "ALIEXPRESS_INSTAGRAM_TRACKING_ID", "trendai_instagram"
        ),
    },
    "facebook": {
        "name": "Facebook",
        "tracking_id": os.getenv(
            "ALIEXPRESS_FACEBOOK_TRACKING_ID", "trendai_facebook"
        ),
    },
    "youtube": {
        "name": "YouTube",
        "tracking_id": os.getenv(
            "ALIEXPRESS_YOUTUBE_TRACKING_ID", "trendai_youtube"
        ),
    },
}

# Claude API (ключ: ANTHROPIC_API_KEY або `ant auth login` локально)
# Модель для генерації контенту; напр. claude-haiku-5-5 — дешевше.
AI_MODEL = os.getenv("AI_MODEL", "claude-opus-5-5")

# Фонові задачі (Celery). Брокер — Redis з REDIS_URL.
# Без REDIS_URL задачі виконуються одразу, у тому ж запиті (як раніше),
# тож сайт працює і без Redis/worker.
REDIS_URL = os.getenv("REDIS_URL", "")
CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_TASK_ALWAYS_EAGER = not REDIS_URL
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 14 * 60
CELERY_TASK_TIME_LIMIT = 15 * 60
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_IGNORE_RESULT = True


def _env_int(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


# Щоденний автоконвеєр (ai/pipeline.py).
# Вимкнений, доки PIPELINE_ENABLED=true (змінна сервісу worker на Railway).
PIPELINE_ENABLED = os.getenv("PIPELINE_ENABLED", "False").lower() == "true"
PIPELINE_HOUR = _env_int("PIPELINE_HOUR", 6)  # за Києвом
PIPELINE_DAILY_COUNT = _env_int("PIPELINE_DAILY_COUNT", 5)
PIPELINE_KEYWORDS_PER_DAY = _env_int("PIPELINE_KEYWORDS_PER_DAY", 3)
# Дешева модель для масової генерації; ручна генерація — AI_MODEL
PIPELINE_AI_MODEL = os.getenv("PIPELINE_AI_MODEL", "claude-haiku-5-5")

# Постійні витрати на місяць у USD (Railway, Cloudinary, домен…) для
# ранкового звіту: прибуток = комісія − AI − постійні. Порожнє — 0.
MONTHLY_FIXED_COSTS_USD = os.getenv("MONTHLY_FIXED_COSTS_USD", "")
PIPELINE_MIN_PRICE = 3
PIPELINE_MAX_PRICE = 60
# Категорії для ротації (через кому в змінній PIPELINE_KEYWORDS).
# Товари, зрозумілі з фото: дім, кухня, авто, телефон, тварини.
PIPELINE_KEYWORDS = [
    keyword.strip()
    for keyword in os.getenv(
        "PIPELINE_KEYWORDS",
        "kitchen gadgets,home organizer,car accessories,phone accessories,"
        "pet supplies,cleaning tools,led lights,beauty tools,"
        "travel accessories,fitness accessories",
    ).split(",")
    if keyword.strip()
]

# Слова в назві, через які товар не береться в пайплайн і не показується
# на вітрині (product_engine/quality.py). Ціле слово/фраза, без регістру.
# Додаткові — через кому в PIPELINE_BLOCKED_WORDS_EXTRA.
PIPELINE_BLOCKED_WORDS = [
    # Запчастини й ремонт: не купують з коротких відео
    "motherboard", "mainboard", "logic board", "flex cable", "screen assembly",
    "lcd screen", "digitizer", "spare part", "spare parts", "repair part",
    "replacement part", "replacement parts", "component", "components",
    # Чужі бренди й персонажі: ризик підробки і блокування в Meta
    "official merch", "merch", "anime", "cosplay", "cartoon character",
    "pokemon", "disney", "marvel", "hello kitty", "sanrio", "kuromi",
    "naruto", "one piece", "genshin", "tamagotchi", "love and deepspace",
    "harry potter", "barbie", "minecraft", "spiderman", "spider-man",
    # Одяг з розмірами й підліткове: повернення, чутлива тематика
    "pajama", "pajamas", "pyjama", "dress", "skirt", "lingerie", "underwear",
    "bra", "bikini", "swimsuit", "leggings", "hoodie", "t-shirt", "teenage",
    "teen", "girls clothing", "boys clothing",
    # Не для англомовної аудиторії
    "chinese songs", "dj mp3", "mp3 songs", "new songs",
    # Заборонене або ризиковане в рекламі
    "vape", "e-cigarette", "sexy", "adult toy", "erotic", "stun gun",
    "pepper spray", "taser", "self defense", "weight loss", "slimming",
    "fat burning",
]
PIPELINE_BLOCKED_WORDS += [
    word.strip().lower()
    for word in os.getenv("PIPELINE_BLOCKED_WORDS_EXTRA", "").split(",")
    if word.strip()
]

# Video Factory (ai/video_factory.py): вертикальні відео для TikTok,
# Instagram/Facebook Reels і YouTube Shorts.
# Ціна у відео застаріває (відео живе місяцями, ціна AliExpress — ні),
# а «стара ціна» продавців часто завищена. Тому за замовчуванням вимкнено:
# замість ціни — сцена «CHECK TODAY'S PRICE».
VIDEO_SHOW_PRICE = os.getenv("VIDEO_SHOW_PRICE", "False").lower() == "true"
# Шрифти за пріоритетом: Montserrat ExtraBold (OFL, кладеться в assets/fonts),
# інакше DejaVu Sans Bold (є в Docker-образі)
VIDEO_FONT_PATHS = [
    BASE_DIR / "assets" / "fonts" / "Montserrat-ExtraBold.ttf",
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
]
# Фонова музика: треки з ліцензією на комерційне використання лежать
# у папці Cloudinary VIDEO_MUSIC_CLOUDINARY_FOLDER (не в репозиторії —
# він публічний). "" — вимкнути. VIDEO_MUSIC_DIR — лише для розробки
# (у .gitignore). Немає треків — тиха доріжка.
VIDEO_MUSIC_CLOUDINARY_FOLDER = os.getenv("VIDEO_MUSIC_CLOUDINARY_FOLDER", "music")
VIDEO_MUSIC_DIR = BASE_DIR / "assets" / "music"
VIDEO_MUSIC_VOLUME = 0.3

# Особисті сповіщення власнику (готові відео, підсумки, помилки).
# ID свого чату — у @userinfobot; спершу натисніть Start у своєму боті.
TELEGRAM_ADMIN_CHAT_ID = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "")

# Публічна адреса сайту. Пости в Telegram-каналі ведуть через наш
# редирект (<SITE_URL>/products/<id>/buy/?src=telegram) — так рахуються
# кліки з каналу. SITE_URL="" — запасний варіант: напряму на AliExpress.
SITE_URL = os.getenv("SITE_URL", "https://www.trendaideals.com").rstrip("/")

# Хост для коротких посилань у підписах (www.trendaideals.com/253).
# Порожній — береться з SITE_URL. Після переходу на постійний домен
# досить змінити SITE_URL / SHORT_LINK_HOST.
SHORT_LINK_HOST = os.getenv("SHORT_LINK_HOST", "").strip()

# Amazon Associates (US): наш тег у посиланнях (публічний, не секрет).
# Задано — повні посилання amazon.com в адмінці мають містити tag=<тег>.
AMAZON_ASSOCIATE_TAG = os.getenv("AMAZON_ASSOCIATE_TAG", "trendaideals-20").strip()
# Товар без ручного посилання Amazon — кнопка пошуку Amazon з нашим тегом
AMAZON_SEARCH_FALLBACK = os.getenv("AMAZON_SEARCH_FALLBACK", "1") == "1"

# Публічне посилання на Telegram-канал (https://t.me/…) для кнопки
# «Get daily deals» на сайті. Порожнє — кнопки немає.
TELEGRAM_CHANNEL_URL = os.getenv("TELEGRAM_CHANNEL_URL", "").strip()

# Пошта для запитів щодо даних на /privacy/ (публічна, лише в env —
# не в репозиторії). Порожня — сторінка пропонує писати на сторінку Facebook.
PRIVACY_CONTACT_EMAIL = os.getenv("PRIVACY_CONTACT_EMAIL", "").strip()
PRIVACY_FACEBOOK_PAGE_URL = os.getenv(
    "PRIVACY_FACEBOOK_PAGE_URL",
    "https://www.facebook.com/profile.php?id=1448064191734409",
)

# Автопублікація Reels в Instagram і на сторінку Facebook (Meta Graph API).
# META_PAGE_ACCESS_TOKEN — секрет (безстроковий токен сторінки), лише в env.
# Вимкнено, доки META_AUTOPUBLISH не true. Відео виходять по одному
# в години META_PUBLISH_HOURS (за Києвом), а не всі разом.
META_AUTOPUBLISH = os.getenv("META_AUTOPUBLISH", "False").lower() == "true"
META_GRAPH_VERSION = os.getenv("META_GRAPH_VERSION", "v24.0")
META_PAGE_ACCESS_TOKEN = os.getenv("META_PAGE_ACCESS_TOKEN", "")
META_PAGE_ID = os.getenv("META_PAGE_ID", "")
META_IG_USER_ID = os.getenv("META_IG_USER_ID", "")
META_PUBLISH_HOURS = sorted({
    int(hour) for hour in os.getenv("META_PUBLISH_HOURS", "9,12,15,18,21").split(",")
    if hour.strip().isdigit() and 0 <= int(hour) <= 23
}) or [12]
META_MAX_HASHTAGS = _env_int("META_MAX_HASHTAGS", 5)

# Аналітика заробітку: звіт замовлень AliExpress щоранку (за Києвом)
EARNINGS_REPORT_HOUR = _env_int("EARNINGS_REPORT_HOUR", 7)
EARNINGS_SYNC_DAYS = _env_int("EARNINGS_SYNC_DAYS", 30)

# Статистика Reels з Meta (ai/insights.py): щоранку перед звітом,
# для Reels за останні INSIGHTS_DAYS днів
INSIGHTS_HOUR = _env_int("INSIGHTS_HOUR", 6)
INSIGHTS_MINUTE = _env_int("INSIGHTS_MINUTE", 40)
INSIGHTS_DAYS = _env_int("INSIGHTS_DAYS", 30)

# Щоденний «пульс» системи в Telegram (після конвеєра, до першого слоту Reels)
HEARTBEAT_HOUR = _env_int("HEARTBEAT_HOUR", 8)

CELERY_TIMEZONE = "Europe/Kyiv"
CELERY_BEAT_SCHEDULE = {
    "daily-pipeline": {
        "task": "ai.tasks.run_daily_pipeline",
        "schedule": crontab(hour=PIPELINE_HOUR, minute=0),
    },
    "daily-earnings-report": {
        "task": "ai.tasks.run_daily_earnings_report",
        "schedule": crontab(hour=EARNINGS_REPORT_HOUR, minute=0),
    },
    "daily-reel-insights": {
        "task": "ai.tasks.run_reel_insights",
        "schedule": crontab(hour=INSIGHTS_HOUR, minute=INSIGHTS_MINUTE),
    },
    "daily-heartbeat": {
        "task": "ai.tasks.run_daily_heartbeat",
        "schedule": crontab(hour=HEARTBEAT_HOUR, minute=0),
    },
    # Публікує Reels, чий слот настав (нічого не робить без META_AUTOPUBLISH)
    "publish-due-reels": {
        "task": "ai.tasks.run_publish_due",
        "schedule": crontab(minute="*/10"),
    },
}

# Довіряти Railway-проксі
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# CSRF Trusted Origins
CSRF_TRUSTED_ORIGINS = [
    'https://web-production-1ee3e7.up.railway.app',
    'https://*.railway.app',
]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Application definition
INSTALLED_APPS = [
    # Django core
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    #файли з ImageField будуть зберігатися у Cloudinary
    'cloudinary',
    'cloudinary_storage',

    # Third-party
    'rest_framework',
    'django_extensions',

    # Your apps
    'product_engine',
    'campaigns',
    'ai',
    'analytics',
    'trends',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

# Вхід для @login_required (стандартна сторінка входу адмінки)
LOGIN_URL = "/admin/login/"

# Django REST Framework: API доступне лише staff-користувачам
REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAdminUser",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
}

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / "templates"],  # глобальні шаблони
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'product_engine.context_processors.public_site',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Database

# Локально (DEBUG=True) — лише локальна база, щоб випадково не змінити прод
check_database_safety(
    os.getenv("DATABASE_URL"),
    debug=DEBUG,
    allow_remote=os.getenv("ALLOW_REMOTE_DB", "False").lower() == "true",
)

DATABASES = {
    "default": dj_database_url.config(
        default=os.getenv("DATABASE_URL")
    )
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
]

CLOUDINARY_STORAGE = {
    'CLOUD_NAME': os.getenv('CLOUDINARY_CLOUD_NAME'),
    'API_KEY': os.getenv('CLOUDINARY_API_KEY'),
    'API_SECRET': os.getenv('CLOUDINARY_API_SECRET')
}
DEFAULT_FILE_STORAGE = 'cloudinary_storage.storage.MediaCloudinaryStorage'

# Internationalization
LANGUAGE_CODE = 'en'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# підтримка багатьох мов
LANGUAGES = [
    ('en', 'English'),
    ('de', 'Deutsch'),
    ('uk', 'Українська'),
    ('fr', 'Français'),
    ('es', 'Español'),
    ('it', 'Italiano'),
    ('ja', '日本語'),
]

LOCALE_PATHS = [
    BASE_DIR / 'locale',
]

# Static & Media files
STATIC_URL = '/static/'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
