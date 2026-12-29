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

    return {"telegram_channel_url": url}
