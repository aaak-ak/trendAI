"""
Аналітика заробітку:
- розбір відповіді AliExpress (порожня 405, помилка, сторінки);
- визначення платформи з tracking ID;
- синхронізація оновлює статус без дублікатів, прив'язує товар;
- ранковий звіт (з замовленнями й без), помилка теж приходить у Telegram;
- сторінка /ai/earnings/ лише після входу.

Реальних запитів до AliExpress і Telegram немає.
"""
from datetime import datetime
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import User

from ai import earnings
from ai.models import AffiliateOrder
from product_engine.models import Product

KYIV = ZoneInfo("Europe/Kyiv")
NOW = datetime(2026, 12, 21, 8, 0, tzinfo=KYIV)


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.ALIEXPRESS_TRACKING_ID = "trendai_telegram"
    settings.ALIEXPRESS_TIKTOK_TRACKING_ID = "trendai_tiktok"
    settings.BIO_PLATFORMS = {
        "tiktok": {"name": "TikTok"},
        "instagram": {"name": "Instagram", "tracking_id": "trendai_instagram"},
    }


@pytest.fixture(autouse=True)
def _no_sleep():
    with mock.patch.object(earnings.time, "sleep"):
        yield


def ok_body(orders, total=None):
    return {
        "aliexpress_affiliate_order_list_response": {
            "resp_result": {
                "resp_code": 200,
                "resp_msg": "success",
                "result": {
                    "total_record_count": len(orders) if total is None else total,
                    "orders": {"order": orders},
                },
            }
        }
    }


EMPTY = {
    "aliexpress_affiliate_order_list_response": {
        "resp_result": {"resp_code": 405, "resp_msg": "The result is empty"}
    }
}

ERROR = {"error_response": {"code": "InsufficientPermission", "msg": "no access"}}


def api_order(**kwargs):
    data = {
        "order_id": "1001",
        "sub_order_id": "1001-1",
        "tracking_id": "trendai_instagram",
        "product_id": "7777",
        "product_title": "Kitchen Organizer",
        "order_status": "Payment Completed",
        "paid_amount": "12.50",
        "estimated_paid_commission": "0.92",
        "estimated_finished_commission": "0",
        "settled_currency": "USD",
        "paid_time": "2026-12-20 02:00:00",
    }
    data.update(kwargs)
    return data


# ---------- Розбір ----------

@pytest.mark.parametrize("tracking_id, platform", [
    ("trendai_telegram", "telegram"),
    ("trendai_tiktok", "tiktok"),
    ("trendai_instagram", "instagram"),
    ("someone_else", "other"),
    ("", "other"),
])
def test_platform_for_tracking_id(tracking_id, platform):
    assert earnings.platform_for_tracking_id(tracking_id) == platform


def test_site_tracking_id_maps_to_site(settings):
    settings.ALIEXPRESS_SITE_TRACKING_ID = "trendai_site"

    assert earnings.platform_for_tracking_id("trendai_site") == "site"


def test_empty_site_tracking_id_is_not_matched(settings):
    settings.ALIEXPRESS_SITE_TRACKING_ID = ""

    assert earnings.platform_for_tracking_id("") == "other"


def test_parse_order():
    data = earnings.parse_order(api_order())

    assert data["order_key"] == "1001:1001-1"
    assert data["platform"] == "instagram"
    assert data["paid_amount"] == Decimal("12.50")
    # Нарахованої ще немає (0) — беремо очікувану
    assert data["commission"] == Decimal("0.92")
    assert data["ordered_at"].tzinfo is not None


def test_parse_settled_order_uses_finished_commission():
    data = earnings.parse_order(api_order(
        order_status="Completed Settlement",
        estimated_finished_commission="0.80",
    ))

    assert data["commission"] == Decimal("0.80")


def test_parse_order_without_id_is_skipped():
    assert earnings.parse_order({"product_id": "1"}) is None
    assert earnings.parse_order("junk") is None


def test_extract_empty_405():
    assert earnings.extract_orders(EMPTY) == ([], 0)


def test_extract_error_raises():
    with pytest.raises(earnings.EarningsError):
        earnings.extract_orders(ERROR)


def test_extract_single_order_dict():
    body = ok_body([])
    body["aliexpress_affiliate_order_list_response"]["resp_result"]["result"][
        "orders"]["order"] = api_order()

    orders, total = earnings.extract_orders(body)

    assert len(orders) == 1


# ---------- Синхронізація ----------

def _responses(by_status):
    """side_effect для request_orders: відповідь за статусом і сторінкою."""
    def fake(start, end, status, page_no):
        pages = by_status.get(status, [EMPTY])
        return pages[min(page_no, len(pages)) - 1]

    return fake


@pytest.mark.django_db
def test_sync_creates_and_links_product():
    product = Product.objects.bulk_create([
        Product(title="Organizer", price=5, aliexpress_id="7777")
    ])[0]

    with mock.patch.object(earnings, "request_orders", side_effect=_responses({
        AffiliateOrder.STATUS_PAID: [ok_body([api_order()])],
    })):
        stats = earnings.sync_orders(now=NOW)

    assert stats["created"] == 1 and not stats["errors"]
    order = AffiliateOrder.objects.get()
    assert order.product == product
    assert order.platform == "instagram"


