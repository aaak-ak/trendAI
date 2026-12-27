"""
Bio-сторінки платформ (/tiktok/, /instagram/, /facebook/, /youtube/):
- кожна сторінка відкривається, кнопки ведуть на ?src=<платформа>;
- перший клік створює посилання з Tracking ID платформи, далі — з бази;
- збій AliExpress — запасне звичайне посилання;
- TikTok як і раніше бере Product.tiktok_link, без запитів до API;
- невідома платформа — 404.

Реальних запитів до AliExpress немає.
"""
from unittest import mock

import pytest

from ai import aliexpress_service
from ai.aliexpress_service import ensure_platform_link
from ai.models import Video
from product_engine.models import PlatformLink, Product

DEFAULT_LINK = "https://s.click.aliexpress.com/e/_telegram"
INSTAGRAM_LINK = "https://s.click.aliexpress.com/e/_instagram"
TIKTOK_LINK = "https://s.click.aliexpress.com/e/_tiktok"

PLATFORMS = ["tiktok", "instagram", "facebook", "youtube"]


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False


def make_product(**kwargs):
    data = dict(
        title="Gadget",
        price=5,
        aliexpress_id="7777",
        affiliate_link=DEFAULT_LINK,
        image_url="https://img.example.com/g.jpg",
    )
    data.update(kwargs)
    return Product.objects.bulk_create([Product(**data)])[0]


@pytest.fixture
def product(db):
    return make_product()


@pytest.fixture
def with_video(product):
    Video.objects.create(product=product, status="READY", video_path="x.mp4")
    return product


# ---------- Сторінки ----------

@pytest.mark.parametrize("platform", PLATFORMS)
def test_bio_page_for_each_platform(client, with_video, platform):
    response = client.get(f"/{platform}/")
    html = response.content.decode()

    assert response.status_code == 200
    assert response.context["platform"] == platform
    assert f"/products/{with_video.pk}/buy/?src={platform}" in html
    # Ціни на сторінці немає — вона швидко застаріває
    assert "$ 5" not in html


def test_bio_page_search_by_number(client, with_video):
    response = client.get(f"/instagram/?n=%23{with_video.pk}")

    assert response.context["found"] == with_video
    assert 'action="/instagram/"' in response.content.decode()


def test_unknown_platform_is_404(client, db):
    assert client.get("/myspace/").status_code == 404


# ---------- ensure_platform_link ----------

def test_platform_link_generated_once_with_tracking_id(settings, product):
    settings.BIO_PLATFORMS = {
        "instagram": {"name": "Instagram", "tracking_id": "trendai_instagram"},
    }

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link",
        return_value=INSTAGRAM_LINK,
    ) as generate:
        assert ensure_platform_link(product, "instagram") == INSTAGRAM_LINK
        assert ensure_platform_link(product, "instagram") == INSTAGRAM_LINK

    generate.assert_called_once_with(
        "https://www.aliexpress.com/item/7777.html", "trendai_instagram"
    )
    assert PlatformLink.objects.get(
        product=product, platform="instagram"
    ).url == INSTAGRAM_LINK


@pytest.mark.parametrize("behaviour", ["none", "exception"])
def test_platform_link_failure_is_safe(product, behaviour):
    kwargs = (
        {"return_value": None}
        if behaviour == "none"
        else {"side_effect": RuntimeError("network down")}
    )

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link", **kwargs
    ):
        assert ensure_platform_link(product, "facebook") is None

    assert not PlatformLink.objects.exists()


def test_platform_link_skips_without_aliexpress_id(db):
    product = make_product(aliexpress_id=None)

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        assert ensure_platform_link(product, "youtube") is None

    generate.assert_not_called()


def test_platform_link_skips_without_tracking_id(settings, product):
    settings.BIO_PLATFORMS = {"youtube": {"name": "YouTube", "tracking_id": ""}}

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        assert ensure_platform_link(product, "youtube") is None

    generate.assert_not_called()


# ---------- Кнопка Buy ----------

def test_buy_from_instagram_uses_platform_link(client, product):
    with mock.patch.object(
        aliexpress_service, "generate_promotion_link",
        return_value=INSTAGRAM_LINK,
    ):
        response = client.get(f"/products/{product.pk}/buy/?src=instagram")

    assert response.status_code == 302
    assert response.url == INSTAGRAM_LINK


def test_buy_uses_saved_link_without_api(client, product):
    PlatformLink.objects.create(
        product=product, platform="facebook", url=INSTAGRAM_LINK
    )

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        response = client.get(f"/products/{product.pk}/buy/?src=facebook")

    generate.assert_not_called()
    assert response.url == INSTAGRAM_LINK


def test_buy_falls_back_when_api_fails(client, product):
    with mock.patch.object(
        aliexpress_service, "generate_promotion_link", return_value=None
    ):
        response = client.get(f"/products/{product.pk}/buy/?src=youtube")

    assert response.url == DEFAULT_LINK


def test_buy_from_tiktok_never_calls_api(client, db):
    with_link = make_product(tiktok_link=TIKTOK_LINK)
    without_link = make_product()

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        first = client.get(f"/products/{with_link.pk}/buy/?src=tiktok")
        second = client.get(f"/products/{without_link.pk}/buy/?src=tiktok")

    generate.assert_not_called()
    assert first.url == TIKTOK_LINK
    assert second.url == DEFAULT_LINK


def test_buy_unknown_source_uses_default_link(client, product):
    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        response = client.get(f"/products/{product.pk}/buy/?src=evil")

    generate.assert_not_called()
    assert response.url == DEFAULT_LINK


# ---------- Tracking ID сайту (вітрина, короткі посилання) ----------

SITE_LINK = "https://s.click.aliexpress.com/e/_site"


@pytest.mark.parametrize("query", ["", "?src=evil"])
def test_buy_from_site_uses_site_tracking_id(client, settings, product, query):
    settings.ALIEXPRESS_SITE_TRACKING_ID = "trendai_site"

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link", return_value=SITE_LINK,
    ) as generate:
        response = client.get(f"/products/{product.pk}/buy/{query}")

    generate.assert_called_once_with(
        "https://www.aliexpress.com/item/7777.html", "trendai_site"
    )
    assert response.url == SITE_LINK
    assert PlatformLink.objects.get(product=product, platform="site").url == SITE_LINK


def test_buy_from_site_without_site_id_uses_default(client, settings, product):
    settings.ALIEXPRESS_SITE_TRACKING_ID = ""

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        response = client.get(f"/products/{product.pk}/buy/")

    generate.assert_not_called()
    assert response.url == DEFAULT_LINK


def test_buy_from_telegram_keeps_default_link(client, settings, product):
    settings.ALIEXPRESS_SITE_TRACKING_ID = "trendai_site"

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        response = client.get(f"/products/{product.pk}/buy/?src=telegram")

    generate.assert_not_called()
    assert response.url == DEFAULT_LINK


def test_buy_from_site_falls_back_when_api_fails(client, settings, product):
    settings.ALIEXPRESS_SITE_TRACKING_ID = "trendai_site"

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link", return_value=None
    ):
        response = client.get(f"/products/{product.pk}/buy/")

    assert response.url == DEFAULT_LINK
