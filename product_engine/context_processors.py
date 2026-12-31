"""Дані для всіх публічних сторінок (public_base.html)."""
from django.conf import settings


def public_site(request):
    """
    Посилання на Telegram-канал для кнопки «Get daily deals».
    Лише https://t.me/… — інше значення вимикає кнопку.
    """
    url = (getattr(settings, "TELEGRAM_CHANNEL_URL", "") or "").strip()

    if not url.startswith("https://t.me/"):
        url = ""

    return {
        "telegram_channel_url": url,
        "amazon_disclosure": _has_amazon_offers(),
    }


def _has_amazon_offers():
    """Розкриття Amazon у футері — щойно на сайті є хоч одна кнопка Amazon."""
    from product_engine.models import ProductOffer

    if getattr(settings, "AMAZON_SEARCH_FALLBACK", True) and settings.AMAZON_ASSOCIATE_TAG:
        return True  # кнопка пошуку Amazon є на кожній сторінці товару

    try:
        return ProductOffer.objects.filter(
            merchant=ProductOffer.AMAZON, is_active=True
        ).exists()
    except Exception:
        return False
