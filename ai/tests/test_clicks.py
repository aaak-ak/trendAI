"""
Лічильник кліків по платформах (ClickEvent):
- кожен клік «Buy» записується з платформою з ?src= (site / other для решти);
- боти (прев'ю посилань) позначаються й не рахуються;
- IP не зберігається, лише добовий хеш відвідувача;
- помилка запису не ламає перехід на AliExpress;
- кліки й конверсія у звіті та на сторінці /ai/earnings/.

Реальних запитів до AliExpress немає.
"""
from datetime import datetime
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

import pytest

from ai import aliexpress_service, earnings
from ai.models import AffiliateOrder
from analytics import tracking
from analytics.models import Analytics, ClickEvent
from product_engine.models import Product

KYIV = ZoneInfo("Europe/Kyiv")
NOW = datetime(2026, 12, 21, 8, 0, tzinfo=KYIV)
YESTERDAY = datetime(2026, 12, 20, 12, 0, tzinfo=KYIV)

DEFAULT_LINK = "https://s.click.aliexpress.com/e/_telegram"

IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
)
INSTAGRAM_APP = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Mobile Safari/537.36 Instagram 360.0.0.0 Android"
)
FACEBOOK_APP = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Mobile/15E148 [FBAN/FBIOS;FBAV/480.0]"
)
TELEGRAM_PREVIEW = "TelegramBot (like TwitterBot)"
FACEBOOK_PREVIEW = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.ALIEXPRESS_TRACKING_ID = "trendai_telegram"
    settings.BIO_PLATFORMS = {
        "tiktok": {"name": "TikTok"},
        "instagram": {"name": "Instagram", "tracking_id": "trendai_instagram"},
    }


@pytest.fixture
def product(db):
    return Product.objects.bulk_create([
        Product(title="Gadget", price=5, aliexpress_id="7777",
                affiliate_link=DEFAULT_LINK)
    ])[0]


def buy(client, product, src="", ua=IPHONE, **extra):
    url = f"/products/{product.pk}/buy/" + (f"?src={src}" if src else "")
    return client.get(url, HTTP_USER_AGENT=ua, **extra)


# ---------- Запис кліку ----------

@pytest.mark.parametrize("src, platform", [
    ("", "site"),
    ("telegram", "telegram"),
    ("TikTok", "tiktok"),
    ("evil", "other"),
])
def test_click_recorded_with_platform(client, product, src, platform):
    response = buy(client, product, src)

    assert response.status_code == 302
    event = ClickEvent.objects.get()
    assert event.platform == platform
    assert event.is_bot is False


def test_instagram_click(client, product):
    with mock.patch.object(
        aliexpress_service, "generate_promotion_link",
        return_value="https://s.click.aliexpress.com/e/_ig",
    ):
        buy(client, product, "instagram")

    assert ClickEvent.objects.get().platform == "instagram"


def test_telegram_click_goes_to_default_link_without_api(client, product):
    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        response = buy(client, product, "telegram")

    generate.assert_not_called()
    assert response.url == DEFAULT_LINK


def test_human_click_counts_in_old_dashboard(client, product):
    buy(client, product)
    buy(client, product)

    assert Analytics.objects.get(product=product).clicks == 2


@pytest.mark.parametrize("ua", [TELEGRAM_PREVIEW, FACEBOOK_PREVIEW])
def test_bot_click_marked_and_not_counted(client, product, ua):
    response = buy(client, product, "telegram", ua=ua)

    # Бот теж іде далі (прев'ю), але не рахується
    assert response.status_code == 302
    assert ClickEvent.objects.get().is_bot is True
    assert not Analytics.objects.filter(product=product, clicks__gt=0).exists()


@pytest.mark.parametrize("ua, bot", [
    (IPHONE, False),
    (INSTAGRAM_APP, False),
    (FACEBOOK_APP, False),
    ("", False),
    (TELEGRAM_PREVIEW, True),
    (FACEBOOK_PREVIEW, True),
    ("Mozilla/5.0 (compatible; Googlebot/2.1)", True),
    ("WhatsApp/2.24.1 A", True),
    ("python-requests/2.32", True),
    # Реальні сканери з логів продакшну (27.12.2026)
    ("Mozilla/5.0 (compatible; Dataprovider.com)", True),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like "
     "Gecko; compatible; BuiltWith/1.4; rb.gy/xprgqj) Chrome/159.0.0.0 Safari/537.36", True),
    ("tphotobot/0.1 (+https://crawler.estidraft.com/bot)", True),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 13_2_3 like Mac OS X) AppleWebKit/605.1.15 "
     "(KHTML, like Gecko) Version/13.0.3 Mobile/15E148 Safari/604.1", True),
    # Справжні браузери не чіпаємо
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like "
     "Gecko) Chrome/157.0.0.0 Safari/537.36", False),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 13_2_3 like Mac OS X) AppleWebKit/605.1.15 "
     "(KHTML, like Gecko) Mobile/15E148 [FBAN/FBIOS;FBAV/480.0]", False),
])
def test_is_bot(ua, bot):
    assert tracking.is_bot(ua) is bot


