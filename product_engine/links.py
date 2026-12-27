"""
Короткі посилання на товар і рядок товару для підписів до відео.

- short_link(253) → "www.trendaideals.com/253" — легко ввести вручну;
  веде на публічну сторінку товару (product_engine.views.product_landing).
- caption_line(253) → рядок для підписів Reels / TikTok, БЕЗ «#»:
  у соцмережах «#253» стає хештегом і веде в пошук, а не до товару.

Хост береться з SHORT_LINK_HOST (або з SITE_URL), тож зміна домену —
лише зміна змінної оточення.
"""
from django.conf import settings


def short_link_host():
    host = getattr(settings, "SHORT_LINK_HOST", "") or ""

    if not host:
        site_url = getattr(settings, "SITE_URL", "") or ""
        host = site_url.split("://", 1)[-1]

    return host.strip().strip("/")


def short_link(product_id):
    """«www.trendaideals.com/253» або "" (якщо сайт не налаштовано)."""
    host = short_link_host()

    return f"{host}/{product_id}" if host and product_id else ""


def caption_line(product_id):
    """Рядок товару в підписі: номер без «#» + коротке посилання."""
    link = short_link(product_id)

    if link:
        return f"🛒 Product {product_id} → {link} (link in bio)"

    return f"🛒 Product {product_id} — link in bio"
