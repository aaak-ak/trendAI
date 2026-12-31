"""
Пропозиції інших магазинів (ProductOffer): перевірка посилань і дані
для кнопок на сторінці товару.

- Посилання лише https і лише з доменів свого магазину.
- Amazon: якщо задано AMAZON_ASSOCIATE_TAG, повне посилання amazon.com
  має містити tag=<наш тег> (короткі amzn.to з SiteStripe — без перевірки).
- Товар без ручного посилання Amazon отримує кнопку «Compare on Amazon»:
  пошук Amazon за короткою назвою з нашим тегом (AMAZON_SEARCH_FALLBACK).
  Ціни Amazon не показуємо — правила Associates це забороняють без API.
"""
import re
from urllib.parse import parse_qs, urlencode, urlparse

from django.conf import settings

LABELS = {
    "amazon": "📦 Also on Amazon",
    "amazon_search": "🔍 Compare price on Amazon",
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


# Кількість і пакування («2PCS», «10/20/50pcs», «24Pcs/Set») та рекламні слова
_QUANTITY = re.compile(
    r"^\d+([/-]\d+)*-?(pcs?|pack|set|pieces?)?(/set)?$|^(pcs?|pack|set)$"
)
_FILLER = {"new", "upgrade", "upgraded", "hot", "sale", "2025", "2026", "2027",
           "style", "fashion", "high", "quality", "choice", "pcs/set"}
# Усе після цих слів — уточнення («with…», «for iPhone…»), для пошуку зайве
_CUT = re.compile(r"\s(?:with|for|compatible)\s|[,(|–—]|\s-\s", re.IGNORECASE)

SEARCH_WORDS = 6


def search_query(title):
    """Коротка назва для пошуку в іншому магазині: 'car seat gap filler'."""
    head = _CUT.split(title or "", maxsplit=1)[0].replace("'s ", " ")
    words = []

    for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9/+.-]*", head.lower()):
        word = word.strip(".-/")
        if not word or word in _FILLER or _QUANTITY.match(word):
            continue
        words.append(word)

    return " ".join(words[:SEARCH_WORDS])


def amazon_search_url(product):
    """Пошук Amazon з нашим тегом або None (немає тегу чи назви)."""
    tag = getattr(settings, "AMAZON_ASSOCIATE_TAG", "")
    query = search_query(product.title)

    if not tag or not query:
        return None

    return "https://www.amazon.com/s?" + urlencode({"k": query, "tag": tag})


def offers_with_fallback(product):
    """
    Кнопки магазинів для сторінки товару: ручні пропозиції, а якщо
    Amazon серед них немає — пошук Amazon (AMAZON_SEARCH_FALLBACK).
    """
    offers = active_offers(product)

    if (
        getattr(settings, "AMAZON_SEARCH_FALLBACK", True)
        and not any(o["merchant"] == "amazon" for o in offers)
    ):
        url = amazon_search_url(product)
        if url:
            offers.append({
                "merchant": "amazon",
                "url": url,
                "label": LABELS["amazon_search"],
            })

    return offers