def test_ip_is_not_stored(client, product):
    buy(client, product, HTTP_X_FORWARDED_FOR="203.0.113.7, 10.0.0.1")

    event = ClickEvent.objects.get()
    stored = " ".join([event.visitor_hash, event.user_agent, event.platform])
    assert "203.0.113.7" not in stored
    # Хеш від першого IP із X-Forwarded-For (справжній клієнт)
    assert event.visitor_hash == tracking.visitor_hash("203.0.113.7", IPHONE)


def test_visitor_hash_same_person_same_day():
    day = datetime(2026, 12, 20).date()

    same = tracking.visitor_hash("1.1.1.1", IPHONE, day)
    assert same == tracking.visitor_hash("1.1.1.1", IPHONE, day)
    assert same != tracking.visitor_hash("2.2.2.2", IPHONE, day)
    # Наступного дня — інший хеш: відстежити людину довше доби не можна
    assert same != tracking.visitor_hash(
        "1.1.1.1", IPHONE, datetime(2026, 12, 21).date()
    )


def test_tracking_error_does_not_break_redirect(client, product):
    with mock.patch.object(
        ClickEvent.objects, "create", side_effect=RuntimeError("db down")
    ):
        response = buy(client, product)

    assert response.status_code == 302
    assert response.url == DEFAULT_LINK


# ---------- Звіт і конверсія ----------

def _click(product, platform, when, visitor="v1", bot=False):
    event = ClickEvent.objects.create(
        product=product, platform=platform, is_bot=bot, visitor_hash=visitor,
    )
    ClickEvent.objects.filter(pk=event.pk).update(created_at=when)


@pytest.mark.parametrize("number, word", [
    (1, "клік"), (2, "кліки"), (5, "кліків"), (11, "кліків"),
    (21, "клік"), (22, "кліки"), (112, "кліків"),
])
def test_uk_plural(number, word):
    assert earnings.uk_plural(number, ("клік", "кліки", "кліків")) == word


def test_clicks_stats_excludes_bots(product):
    _click(product, "instagram", YESTERDAY, "a")
    _click(product, "instagram", YESTERDAY, "a")
    _click(product, "tiktok", YESTERDAY, "b")
    _click(product, "instagram", YESTERDAY, "bot", bot=True)

    stats = earnings.clicks_stats(datetime(2026, 12, 20, tzinfo=KYIV))

    assert stats["clicks"] == 3
    assert stats["people"] == 2
    assert stats["by_platform"][0] == {"platform": "instagram", "clicks": 2}


def test_report_has_clicks_and_conversion(product):
    _click(product, "instagram", YESTERDAY, "a")
    _click(product, "instagram", YESTERDAY, "a")
    _click(product, "tiktok", YESTERDAY, "b")
    _click(product, "telegram", YESTERDAY, "bot", bot=True)

    text = earnings.build_report(now=NOW)

    assert "👆 Вчора: 3 кліки · 2 людини (Instagram 2 · TikTok 1)" in text
    assert "📈 Конверсія 30 днів: 0.0% (0 замовл. / 3 кліки)" in text


def test_platform_table_conversion(product):
    for index in range(10):
        _click(product, "instagram", YESTERDAY, f"v{index}")

    AffiliateOrder.objects.create(
        order_key="1:1", platform="instagram", status="Payment Completed",
        commission=Decimal("0.90"), ordered_at=YESTERDAY,
    )

    table = earnings.platform_table(30, now=NOW)
    row = table["rows"][0]

    assert row["name"] == "Instagram"
    assert (row["clicks"], row["orders"], row["conversion"]) == (10, 1, 10.0)
    assert table["conversion"] == 10.0


def test_platform_table_without_clicks_has_no_conversion(product):
    AffiliateOrder.objects.create(
        order_key="1:1", platform="telegram", status="Payment Completed",
        commission=Decimal("0.50"), ordered_at=YESTERDAY,
    )

    row = earnings.platform_table(30, now=NOW)["rows"][0]

    assert row["clicks"] == 0 and row["conversion"] is None


def test_robots_txt_blocks_buy_links(client, settings):
    settings.SECURE_SSL_REDIRECT = False
    response = client.get("/robots.txt")
    text = response.content.decode()

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/plain")
    assert "Disallow: /products/" in text
    # Вітрина і сторінки товарів (/253/) відкриті для пошуку
    assert "Disallow: /\n" not in text