@pytest.mark.django_db
def test_sync_updates_status_without_duplicates():
    with mock.patch.object(earnings, "request_orders", side_effect=_responses({
        AffiliateOrder.STATUS_PAID: [ok_body([api_order()])],
    })):
        earnings.sync_orders(now=NOW)

    settled = api_order(
        order_status="Completed Settlement",
        estimated_finished_commission="0.85",
    )

    with mock.patch.object(earnings, "request_orders", side_effect=_responses({
        AffiliateOrder.STATUS_SETTLED: [ok_body([settled])],
    })):
        stats = earnings.sync_orders(now=NOW)

    assert stats["updated"] == 1
    order = AffiliateOrder.objects.get()
    assert order.status == "Completed Settlement"
    assert order.commission == Decimal("0.85")


@pytest.mark.django_db
def test_sync_reads_all_pages(monkeypatch):
    monkeypatch.setattr(earnings, "PAGE_SIZE", 2)
    page1 = [api_order(sub_order_id="a"), api_order(sub_order_id="b")]
    page2 = [api_order(sub_order_id="c")]

    with mock.patch.object(earnings, "request_orders", side_effect=_responses({
        AffiliateOrder.STATUS_PAID: [ok_body(page1, 3), ok_body(page2, 3)],
    })):
        stats = earnings.sync_orders(now=NOW)

    assert stats["created"] == 3


@pytest.mark.django_db
def test_sync_empty_everywhere_is_fine():
    with mock.patch.object(earnings, "request_orders", return_value=EMPTY):
        stats = earnings.sync_orders(now=NOW)

    assert stats == {"fetched": 0, "created": 0, "updated": 0, "errors": []}


@pytest.mark.django_db
def test_sync_all_errors_raises():
    with mock.patch.object(earnings, "request_orders", return_value=ERROR):
        with pytest.raises(earnings.EarningsError):
            earnings.sync_orders(now=NOW)


@pytest.mark.django_db
def test_sync_partial_error_keeps_other_statuses():
    def fake(start, end, status, page_no):
        if status == AffiliateOrder.STATUS_INVALID:
            return ERROR
        if status == AffiliateOrder.STATUS_PAID:
            return ok_body([api_order()])
        return EMPTY

    with mock.patch.object(earnings, "request_orders", side_effect=fake):
        stats = earnings.sync_orders(now=NOW)

    assert stats["created"] == 1
    assert len(stats["errors"]) == 1


# ---------- Звіт ----------

def _order(key, platform, commission, when, status="Payment Completed", **kw):
    return AffiliateOrder.objects.create(
        order_key=key, platform=platform, commission=Decimal(commission),
        ordered_at=when, status=status, product_title="Kitchen Organizer", **kw
    )


@pytest.mark.django_db
def test_report_without_orders():
    lines = earnings.build_report(now=NOW).splitlines()

    assert lines[0] == "💰 Вчора: 0 замовлень"
    assert lines[1] == "🧾 Витрати вчора: AI $0.00 (0 запитів) · постійні не задано"


@pytest.mark.django_db
def test_report_with_orders():
    yesterday = datetime(2026, 12, 20, 12, 0, tzinfo=KYIV)
    _order("1", "instagram", "0.92", yesterday)
    _order("2", "tiktok", "0.50", yesterday)
    _order("3", "instagram", "9.99", yesterday, status="Invalid")
    _order("4", "telegram", "0.30", datetime(2026, 12, 10, 12, 0, tzinfo=KYIV),
           status="Completed Settlement")

    text = earnings.build_report(now=NOW)

    assert "Вчора: 2 замовл. · $1.42 комісії" in text
    assert "Instagram 1" in text and "TikTok 1" in text
    assert "30 днів: 3 замовл. · $1.72 (нараховано $0.30)" in text
    assert "Топ:" in text
    # Недійсне замовлення не рахується
    assert "9.99" not in text


@pytest.mark.django_db
def test_daily_report_sends_to_admin():
    with mock.patch.object(earnings, "request_orders", return_value=EMPTY), \
         mock.patch("ai.telegram.send_admin_message") as send:
        earnings.run_daily_report(now=NOW)

    text = send.call_args.args[0]
    send.assert_called_once()
    assert text.startswith("💰 Вчора: 0 замовлень\n🧾 Витрати вчора")


@pytest.mark.django_db
def test_daily_report_failure_is_reported():
    with mock.patch.object(earnings, "request_orders", return_value=ERROR), \
         mock.patch("ai.telegram.send_admin_message") as send:
        assert earnings.run_daily_report(now=NOW) is None

    assert send.call_args.args[0].startswith("❌")


def test_beat_schedule_has_earnings_report(settings):
    schedule = settings.CELERY_BEAT_SCHEDULE["daily-earnings-report"]

    assert schedule["task"] == "ai.tasks.run_daily_earnings_report"


# ---------- Сторінка ----------

@pytest.mark.django_db
def test_earnings_page_requires_login(client):
    response = client.get("/ai/earnings/")

    assert response.status_code == 302
    assert "/login" in response.url or "login" in response.url


@pytest.mark.django_db
def test_earnings_page_shows_orders(client):
    user = User.objects.create_user(username="owner", password="pass-12345")
    client.force_login(user)
    _order("1", "instagram", "0.92", datetime.now(KYIV))

    response = client.get("/ai/earnings/")
    html = response.content.decode()

    assert response.status_code == 200
    assert "Instagram" in html
    assert "0.92" in html


@pytest.mark.django_db
def test_sync_button_runs_sync(client):
    user = User.objects.create_user(username="owner", password="pass-12345")
    client.force_login(user)

    with mock.patch.object(earnings, "request_orders", return_value=EMPTY) as request:
        response = client.post("/ai/earnings/sync/")

    assert response.status_code == 302
    assert request.call_count == len(AffiliateOrder.STATUSES)
