"""
Запис кліків «Buy» як подій (ClickEvent).

- Платформа — з ?src= (лише відомі значення), без src — "site".
- Боти (прев'ю посилань у Telegram, Facebook, пошуковики) позначаються
  is_bot і не входять у звіти та старий лічильник Analytics.clicks.
- IP не зберігається: visitor_hash = sha256(SECRET_KEY + дата + IP + браузер),
  тож унікальних відвідувачів видно лише в межах доби.

Запис кліку ніколи не ламає перехід на AliExpress.
"""
import hashlib
import re

from django.conf import settings
from django.db.models import F
from django.utils import timezone

from analytics.models import Analytics, ClickEvent

SITE = "site"
OTHER = "other"

# "compatible;" — так підписуються сканери (Dataprovider, BuiltWith,
# meta-webindexer…); сучасні браузери цього слова не мають.
# "iPhone OS 13_2_3 … Version/13.0.3" — типовий UA емуляції iPhone
# у Chrome DevTools / headless-скраперах: реальних iOS 13 у 2026 майже немає.
BOT_PATTERN = re.compile(
    r"bot|crawl|spider|slurp|preview|facebookexternalhit|facebot|whatsapp|"
    r"skypeuripreview|vkshare|embedly|headless|python-requests|"
    r"curl|wget|httpclient|okhttp|go-http|"
    r"compatible;|dataprovider|builtwith|webindexer|"
    r"iPhone OS 13_2_3 like Mac OS X\).*Version/13\.0\.3",
    re.IGNORECASE,
)


def known_platforms():
    return set(getattr(settings, "BIO_PLATFORMS", {})) | {"telegram"}


def platform_from_source(source):
    source = (source or "").strip().lower()

    if not source:
        return SITE

    return source if source in known_platforms() else OTHER


def is_bot(user_agent):
    return bool(user_agent) and bool(BOT_PATTERN.search(user_agent))


def client_ip(request):
    # Railway стоїть за проксі: справжній IP — перший у X-Forwarded-For
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")

    if forwarded:
        return forwarded.split(",")[0].strip()

    return request.META.get("REMOTE_ADDR", "")


def visitor_hash(ip, user_agent, day=None):
    day = day or timezone.localdate()
    raw = f"{settings.SECRET_KEY}|{day.isoformat()}|{ip}|{user_agent}"
    return hashlib.sha256(raw.encode()).hexdigest()


def record_click(request, product, source=None, merchant="aliexpress"):
    """ClickEvent або None (помилка лише пишеться в лог)."""
    try:
        user_agent = request.META.get("HTTP_USER_AGENT", "")
        bot = is_bot(user_agent)

        event = ClickEvent.objects.create(
            product=product,
            platform=platform_from_source(source),
            merchant=merchant,
            is_bot=bot,
            visitor_hash=visitor_hash(client_ip(request), user_agent),
            user_agent=user_agent[:300],
        )

        if not bot:
            # Старий лічильник для /analytics/ — атомарно, без втрат
            # (рядків на товар може бути кілька — панель бере перший)
            analytics = (
                Analytics.objects.filter(product=product).order_by("id").first()
                or Analytics.objects.create(product=product)
            )
            Analytics.objects.filter(pk=analytics.pk).update(
                clicks=F("clicks") + 1
            )

        return event

    except Exception as e:
        print(f"CLICK TRACKING ERROR (product {product.pk}): {type(e).__name__}: {e}")
        return None
