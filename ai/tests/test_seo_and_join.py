"""
Карта сайту, robots.txt і кнопка підписки на Telegram-канал:
- sitemap.xml: вітрина, bio-сторінки, товари з відео (без відео — ні);
- robots.txt посилається на sitemap;
- кнопка «Join us on Telegram» лише з https://t.me/… посиланням.
"""
import pytest

from ai.models import Video
from product_engine.models import Product

LINK = "https://s.click.aliexpress.com/e/_deal"


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.SITE_URL = "https://www.trendaideals.com"
    settings.TELEGRAM_CHANNEL_URL = ""


def make_product(with_video=True, **kwargs):
    data = dict(title="Gadget", price=5, affiliate_link=LINK)
    data.update(kwargs)
    product = Product.objects.bulk_create([Product(**data)])[0]

    if with_video:
        Video.objects.create(product=product, status="READY", video_path="x.mp4")

    return product


@pytest.mark.django_db
def test_sitemap_lists_public_pages(client):
    public = make_product()
    hidden = make_product(with_video=False)
    no_link = make_product(affiliate_link="")

    response = client.get("/sitemap.xml")
    xml = response.content.decode()

    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/xml")
    assert "<loc>https://www.trendaideals.com/</loc>" in xml
    assert "<loc>https://www.trendaideals.com/tiktok/</loc>" in xml
    assert f"<loc>https://www.trendaideals.com/{public.pk}/</loc>" in xml
    assert f"/{hidden.pk}/<" not in xml
    assert f"/{no_link.pk}/<" not in xml
    # Кнопки «Buy» в карті немає
    assert "/buy/" not in xml


@pytest.mark.django_db
def test_sitemap_lists_product_once_with_several_videos(client):
    product = make_product()
    Video.objects.create(product=product, status="READY", video_path="y.mp4")

    xml = client.get("/sitemap.xml").content.decode()

    assert xml.count(f"/{product.pk}/</loc>") == 1


def test_robots_points_to_sitemap(client):
    text = client.get("/robots.txt").content.decode()

    assert "Sitemap: https://www.trendaideals.com/sitemap.xml" in text
    assert "Disallow: /products/" in text


@pytest.mark.django_db
def test_join_button_shown_with_channel_url(client, settings):
    settings.TELEGRAM_CHANNEL_URL = "https://t.me/trendai_deals"
    product = make_product()

    for url in ["/", f"/{product.pk}/", "/instagram/"]:
        html = client.get(url).content.decode()
        assert 'href="https://t.me/trendai_deals"' in html, url
        assert "Join us on Telegram" in html


@pytest.mark.django_db
@pytest.mark.parametrize("value", ["", "https://evil.example.com/x", "javascript:alert(1)"])
def test_join_button_hidden_without_valid_url(client, settings, value):
    settings.TELEGRAM_CHANNEL_URL = value

    html = client.get("/").content.decode()

    assert "Join us on Telegram" not in html
