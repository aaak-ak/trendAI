"""
Пропозиції інших магазинів (Amazon, eBay…) на сторінці товару:
- посилання лише https з доменів магазину; Amazon — з нашим тегом;
- кнопка веде прямо в магазин, клік рахується через sendBeacon (POST);
- розкриття Amazon на сторінці й у футері, лише коли є кнопка Amazon;
- сторінка товару індексується (без noindex);
- у ранковому звіті — кліки по магазинах.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import ValidationError

from ai import earnings
from ai.models import Video
from analytics.models import ClickEvent
from product_engine.models import Product, ProductOffer
from product_engine.offers import offer_url_error

AMAZON_URL = "https://www.amazon.com/dp/B0TEST1234?tag=trendaideals-20&linkCode=ll1"
DISCLOSURE = "As an Amazon Associate I earn from qualifying purchases."
BROWSER = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15"


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.SITE_URL = "https://www.trendaideals.com"
    settings.AMAZON_ASSOCIATE_TAG = "trendaideals-20"


@pytest.fixture
def product(db):
    product = Product.objects.bulk_create([
        Product(title="Spice Rack", price=5,
                affiliate_link="https://s.click.aliexpress.com/e/_x")
    ])[0]
    Video.objects.create(product=product, status="READY", video_path="x.mp4")
    return product


# ---------- Перевірка посилань ----------

@pytest.mark.parametrize("merchant, url", [
    ("amazon", AMAZON_URL),
    ("amazon", "https://amzn.to/3AbCdEf"),
    ("ebay", "https://www.ebay.com/itm/1234567890?campid=5339"),
    ("walmart", "https://www.walmart.com/ip/123"),
    ("temu", "https://www.temu.com/goods.html?goods_id=1"),
])
def test_valid_offer_urls(merchant, url):
    assert offer_url_error(merchant, url) is None


@pytest.mark.parametrize("merchant, url", [
    ("amazon", "http://www.amazon.com/dp/B0TEST1234?tag=trendaideals-20"),
    ("amazon", "https://www.amazon.com/dp/B0TEST1234"),
    ("amazon", "https://www.amazon.com/dp/B0TEST1234?tag=someone-20"),
    ("amazon", "https://amazon.com.evil.example/dp/B0?tag=trendaideals-20"),
    ("amazon", "https://www.ebay.com/itm/1"),
    ("ebay", "https://evil.example/ebay.com"),
    ("myspace", "https://myspace.com"),
    ("amazon", ""),
])
def test_invalid_offer_urls(merchant, url):
    assert offer_url_error(merchant, url)


def test_model_clean_rejects_bad_url(product):
    offer = ProductOffer(product=product, merchant="amazon",
                         url="https://www.amazon.com/dp/B0TEST1234")

    with pytest.raises(ValidationError):
        offer.full_clean()


# ---------- Сторінка товару ----------

def test_landing_shows_amazon_button_and_disclosure(client, product):
    ProductOffer.objects.create(product=product, merchant="amazon", url=AMAZON_URL)

    html = client.get(f"/{product.pk}/?src=instagram").content.decode()

    assert "📦 Also on Amazon" in html
    assert 'href="https://www.amazon.com/dp/B0TEST1234?tag=trendaideals-20&amp;linkCode=ll1"' in html
    assert f'data-track="/products/{product.pk}/go/amazon/?src=instagram"' in html
    assert html.count(DISCLOSURE) == 2          # біля кнопки і у футері
    assert "noindex" not in html


def test_landing_without_offers_has_no_amazon_text(client, product, settings):
    settings.AMAZON_SEARCH_FALLBACK = False
    ProductOffer.objects.create(product=product, merchant="amazon",
                                url=AMAZON_URL, is_active=False)

    html = client.get(f"/{product.pk}/").content.decode()

    assert "Also on Amazon" not in html
    assert DISCLOSURE not in html


def test_footer_disclosure_on_other_pages(client, product):
    ProductOffer.objects.create(product=product, merchant="amazon", url=AMAZON_URL)

    assert DISCLOSURE in client.get("/").content.decode()


# ---------- Лічильник кліків ----------

def test_offer_click_records_merchant_and_platform(client, product):
    response = client.post(
        f"/products/{product.pk}/go/amazon/?src=tiktok", HTTP_USER_AGENT=BROWSER
    )

    assert response.status_code == 204
    event = ClickEvent.objects.get()
    assert (event.merchant, event.platform, event.is_bot) == ("amazon", "tiktok", False)


def test_offer_click_requires_post(client, product):
    assert client.get(f"/products/{product.pk}/go/amazon/").status_code == 405
    assert not ClickEvent.objects.exists()


def test_offer_click_unknown_merchant_is_404(client, product):
    assert client.post(f"/products/{product.pk}/go/myspace/").status_code == 404


def test_offer_click_from_bot_is_flagged(client, product):
    client.post(f"/products/{product.pk}/go/ebay/",
                HTTP_USER_AGENT="Mozilla/5.0 (compatible; Googlebot/2.1)")

    assert ClickEvent.objects.get().is_bot is True


def test_aliexpress_buy_still_records_aliexpress(client, product):
    client.get(f"/products/{product.pk}/buy/", HTTP_USER_AGENT=BROWSER)

    assert ClickEvent.objects.get().merchant == "aliexpress"


# ---------- Звіт ----------

def test_report_shows_store_split(product):
    kyiv = ZoneInfo("Europe/Kyiv")
    yesterday = datetime(2026, 12, 20, 12, 0, tzinfo=kyiv)

    for merchant in ["aliexpress", "aliexpress", "amazon"]:
        event = ClickEvent.objects.create(product=product, platform="site",
                                          merchant=merchant, visitor_hash="v")
        ClickEvent.objects.filter(pk=event.pk).update(created_at=yesterday)

    text = earnings.build_report(now=datetime(2026, 12, 21, 7, 0, tzinfo=kyiv))

    assert "🛍 Магазини: AliExpress 2 · Amazon 1" in text


def test_report_hides_store_line_with_only_aliexpress(product):
    kyiv = ZoneInfo("Europe/Kyiv")
    event = ClickEvent.objects.create(product=product, platform="site", visitor_hash="v")
    ClickEvent.objects.filter(pk=event.pk).update(
        created_at=datetime(2026, 12, 20, 12, 0, tzinfo=kyiv)
    )

    text = earnings.build_report(now=datetime(2026, 12, 21, 7, 0, tzinfo=kyiv))

    assert "Магазини" not in text


def test_admin_offer_checkbox_has_clear_label(admin_client, product):
    response = admin_client.get(f"/admin/product_engine/product/{product.pk}/change/")

    assert response.status_code == 200
    assert "Показувати на сайті" in response.content.decode()


def test_admin_search_by_product_number(admin_client, product):
    other = Product.objects.create(title=f"Item number {product.pk}", price=1)

    for term in (str(product.pk), f"#{product.pk}"):
        response = admin_client.get("/admin/product_engine/product/", {"q": term})
        ids = [p.pk for p in response.context["cl"].result_list]
        assert ids == [product.pk]

    assert other.pk != product.pk


def test_admin_amazon_filter(admin_client, product):
    plain = Product.objects.create(title="No offer", price=1)
    ProductOffer.objects.create(
        product=product, merchant="amazon",
        url="https://www.amazon.com/dp/B000000000?tag=trendaideals-20",
    )

    yes = admin_client.get("/admin/product_engine/product/", {"amazon": "yes"})
    no = admin_client.get("/admin/product_engine/product/", {"amazon": "no"})

    assert [p.pk for p in yes.context["cl"].result_list] == [product.pk]
    assert product.pk not in [p.pk for p in no.context["cl"].result_list]
    assert plain.pk in [p.pk for p in no.context["cl"].result_list]


# ---------- Кнопка пошуку Amazon ----------

@pytest.mark.parametrize("title, query", [
    ("2PCS Car Seat Gap Filler Between Seats Console Organizer", "car seat gap filler between seats"),
    ("Foldable Magnetic Car Phone Holder with Large Vacuum Suction Cup", "foldable magnetic car phone holder"),
    ("24Pcs/Set Car Cable Clips, 3.4mm Wire Organizer", "car cable clips"),
    ("1-Pack Portable Phone Stand – Adjustable Desktop Holder", "portable phone stand"),
    ("10/20/50PCS Cable Organizer Clips Wire Winder", "cable organizer clips wire winder"),
    ("2026 New Upgrade Choice Automatic Soap Dispenser", "automatic soap dispenser"),
    ("", ""),
])
def test_search_query(title, query):
    from product_engine.offers import search_query

    assert search_query(title) == query


def test_landing_without_offer_shows_amazon_search(client, product):
    html = client.get(f"/{product.pk}/").content.decode()

    assert "Compare price on Amazon" in html
    assert "https://www.amazon.com/s?k=spice+rack&amp;tag=trendaideals-20" in html
    assert "As an Amazon Associate" in html
    assert 'target="_blank"' in html


def test_manual_offer_replaces_amazon_search(client, product):
    ProductOffer.objects.create(product=product, merchant="amazon", url=AMAZON_URL)

    html = client.get(f"/{product.pk}/").content.decode()

    assert "Also on Amazon" in html
    assert "Compare price on Amazon" not in html


def test_amazon_search_can_be_disabled(client, product, settings):
    settings.AMAZON_SEARCH_FALLBACK = False

    html = client.get(f"/{product.pk}/").content.decode()

    assert "Compare price on Amazon" not in html


# ---------- Bio-сторінки (/instagram/, /facebook/) ----------

def test_bio_found_product_has_store_buttons(client, product, settings):
    settings.BIO_PLATFORMS = {"instagram": {"name": "Instagram", "tracking_id": ""}}

    html = client.get("/instagram/", {"n": product.pk}).content.decode()

    assert "Compare price on Amazon" in html
    assert f"/products/{product.pk}/go/amazon/?src=instagram" in html
    assert "As an Amazon Associate" in html
    assert "sendBeacon" in html


def test_bio_without_search_has_no_store_buttons(client, product, settings):
    settings.BIO_PLATFORMS = {"instagram": {"name": "Instagram", "tracking_id": ""}}

    html = client.get("/instagram/").content.decode()

    assert "Compare price on Amazon" not in html
