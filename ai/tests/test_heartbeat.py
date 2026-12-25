"""
Щоденний «пульс» (ai/heartbeat.py):
- конвеєр: виконано / впав / не запускався / вимкнений;
- Reels за добу й черга;
- токен Meta: дійсний / помилка / автопублікація вимкнена;
- без TELEGRAM_ADMIN_CHAT_ID нічого не надсилається; помилки не ламають задачу.
"""
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import pytest

from ai import heartbeat, meta
from ai.models import Job, Publication, Video
from product_engine.models import Product

KYIV = ZoneInfo("Europe/Kyiv")
NOW = datetime(2026, 12, 25, 8, 0, tzinfo=KYIV)
TOKEN = "SECRET-PAGE-TOKEN"


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.PIPELINE_ENABLED = True
    settings.META_AUTOPUBLISH = True
    settings.META_PAGE_ACCESS_TOKEN = TOKEN
    settings.META_PAGE_ID = "111"
    settings.META_IG_USER_ID = "222"
    settings.META_GRAPH_VERSION = "v24.0"


@pytest.fixture
def token_ok():
    with mock.patch.object(meta, "check_page_token", return_value="Trend.ai Deals"):
        yield


def make_publication(platform, status, **kwargs):
    product = Product.objects.bulk_create([Product(title="P", price=1)])[0]
    video = Video.objects.create(product=product, status="READY")
    return Publication.objects.create(
        product=product, video=video, platform=platform, status=status,
        scheduled_at=kwargs.pop("scheduled_at", NOW), **kwargs,
    )


def make_pipeline(status, **kwargs):
    job = Job.objects.create(kind=Job.KIND_PIPELINE, status=status, **kwargs)
    Job.objects.filter(pk=job.pk).update(created_at=NOW - timedelta(hours=2))
    return job


@pytest.mark.django_db
def test_heartbeat_all_good(token_ok):
    make_pipeline(Job.STATUS_DONE, result={"imported": 5, "videos_queued": 5, "published": 5})
    make_publication("facebook", Publication.STATUS_PUBLISHED, published_at=NOW - timedelta(hours=3))
    make_publication("instagram", Publication.STATUS_PUBLISHED, published_at=NOW - timedelta(hours=3))
    make_publication("facebook", Publication.STATUS_QUEUED, scheduled_at=NOW + timedelta(hours=1))

    text = heartbeat.build_heartbeat(NOW)

    assert "✅ Worker & scheduler: running" in text
    assert "✅ Pipeline: imported 5 · videos 5 · Telegram 5" in text
    assert "✅ 2 (Facebook 1, Instagram 1)" in text
    assert "Queue: 1 · next 25.12 09:00 (Facebook)" in text
    assert "✅ Meta token: Trend.ai Deals · Instagram, Facebook" in text
    assert TOKEN not in text


@pytest.mark.django_db
def test_heartbeat_pipeline_failed(token_ok):
    make_pipeline(Job.STATUS_FAILED, error="AliExpress <down>")

    assert "❌ Pipeline failed: AliExpress &lt;down&gt;" in heartbeat.build_heartbeat(NOW)


@pytest.mark.django_db
def test_heartbeat_pipeline_missing(token_ok, settings):
    assert "⚠️ Pipeline: did not run today" in heartbeat.build_heartbeat(NOW)

    settings.PIPELINE_ENABLED = False
    assert "⏸ Pipeline: off" in heartbeat.build_heartbeat(NOW)


@pytest.mark.django_db
def test_heartbeat_reports_failed_reels_and_empty_queue(token_ok):
    make_publication("instagram", Publication.STATUS_FAILED, scheduled_at=NOW - timedelta(hours=5))

    text = heartbeat.build_heartbeat(NOW)

    assert "❌ 1" in text
    assert "Queue: empty" in text


@pytest.mark.django_db
def test_heartbeat_meta_token_error():
    error = meta.MetaError("HTTP 400: Cannot call API for app · code 200")

    with mock.patch.object(meta, "check_page_token", side_effect=error):
        text = heartbeat.build_heartbeat(NOW)

    assert "❌ Meta token: HTTP 400: Cannot call API for app" in text
    assert "developers.facebook.com" in text


@pytest.mark.django_db
def test_heartbeat_autopublish_off(settings):
    settings.META_AUTOPUBLISH = False

    with mock.patch.object(meta, "check_page_token") as check:
        text = heartbeat.build_heartbeat(NOW)

    assert "⏸ Autopublish: off" in text
    check.assert_not_called()


@pytest.mark.django_db
def test_run_heartbeat_sends_to_admin(token_ok, settings):
    settings.TELEGRAM_ADMIN_CHAT_ID = "12345"

    with mock.patch("ai.telegram.send_admin_message", return_value=True) as send:
        assert heartbeat.run_heartbeat() is True

    assert "daily status" in send.call_args.args[0]


@pytest.mark.django_db
def test_run_heartbeat_without_admin_chat(settings):
    settings.TELEGRAM_ADMIN_CHAT_ID = ""

    with mock.patch("ai.telegram.send_admin_message") as send:
        assert heartbeat.run_heartbeat() is False

    send.assert_not_called()


@pytest.mark.django_db
def test_run_heartbeat_never_raises(settings):
    settings.TELEGRAM_ADMIN_CHAT_ID = "12345"

    with mock.patch.object(heartbeat, "build_heartbeat", side_effect=RuntimeError("db down")):
        assert heartbeat.run_heartbeat() is False


def test_beat_schedule_has_heartbeat(settings):
    entry = settings.CELERY_BEAT_SCHEDULE["daily-heartbeat"]
    assert entry["task"] == "ai.tasks.run_daily_heartbeat"


# ---------- Перевірка токена ----------

def _reply(data, status=200):
    return mock.Mock(status_code=status, json=mock.Mock(return_value=data))


def test_check_page_token_ok():
    with mock.patch.object(meta.requests, "request", return_value=_reply({"id": "111", "name": "Trend.ai Deals"})) as request:
        assert meta.check_page_token() == "Trend.ai Deals"

    assert request.call_args.kwargs["headers"]["Authorization"] == f"OAuth {TOKEN}"
    assert TOKEN not in request.call_args.args[1]


def test_check_page_token_user_token_is_rejected():
    # Типова помилка: у Railway токен профілю, а не сторінки
    with mock.patch.object(meta.requests, "request", return_value=_reply({"id": "999", "name": "Profile"})):
        with pytest.raises(meta.MetaError, match="not META_PAGE_ID"):
            meta.check_page_token()
