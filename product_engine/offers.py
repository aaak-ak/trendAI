"""
Пропозиції інших магазинів (ProductOffer): перевірка посилань і дані
для кнопок на сторінці товару.

- Посилання лише https і лише з доменів свого магазину.
- Amazon: якщо задано AMAZON_ASSOCIATE_TAG, повне посилання amazon.com
  має містити tag=<наш тег> (короткі amzn.to з SiteStripe — без перевірки).
"""
from urllib.parse import parse_qs, urlparse

from django.conf import settings

LABELS = {
    "amazon": "📦 Also on Amazon",
    "ebay": "🏷 Also on eBay",
    "walmart": "🛍 Also on Walmart",
    "temu": "🧡 Also on Temu",
}


def _host_allowed(host, allowed):
    host = (host or "").lower()
    return any(host == name or host.endswith("." + name) for name in allowed)


def offer_url_error(merchant, url):
    """Текст помилки або None, якщо посилання підходить магазину."""
    from product_engine.models import ProductOffer

    allowed = ProductOffer.HOSTS.get(merchant)

    if not allowed:
        return "Unknown store."

    parsed = urlparse(url or "")

    if parsed.scheme != "https" or not _host_allowed(parsed.hostname, allowed):
        return f"Link must start with https:// and be on {', '.join(allowed)}."

    tag = getattr(settings, "AMAZON_ASSOCIATE_TAG", "")

    if (
        merchant == ProductOffer.AMAZON
        and tag
        and _host_allowed(parsed.hostname, ("amazon.com",))
        and parse_qs(parsed.query).get("tag", [""])[0] != tag
    ):
        return f"Amazon link must contain tag={tag} (copy it from SiteStripe)."

    return None


def active_offers(product):
    """Кнопки для сторінки товару: [{merchant, url, label}]."""
    offers = []

    for offer in product.offers.filter(is_active=True):
        if offer_url_error(offer.merchant, offer.url):
            continue

        offers.append({
            "merchant": offer.merchant,
            "url": offer.url,
            "label": LABELS.get(offer.merchant, offer.get_merchant_display()),
        })

    return offers
